/* Nelly Hub — application de la tablette.
 * Rôle : micro → serveur, haut-parleur, écran. Toute l'intelligence est sur le serveur.
 * Ce fichier est servi par le serveur : mettre à jour le serveur met à jour la tablette.
 */
(() => {
  'use strict';

  const VERSION = document.documentElement.dataset.version;
  const $ = (id) => document.getElementById(id);
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* stockage indisponible */ } },
    del: (k) => { try { localStorage.removeItem(k); } catch (e) { /* idem */ } },
  };

  // Identifiant du hub : choisi par l'URL (?id=salon) ou généré une fois.
  const params = new URLSearchParams(location.search);
  let hubId = params.get('id') ? `hub-${params.get('id').replace(/[^A-Za-z0-9_-]/g, '')}` : store.get('nelly.hubId');
  if (!hubId || hubId.length < 4) {
    hubId = 'hub-' + Math.random().toString(36).slice(2, 10);
  }
  store.set('nelly.hubId', hubId);

  const S = {
    ws: null,
    authed: false,
    token: store.get('nelly.token.' + hubId),
    volume: 0.8,
    audio: null,
    gain: null,
    micStarted: false,
    micError: null,
    current: null,      // source audio en cours
    speakQueue: [],     // phrases en attente (Nelly ne se coupe pas elle-même)
    speaking: false,
    form: null,         // formulaire affiché
    displayTimer: null,
    cameraTimer: null,
    reconnectDelay: 1000,
    timers: {},
    wakeLock: null,
    lastMessage: Date.now(),
  };

  // ------------------------------------------------------------------ UI de base
  function setState(state) {
    document.body.className = document.body.className.replace(/state-\S+/g, '').trim() + ' state-' + state;
  }

  function tickClock() {
    const now = new Date();
    $('clock').textContent = now.toLocaleTimeString('fr-BE', { hour: '2-digit', minute: '2-digit' });
    $('date').textContent = now.toLocaleDateString('fr-BE', { weekday: 'long', day: 'numeric', month: 'long' });
    for (const [id, t] of Object.entries(S.timers)) {
      const left = Math.max(0, Math.round(t.endsAt - Date.now() / 1000));
      const m = Math.floor(left / 60), s = left % 60;
      t.el.querySelector('span').textContent = `${m}:${String(s).padStart(2, '0')}`;
      if (left <= 0) removeTimer(id);
    }
    // Pas de message du serveur depuis 70 s : la connexion est probablement morte.
    if (S.ws && S.ws.readyState === 1 && Date.now() - S.lastMessage > 70000) S.ws.close();
  }
  setInterval(tickClock, 1000);
  tickClock();

  function toast(text, ms = 4000) {
    const el = $('toast');
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(toast.t);
    toast.t = setTimeout(() => el.classList.add('hidden'), ms);
  }

  function warn(text) {
    const el = $('warning');
    el.textContent = text || '';
    el.classList.toggle('hidden', !text);
  }

  function setConn(ok, half) {
    const dot = $('status-dot');
    dot.className = ok ? (half ? 'warn' : 'ok') : '';
  }

  // ------------------------------------------------------------------ WebSocket
  function connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${location.host}/ws/hub`);
    ws.binaryType = 'arraybuffer';
    S.ws = ws;
    ws.onopen = () => {
      S.reconnectDelay = 1000;
      S.lastMessage = Date.now();
      ws.send(JSON.stringify({
        type: 'hello', hub_id: hubId, token: S.token, version: VERSION,
        capabilities: { mic: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia), screen: true, speaker: true },
        screen: { w: screen.width, h: screen.height },
      }));
    };
    ws.onmessage = (ev) => {
      S.lastMessage = Date.now();
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      handle(msg);
    };
    ws.onclose = () => {
      S.authed = false;
      setConn(false);
      setTimeout(connect, S.reconnectDelay);
      S.reconnectDelay = Math.min(S.reconnectDelay * 1.7, 10000);
    };
    ws.onerror = () => { /* onclose gère la reconnexion */ };
  }

  function send(obj) {
    if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify(obj));
  }

  function handle(msg) {
    switch (msg.type) {
      case 'pairing':
        S.authed = false;
        $('pair-code').textContent = msg.code;
        $('pair-id').textContent = hubId;
        $('pairing').classList.remove('hidden');
        setConn(true, true);
        break;
      case 'paired':
        S.token = msg.token;
        store.set('nelly.token.' + hubId, msg.token);
        break;
      case 'unpaired':
        store.del('nelly.token.' + hubId);
        S.token = null;
        location.reload();
        break;
      case 'welcome':
        if (msg.server_version && msg.server_version !== VERSION) {
          // Le serveur a été mis à jour : on recharge pour prendre la nouvelle version.
          $('update-detail').textContent = `Nouvelle version ${msg.server_version}`;
          $('updating').classList.remove('hidden');
          setTimeout(() => location.reload(), 800);
          return;
        }
        S.authed = true;
        $('pairing').classList.add('hidden');
        $('updating').classList.add('hidden');
        setConn(true, !msg.voice_ready);
        applyHubInfo(msg.hub || {});
        if (msg.hub && typeof msg.hub.volume === 'number') S.volume = msg.hub.volume;
        startAudio(false);
        break;
      case 'hub_info':
        applyHubInfo(msg.hub || {});
        break;
      case 'voice_ready':
        setConn(true, !msg.ready);
        break;
      case 'ping':
        send({ type: 'pong', t: msg.t });
        break;
      case 'state':
        setState(msg.state);
        if (msg.state === 'listening') { $('subtitle').textContent = ''; $('heard').textContent = 'Je t\'écoute…'; }
        if (msg.state === 'idle') { setTimeout(() => { if (document.body.classList.contains('state-idle')) $('heard').textContent = ''; }, 4000); }
        break;
      case 'transcript':
        $('heard').textContent = (msg.user && msg.user !== 'Invité' ? msg.user + ' : ' : '') + '« ' + msg.text + ' »';
        $('subtitle').textContent = '';
        break;
      case 'speak':
        S.speakQueue.push(msg);
        if (!S.speaking) nextSpeech();
        break;
      case 'form':
        openForm(msg);
        break;
      case 'capture':
        takePhoto(msg);
        break;
      case 'form_close':
        if (S.form && S.form.id === msg.id) closeForm(false);
        break;
      case 'sound':
        playSound(msg.name, msg.volume == null ? 0.6 : msg.volume);
        break;
      case 'stop':
        stopAudio();
        if (S.form) closeForm(true);
        setState('idle');
        break;
      case 'display':
        showDisplay(msg.view, msg.data || {}, msg.duration);
        break;
      case 'timer_cancel':
        removeTimer(msg.id);
        break;
      case 'notify':
        toast(msg.message || msg.title || '');
        break;
      case 'set_volume':
        S.volume = msg.volume;
        toast(`Volume : ${Math.round(msg.volume * 100)} %`, 1500);
        break;
      case 'update':
        $('update-detail').textContent = msg.version ? `Installation de la version ${msg.version}` : 'Le hub se relancera tout seul.';
        $('updating').classList.remove('hidden');
        break;
      case 'reload':
        location.reload();
        break;
    }
  }

  function applyHubInfo(hub) {
    $('hub-name').textContent = hub.name || 'Nelly Hub';
    $('hub-room').textContent = hub.room || '';
  }

  // ------------------------------------------------------------------ Audio
  function ensureAudio() {
    if (!S.audio) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      S.audio = new Ctx();
      S.gain = S.audio.createGain();
      S.gain.connect(S.audio.destination);
    }
    return S.audio;
  }

  async function startAudio(fromGesture) {
    const ctx = ensureAudio();
    try { await ctx.resume(); } catch (e) { /* bloqué sans geste */ }
    const blocked = ctx.state !== 'running';
    $('unlock').classList.toggle('hidden', !blocked);
    send({ type: 'audio_blocked', blocked });
    if (!blocked) {
      await startMic();
      requestWakeLock();
    } else if (fromGesture) {
      $('unlock-detail').textContent = 'Le son est toujours bloqué. Vérifie les autorisations du navigateur.';
    }
  }

  async function startMic() {
    if (S.micStarted) return;
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      S.micError = 'Micro indisponible : la page doit être ouverte en HTTPS (voir le guide d\'installation).';
      warn(S.micError);
      send({ type: 'mic', enabled: false });
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const ctx = ensureAudio();
      await ctx.audioWorklet.addModule('/hub/static/mic-worklet.js?v=' + VERSION);
      const source = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, 'nelly-mic', { processorOptions: { targetRate: 16000 } });
      node.port.onmessage = (e) => {
        if (S.authed && S.ws && S.ws.readyState === 1 && S.ws.bufferedAmount < 256000) S.ws.send(e.data);
      };
      const mute = ctx.createGain();
      mute.gain.value = 0;
      source.connect(node);
      node.connect(mute);
      mute.connect(ctx.destination);
      S.micStarted = true;
      S.micError = null;
      warn('');
      send({ type: 'mic', enabled: true });
    } catch (e) {
      S.micError = 'Micro refusé : autorise le micro pour cette page dans le navigateur.';
      warn(S.micError + ' (' + e.name + ')');
      send({ type: 'mic', enabled: false });
    }
  }

  function stopAudio() {
    S.speakQueue = [];
    S.speaking = false;
    if (S.current) {
      try { S.current.onended = null; S.current.stop(); } catch (e) { /* déjà arrêté */ }
      S.current = null;
    }
    if (window.speechSynthesis) speechSynthesis.cancel();
  }

  function b64ToBuffer(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }

  function nextSpeech() {
    const msg = S.speakQueue.shift();
    if (!msg) { S.speaking = false; return; }
    S.speaking = true;
    speak(msg);
  }

  async function speak(msg) {
    setState('speaking');
    $('subtitle').textContent = msg.text || '';
    const volume = msg.volume == null ? S.volume : msg.volume;
    let finished = false;
    const done = () => {
      if (finished) return;
      finished = true;
      S.current = null;
      if (S.speakQueue.length) { nextSpeech(); return; }
      S.speaking = false;
      send({ type: 'playback_done', id: msg.id });
      if (!msg.follow_up) setState('idle');
      clearTimeout(speak.clear);
      speak.clear = setTimeout(() => { if (!S.current) $('subtitle').textContent = ''; }, 6000);
    };
    if (msg.audio) {
      try {
        const ctx = ensureAudio();
        const buffer = await ctx.decodeAudioData(b64ToBuffer(msg.audio));
        const src = ctx.createBufferSource();
        const g = ctx.createGain();
        g.gain.value = volume;
        src.buffer = buffer;
        src.connect(g);
        g.connect(S.gain);
        src.onended = done;
        S.current = src;
        src.start();
        return;
      } catch (e) {
        console.warn('Lecture audio impossible, voix du navigateur utilisée', e);
      }
    }
    // Repli : voix intégrée du navigateur.
    if (window.speechSynthesis) {
      const u = new SpeechSynthesisUtterance(msg.text);
      u.lang = 'fr-FR';
      u.volume = volume;
      u.onend = done;
      u.onerror = done;
      speechSynthesis.speak(u);
    } else {
      setTimeout(done, 1500);
    }
  }

  // Sons synthétisés (pas de fichiers à télécharger).
  const SOUNDS = {
    listen: [[880, 0, 0.09], [1320, 0.09, 0.12]],
    chime: [[784, 0, 0.18], [1047, 0.16, 0.35]],
    success: [[660, 0, 0.1], [880, 0.1, 0.1], [1320, 0.2, 0.2]],
    error: [[330, 0, 0.18], [247, 0.18, 0.3]],
    notification: [[1047, 0, 0.12], [1319, 0.12, 0.2]],
    doorbell: [[659, 0, 0.45], [523, 0.45, 0.7]],
    alarm: Array.from({ length: 12 }, (_, i) => [i % 2 ? 988 : 1319, i * 0.25, 0.2]),
  };

  function playSound(name, volume) {
    const ctx = ensureAudio();
    if (ctx.state !== 'running') return;
    const notes = SOUNDS[name] || SOUNDS.chime;
    const now = ctx.currentTime + 0.02;
    for (const [freq, start, dur] of notes) {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = name === 'alarm' ? 'square' : 'sine';
      osc.frequency.value = freq;
      g.gain.setValueAtTime(0, now + start);
      g.gain.linearRampToValueAtTime(volume * (name === 'alarm' ? 0.25 : 0.5), now + start + 0.015);
      g.gain.exponentialRampToValueAtTime(0.0001, now + start + dur);
      osc.connect(g);
      g.connect(S.gain);
      osc.start(now + start);
      osc.stop(now + start + dur + 0.05);
    }
  }

  // ------------------------------------------------------------------ Affichage
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const safeUrl = (u) => (/^(https?:)?\/\//i.test(u || '') || String(u || '').startsWith('/') ? u : '');

  function cameraUrl(id) {
    const q = new URLSearchParams({ hub_id: hubId, token: S.token || '', t: Date.now() });
    return `/api/hub/camera/${encodeURIComponent(id)}.jpg?${q}`;
  }

  function uploadUrl(id) {
    const q = new URLSearchParams({ hub_id: hubId, token: S.token || '' });
    return `/api/hub/upload/${encodeURIComponent(id)}.jpg?${q}`;
  }

  function closeDisplay() {
    clearTimeout(S.displayTimer);
    clearInterval(S.cameraTimer);
    $('display').classList.add('hidden');
    $('display-content').innerHTML = '';
  }

  function showDisplay(view, data, duration) {
    if (view === 'clear') return closeDisplay();
    if (view === 'timer') return addTimer(data);
    clearTimeout(S.displayTimer);
    clearInterval(S.cameraTimer);
    const box = $('display-content');
    let html = '';
    if (view === 'text') {
      html = `<div class="d-text">${data.title ? `<h2>${esc(data.title)}</h2>` : ''}<p>${esc(data.text)}</p></div>`;
    } else if (view === 'card') {
      const items = (data.items || []).map((i) => `<li>${esc(i)}</li>`).join('');
      const img = safeUrl(data.image_url) ? `<img src="${esc(data.image_url)}" alt="">` : '';
      html = `<div class="d-card">${data.icon ? `<div class="icon">${esc(data.icon)}</div>` : ''}<div style="flex:1">
        <h2>${esc(data.title)}</h2>${data.body ? `<p>${esc(data.body)}</p>` : ''}${items ? `<ul>${items}</ul>` : ''}</div>${img}</div>`;
    } else if (view === 'list') {
      const items = (data.items || []).map((i) => `<li>${esc(i)}</li>`).join('');
      html = `<div class="d-list"><h2>${esc(data.title)}</h2><ul>${items}</ul></div>`;
    } else if (view === 'image') {
      const src = data.upload ? uploadUrl(data.upload) : safeUrl(data.url);
      html = `<div class="d-image"><img src="${esc(src)}" alt="">${data.caption ? `<p>${esc(data.caption)}</p>` : ''}</div>`;
    } else if (view === 'camera') {
      html = `<div class="d-camera"><img id="cam-img" src="${cameraUrl(data.camera_id)}" alt=""><p><span class="live">EN DIRECT</span>${esc(data.name)}</p></div>`;
    } else if (view === 'web') {
      html = `<div class="d-web"><iframe src="${esc(safeUrl(data.url))}" sandbox="allow-scripts allow-same-origin allow-forms"></iframe></div>`;
    } else if (view === 'enroll') {
      html = `<div class="d-enroll"><div class="step">Phrase ${data.step} sur ${data.total} — lis-la à voix normale</div><p>« ${esc(data.phrase)} »</p></div>`;
    } else {
      return;
    }
    box.innerHTML = html;
    $('display').classList.remove('hidden');
    if (view === 'list') {
      box.querySelectorAll('li').forEach((li) => li.addEventListener('click', () => li.classList.toggle('done')));
    }
    if (view === 'camera') {
      const refresh = Math.max(0.5, Number(data.refresh) || 1) * 1000;
      S.cameraTimer = setInterval(() => {
        const img = $('cam-img');
        if (!img) return;
        const next = new Image();
        next.onload = () => { img.src = next.src; };
        next.src = cameraUrl(data.camera_id);
      }, refresh);
    }
    const seconds = duration === null || duration === undefined ? 120 : Number(duration);
    if (seconds > 0) S.displayTimer = setTimeout(closeDisplay, seconds * 1000);
  }

  function addTimer(data) {
    removeTimer(data.id);
    const el = document.createElement('div');
    el.className = 'timer-chip';
    el.innerHTML = `<b>⏱</b>${data.label ? esc(data.label) + ' ' : ''}<span></span>`;
    $('timers').appendChild(el);
    S.timers[data.id] = { endsAt: data.ends_at, el };
    tickClock();
  }

  function removeTimer(id) {
    const t = S.timers[id];
    if (t) { t.el.remove(); delete S.timers[id]; }
  }

  // ------------------------------------------------------------------ Formulaires
  // Nelly demande une information plus simple à taper qu'à dicter (lien, date, couleur, photo…).
  const INPUT_TYPES = { text: 'text', url: 'url', email: 'email', phone: 'tel', number: 'number', date: 'date', time: 'time', datetime: 'datetime-local' };

  function fieldHtml(f, i) {
    const id = `f-${i}`;
    const req = f.required ? ' *' : '';
    const label = `<label for="${id}">${esc(f.label)}${req}</label>`;
    const help = f.help ? `<div class="help">${esc(f.help)}</div>` : '';
    const def = f.default == null ? '' : f.default;
    let input = '';
    if (INPUT_TYPES[f.type]) {
      const extra = ['min', 'max', 'step'].filter((k) => f[k] != null).map((k) => ` ${k}="${esc(f[k])}"`).join('');
      input = `<input id="${id}" name="${esc(f.name)}" type="${INPUT_TYPES[f.type]}" placeholder="${esc(f.placeholder)}" value="${esc(def)}"${extra}>`;
    } else if (f.type === 'textarea') {
      input = `<textarea id="${id}" name="${esc(f.name)}" placeholder="${esc(f.placeholder)}">${esc(def)}</textarea>`;
    } else if (f.type === 'color') {
      input = `<input id="${id}" name="${esc(f.name)}" type="color" value="${esc(def || '#7c9cff')}">`;
    } else if (f.type === 'range') {
      const v = def === '' ? (f.min != null ? f.min : 50) : def;
      input = `<input id="${id}" name="${esc(f.name)}" type="range" min="${f.min != null ? f.min : 0}" max="${f.max != null ? f.max : 100}" step="${f.step != null ? f.step : 1}" value="${esc(v)}">`;
      return `<div class="f-field"><label for="${id}">${esc(f.label)}${req} <span class="f-range-value">${esc(v)}</span></label>${input}${help}</div>`;
    } else if (f.type === 'boolean') {
      return `<div class="f-field"><label class="f-toggle"><input id="${id}" name="${esc(f.name)}" type="checkbox" ${def ? 'checked' : ''}> ${esc(f.label)}</label>${help}</div>`;
    } else if (f.type === 'select' || f.type === 'multiselect') {
      const kind = f.type === 'select' ? 'radio' : 'checkbox';
      const defs = Array.isArray(def) ? def : [def];
      input = `<div class="f-chips">${(f.options || []).map((o) => `<label><input type="${kind}" name="${esc(f.name)}" value="${esc(o)}" ${defs.includes(o) ? 'checked' : ''}><span>${esc(o)}</span></label>`).join('')}</div>`;
    } else if (f.type === 'image') {
      input = `<div class="f-photo" data-photo="${esc(f.name)}">
        <input type="file" accept="image/*" capture="environment" hidden>
        <button type="button" data-take>📷 Prendre une photo</button>
        <button type="button" data-pick>🖼️ Choisir une image</button>
        <img hidden alt=""><span class="status"></span></div>`;
    }
    return `<div class="f-field">${label}${input}${help}</div>`;
  }

  function openForm(msg) {
    if (S.form) closeForm(true);
    S.form = { id: msg.id, fields: msg.fields || [], uploads: {} };
    $('form-title').textContent = msg.title || 'Nelly a besoin d\'une information';
    $('form-message').textContent = msg.message || '';
    $('form-submit').textContent = msg.submit_label || 'Valider';
    $('form-error').textContent = '';
    $('form-fields').innerHTML = S.form.fields.map(fieldHtml).join('');
    $('form').classList.remove('hidden');
    $('form-fields').querySelectorAll('input[type=range]').forEach((r) => r.addEventListener('input', () => {
      r.closest('.f-field').querySelector('.f-range-value').textContent = r.value;
    }));
    $('form-fields').querySelectorAll('[data-photo]').forEach(setupPhoto);
    const first = $('form-fields').querySelector('input:not([type=hidden]):not([type=file]), textarea');
    if (first && first.type !== 'range' && first.type !== 'checkbox' && first.type !== 'radio') setTimeout(() => first.focus(), 150);
  }

  function setupPhoto(box) {
    const name = box.dataset.photo;
    const file = box.querySelector('input[type=file]');
    const status = box.querySelector('.status');
    const img = box.querySelector('img');
    box.querySelector('[data-take]').addEventListener('click', () => { file.setAttribute('capture', 'environment'); file.click(); });
    box.querySelector('[data-pick]').addEventListener('click', () => { file.removeAttribute('capture'); file.click(); });
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0];
      if (!f) return;
      img.src = URL.createObjectURL(f);
      img.hidden = false;
      status.textContent = 'Envoi…';
      $('form-submit').disabled = true;
      try {
        const q = new URLSearchParams({ hub_id: hubId, token: S.token || '' });
        const res = await fetch(`/api/hub/upload?${q}`, { method: 'POST', body: f, headers: { 'Content-Type': f.type || 'application/octet-stream' } });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Erreur');
        S.form.uploads[name] = data.ref;
        status.textContent = '✔ Photo prête';
      } catch (e) {
        status.textContent = 'Échec de l\'envoi : ' + e.message;
      }
      $('form-submit').disabled = false;
    });
  }

  function readForm() {
    const box = $('form-fields');
    const values = {};
    for (const f of S.form.fields) {
      if (f.type === 'image') { values[f.name] = S.form.uploads[f.name] || null; continue; }
      if (f.type === 'boolean') { values[f.name] = box.querySelector(`[name="${CSS.escape(f.name)}"]`).checked; continue; }
      if (f.type === 'select') { const c = box.querySelector(`[name="${CSS.escape(f.name)}"]:checked`); values[f.name] = c ? c.value : null; continue; }
      if (f.type === 'multiselect') { values[f.name] = Array.from(box.querySelectorAll(`[name="${CSS.escape(f.name)}"]:checked`)).map((c) => c.value); continue; }
      const el = box.querySelector(`[name="${CSS.escape(f.name)}"]`);
      values[f.name] = el ? el.value.trim() : null;
    }
    return values;
  }

  function closeForm(cancelled) {
    if (!S.form) return;
    if (cancelled) send({ type: 'form_cancel', id: S.form.id });
    S.form = null;
    $('form').classList.add('hidden');
    $('form-fields').innerHTML = '';
  }

  $('form-box').addEventListener('submit', (e) => {
    e.preventDefault();
    if (!S.form) return;
    const values = readForm();
    const missing = S.form.fields.filter((f) => f.required && f.type !== 'boolean' && (values[f.name] == null || values[f.name] === '' || (Array.isArray(values[f.name]) && !values[f.name].length)));
    if (missing.length) {
      $('form-error').textContent = 'À compléter : ' + missing.map((f) => f.label).join(', ');
      return;
    }
    send({ type: 'form_result', id: S.form.id, values });
    S.form = null;
    $('form').classList.add('hidden');
    $('form-fields').innerHTML = '';
    playSound('success', 0.4);
  });
  $('form-cancel').addEventListener('click', () => closeForm(true));

  // ------------------------------------------------------------------ Photo par la tablette
  async function uploadBlob(blob) {
    const q = new URLSearchParams({ hub_id: hubId, token: S.token || '' });
    const res = await fetch(`/api/hub/upload?${q}`, { method: 'POST', body: blob, headers: { 'Content-Type': blob.type || 'image/jpeg' } });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Envoi impossible');
    return data.ref;
  }

  async function takePhoto(msg) {
    const box = $('capture');
    const video = $('capture-video');
    let stream = null;
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error('Caméra indisponible (HTTPS nécessaire)');
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: msg.facing || 'user', width: { ideal: 1280 }, height: { ideal: 960 } }, audio: false });
      box.classList.toggle('back', msg.facing === 'environment');
      box.classList.remove('hidden');
      video.srcObject = stream;
      await video.play();
      for (let n = msg.countdown || 0; n > 0; n--) {
        $('capture-count').textContent = n;
        playSound('listen', 0.3);
        await new Promise((r) => setTimeout(r, 1000));
      }
      $('capture-count').textContent = '';
      const canvas = document.createElement('canvas');
      canvas.width = video.videoWidth || 1280;
      canvas.height = video.videoHeight || 960;
      canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
      $('capture-flash').classList.remove('on');
      void $('capture-flash').offsetWidth;
      $('capture-flash').classList.add('on');
      playSound('success', 0.4);
      const blob = await new Promise((r) => canvas.toBlob(r, 'image/jpeg', 0.88));
      const ref = await uploadBlob(blob);
      send({ type: 'capture_result', id: msg.id, ref });
    } catch (e) {
      send({ type: 'capture_error', id: msg.id, message: e.message || String(e) });
      toast('Photo impossible : ' + (e.message || e));
    } finally {
      if (stream) stream.getTracks().forEach((t) => t.stop());
      setTimeout(() => box.classList.add('hidden'), 600);
    }
  }

  // ------------------------------------------------------------------ Contrôles
  $('btn-talk').addEventListener('click', async () => {
    await startAudio(true);
    stopAudio();
    send({ type: 'ptt' });
  });
  $('btn-stop').addEventListener('click', () => {
    stopAudio();
    closeDisplay();
    closeForm(true);
    setState('idle');
    send({ type: 'stop' });
  });
  $('btn-keyboard').addEventListener('click', () => {
    $('type-box').classList.toggle('hidden');
    if (!$('type-box').classList.contains('hidden')) $('type-input').focus();
  });
  $('type-box').addEventListener('submit', (e) => {
    e.preventDefault();
    const text = $('type-input').value.trim();
    if (!text) return;
    startAudio(true);
    send({ type: 'text', text });
    $('type-input').value = '';
    $('type-box').classList.add('hidden');
  });
  $('display-close').addEventListener('click', closeDisplay);
  $('unlock').addEventListener('click', () => startAudio(true));
  document.addEventListener('pointerdown', () => { if (S.audio && S.audio.state !== 'running') startAudio(true); });

  // Écran toujours allumé.
  async function requestWakeLock() {
    try {
      if ('wakeLock' in navigator && !S.wakeLock) {
        S.wakeLock = await navigator.wakeLock.request('screen');
        S.wakeLock.addEventListener('release', () => { S.wakeLock = null; });
      }
    } catch (e) { /* non supporté */ }
  }
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') { requestWakeLock(); startAudio(false); }
  });

  // Application installable (écran d'accueil) : lancement plein écran et son autorisé.
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('/hub/sw.js', { scope: '/hub/' }).catch(() => {});
  }

  connect();
})();
