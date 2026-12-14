/* CodeConnect live practice room. */
(function () {
  'use strict';
  const CC = window.CC, $ = CC.$;
  const cfg = $('#room').dataset;
  const ROOM = (CC.room = cfg.room);
  const isMentor = cfg.mentor === '1';
  const socket = CC.socket;
  const out = $('#practiceOutput');
  const syncStatus = $('#syncStatus');

  const ed = CC.editor($('#practiceCode'), {
    keys: { 'Ctrl-Enter': runCode, 'Cmd-Enter': runCode },
  });
  // Ctrl+S anywhere on the page saves the code instead of the browser "Save page" dialog.
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); saveCode(); }
  });

  const status = (text, cls) => { syncStatus.textContent = text; syncStatus.style.color = cls === 'ok' ? '#86efac' : cls === 'warn' ? '#fcd34d' : cls === 'err' ? '#fda4af' : ''; };

  /* ------------------------------------------------ live code sync with merging */
  let lastSynced = ed.get();
  let sendTimer = null;

  function diffRegion(base, next) {
    let s = 0; const max = Math.min(base.length, next.length);
    while (s < max && base[s] === next[s]) s++;
    let e1 = base.length, e2 = next.length;
    while (e1 > s && e2 > s && base[e1 - 1] === next[e2 - 1]) { e1--; e2--; }
    return { s, e: e1, ins: next.slice(s, e2) };
  }

  function sendCode() {
    if (!socket || !socket.connected) { status('Offline · use Save', 'warn'); return; }
    const code = ed.get();
    status('Syncing…');
    socket.emit('practice_code_change', { username: ROOM, code }, (ack) => {
      if (ack && ack.ok) { lastSynced = code; status('✓ Synced live · ' + ack.updated.split(' ')[1], 'ok'); }
      else status((ack && ack.error) || 'Sync failed', 'err');
    });
  }
  ed.onChange(() => { clearTimeout(sendTimer); status('Typing…'); sendTimer = setTimeout(sendCode, 300); });

  function applyRemote(remote, by) {
    const local = ed.get();
    if (local === lastSynced) {
      ed.patch(remote);
    } else {
      // Local edits not yet sent: three-way merge when the two edits touch different parts.
      const base = lastSynced, l = diffRegion(base, local), r = diffRegion(base, remote);
      if (r.e < l.s || r.s > l.e) {
        const merged = r.e < l.s
          ? base.slice(0, r.s) + r.ins + base.slice(r.e, l.s) + l.ins + base.slice(l.e)
          : base.slice(0, l.s) + l.ins + base.slice(l.e, r.s) + r.ins + base.slice(r.e);
        ed.patch(merged);
        clearTimeout(sendTimer); sendTimer = setTimeout(sendCode, 150);
      } else {
        status('⚠ Edit clash with ' + by + ' — your version kept', 'warn');
        lastSynced = remote;
        clearTimeout(sendTimer); sendTimer = setTimeout(sendCode, 150);
        return;
      }
    }
    lastSynced = remote;
    status('✎ Live edit by ' + by, 'ok');
  }

  /* ------------------------------------------------ socket events */
  const pill = $('#livePill'), liveText = $('#liveText');
  let people = [];
  function renderPresence() {
    const others = people.filter((p) => p.username !== CC.me).map((p) => p.username);
    setLive(true, others.length ? 'Live · with ' + others.join(', ') : 'Live · only you');
  }
  function setLive(on, text) { pill.className = 'live-pill ' + (on ? 'on' : 'off'); liveText.textContent = text; }

  if (socket) {
    const join = () => socket.emit('join_practice', { username: ROOM }, (ack) => {
      if (ack && ack.ok) renderPresence(); else setLive(false, 'Not authorised');
    });
    socket.on('connect', () => { join(); refreshChat(); });
    if (socket.connected) join();
    socket.on('disconnect', () => setLive(false, 'Reconnecting…'));
    socket.on('connect_error', () => setLive(false, 'Offline'));

    socket.on('practice_code_sync', (d) => {
      if (d.code !== ed.get() && ed.get() === lastSynced) { ed.patch(d.code); }
      lastSynced = d.code;
    });
    socket.on('practice_code_update', (d) => applyRemote(d.code, d.by));

    socket.on('presence', (d) => {
      const box = $('#presence'); box.innerHTML = '';
      (d.people || []).forEach((p) => {
        const a = document.createElement('span');
        a.className = 'avatar online av-' + (p.role === 'mentor' ? 'mentor' : p.username);
        a.textContent = p.username[0];
        a.title = p.username + ' (' + p.role + ')' + (p.username === CC.me ? ' — you' : '') + ' is here';
        box.appendChild(a);
      });
      people = d.people || [];
      renderPresence();
    });

    socket.on('practice_chat_message', (m) => { addMessage(m); if (m.username !== CC.me) $('#typing').textContent = ''; });
    let typingTimer = null;
    socket.on('typing', (d) => {
      clearTimeout(typingTimer);
      $('#typing').textContent = d.active ? d.username + ' is typing…' : '';
      if (d.active) typingTimer = setTimeout(() => { $('#typing').textContent = ''; }, 4000);
    });

    socket.on('practice_run_result', (d) => {
      addRun(d);
      if (d.by !== CC.me) CC.renderOutput(out, d, '▶ Run by ' + d.by + ' at ' + d.ran.split(' ')[1]);
    });
    socket.on('help_update', (d) => { if (d.username === ROOM) setHelp(d.active, d.at, d.by); });
    socket.on('note_update', (d) => {
      $('#noteText').textContent = d.note;
      $('#noteCard').hidden = !d.note;
      $('#noteFresh').hidden = false;
      if (!isMentor && d.note) CC.toast('📝 New mentor feedback', d.note.slice(0, 120), 'ok');
    });
    socket.on('question_assigned', (d) => CC.toast('📌 New practice question', '"' + d.title + '" was assigned. Reload the page to load it.', 'ok'));
  } else {
    setLive(false, 'Live updates unavailable');
  }

  /* ------------------------------------------------ chat */
  const chatlog = $('#chatlog');
  chatlog.scrollTop = chatlog.scrollHeight;
  function addMessage(m) {
    $('#chatEmpty')?.remove();
    const row = document.createElement('div');
    row.className = 'msg ' + (m.username === CC.me ? 'mine ' : '') + m.role;
    const av = document.createElement('span');
    av.className = 'avatar av-' + m.username; av.textContent = m.username[0];
    const body = document.createElement('div'); body.className = 'body';
    const meta = document.createElement('div'); meta.className = 'meta';
    meta.textContent = m.username.charAt(0).toUpperCase() + m.username.slice(1) + ' · ' + m.sent;
    body.appendChild(meta); body.appendChild(document.createTextNode(m.message));
    row.append(av, body);
    const nearBottom = chatlog.scrollHeight - chatlog.scrollTop - chatlog.clientHeight < 120;
    chatlog.appendChild(row);
    if (nearBottom || m.username === CC.me) chatlog.scrollTop = chatlog.scrollHeight;
  }
  async function refreshChat() {
    try {
      const r = await fetch(cfg.chatApi, { headers: { Accept: 'application/json' }, credentials: 'same-origin' });
      if (!r.ok) return;
      const ms = await r.json();
      if (!ms.length) return;
      chatlog.innerHTML = '';
      ms.forEach(addMessage);
      chatlog.scrollTop = chatlog.scrollHeight;
    } catch (e) {}
  }
  // Fallback: poll only while the live connection is down.
  setInterval(() => { if (!socket || !socket.connected) refreshChat(); }, 5000);

  const chatInput = $('#chatInput');
  let typingSent = false, typingStop = null;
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
        if (!ack || !ack.ok) { chatInput.value = message; CC.toast('Message not sent', 'Please try again.', 'err'); }
      });
    } else {
      const body = new URLSearchParams({ message, csrf_token: CC.csrf });
      const r = await fetch(cfg.chatUrl, { method: 'POST', body, credentials: 'same-origin', headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' } });
      if (r.ok) refreshChat(); else { chatInput.value = message; CC.toast('Message not sent', 'Please check your connection.', 'err'); }
    }
  });

  /* ------------------------------------------------ run & save */
  async function runCode() {
    const b = $('#runBtn');
    if (b.disabled) return;
    b.disabled = true; b.textContent = 'Running…';
    out.innerHTML = '<span class="meta">Running…</span>';
    try {
      const d = await CC.postJSON(cfg.runUrl, { code: ed.get(), input: $('#practiceInput').value });
      CC.renderOutput(out, d, d.ran ? '▶ Your run at ' + d.ran.split(' ')[1] : null);
      const pick = $('#questionPicker');
      const exp = pick && pick.value ? pick.options[pick.selectedIndex].dataset.expected : '';
      if (exp && d.ok) {
        const pass = (d.output || '').trim() === exp.trim();
        const r = document.createElement('div'); r.className = pass ? 'ok' : 'err';
        r.textContent = pass ? '✓ Matches the expected output' : '✗ Expected: ' + exp;
        out.appendChild(r);
      }
    } catch (e) { out.textContent = 'Run failed: ' + e.message; }
    finally { b.disabled = false; b.textContent = '▶ Run Python code'; }
  }
  async function saveCode() {
    const b = $('#saveBtn'); b.disabled = true;
    const code = ed.get();
    try {
      const d = await CC.postJSON(cfg.saveUrl, { code });
      if (d.ok) { lastSynced = code; status('✓ Saved by ' + d.updated_by + ' · ' + d.updated.split(' ')[1], 'ok'); CC.toast('Saved', 'Practice code saved.', 'ok'); }
      else status(d.error || 'Save failed', 'err');
    } catch (e) { status('Save failed', 'err'); }
    finally { b.disabled = false; }
  }
  $('#runBtn').addEventListener('click', runCode);
  $('#saveBtn').addEventListener('click', saveCode);

  function addRun(d) {
    $('#runsEmpty')?.remove();
    const item = document.createElement('div'); item.className = 'run-item';
    const meta = document.createElement('span'); meta.className = 'muted tiny'; meta.textContent = d.ran + ' · by ' + d.by + ' · ' + d.ms + ' ms';
    const pre = document.createElement('pre'); pre.textContent = d.error ? 'Error: ' + d.error : (d.output || 'No output');
    item.append(meta, pre);
    $('#runList').prepend(item);
  }

  /* ------------------------------------------------ questions */
  const picker = $('#questionPicker');
  picker?.addEventListener('change', () => {
    const op = picker.options[picker.selectedIndex];
    if (!op.value) { $('#questionCard').hidden = true; return; }
    $('#qTitle').textContent = op.dataset.title;
    $('#qDesc').textContent = op.dataset.description;
    $('#qIn').textContent = op.dataset.input || '—';
    $('#qExp').textContent = op.dataset.expected || '—';
    $('#questionCard').hidden = false;
    $('#practiceInput').value = op.dataset.input || '';
    if (op.dataset.code && (!ed.get().trim() || confirm('Replace the current code with the starter code for "' + op.dataset.title + '"?'))) {
      ed.set(op.dataset.code); clearTimeout(sendTimer); sendTimer = setTimeout(sendCode, 100);
    }
  });

  /* ------------------------------------------------ help requests */
  const helpBtn = $('#helpBtn'), resolveBtn = $('#resolveBtn');
  function setHelp(active, at, by) {
    $('#helpBanner').classList.toggle('show', active);
    if (active) $('#helpText').textContent = (isMentor ? ROOM.charAt(0).toUpperCase() + ROOM.slice(1) + ' asked for help' : 'Your mentor has been notified and will join soon') + (at ? ' · ' + at : '');
    if (helpBtn) { helpBtn.dataset.active = active ? '1' : '0'; helpBtn.textContent = active ? '✋ Cancel help request' : '✋ Raise hand for help'; }
    if (resolveBtn) resolveBtn.hidden = !active;
    if (!active && !isMentor && by && by !== CC.me) CC.toast('✓ Help request resolved', by + ' marked your request as resolved.', 'ok');
  }
  async function help(action) {
    const d = await CC.postJSON(cfg.helpUrl, { action });
    if (!d.ok) { CC.toast('Could not update help request', d.error || '', 'err'); return; }
    setHelp(d.active, d.at, CC.me);
    if (d.active) CC.toast('✋ Help requested', 'Your mentor was notified in real time.', 'help');
  }
  helpBtn?.addEventListener('click', () => help(helpBtn.dataset.active === '1' ? 'resolve' : 'raise'));
  resolveBtn?.addEventListener('click', () => help('resolve'));

  /* ------------------------------------------------ tabs */
  CC.$$('.tabs button').forEach((t) => t.addEventListener('click', () => {
    CC.$$('.tabs button').forEach((x) => x.classList.toggle('active', x === t));
    CC.$$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === t.dataset.tab));
  }));
  if (location.hash === '#feedback') $('[data-tab="tabNote"]')?.click();
})();
