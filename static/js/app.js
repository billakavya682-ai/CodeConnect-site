/* CodeConnect shared client: theme, CSRF, toasts, editor wrapper, live notifications. */
(function () {
  'use strict';
  const CC = (window.CC = window.CC || {});
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  CC.$ = $; CC.$$ = $$;
  CC.csrf = $('meta[name="csrf-token"]')?.content || '';
  CC.me = document.body.dataset.user || '';
  CC.role = document.body.dataset.role || '';

  /* ---- CSRF token on every ordinary form ---- */
  $$('form').forEach((f) => {
    if ((f.method || '').toLowerCase() === 'post' && !f.querySelector('input[name="csrf_token"]')) {
      const i = document.createElement('input');
      i.type = 'hidden'; i.name = 'csrf_token'; i.value = CC.csrf; f.appendChild(i);
    }
  });

  /* ---- Theme ---- */
  const themeBtn = $('#themeToggle');
  const setThemeIcon = () => { if (themeBtn) themeBtn.textContent = document.documentElement.dataset.theme === 'dark' ? '☀' : '☾'; };
  setThemeIcon();
  themeBtn?.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('cc-theme', next); } catch (e) {}
    setThemeIcon();
  });

  /* ---- Mobile nav & flash close ---- */
  $('#menuToggle')?.addEventListener('click', () => $('.nav-links')?.classList.toggle('open'));
  $$('.flash .x').forEach((b) => b.addEventListener('click', () => b.parentElement.remove()));
  setTimeout(() => $$('.flash.success').forEach((f) => { f.style.transition = 'opacity .4s'; f.style.opacity = '0'; setTimeout(() => f.remove(), 400); }), 6000);

  /* ---- Toasts ---- */
  CC.toast = function (title, text, kind, href) {
    let box = $('#toasts');
    if (!box) { box = document.createElement('div'); box.id = 'toasts'; box.className = 'toasts'; document.body.appendChild(box); }
    const t = document.createElement('div');
    t.className = 'toast ' + (kind || '');
    const wrap = document.createElement('div');
    const b = document.createElement('b'); b.textContent = title;
    const p = document.createElement('div'); p.className = 'small'; p.textContent = text || '';
    wrap.append(b, p);
    if (href) { const a = document.createElement('a'); a.href = href; a.className = 'small'; a.textContent = 'Open room →'; wrap.appendChild(a); }
    t.appendChild(wrap);
    box.appendChild(t);
    setTimeout(() => { t.style.transition = 'opacity .4s, transform .4s'; t.style.opacity = '0'; t.style.transform = 'translateY(8px)'; setTimeout(() => t.remove(), 450); }, 6500);
  };

  /* ---- JSON helper ---- */
  CC.postJSON = async function (url, body) {
    const r = await fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRFToken': CC.csrf, 'X-Requested-With': 'fetch' },
      body: JSON.stringify(body || {}),
    });
    let data = {};
    try { data = await r.json(); } catch (e) { data = { ok: false, error: 'Unexpected server response (HTTP ' + r.status + ').' }; }
    if (r.status === 401) data.error = data.error || 'Please sign in again.';
    data._status = r.status;
    return data;
  };

  /* ---- Code editor wrapper (CodeMirror with textarea fallback) ---- */
  CC.editor = function (textarea, opts) {
    opts = opts || {};
    const keys = opts.keys || {};
    let cm = null;
    if (window.CodeMirror) {
      const extra = {};
      Object.keys(keys).forEach((k) => { extra[k] = () => keys[k](); });
      cm = CodeMirror.fromTextArea(textarea, {
        mode: 'python', theme: 'cc', lineNumbers: true, indentUnit: 4, tabSize: 4, indentWithTabs: false,
        matchBrackets: true, autoCloseBrackets: true, styleActiveLine: true, lineWrapping: false,
        extraKeys: Object.assign({
          Tab: (c) => (c.somethingSelected() ? c.indentSelection('add') : c.replaceSelection('    ', 'end')),
          'Shift-Tab': (c) => c.indentSelection('subtract'),
          'Ctrl-/': (c) => toggleComment(c), 'Cmd-/': (c) => toggleComment(c),
        }, extra),
      });
    } else {
      textarea.addEventListener('keydown', (e) => {
        if (e.key === 'Tab') { e.preventDefault(); textarea.setRangeText('    ', textarea.selectionStart, textarea.selectionEnd, 'end'); }
        Object.keys(keys).forEach((k) => {
          const [mod, key] = k.split('-');
          if (mod === 'Ctrl' && e.ctrlKey && e.key.toLowerCase() === key.toLowerCase()) { e.preventDefault(); keys[k](); }
        });
      });
    }
    function toggleComment(c) {
      const from = c.getCursor('from').line, to = c.getCursor('to').line;
      const lines = []; for (let i = from; i <= to; i++) lines.push(c.getLine(i));
      const allCommented = lines.filter((l) => l.trim()).every((l) => /^\s*#/.test(l));
      c.operation(() => {
        for (let i = from; i <= to; i++) {
          const l = c.getLine(i);
          if (!l.trim()) continue;
          const next = allCommented ? l.replace(/^(\s*)# ?/, '$1') : l.replace(/^(\s*)/, '$1# ');
          c.replaceRange(next, { line: i, ch: 0 }, { line: i, ch: l.length }, '+comment');
        }
      });
    }
    const api = {
      cm,
      get: () => (cm ? cm.getValue() : textarea.value),
      set: (v) => { if (cm) cm.setValue(v); else textarea.value = v; },
      focus: () => (cm ? cm.focus() : textarea.focus()),
      /* Replace only the changed region so local cursors/selections survive remote edits. */
      patch: function (next) {
        const cur = api.get();
        if (cur === next) return;
        let s = 0; const max = Math.min(cur.length, next.length);
        while (s < max && cur[s] === next[s]) s++;
        let e1 = cur.length, e2 = next.length;
        while (e1 > s && e2 > s && cur[e1 - 1] === next[e2 - 1]) { e1--; e2--; }
        const ins = next.slice(s, e2);
        if (cm) {
          cm.replaceRange(ins, cm.posFromIndex(s), cm.posFromIndex(e1), 'remote');
        } else {
          const a = textarea.selectionStart, b = textarea.selectionEnd;
          const shift = (p) => (p <= s ? p : p >= e1 ? p + ins.length - (e1 - s) : s + ins.length);
          textarea.value = next; textarea.setSelectionRange(shift(a), shift(b));
        }
      },
      onChange: function (fn) {
        if (cm) cm.on('change', (c, ch) => { if (ch.origin !== 'remote' && ch.origin !== 'setValue') fn(); });
        else textarea.addEventListener('input', fn);
      },
      cursorLine: () => (cm ? cm.getCursor().line + 1 : null),
    };
    return api;
  };

  /* ---- Output rendering ---- */
  CC.renderOutput = function (el, d, meta) {
    el.textContent = '';
    if (meta) { const m = document.createElement('div'); m.className = 'meta'; m.textContent = meta; el.appendChild(m); }
    if (d.output) { const o = document.createElement('span'); o.textContent = d.output + (d.error ? '\n' : ''); el.appendChild(o); }
    if (d.error) { const e = document.createElement('span'); e.className = 'err'; e.textContent = d.error; el.appendChild(e); }
    if (!d.output && !d.error) { const n = document.createElement('span'); n.className = 'meta'; n.textContent = 'Program finished with no output.'; el.appendChild(n); }
    if (d.ms != null) { const t = document.createElement('div'); t.className = d.ok ? 'ok' : 'err'; t.textContent = '\n' + (d.ok ? '✓ Exited normally' : '✗ Exited with an error') + ' · ' + d.ms + ' ms'; el.appendChild(t); }
  };

  /* ---- Live connection shared across pages ---- */
  if (CC.me && window.io) {
    const socket = (CC.socket = io({ transports: ['websocket', 'polling'] }));
    socket.on('mentor_event', (e) => {
      if (CC.room && CC.room === e.username && e.kind === 'chat') return; // already visible in the room
      const href = '/practice/' + encodeURIComponent(e.username);
      if (e.kind === 'help') CC.toast('✋ Help requested', e.text, 'help', href);
      else if (e.kind === 'submission') CC.toast('📥 New submission', e.text, 'ok');
      else CC.toast('💬 New message', e.text, '', href);
      if (e.kind === 'help') bumpBell();
    });
    socket.on('student_event', (e) => CC.toast('📌 Update', e.text, 'ok'));
    socket.on('help_update', (e) => {
      const card = document.querySelector('[data-room-card="' + e.username + '"]');
      if (card) {
        card.classList.toggle('needs-help', e.active);
        const b = card.querySelector('.help-badge'); if (b) b.hidden = !e.active;
      }
      if (!e.active) refreshBell();
    });
    socket.on('online_students', (d) => {
      const online = new Set(d.online || []);
      $$('[data-online-user]').forEach((el) => {
        const on = online.has(el.dataset.onlineUser);
        el.classList.toggle('online', on);
      });
      $$('[data-online-label]').forEach((el) => {
        const on = online.has(el.dataset.onlineLabel);
        el.className = 'badge ' + (on ? 'green' : '');
        el.innerHTML = on ? '<i class="pulse"></i> In room' : 'Offline';
      });
      const cnt = $('#onlineCount'); if (cnt) cnt.textContent = online.size;
    });
  }
  const bell = $('#helpBell');
  function bumpBell() { if (!bell) return; const n = (parseInt(bell.textContent, 10) || 0) + 1; bell.textContent = n; bell.classList.add('show'); }
  function refreshBell() { if (!bell) return; const n = Math.max((parseInt(bell.textContent, 10) || 0) - 1, 0); bell.textContent = n; bell.classList.toggle('show', n > 0); }
})();
