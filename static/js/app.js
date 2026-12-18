/**
 * CodeConnect - shared client code.
 * Theme switching, CSRF handling, notifications, the code editor wrapper
 * and the application-wide Socket.IO connection.
 */
(function () {
  'use strict';

  const CC = (window.CC = window.CC || {});
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  CC.$ = $;
  CC.$$ = $$;
  CC.csrf = $('meta[name="csrf-token"]')?.content || '';
  CC.me = document.body.dataset.user || '';
  CC.langs = window.CC_LANGS || { python: { label: 'Python 3', mode: 'python', template: '' } };
  CC.avatarClass = function (username, role) {
    if (role === 'mentor') return 'av-mentor';
    let n = 0;
    for (const ch of username || '') n += ch.charCodeAt(0);
    return 'av-' + (n % 6);
  };
  CC.initials = function (name) {
    const parts = String(name || '?').trim().split(/\s+/);
    return ((parts[0][0] || '?') + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
  };
  CC.role = document.body.dataset.role || '';

  // Attach the CSRF token to every POST form.
  $$('form').forEach((form) => {
    if ((form.method || '').toLowerCase() === 'post' && !form.querySelector('input[name="csrf_token"]')) {
      const input = document.createElement('input');
      input.type = 'hidden';
      input.name = 'csrf_token';
      input.value = CC.csrf;
      form.appendChild(input);
    }
  });

  // ---------------------------------------------------------------- theme
  const themeIcon = $('#themeIcon');
  const syncThemeIcon = () => themeIcon?.setAttribute('href', document.documentElement.dataset.theme === 'dark' ? '#i-sun' : '#i-moon');
  syncThemeIcon();
  $('#themeToggle')?.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('cc-theme', next); } catch (e) { /* storage unavailable */ }
    syncThemeIcon();
  });

  // ---------------------------------------------------------------- navigation & alerts
  $('#menuToggle')?.addEventListener('click', () => $('#nav')?.classList.toggle('open'));
  $$('.alert-close').forEach((btn) => btn.addEventListener('click', () => btn.closest('.alert').remove()));
  setTimeout(() => $$('main > .alert-success').forEach((el) => el.remove()), 8000);

  // ---------------------------------------------------------------- toasts
  const ICONS = { info: 'i-bell', success: 'i-check-circle', warning: 'i-bell', error: 'i-alert' };
  CC.toast = function (title, text, kind, href) {
    kind = kind || 'info';
    const toast = document.createElement('div');
    toast.className = 'toast ' + kind;
    toast.innerHTML = '<svg class="i" aria-hidden="true"><use href="#' + ICONS[kind] + '"></use></svg><div></div>';
    const body = toast.lastChild;
    const t = document.createElement('div'); t.className = 'toast-title'; t.textContent = title;
    const p = document.createElement('div'); p.className = 'toast-text'; p.textContent = text || '';
    body.append(t, p);
    if (href) {
      const a = document.createElement('a'); a.href = href; a.className = 'small'; a.textContent = 'Open room';
      body.appendChild(a);
    }
    $('#toasts').appendChild(toast);
    setTimeout(() => toast.remove(), 7000);
  };

  // ---------------------------------------------------------------- HTTP helper
  CC.postJSON = async function (url, body) {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRFToken': CC.csrf, 'X-Requested-With': 'fetch' },
      body: JSON.stringify(body || {}),
    });
    let data;
    try { data = await res.json(); } catch (e) { data = { ok: false, error: 'Unexpected server response (HTTP ' + res.status + ').' }; }
    data._status = res.status;
    return data;
  };

  // ---------------------------------------------------------------- editor wrapper
  /** Wraps a textarea in CodeMirror when available, with a plain textarea fallback. */
  CC.editor = function (textarea, opts) {
    const keys = (opts && opts.keys) || {};
    let cm = null;

    if (window.CodeMirror) {
      const extraKeys = {
        Tab: (c) => (c.somethingSelected() ? c.indentSelection('add') : c.replaceSelection('    ', 'end')),
        'Shift-Tab': (c) => c.indentSelection('subtract'),
        'Ctrl-/': toggleComment,
        'Cmd-/': toggleComment,
      };
      Object.keys(keys).forEach((k) => { extraKeys[k] = () => keys[k](); });
      cm = CodeMirror.fromTextArea(textarea, {
        mode: 'python', theme: 'cc', lineNumbers: true, indentUnit: 4, tabSize: 4,
        matchBrackets: true, autoCloseBrackets: true, styleActiveLine: true, extraKeys,
        gutters: (opts && opts.gutters) || ['CodeMirror-linenumbers'],
        readOnly: !!(opts && opts.readOnly),
      });
    } else {
      textarea.addEventListener('keydown', (e) => {
        if (e.key === 'Tab') {
          e.preventDefault();
          textarea.setRangeText('    ', textarea.selectionStart, textarea.selectionEnd, 'end');
        }
        Object.keys(keys).forEach((k) => {
          const [mod, key] = k.split('-');
          if (mod === 'Ctrl' && e.ctrlKey && e.key.toLowerCase() === key.toLowerCase()) { e.preventDefault(); keys[k](); }
        });
      });
    }

    function toggleComment(c) {
      const from = c.getCursor('from').line;
      const to = c.getCursor('to').line;
      const lines = [];
      for (let i = from; i <= to; i++) lines.push(c.getLine(i));
      const mark = c.getOption('mode') === 'python' ? '#' : '//';
      const commented = lines.filter((l) => l.trim()).every((l) => l.trim().startsWith(mark));
      c.operation(() => {
        for (let i = from; i <= to; i++) {
          const line = c.getLine(i);
          if (!line.trim()) continue;
          const indent = line.match(/^\s*/)[0];
          const rest = line.slice(indent.length);
          const next = commented ? indent + rest.slice(mark.length).replace(/^ /, '') : indent + mark + ' ' + rest;
          c.replaceRange(next, { line: i, ch: 0 }, { line: i, ch: line.length }, '+comment');
        }
      });
    }

    const api = {
      cm,
      get: () => (cm ? cm.getValue() : textarea.value),
      set: (value) => (cm ? cm.setValue(value) : (textarea.value = value)),
      setLanguage(lang) { if (cm) cm.setOption('mode', (CC.langs[lang] || { mode: 'python' }).mode); },
      /** Replace only the changed region so local cursors and selections are preserved. */
      patch(next) {
        const cur = api.get();
        if (cur === next) return;
        let start = 0;
        const max = Math.min(cur.length, next.length);
        while (start < max && cur[start] === next[start]) start++;
        let endCur = cur.length;
        let endNext = next.length;
        while (endCur > start && endNext > start && cur[endCur - 1] === next[endNext - 1]) { endCur--; endNext--; }
        const insert = next.slice(start, endNext);
        if (cm) {
          cm.replaceRange(insert, cm.posFromIndex(start), cm.posFromIndex(endCur), 'remote');
        } else {
          const a = textarea.selectionStart;
          const b = textarea.selectionEnd;
          const shift = (p) => (p <= start ? p : p >= endCur ? p + insert.length - (endCur - start) : start + insert.length);
          textarea.value = next;
          textarea.setSelectionRange(shift(a), shift(b));
        }
      },
      onChange(fn) {
        if (cm) cm.on('change', (c, change) => { if (change.origin !== 'remote' && change.origin !== 'setValue') fn(); });
        else textarea.addEventListener('input', fn);
      },
    };
    return api;
  };

  // ---------------------------------------------------------------- program output
  CC.renderOutput = function (el, d, heading) {
    el.textContent = '';
    const add = (cls, text) => { const s = document.createElement('span'); if (cls) s.className = cls; s.textContent = text; el.appendChild(s); };
    if (heading) add('meta', heading + '\n');
    if (d.output) add('', d.output + '\n');
    if (d.error) add('err', d.error + '\n');
    if (!d.output && !d.error) add('meta', '(no output)\n');
    if (d.ms != null) add(d.ok ? 'ok' : 'err', '\n' + (d.ok ? 'Process finished' : 'Process failed') + ' in ' + d.ms + ' ms');
  };

  // ---------------------------------------------------------------- live notifications
  const counter = $('#helpCounter');
  const setCounter = (delta) => {
    if (!counter) return;
    const n = Math.max((parseInt(counter.textContent, 10) || 0) + delta, 0);
    counter.textContent = n;
    counter.classList.toggle('show', n > 0);
  };

  if (CC.me && window.io) {
    const socket = (CC.socket = io({ transports: ['websocket', 'polling'] }));

    socket.on('mentor_event', (e) => {
      const href = '/practice/' + encodeURIComponent(e.username);
      if (e.kind === 'help') { CC.toast('Help requested', e.text, 'warning', href); setCounter(1); }
      else if (e.kind === 'submission') CC.toast('New submission', e.text, 'success');
      else if (CC.room !== e.username) CC.toast('New message', e.text, 'info', href);
    });
    // Live data: sections marked data-live="name" are reloaded from the server when a student submits
    // or signs up, so mentor pages stay current without a manual refresh.
    CC.liveRefresh = (() => {
      let timer = null, busy = false, again = false;
      const swap = async () => {
        if (busy) { again = true; return; }
        busy = true;
        try {
          const res = await fetch(location.href, { credentials: 'same-origin', cache: 'no-store' });
          if (!res.ok || res.redirected) return;
          const fresh = new DOMParser().parseFromString(await res.text(), 'text/html');
          let changed = false;
          $$('[data-live]').forEach((el) => {
            const next = fresh.querySelector('[data-live="' + el.dataset.live + '"]');
            if (!next || next.innerHTML === el.innerHTML) return;
            if (el.contains(document.activeElement) && document.activeElement !== document.body) { again = true; return; }
            next.classList.add('live-updated');
            el.replaceWith(next);
            setTimeout(() => next.classList.remove('live-updated'), 2000);
            changed = true;
          });
          if (changed) document.dispatchEvent(new CustomEvent('cc:live-refreshed'));
        } catch (err) { /* network hiccup: the next event or reconnect will retry */ }
        finally {
          busy = false;
          if (again) { again = false; timer = setTimeout(swap, 1500); }
        }
      };
      return () => { clearTimeout(timer); timer = setTimeout(swap, 300); };
    })();
    let connectedOnce = false;
    socket.on('connect', () => {
      if (connectedOnce && $('[data-live]')) CC.liveRefresh();  // catch up on anything missed while offline
      connectedOnce = true;
    });
    socket.on('live_refresh', () => { if ($('[data-live]')) CC.liveRefresh(); });

    socket.on('student_event', (e) => CC.toast('Update', e.text, 'info'));
    socket.on('help_update', (e) => {
      const card = document.querySelector('[data-room-card="' + e.username + '"]');
      if (card) {
        card.classList.toggle('needs-help', e.active);
        const badge = card.querySelector('.help-badge');
        if (badge) badge.hidden = !e.active;
      }
      if (!e.active) setCounter(-1);
    });
    socket.on('online_students', (d) => {
      const online = new Set(d.online || []);
      $$('[data-online-user]').forEach((el) => el.classList.toggle('online', online.has(el.dataset.onlineUser)));
      $$('[data-online-label]').forEach((el) => {
        const on = online.has(el.dataset.onlineLabel);
        el.querySelector('.status-dot')?.classList.toggle('on', on);
        el.lastChild.textContent = on ? (el.closest('.room-card') ? 'Online' : 'In practice room') : 'Offline';
      });
      const count = $('#onlineCount');
      if (count) count.textContent = online.size;
    });
  }
})();
