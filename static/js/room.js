/**
 * CodeConnect - practice room client.
 * Live code sync (with merging of non-overlapping edits), presence, chat,
 * typing indicator, shared run console, help requests and mentor feedback.
 */
(function () {
  'use strict';

  const CC = window.CC;
  const $ = CC.$;
  const cfg = $('#room').dataset;
  const ROOM = (CC.room = cfg.room);
  const isMentor = cfg.mentor === '1';
  const socket = CC.socket;
  const output = $('#practiceOutput');
  const syncStatus = $('#syncStatus');
  const capitalize = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const timeOf = (stamp) => (stamp || '').split(' ')[1] || stamp;

  const editor = CC.editor($('#practiceCode'), { keys: { 'Ctrl-Enter': runCode, 'Cmd-Enter': runCode }, gutters: ['CodeMirror-linenumbers', 'cc-comments'] });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); saveCode(); }
  });

  function setSync(text, state) {
    syncStatus.textContent = text;
    syncStatus.className = 'sync-state' + (state ? ' ' + state : '');
  }

  // ------------------------------------------------------------ live code sync
  let lastSynced = editor.get();
  let sendTimer = null;

  function diffRegion(base, next) {
    let s = 0;
    const max = Math.min(base.length, next.length);
    while (s < max && base[s] === next[s]) s++;
    let e1 = base.length;
    let e2 = next.length;
    while (e1 > s && e2 > s && base[e1 - 1] === next[e2 - 1]) { e1--; e2--; }
    return { s, e: e1, ins: next.slice(s, e2) };
  }

  function scheduleSend(delay) {
    clearTimeout(sendTimer);
    sendTimer = setTimeout(sendCode, delay);
  }

  function sendCode() {
    if (!socket || !socket.connected) { setSync('Offline – use Save', 'warn'); return; }
    const code = editor.get();
    setSync('Saving…');
    socket.emit('practice_code_change', { username: ROOM, code }, (ack) => {
      if (ack && ack.ok) { lastSynced = code; setSync('Saved ' + timeOf(ack.updated), 'ok'); }
      else setSync((ack && ack.error) || 'Sync failed', 'err');
    });
  }

  editor.onChange(() => { setSync('Editing…'); scheduleSend(300); });

  function applyRemote(remote, by) {
    const local = editor.get();
    if (local === lastSynced) {
      editor.patch(remote);
    } else {
      // Unsent local edits: merge when both edits touch different regions.
      const base = lastSynced;
      const l = diffRegion(base, local);
      const r = diffRegion(base, remote);
      if (r.e < l.s || r.s > l.e) {
        const merged = r.e < l.s
          ? base.slice(0, r.s) + r.ins + base.slice(r.e, l.s) + l.ins + base.slice(l.e)
          : base.slice(0, l.s) + l.ins + base.slice(l.e, r.s) + r.ins + base.slice(r.e);
        editor.patch(merged);
      } else {
        setSync('Conflicting edit from ' + by + ' – kept your version', 'warn');
      }
      scheduleSend(150);
    }
    lastSynced = remote;
    if (local === editor.get() && local !== remote) return;
    setSync('Edited by ' + by, 'ok');
  }

  // ------------------------------------------------------------ connection & presence
  const connDot = $('#connDot');
  const liveText = $('#liveText');
  let people = [];

  function setConnection(on, text) {
    connDot.className = 'status-dot ' + (on ? 'on' : 'off');
    liveText.textContent = text;
  }

  function renderPresence() {
    const box = $('#presence');
    box.textContent = '';
    people.forEach((p) => {
      const a = document.createElement('span');
      a.className = 'avatar sm ' + CC.avatarClass(p.username, p.role);
      a.textContent = CC.initials(p.name || p.username);
      a.title = (p.name || p.username) + (p.username === CC.me ? ' (you)' : '');
      box.appendChild(a);
    });
    const others = people.filter((p) => p.username !== CC.me).map((p) => p.name || capitalize(p.username));
    setConnection(true, others.length ? 'Live with ' + others.join(', ') : 'Live');
  }

  if (socket) {
    const join = () => socket.emit('join_practice', { username: ROOM }, (ack) => {
      if (ack && ack.ok) renderPresence(); else setConnection(false, 'Not authorised');
    });
    socket.on('connect', () => { join(); refreshChat(); });
    if (socket.connected) join();
    socket.on('disconnect', () => setConnection(false, 'Reconnecting…'));
    socket.on('connect_error', () => setConnection(false, 'Offline'));

    socket.on('practice_code_sync', (d) => {
      if (d.code !== editor.get() && editor.get() === lastSynced) editor.patch(d.code);
      lastSynced = d.code;
    });
    socket.on('practice_code_update', (d) => applyRemote(d.code, capitalize(d.by)));
    socket.on('presence', (d) => { people = d.people || []; renderPresence(); });

    socket.on('practice_chat_message', (m) => {
      addMessage(m);
      if (m.username !== CC.me) $('#typing').textContent = '';
    });
    let typingTimer = null;
    socket.on('typing', (d) => {
      clearTimeout(typingTimer);
      $('#typing').textContent = d.active ? (d.name || capitalize(d.username)) + ' is typing…' : '';
      if (d.active) typingTimer = setTimeout(() => { $('#typing').textContent = ''; }, 4000);
    });

    socket.on('practice_run_result', (d) => {
      addRun(d);
      if (d.by !== CC.me) CC.renderOutput(output, d, 'Run by ' + (d.name || capitalize(d.by)) + ' at ' + timeOf(d.ran));
    });
    socket.on('help_update', (d) => { if (d.username === ROOM) setHelp(d.active, d.at, d.by); });
    socket.on('note_update', (d) => {
      $('#noteText').textContent = d.note;
      $('#noteCard').hidden = !d.note;
      $('#noteFresh').hidden = false;
      if (!isMentor && d.note) CC.toast('New feedback from your mentor', d.note.slice(0, 140), 'success');
    });
    socket.on('question_assigned', (d) => CC.toast('Question assigned', '"' + d.title + '" was assigned to you. Reload the page to open it.', 'info'));
  } else {
    setConnection(false, 'Live updates unavailable');
  }

  // ------------------------------------------------------------ chat
  const chatlog = $('#chatlog');
  chatlog.scrollTop = chatlog.scrollHeight;

  function addMessage(m) {
    $('#chatEmpty')?.remove();
    const row = document.createElement('div');
    row.className = 'msg ' + m.role;
    const avatar = document.createElement('span');
    avatar.className = 'avatar ' + CC.avatarClass(m.username, m.role);
    avatar.textContent = CC.initials(m.name || m.username);
    const body = document.createElement('div');
    body.className = 'body';
    const meta = document.createElement('div');
    meta.className = 'meta';
    const name = document.createElement('b');
    name.textContent = m.name || m.username;
    meta.append(name, document.createTextNode(m.sent));
    const text = document.createElement('div');
    text.className = 'text';
    text.textContent = m.message;
    body.append(meta, text);
    row.append(avatar, body);
    const nearBottom = chatlog.scrollHeight - chatlog.scrollTop - chatlog.clientHeight < 120;
    chatlog.appendChild(row);
    if (nearBottom || m.username === CC.me) chatlog.scrollTop = chatlog.scrollHeight;
  }

  async function refreshChat() {
    try {
      const res = await fetch(cfg.chatApi, { headers: { Accept: 'application/json' }, credentials: 'same-origin' });
      if (!res.ok) return;
      const messages = await res.json();
      if (!messages.length) return;
      chatlog.textContent = '';
      messages.forEach(addMessage);
      chatlog.scrollTop = chatlog.scrollHeight;
    } catch (e) { /* retry on next tick */ }
  }
  // Poll only while the live connection is down.
  setInterval(() => { if (!socket || !socket.connected) refreshChat(); }, 5000);

  const chatInput = $('#chatInput');
  let typingSent = false;
  let typingStop = null;
  chatInput.addEventListener('input', () => {
    if (!socket || !socket.connected) return;
    if (!typingSent) { socket.emit('typing', { username: ROOM, active: true }); typingSent = true; }
    clearTimeout(typingStop);
    typingStop = setTimeout(() => { socket.emit('typing', { username: ROOM, active: false }); typingSent = false; }, 1500);
  });

  $('#chatForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const message = chatInput.value.trim();
    if (!message) return;
    chatInput.value = '';
    if (typingSent) { socket.emit('typing', { username: ROOM, active: false }); typingSent = false; }
    if (socket && socket.connected) {
      socket.emit('practice_chat_send', { username: ROOM, message }, (ack) => {
        if (!ack || !ack.ok) { chatInput.value = message; CC.toast('Message not sent', 'Please try again.', 'error'); }
      });
      return;
    }
    const body = new URLSearchParams({ message, csrf_token: CC.csrf });
    const res = await fetch(cfg.chatUrl, { method: 'POST', body, credentials: 'same-origin', headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' } });
    if (res.ok) refreshChat();
    else { chatInput.value = message; CC.toast('Message not sent', 'Check your connection and try again.', 'error'); }
  });

  // ------------------------------------------------------------ run & save
  async function runCode() {
    const btn = $('#runBtn');
    if (btn.disabled) return;
    if (!editor.get().trim()) {
      output.innerHTML = '<span class="meta">Write some code first, then run it.</span>';
      return;
    }
    btn.disabled = true;
    output.innerHTML = '<span class="meta">Running…</span>';
    try {
      const d = await CC.postJSON(cfg.runUrl, { code: editor.get(), input: $('#practiceInput').value, language: lang });
      CC.renderOutput(output, d);
      const picker = $('#questionPicker');
      const expected = picker && picker.value ? picker.options[picker.selectedIndex].dataset.expected : '';
      if (expected && d.ok) {
        const pass = (d.output || '').trim() === expected.trim();
        const line = document.createElement('div');
        line.className = pass ? 'ok' : 'err';
        line.textContent = pass ? 'Output matches the expected result.' : 'Expected: ' + expected;
        output.appendChild(line);
      }
    } catch (e) {
      output.textContent = 'Request failed: ' + e.message;
    } finally {
      btn.disabled = false;
    }
  }

  async function saveCode() {
    const btn = $('#saveBtn');
    btn.disabled = true;
    const code = editor.get();
    try {
      const d = await CC.postJSON(cfg.saveUrl, { code });
      if (d.ok) { lastSynced = code; setSync('Saved ' + timeOf(d.updated), 'ok'); CC.toast('Saved', 'Your code has been saved.', 'success'); }
      else setSync(d.error || 'Save failed', 'err');
    } catch (e) {
      setSync('Save failed', 'err');
    } finally {
      btn.disabled = false;
    }
  }

  $('#runBtn').addEventListener('click', runCode);
  $('#saveBtn').addEventListener('click', saveCode);

  function addRun(d) {
    $('#runsEmpty')?.remove();
    const item = document.createElement('div');
    item.className = 'run-item';
    const meta = document.createElement('span');
    meta.className = 'muted tiny';
    meta.textContent = d.ran + ' · ' + d.by + ' · ' + d.ms + ' ms';
    const pre = document.createElement('pre');
    pre.className = 'block';
    pre.textContent = d.error ? 'Error: ' + d.error : (d.output || 'No output');
    item.append(meta, pre);
    $('#runList').prepend(item);
  }

  // ------------------------------------------------------------ assigned questions
  const examplePicker = $('#examplePicker');
  examplePicker?.addEventListener('change', () => {
    const option = examplePicker.options[examplePicker.selectedIndex];
    if (!option.value) return;
    const code = option.dataset.code || '';
    const current = editor.get().trim();
    if (!current || current === code.trim() || confirm('Replace the current code with the "' + option.textContent + '" example?')) {
      ensurePython();
      editor.set(code);
      $('#practiceInput').value = option.dataset.input || '';
      scheduleSend(100);
    }
    examplePicker.value = '';
  });

  const picker = $('#questionPicker');
  picker?.addEventListener('change', () => {
    const option = picker.options[picker.selectedIndex];
    if (!option.value) { $('#questionCard').hidden = true; return; }
    $('#qTitle').textContent = option.dataset.title;
    $('#qDesc').textContent = option.dataset.description;
    $('#qIn').textContent = option.dataset.input || '—';
    $('#qExp').textContent = option.dataset.expected || '—';
    $('#questionCard').hidden = false;
    $('#practiceInput').value = option.dataset.input || '';
    if (option.dataset.code && (!editor.get().trim() || confirm('Replace the current code with the starter code for "' + option.dataset.title + '"?'))) {
      ensurePython();
      editor.set(option.dataset.code);
      scheduleSend(100);
    }
  });

  // ------------------------------------------------------------ help requests
  const helpBtn = $('#helpBtn');
  const resolveBtn = $('#resolveBtn');

  function setHelp(active, at, by) {
    $('#helpBanner').classList.toggle('show', active);
    if (active) {
      $('#helpText').textContent = (isMentor ? capitalize(ROOM) + ' has requested help' : 'Help requested. Your mentor has been notified.') + (at ? ' (' + at + ')' : '');
    }
    if (helpBtn) {
      helpBtn.dataset.active = active ? '1' : '0';
      helpBtn.classList.toggle('btn-warning', active);
      helpBtn.querySelector('span').textContent = active ? 'Cancel help request' : 'Request help';
    }
    if (resolveBtn) resolveBtn.hidden = !active;
    if (!active && !isMentor && by && by !== CC.me) CC.toast('Help request resolved', capitalize(by) + ' marked your request as resolved.', 'success');
  }

  async function updateHelp(action) {
    const d = await CC.postJSON(cfg.helpUrl, { action });
    if (!d.ok) { CC.toast('Could not update the help request', d.error || '', 'error'); return; }
    setHelp(d.active, d.at, CC.me);
  }
  helpBtn?.addEventListener('click', () => updateHelp(helpBtn.dataset.active === '1' ? 'resolve' : 'raise'));
  resolveBtn?.addEventListener('click', () => updateHelp('resolve'));


  // ------------------------------------------------------------ language
  const FILES = { python: 'practice.py', javascript: 'practice.js', c: 'practice.c', java: 'Main.java' };
  const langSelect = $('#roomLanguage');
  let lang = CC.langs[cfg.language] ? cfg.language : 'python';

  function applyLanguage(next) {
    lang = CC.langs[next] ? next : 'python';
    editor.setLanguage(lang);
    if (langSelect) langSelect.value = lang;
    $('#fileName').textContent = FILES[lang];
  }
  function looksLikeTemplate(code) {
    const c = code.trim();
    return !c || Object.keys(CC.langs).some((k) => c === (CC.langs[k].template || '').trim()) || /^name = "CodeConnect"/.test(c);
  }
  applyLanguage(lang);
  langSelect?.addEventListener('change', () => {
    const next = langSelect.value;
    if (!looksLikeTemplate(editor.get()) && !confirm('Switch to ' + CC.langs[next].label + '? Your current code will be replaced with a starter template.')) {
      langSelect.value = lang;
      return;
    }
    applyLanguage(next);
    editor.set(CC.langs[next].template || '');
    $('#practiceInput').value = 'Asha';
    scheduleSend(50);
    socket?.emit('practice_language', { username: ROOM, language: next });
  });
  socket?.on('practice_language', (d) => {
    applyLanguage(d.language);
    CC.toast('Language changed', (d.by === ROOM ? 'The student' : 'The mentor') + ' switched the room to ' + CC.langs[lang].label + '.', 'info');
  });
  CC.roomLanguage = () => lang;
  function ensurePython() {
    if (lang === 'python') return;
    applyLanguage('python');
    socket?.emit('practice_language', { username: ROOM, language: 'python' });
  }

  // ------------------------------------------------------------ line comments
  const commentList = $('#commentList');
  const commentForm = $('#commentForm');
  const markers = {};

  function showTab(id) {
    CC.$$('.tabs button').forEach((t) => t.classList.toggle('active', t.dataset.tab === id));
    CC.$$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === id));
  }
  function updateCount() {
    const open = CC.$$('.comment-item:not(.resolved)').length;
    $('#commentCount').textContent = open || '';
  }
  function placeMarker(id, line, body) {
    if (!editor.cm) return;
    const el = document.createElement('span');
    el.className = 'comment-marker';
    el.title = 'Line ' + line + ': ' + body;
    el.addEventListener('click', (e) => {
      e.stopPropagation();
      showTab('tabComments');
      const item = commentList.querySelector('[data-comment="' + id + '"]');
      item?.scrollIntoView({ block: 'nearest' });
      item?.classList.add('flash');
      setTimeout(() => item?.classList.remove('flash'), 1200);
    });
    const handle = editor.cm.getLineHandle(Math.min(line, editor.cm.lineCount()) - 1);
    if (handle) { editor.cm.setGutterMarker(handle, 'cc-comments', el); markers[id] = handle; }
  }
  function removeMarker(id) {
    if (editor.cm && markers[id]) editor.cm.setGutterMarker(markers[id], 'cc-comments', null);
    delete markers[id];
  }
  function renderComment(c) {
    $('#commentsEmpty')?.remove();
    const item = document.createElement('div');
    item.className = 'comment-item' + (c.resolved ? ' resolved' : '');
    item.dataset.comment = c.id;
    const head = document.createElement('div');
    head.className = 'comment-head';
    const tag = document.createElement('span'); tag.className = 'label-tag'; tag.textContent = 'Line ' + c.line;
    const who = document.createElement('b'); who.textContent = c.name || c.author;
    const when = document.createElement('span'); when.className = 'tiny muted'; when.textContent = c.created;
    const gap = document.createElement('span'); gap.className = 'spacer';
    const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'btn btn-sm'; btn.dataset.resolve = c.id; btn.textContent = 'Resolve';
    head.append(tag, who, when, gap, btn);
    item.appendChild(head);
    if (c.line_text) { const pre = document.createElement('pre'); pre.className = 'comment-code'; pre.textContent = c.line_text; item.appendChild(pre); }
    const body = document.createElement('div'); body.className = 'comment-body'; body.textContent = c.body;
    item.appendChild(body);
    commentList.prepend(item);
    placeMarker(c.id, c.line, c.body);
    updateCount();
  }
  function markResolved(id) {
    const item = commentList.querySelector('[data-comment="' + id + '"]');
    if (item && !item.classList.contains('resolved')) {
      item.classList.add('resolved');
      const btn = item.querySelector('[data-resolve]');
      if (btn) { const done = document.createElement('span'); done.className = 'label-tag success'; done.textContent = 'Resolved'; btn.replaceWith(done); }
    }
    removeMarker(id);
    updateCount();
  }

  CC.$$('.comment-item').forEach((item) => {
    if (item.dataset.resolved === '0') placeMarker(item.dataset.comment, parseInt(item.dataset.line, 10), item.dataset.body);
  });
  commentList.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-resolve]');
    if (!btn) return;
    btn.disabled = true;
    try {
      await CC.postJSON(cfg.commentUrl + '/' + btn.dataset.resolve + '/resolve', {});
      markResolved(btn.dataset.resolve);
    } catch (err) { btn.disabled = false; CC.toast('Could not resolve', err.message, 'error'); }
  });
  socket?.on('line_comment', (c) => {
    if (!commentList.querySelector('[data-comment="' + c.id + '"]')) renderComment(c);
    if (!isMentor) CC.toast('New comment on line ' + c.line, c.body, 'info');
  });
  socket?.on('line_comment_resolved', (d) => markResolved(d.id));

  if (isMentor && commentForm) {
    const lineInput = $('#commentLine');
    const lineText = $('#commentLineText');
    const syncLineText = () => {
      const n = parseInt(lineInput.value, 10);
      lineText.textContent = editor.cm && n >= 1 && n <= editor.cm.lineCount() ? editor.cm.getLine(n - 1).trim().slice(0, 80) : '';
    };
    lineInput.addEventListener('input', syncLineText);
    editor.cm?.on('gutterClick', (cm, line) => {
      showTab('tabComments');
      lineInput.value = line + 1;
      syncLineText();
      $('#commentBody').focus();
    });
    syncLineText();
    commentForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const line = parseInt(lineInput.value, 10);
      const body = $('#commentBody').value.trim();
      if (!body || !line) return;
      const btn = commentForm.querySelector('button');
      btn.disabled = true;
      try {
        const d = await CC.postJSON(cfg.commentUrl, { line, body, line_text: lineText.textContent });
        if (d.ok) {
          if (!commentList.querySelector('[data-comment="' + d.comment.id + '"]')) renderComment(d.comment);
          $('#commentBody').value = '';
        } else CC.toast('Comment not saved', d.error || '', 'error');
      } catch (err) { CC.toast('Comment not saved', err.message, 'error'); }
      finally { btn.disabled = false; }
    });
  }

  // ------------------------------------------------------------ tabs
  CC.$$('.tabs button').forEach((tab) => tab.addEventListener('click', () => {
    CC.$$('.tabs button').forEach((t) => t.classList.toggle('active', t === tab));
    CC.$$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === tab.dataset.tab));
  }));
})();
