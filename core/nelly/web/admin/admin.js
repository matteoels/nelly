/* Panneau d'administration de Nelly (JavaScript sans dépendance). */
(() => {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const page = () => $('#page');
  const VERSION = document.documentElement.dataset.version;
  let eventSource = null;
  let refreshTimer = null;

  // -------------------------------------------------------------- utilitaires
  async function api(method, path, body, isForm) {
    const opts = { method, headers: {}, credentials: 'same-origin' };
    if (body !== undefined) {
      if (isForm) opts.body = body;
      else { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    }
    const res = await fetch(path, opts);
    if (res.status === 401) { showLogin(); throw new Error('Connexion requise'); }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) throw new Error((data && data.detail) ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : `Erreur ${res.status}`);
    return data;
  }
  const GET = (p) => api('GET', p);
  const POST = (p, b) => api('POST', p, b === undefined ? {} : b);
  const PUT = (p, b) => api('PUT', p, b);
  const DEL = (p) => api('DELETE', p);

  function toast(text, isError) {
    const el = $('#toast');
    el.textContent = text;
    el.className = isError ? 'err' : '';
    clearTimeout(toast.t);
    toast.t = setTimeout(() => el.classList.add('hidden'), isError ? 6000 : 2500);
  }

  async function run(fn, okText) {
    try {
      const r = await fn();
      if (okText) toast(okText);
      return r;
    } catch (e) {
      toast(e.message, true);
      return undefined;
    }
  }

  function ago(ts) {
    if (!ts) return 'jamais';
    const s = Math.round(Date.now() / 1000 - ts);
    if (s < 60) return `il y a ${s} s`;
    if (s < 3600) return `il y a ${Math.round(s / 60)} min`;
    if (s < 86400) return `il y a ${Math.round(s / 3600)} h`;
    return new Date(ts * 1000).toLocaleString('fr-BE');
  }

  function pill(text, kind) { return `<span class="pill ${kind || ''}">${esc(text)}</span>`; }
  function voicePill(v) { return pill(v, v === 'prêt' ? 'ok' : v === 'chargement' ? 'warn' : v === 'erreur' || v === 'indisponible' ? 'err' : ''); }

  // -------------------------------------------------------------- connexion
  async function showLogin() {
    $('#shell').classList.add('hidden');
    $('#login').classList.remove('hidden');
    const st = await fetch('/api/auth/status').then((r) => r.json()).catch(() => ({}));
    const setup = st.setup_needed;
    $('#login-title').textContent = setup ? 'Bienvenue ! Choisis un mot de passe' : 'Connexion';
    $('#login-help').textContent = setup ? 'Ce mot de passe protège le panneau d\'administration (8 caractères minimum).' : 'Mot de passe de l\'hôte de la maison.';
    $('#login-password').autocomplete = setup ? 'new-password' : 'current-password';
    $('#login-form').dataset.setup = setup ? '1' : '';
    $('#login-password').focus();
  }

  $('#login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const password = $('#login-password').value;
    const setup = $('#login-form').dataset.setup === '1';
    try {
      await api('POST', setup ? '/api/auth/setup' : '/api/auth/login', { password });
      $('#login-password').value = '';
      $('#login-error').textContent = '';
      start();
    } catch (err) {
      $('#login-error').textContent = err.message;
    }
  });

  $('#logout').addEventListener('click', async (e) => {
    e.preventDefault();
    await POST('/api/auth/logout');
    showLogin();
  });

  // -------------------------------------------------------------- navigation
  const PAGES = {};
  function route() {
    const name = (location.hash || '#dashboard').slice(1).split('/')[0];
    $$('#nav a[data-page]').forEach((a) => a.classList.toggle('active', a.dataset.page === name));
    clearInterval(refreshTimer);
    if (eventSource) { eventSource.close(); eventSource = null; }
    (PAGES[name] || PAGES.dashboard)();
  }
  window.addEventListener('hashchange', route);

  async function updateBadges() {
    try {
      const st = await GET('/api/admin/status');
      const pendingHubs = st.hubs.filter((h) => h.status === 'pending' && h.online).length;
      $('#badge-hubs').textContent = pendingHubs;
      $('#badge-hubs').classList.toggle('hidden', !pendingHubs);
      $('#badge-modules').textContent = st.pending_modules;
      $('#badge-modules').classList.toggle('hidden', !st.pending_modules);
      return st;
    } catch (e) { return null; }
  }

  async function start() {
    const st = await fetch('/api/auth/status').then((r) => r.json());
    if (!st.logged_in) return showLogin();
    $('#login').classList.add('hidden');
    $('#shell').classList.remove('hidden');
    $('#nav-version').textContent = 'v' + VERSION;
    updateBadges();
    setInterval(updateBadges, 15000);
    route();
  }

  // ================================================================ ACCUEIL
  PAGES.dashboard = async () => {
    page().innerHTML = '<h1>Accueil</h1><p class="muted">Chargement…</p>';
    const st = await updateBadges();
    if (!st) return;
    const hubsActive = st.hubs.filter((h) => h.status === 'active');
    const online = hubsActive.filter((h) => h.online).length;
    const pending = st.hubs.filter((h) => h.status === 'pending' && h.online);
    const v = st.voice || {};
    const warnings = [];
    if (!st.api_key_set) warnings.push(st.ai_provider === 'openai' ? 'Il manque la clé ou l\'adresse de l\'IA : <a href="#settings">complète les Réglages</a>.' : 'Aucune clé API Claude : <a href="#settings">ajoute-la dans les Réglages</a> (ou choisis une IA gratuite).');
    if (pending.length) warnings.push(`${pending.length} hub(s) attendent d'être validés : <a href="#hubs">Hubs</a>.`);
    if (st.pending_modules) warnings.push(`Nelly propose ${st.pending_modules} nouveau(x) module(s) : <a href="#modules">Modules</a>.`);
    if (!st.presence.length) warnings.push('Aucun habitant : <a href="#users">crée ton profil</a> pour que Nelly te reconnaisse.');
    const blocked = hubsActive.filter((h) => h.online && (h.audio_blocked || !h.mic_enabled));
    if (blocked.length) warnings.push(`Micro ou son inactif sur : ${blocked.map((h) => esc(h.name)).join(', ')} (touche l'écran de la tablette, voir le guide HTTPS).`);
    const vision = st.vision && st.vision.received_at ? (Date.now() / 1000 - st.vision.received_at < 120 ? pill('actif', 'ok') : pill('silencieux', 'warn')) : pill('aucune nouvelle', '');
    const upd = st.update || {};
    page().innerHTML = `
      <h1>Accueil</h1>
      ${warnings.map((w) => `<div class="warnbox">${w}</div>`).join('')}
      <div class="grid">
        <div class="stat"><div class="label">Version</div><div class="value">${esc(st.version)}</div><div class="muted">en marche depuis ${Math.round(st.uptime / 60)} min</div></div>
        <div class="stat"><div class="label">Hubs en ligne</div><div class="value">${online} / ${hubsActive.length}</div></div>
        <div class="stat"><div class="label">Voix</div><div class="value" style="font-size:14px">
          Transcription ${voicePill(v.stt || 'désactivée')}<br>Synthèse ${voicePill(v.tts || '-')} ${v.tts_voice ? `<span class="muted">${esc(v.tts_voice)}</span>` : ''}<br>Reconnaissance ${voicePill(v.speaker_id || '-')}</div></div>
        <div class="stat"><div class="label">Caméras (service vision)</div><div class="value">${vision}</div></div>
        <div class="stat"><div class="label">Home Assistant</div><div class="value">${st.home_assistant.connected ? pill('connecté', 'ok') : st.home_assistant.configured ? pill('déconnecté', 'err') : pill('non configuré')}</div></div>
        <div class="stat"><div class="label">Mises à jour</div><div class="value" style="font-size:15px">${esc(upd.message || upd.state || '-')}</div></div>
      </div>
      <div class="card" style="margin-top:16px"><h2>Qui est à la maison</h2>
        ${st.presence.length ? `<table><tr><th>Personne</th><th>État</th><th>Pièce</th><th>Vu</th><th>Par</th></tr>
        ${st.presence.map((p) => `<tr><td>${esc(p.name)}</td><td>${p.state === 'home' ? pill('à la maison', 'ok') : p.state === 'away' ? pill('absent(e)') : pill('inconnu')}</td>
          <td>${esc(p.room || '-')}</td><td>${ago(p.last_seen)}</td><td>${esc(p.via || '-')}</td></tr>`).join('')}</table>` : '<p class="muted">Aucun habitant.</p>'}
      </div>
      ${v.errors && v.errors.length ? `<div class="card"><h2>Messages de la voix</h2><pre>${esc(v.errors.join('\n'))}</pre></div>` : ''}
      <div class="card"><h2>Ouvrir un hub</h2>
        <p>Sur la tablette, ouvre : <code>https://${esc(st.host)}/hub/?id=salon</code> (remplace « salon » par la pièce).</p>
        <p class="muted">Certificat HTTPS à installer sur la tablette : <a href="/ca.crt">télécharger nelly-ca.crt</a>. Voir docs/TABLETTE.md.</p>
      </div>`;
    refreshTimer = setInterval(() => { if (location.hash === '#dashboard' || !location.hash) PAGES.dashboard(); }, 20000);
  };

  // ================================================================ HUBS
  PAGES.hubs = async () => {
    const [hubs, users] = await Promise.all([GET('/api/admin/hubs'), GET('/api/admin/users')]);
    const pending = hubs.filter((h) => h.status === 'pending');
    const active = hubs.filter((h) => h.status === 'active');
    const userOptions = (sel) => `<option value="">— personne —</option>` + users.map((u) => `<option value="${esc(u.id)}" ${u.id === sel ? 'selected' : ''}>${esc(u.name)}</option>`).join('');
    page().innerHTML = `
      <h1>Hubs</h1>
      ${pending.length ? `<div class="card"><h2>En attente d'appairage</h2>
        ${pending.map((h) => `<div class="card" style="background:var(--panel2)">
          <div class="row"><div class="auto"><div class="muted">Code affiché sur la tablette</div><div class="code-big">${esc(h.pairing_code || '------')}</div>
          <div class="muted">${h.online ? pill('connecté', 'ok') : pill('hors ligne')} ${esc(h.id)}</div></div>
          <div><label>Nom du hub</label><input data-f="name" value="Hub ${esc((h.id || '').replace('hub-', ''))}"></div>
          <div><label>Pièce</label><input data-f="room" placeholder="salon, cuisine, chambre de Matteo…"></div>
          <div class="auto"><button class="primary" data-approve="${esc(h.id)}">Valider</button> <button class="danger" data-delete="${esc(h.id)}">Refuser</button></div></div>
        </div>`).join('')}</div>` : ''}
      <div class="card"><h2>Hubs actifs</h2>
        ${active.length ? active.map((h) => `<div class="card" style="background:var(--panel2)" data-hub="${esc(h.id)}">
          <div class="row">
            <div><label>Nom</label><input data-f="name" value="${esc(h.name || '')}"></div>
            <div><label>Pièce</label><input data-f="room" value="${esc(h.room || '')}"></div>
            <div><label>Utilisateur par défaut</label><select data-f="default_user">${userOptions(h.default_user)}</select></div>
            <div><label>Volume normal : <span data-vol>${Math.round((h.volume || 0) * 100)}</span> %</label><input type="range" min="0.05" max="1" step="0.05" data-f="volume" value="${h.volume}"></div>
          </div>
          <div class="actions">
            ${h.online ? pill('en ligne', 'ok') : pill('hors ligne', 'err')} ${pill('état : ' + h.state)} ${h.online && !h.mic_enabled ? pill('micro inactif', 'warn') : ''} ${h.audio_blocked ? pill('son bloqué', 'warn') : ''}
            <span class="muted">v${esc(h.version || '?')} · vu ${ago(h.last_seen)}</span>
          </div>
          <div class="actions">
            <button class="primary small" data-save>Enregistrer</button>
            <button class="small" data-test>Tester la voix</button>
            <button class="small" data-reload>Recharger la tablette</button>
            <button class="small danger" data-delete="${esc(h.id)}">Oublier ce hub</button>
          </div></div>`).join('') : '<p class="muted">Aucun hub. Ouvre <code>/hub/?id=salon</code> sur une tablette pour en ajouter un.</p>'}
      </div>`;
    $$('[data-approve]').forEach((b) => b.addEventListener('click', async () => {
      const box = b.closest('.card');
      await run(() => POST(`/api/admin/hubs/${b.dataset.approve}/approve`, { name: $('[data-f=name]', box).value, room: $('[data-f=room]', box).value }), 'Hub validé');
      PAGES.hubs(); updateBadges();
    }));
    $$('[data-delete]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Oublier ce hub ? Il devra être appairé à nouveau.')) return;
      await run(() => DEL(`/api/admin/hubs/${b.dataset.delete}`), 'Hub oublié');
      PAGES.hubs();
    }));
    $$('[data-hub]').forEach((box) => {
      const id = box.dataset.hub;
      $('[data-f=volume]', box).addEventListener('input', (e) => { $('[data-vol]', box).textContent = Math.round(e.target.value * 100); });
      $('[data-save]', box).addEventListener('click', () => run(() => PUT(`/api/admin/hubs/${id}`, {
        name: $('[data-f=name]', box).value, room: $('[data-f=room]', box).value,
        default_user: $('[data-f=default_user]', box).value, volume: parseFloat($('[data-f=volume]', box).value),
      }), 'Enregistré'));
      $('[data-test]', box).addEventListener('click', () => run(() => POST(`/api/admin/hubs/${id}/test`), 'Message envoyé'));
      $('[data-reload]', box).addEventListener('click', () => run(() => POST(`/api/admin/hubs/${id}/reload`), 'Rechargement demandé'));
    });
    refreshTimer = setInterval(async () => {
      if (location.hash !== '#hubs') return;
      const fresh = await GET('/api/admin/hubs').catch(() => null);
      if (fresh && fresh.filter((h) => h.status === 'pending').length !== pending.length) PAGES.hubs();
    }, 4000);
  };

  // ================================================================ HABITANTS
  PAGES.users = async () => {
    const [users, hubs, cams] = await Promise.all([GET('/api/admin/users'), GET('/api/admin/hubs'), GET('/api/admin/cameras')]);
    const onlineHubs = hubs.filter((h) => h.status === 'active' && h.online);
    page().innerHTML = `
      <h1>Habitants</h1>
      <div class="card"><h2>Ajouter une personne</h2>
        <div class="row">
          <div><label>Prénom</label><input id="nu-name" placeholder="Matteo"></div>
          <div><label>Rôle</label><select id="nu-role"><option value="admin">Hôte (administrateur)</option><option value="member" selected>Membre</option><option value="child">Enfant</option><option value="guest">Invité(e)</option></select></div>
          <div class="auto"><button class="primary" id="nu-add">Ajouter</button></div>
        </div>
      </div>
      ${users.map((u) => `<div class="card" data-user="${esc(u.id)}">
        <h2>${esc(u.name)} ${u.role === 'guest' ? pill('invité(e)', 'warn') : ''} ${u.presence === 'home' ? pill('à la maison', 'ok') : u.presence === 'away' ? pill('absent(e)') : ''}</h2>
        <div class="row">
          <div><label>Prénom</label><input data-f="name" value="${esc(u.name)}"></div>
          <div><label>Rôle</label><select data-f="role">${['admin', 'member', 'child', 'guest'].map((r) => `<option value="${r}" ${u.role === r ? 'selected' : ''}>${{ admin: 'Hôte (administrateur)', member: 'Membre', child: 'Enfant', guest: 'Invité(e)' }[r]}</option>`).join('')}</select></div>
          <div><label>Surnoms (séparés par des virgules)</label><input data-f="aliases" value="${esc((u.aliases || []).join(', '))}"></div>
        </div>
        <div class="row">
          <div><label>Présence par téléphone (pour les arrivées/départs)</label><input data-f="presence_source" value="${esc(u.presence_source || '')}" placeholder="ping:192.168.1.23 ou ha:person.matteo"></div>
          <div><label>Notes pour Nelly</label><input data-f="notes" value="${esc(u.notes || '')}" placeholder="Aime le jazz, se lève tôt…"></div>
        </div>
        <h3>📱 Notifications</h3>
        <p class="muted">Installe l'application <b>ntfy</b> sur le téléphone et abonne-toi à : <code>${esc(u.ntfy_url)}</code></p>
        <h3>🙂 Visage (${u.faces.length} photo(s)) ${u.faces_valid === undefined || u.faces_valid === null ? '' : pill(u.faces_valid + ' visage(s) reconnu(s) par la vision', u.faces_valid ? 'ok' : 'warn')}</h3>
        <p class="muted">Ajoute 3 à 6 photos nettes, de face et un peu de profil, sous différents éclairages.</p>
        <div class="faces">${u.faces.map((f) => `<figure><img src="/api/admin/users/${esc(u.id)}/faces/${esc(f)}" alt=""><button class="danger" data-delface="${esc(f)}">✕</button></figure>`).join('')}</div>
        <div class="row" style="margin-top:8px">
          <div><input type="file" accept="image/*" data-upload multiple></div>
          ${cams.length ? `<div><select data-cam>${cams.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}</select></div><div class="auto"><button class="small" data-fromcam>Prendre une photo avec la caméra</button></div>` : ''}
        </div>
        <h3>🎙️ Voix ${u.voice_enrolled ? pill('enregistrée', 'ok') : pill('non enregistrée', 'warn')}</h3>
        <div class="row">
          <div><select data-enrollhub>${onlineHubs.map((h) => `<option value="${esc(h.id)}">${esc(h.name)} (${esc(h.room || '')})</option>`).join('') || '<option value="">aucun hub en ligne</option>'}</select></div>
          <div class="auto"><button class="small" data-enroll ${onlineHubs.length ? '' : 'disabled'}>Apprendre la voix sur ce hub</button></div>
          ${u.voice_enrolled ? '<div class="auto"><button class="small danger" data-delvoice>Effacer la voix</button></div>' : ''}
        </div>
        <div class="actions">
          <button class="primary small" data-save>Enregistrer</button>
          <button class="small" data-notify>Tester une notification</button>
          <button class="small danger" data-delete>Supprimer</button>
        </div>
      </div>`).join('')}`;

    $('#nu-add').addEventListener('click', async () => {
      const name = $('#nu-name').value.trim();
      if (!name) return toast('Prénom manquant', true);
      await run(() => POST('/api/admin/users', { name, role: $('#nu-role').value }), 'Ajouté');
      PAGES.users();
    });
    $$('[data-user]').forEach((box) => {
      const id = box.dataset.user;
      const field = (f) => $(`[data-f=${f}]`, box).value;
      $('[data-save]', box).addEventListener('click', () => run(() => PUT(`/api/admin/users/${id}`, {
        name: field('name'), role: field('role'), notes: field('notes'), presence_source: field('presence_source'),
        aliases: field('aliases').split(',').map((s) => s.trim()).filter(Boolean),
      }), 'Enregistré'));
      $('[data-notify]', box).addEventListener('click', () => run(() => POST(`/api/admin/users/${id}/notify-test`), 'Notification envoyée'));
      $('[data-delete]', box).addEventListener('click', async () => {
        if (!confirm('Supprimer cette personne ?')) return;
        await run(() => DEL(`/api/admin/users/${id}`), 'Supprimé');
        PAGES.users();
      });
      $('[data-upload]', box).addEventListener('change', async (e) => {
        for (const file of e.target.files) {
          const form = new FormData();
          form.append('file', file);
          await run(() => api('POST', `/api/admin/users/${id}/faces`, form, true));
        }
        toast('Photos ajoutées');
        PAGES.users();
      });
      const fromcam = $('[data-fromcam]', box);
      if (fromcam) fromcam.addEventListener('click', async () => {
        await run(() => POST(`/api/admin/users/${id}/faces/from-camera`, { camera_id: $('[data-cam]', box).value }), 'Photo prise');
        PAGES.users();
      });
      $$('[data-delface]', box).forEach((b) => b.addEventListener('click', async () => {
        await run(() => DEL(`/api/admin/users/${id}/faces/${b.dataset.delface}`));
        PAGES.users();
      }));
      $('[data-enroll]', box).addEventListener('click', () => run(() => POST(`/api/admin/users/${id}/enroll-voice`, { hub_id: $('[data-enrollhub]', box).value }), 'Va devant la tablette et lis les phrases affichées'));
      const delvoice = $('[data-delvoice]', box);
      if (delvoice) delvoice.addEventListener('click', async () => { await run(() => DEL(`/api/admin/users/${id}/voice`), 'Voix effacée'); PAGES.users(); });
    });
  };

  // ================================================================ CAMÉRAS
  function cameraForm(c) {
    c = c || {};
    return `<div class="row">
        <div><label>Nom</label><input data-f="name" value="${esc(c.name || '')}" placeholder="Entrée"></div>
        <div><label>Pièce</label><input data-f="room" value="${esc(c.room || '')}" placeholder="entrée, salon, jardin…"></div>
        <div><label>Adresse IP</label><input data-f="host" value="${esc(c.host || '')}" placeholder="192.168.1.50"></div>
      </div>
      <div class="row">
        <div><label>Utilisateur</label><input data-f="username" value="${esc(c.username || 'admin')}"></div>
        <div><label>Mot de passe</label><input type="password" data-f="password" value="${esc(c.password || '')}" autocomplete="new-password"></div>
        <div><label>Port (vide = défaut)</label><input data-f="port" value="${esc(c.port || '')}"></div>
        <div><label>Canal (NVR)</label><input data-f="channel" value="${esc(c.channel || 0)}"></div>
      </div>
      <div class="row">
        <label class="inline"><input type="checkbox" data-f="use_https" ${c.use_https ? 'checked' : ''}> HTTPS</label>
        <label class="inline"><input type="checkbox" data-f="is_entrance" ${c.is_entrance ? 'checked' : ''}> Caméra d'entrée</label>
        <label class="inline"><input type="checkbox" data-f="enabled" ${c.enabled === false ? '' : 'checked'}> Active</label>
      </div>`;
  }
  function readCamera(box) {
    const v = (f) => $(`[data-f=${f}]`, box);
    return {
      name: v('name').value, room: v('room').value, host: v('host').value, username: v('username').value,
      password: v('password').value, port: v('port').value || null, channel: parseInt(v('channel').value || '0', 10),
      use_https: v('use_https').checked, is_entrance: v('is_entrance').checked, enabled: v('enabled').checked,
    };
  }

  PAGES.cameras = async () => {
    const cams = await GET('/api/admin/cameras');
    page().innerHTML = `
      <h1>Caméras Reolink</h1>
      <div class="card"><h2>Ajouter une caméra</h2><div id="newcam">${cameraForm()}</div>
        <div class="actions"><button class="primary" id="addcam">Ajouter</button></div>
        <p class="muted">Astuce : dans l'application Reolink, donne une adresse IP fixe à la caméra et active « HTTP » ou « HTTPS » dans Réseau → Avancé → Configuration du port.</p>
      </div>
      ${cams.map((c) => `<div class="card" data-cam="${esc(c.id)}"><h2>${esc(c.name)} ${c.vision ? (c.vision.ok ? pill('vision OK', 'ok') : pill('vision : ' + (c.vision.error || 'erreur'), 'err')) : ''}
        ${c.vision && c.vision.ai !== undefined ? pill(c.vision.ai ? 'détection IA de personnes' : 'détection de mouvement seulement') : ''}</h2>
        ${cameraForm(c)}
        <div class="actions">
          <button class="primary small" data-save>Enregistrer</button>
          <button class="small" data-test>Tester</button>
          <button class="small" data-snap>Voir l'image</button>
          <button class="small danger" data-delete>Supprimer</button>
        </div><div data-out></div></div>`).join('')}`;
    $('#addcam').addEventListener('click', async () => {
      await run(() => POST('/api/admin/cameras', readCamera($('#newcam'))), 'Caméra ajoutée');
      PAGES.cameras();
    });
    $$('[data-cam]').forEach((box) => {
      const id = box.dataset.cam;
      $('[data-save]', box).addEventListener('click', () => run(() => PUT(`/api/admin/cameras/${id}`, readCamera(box)), 'Enregistré'));
      $('[data-test]', box).addEventListener('click', async () => {
        const r = await run(() => POST(`/api/admin/cameras/${id}/test`));
        if (r) $('[data-out]', box).innerHTML = `<div class="okbox">Connexion réussie : ${esc(r.model || '')} ${esc(r.name || '')} — ${r.ai_person_detection ? 'détection IA de personnes disponible' : 'détection de mouvement seulement'}</div>`;
      });
      $('[data-snap]', box).addEventListener('click', () => { $('[data-out]', box).innerHTML = `<img class="snap" src="/api/hub/camera/${id}.jpg?t=${Date.now()}" alt="">`; });
      $('[data-delete]', box).addEventListener('click', async () => {
        if (!confirm('Supprimer cette caméra ?')) return;
        await run(() => DEL(`/api/admin/cameras/${id}`), 'Supprimée');
        PAGES.cameras();
      });
    });
  };

  // ================================================================ AUTOMATISATIONS
  const AUTO_EXAMPLE = {
    name: 'Accueil Matteo',
    trigger: { event: 'user.arrived', filter: { user: 'matteo' } },
    conditions: [
      { type: 'compare', left: '{event.away_seconds}', op: '>', right: 1800 },
      { type: 'time_between', from: '07:00', to: '23:00' },
    ],
    actions: [{ action: 'talk.speak', args: { text: 'Bienvenue Matteo !', target: 'all' } }],
    cooldown: 300,
  };

  PAGES.automations = async () => {
    const [autos, scripts] = await Promise.all([GET('/api/admin/automations'), GET('/api/admin/scripts')]);
    page().innerHTML = `
      <h1>Automatisations</h1>
      <div class="okbox">Le plus simple : demande-les à Nelly à voix haute, par exemple « Nelly, envoie-moi une notif quand une personne inconnue entre ». Elle écrit l'automatisation et te demande de confirmer.</div>
      ${autos.map((a) => `<div class="card" data-auto="${esc(a.id)}">
        <h2>${esc(a.name)} ${a.enabled ? pill('active', 'ok') : pill('désactivée')}</h2>
        <p class="muted">Exécutée ${a.run_count} fois · dernière : ${ago(a.last_run)}</p>
        <textarea data-def>${esc(JSON.stringify(a.definition, null, 2))}</textarea>
        <div class="actions">
          <button class="primary small" data-save>Enregistrer</button>
          <button class="small" data-toggle>${a.enabled ? 'Désactiver' : 'Activer'}</button>
          <button class="small" data-run>Lancer maintenant</button>
          <button class="small danger" data-delete>Supprimer</button>
        </div></div>`).join('') || '<p class="muted">Aucune automatisation pour l\'instant.</p>'}
      <div class="card"><h2>Créer à la main (JSON)</h2><textarea id="newauto">${esc(JSON.stringify(AUTO_EXAMPLE, null, 2))}</textarea>
        <div class="actions"><button class="primary" id="addauto">Créer</button></div>
        <p class="muted">Format complet : docs/AUTOMATISATIONS.md</p></div>
      <div class="card"><h2>Scripts enregistrés</h2>
        ${scripts.length ? scripts.map((s) => `<div data-script="${esc(s.name)}"><h3>${esc(s.name)} <span class="muted">${esc(s.description || '')}</span></h3>
          <pre>${esc(JSON.stringify(s.steps, null, 2))}</pre><button class="small danger" data-delscript>Supprimer</button></div>`).join('') : '<p class="muted">Aucun script. Demande par exemple « Nelly, crée un mode cinéma qui… ».</p>'}
      </div>`;
    const parse = (text) => { try { return JSON.parse(text); } catch (e) { toast('JSON invalide : ' + e.message, true); return null; } };
    $('#addauto').addEventListener('click', async () => {
      const def = parse($('#newauto').value);
      if (def && await run(() => POST('/api/admin/automations', def), 'Créée')) PAGES.automations();
    });
    $$('[data-auto]').forEach((box) => {
      const id = box.dataset.auto;
      $('[data-save]', box).addEventListener('click', () => { const d = parse($('[data-def]', box).value); if (d) run(() => PUT(`/api/admin/automations/${id}`, d), 'Enregistrée'); });
      $('[data-toggle]', box).addEventListener('click', async () => {
        const enabled = $('[data-toggle]', box).textContent === 'Activer';
        await run(() => POST(`/api/admin/automations/${id}/enabled`, { enabled }));
        PAGES.automations();
      });
      $('[data-run]', box).addEventListener('click', async () => { const r = await run(() => POST(`/api/admin/automations/${id}/run`)); if (r) toast(JSON.stringify(r)); });
      $('[data-delete]', box).addEventListener('click', async () => {
        if (!confirm('Supprimer cette automatisation ?')) return;
        await run(() => DEL(`/api/admin/automations/${id}`), 'Supprimée');
        PAGES.automations();
      });
    });
    $$('[data-script]').forEach((box) => $('[data-delscript]', box).addEventListener('click', async () => {
      await run(() => DEL(`/api/admin/scripts/${encodeURIComponent(box.dataset.script)}`), 'Supprimé');
      PAGES.automations();
    }));
  };

  // ================================================================ MODULES
  PAGES.modules = async () => {
    const [mods, props] = await Promise.all([GET('/api/admin/modules'), GET('/api/admin/module-proposals')]);
    const pending = props.filter((p) => p.status === 'pending');
    page().innerHTML = `
      <h1>Modules</h1>
      ${pending.map((p) => `<div class="card" data-prop="${esc(p.id)}" style="border-color:var(--warn)">
        <h2>Proposition de Nelly : ${esc(p.name)}</h2>
        <p>${esc(p.description)}</p>
        ${p.manifest.reason ? `<p class="muted">Pourquoi : ${esc(p.manifest.reason)}</p>` : ''}
        <h3>Actions</h3><pre>${esc(JSON.stringify(p.manifest.actions, null, 2))}</pre>
        <h3>Permissions demandées</h3><p>${(p.manifest.permissions || []).map((x) => pill(x)).join(' ') || '<span class="muted">aucune</span>'}</p>
        <h3>Code (relis-le avant d'accepter)</h3><pre>${esc(p.code)}</pre>
        <div class="actions"><button class="primary" data-approve>Approuver et installer</button><button class="danger" data-reject>Refuser</button></div>
      </div>`).join('')}
      <div class="card"><h2>Modules installés</h2>
        <table><tr><th>Module</th><th>Actions</th><th>Actif</th><th></th></tr>
        ${mods.map((m) => `<tr data-mod="${esc(m.name)}"><td><b>${esc(m.name)}</b> ${m.builtin ? '' : pill('personnalisé', 'warn')}<br><span class="muted">${esc(m.description)}</span></td>
          <td>${m.actions.map((a) => `<code title="${esc(a.description)}">${esc(a.name)}</code>`).join(' ')}</td>
          <td><input type="checkbox" data-toggle ${m.enabled ? 'checked' : ''} ${m.name === 'modules' ? 'disabled' : ''}></td>
          <td>${m.builtin ? '' : '<button class="small danger" data-delmod>Supprimer</button>'}</td></tr>`).join('')}</table>
        <div class="actions"><button class="small" id="reloadmods">Recharger les modules personnalisés</button></div>
        <p class="muted">Pour écrire un module à la main : docs/MODULES.md (dossier <code>data/modules/</code> sur le serveur).</p>
      </div>
      ${props.filter((p) => p.status !== 'pending').length ? `<div class="card"><h2>Historique des propositions</h2>
        ${props.filter((p) => p.status !== 'pending').map((p) => `<div>${esc(p.name)} ${pill(p.status === 'approved' ? 'approuvé' : 'refusé', p.status === 'approved' ? 'ok' : '')} <span class="muted">${ago(p.created_at)}</span></div>`).join('')}</div>` : ''}`;
    $$('[data-prop]').forEach((box) => {
      const id = box.dataset.prop;
      $('[data-approve]', box).addEventListener('click', async () => {
        if (!confirm('Installer ce module ? Il pourra exécuter du code sur le serveur.')) return;
        await run(() => POST(`/api/admin/module-proposals/${id}/approve`), 'Module installé');
        PAGES.modules(); updateBadges();
      });
      $('[data-reject]', box).addEventListener('click', async () => { await run(() => POST(`/api/admin/module-proposals/${id}/reject`), 'Refusé'); PAGES.modules(); updateBadges(); });
    });
    $$('[data-mod]').forEach((row) => {
      const name = row.dataset.mod;
      $('[data-toggle]', row).addEventListener('change', (e) => run(() => POST(`/api/admin/modules/${name}/enabled`, { enabled: e.target.checked }), 'Enregistré'));
      const del = $('[data-delmod]', row);
      if (del) del.addEventListener('click', async () => { if (confirm('Supprimer ce module ?')) { await run(() => DEL(`/api/admin/modules/${name}`), 'Supprimé'); PAGES.modules(); } });
    });
    $('#reloadmods').addEventListener('click', async () => { await run(() => POST('/api/admin/modules/reload'), 'Rechargé'); PAGES.modules(); });
  };

  // ================================================================ DISCUTER
  const chatHistory = [];
  PAGES.chat = async () => {
    const [users, hubs] = await Promise.all([GET('/api/admin/users'), GET('/api/admin/hubs')]);
    page().innerHTML = `
      <h1>Parler à Nelly</h1>
      <div class="card">
        <div class="row">
          <div><label>Je parle en tant que</label><select id="chat-user"><option value="">Console (hôte)</option>${users.map((u) => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('')}</select></div>
          <div><label>Réponse dite sur le hub</label><select id="chat-hub"><option value="">Aucun (réponse ici seulement)</option>${hubs.filter((h) => h.status === 'active' && h.online).map((h) => `<option value="${esc(h.id)}">${esc(h.name)}</option>`).join('')}</select></div>
        </div>
      </div>
      <div class="card"><div id="chat-log"></div>
        <form id="chat-form" class="row"><div><input id="chat-input" placeholder="Écris un message… ex : « affiche la caméra de l'entrée sur le hub du salon »" autocomplete="off"></div><div class="auto"><button class="primary">Envoyer</button></div></form>
      </div>`;
    const log = $('#chat-log');
    const render = () => {
      log.innerHTML = chatHistory.map((m) => `<div class="msg ${m.role}">${esc(m.text)}${m.tools && m.tools.length ? `<div class="tools">🧩 ${m.tools.map((t) => esc(t.tool.replace('__', '.')) + (t.error ? ' ⚠️' : '')).join(', ')}</div>` : ''}</div>`).join('');
      log.scrollTop = log.scrollHeight;
    };
    render();
    $('#chat-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const text = $('#chat-input').value.trim();
      if (!text) return;
      $('#chat-input').value = '';
      chatHistory.push({ role: 'user', text });
      chatHistory.push({ role: 'assistant', text: '…' });
      render();
      try {
        const r = await POST('/api/admin/chat', { text, user_id: $('#chat-user').value || null, hub_id: $('#chat-hub').value || null });
        chatHistory[chatHistory.length - 1] = { role: 'assistant', text: r.reply || '(pas de réponse)', tools: r.tools };
      } catch (err) {
        chatHistory[chatHistory.length - 1] = { role: 'assistant', text: '⚠️ ' + err.message };
      }
      render();
    });
  };

  // ================================================================ CONVERSATIONS
  PAGES.conversations = async () => {
    const convs = await GET('/api/admin/conversations');
    page().innerHTML = `<h1>Conversations</h1><div class="card"><table><tr><th>Qui</th><th>Début</th><th>Premier message</th></tr>
      ${convs.map((c) => `<tr><td>${esc(c.user_name)}</td><td>${ago(c.started_at)}</td><td><a href="#" data-conv="${esc(c.id)}">${esc(c.preview || '…')}</a></td></tr>`).join('')}</table></div><div id="conv-view"></div>`;
    $$('[data-conv]').forEach((a) => a.addEventListener('click', async (e) => {
      e.preventDefault();
      const msgs = await GET(`/api/admin/conversations/${a.dataset.conv}`);
      $('#conv-view').innerHTML = `<div class="card"><div id="chat-log" style="max-height:none">${msgs.map((m) => `<div class="msg ${m.role}">${esc(m.content)}${m.meta && m.meta.tools && m.meta.tools.length ? `<div class="tools">🧩 ${m.meta.tools.map((t) => esc(t.tool.replace('__', '.'))).join(', ')}</div>` : ''}</div>`).join('')}</div></div>`;
      $('#conv-view').scrollIntoView({ behavior: 'smooth' });
    }));
  };

  // ================================================================ MÉMOIRE
  PAGES.memory = async () => {
    const [mems, users] = await Promise.all([GET('/api/admin/memories'), GET('/api/admin/users')]);
    const name = (scope) => scope === 'home' ? 'Maison' : ((users.find((u) => u.id === scope) || {}).name || scope);
    page().innerHTML = `<h1>Mémoire de Nelly</h1><div class="card">
      ${mems.length ? `<table><tr><th>Sujet</th><th>Information</th><th></th></tr>${mems.map((m) => `<tr><td>${esc(name(m.scope))}</td><td>${esc(m.text)}</td><td><button class="small danger" data-del="${m.id}">Oublier</button></td></tr>`).join('')}</table>`
        : '<p class="muted">Rien pour l\'instant. Dis par exemple « Nelly, retiens que je suis végétarien ».</p>'}</div>`;
    $$('[data-del]').forEach((b) => b.addEventListener('click', async () => { await run(() => DEL(`/api/admin/memories/${b.dataset.del}`)); PAGES.memory(); }));
  };

  // ================================================================ JOURNAL
  PAGES.events = async () => {
    const events = await GET('/api/admin/events?limit=200');
    page().innerHTML = `<h1>Journal</h1><p class="muted">Les nouveaux événements apparaissent en direct.</p><div class="card" id="events"></div>`;
    const box = $('#events');
    const line = (e) => {
      const data = Object.assign({}, e.data || e);
      delete data.type; delete data.ts;
      return `<div class="event"><span class="muted">${new Date((e.ts || 0) * 1000).toLocaleTimeString('fr-BE')}</span> <b>${esc(e.type)}</b> ${esc(JSON.stringify(data))}</div>`;
    };
    box.innerHTML = events.map(line).join('');
    eventSource = new EventSource('/api/admin/events/stream');
    eventSource.onmessage = (msg) => {
      try { box.insertAdjacentHTML('afterbegin', line(JSON.parse(msg.data))); } catch (e) { /* ignore */ }
    };
  };

  // ================================================================ MISES À JOUR
  PAGES.updates = async () => {
    const u = await GET('/api/admin/updates');
    const up = u.updater || {};
    page().innerHTML = `<h1>Mises à jour</h1>
      <div class="card">
        <div class="grid">
          <div class="stat"><div class="label">Version installée</div><div class="value">${esc(u.current)}</div></div>
          <div class="stat"><div class="label">Dernière version disponible</div><div class="value">${esc(up.latest || '?')}</div></div>
          <div class="stat"><div class="label">État de l'updater</div><div class="value" style="font-size:15px">${esc(up.message || up.state || '?')}</div><div class="muted">vérifié ${ago(up.last_check)}</div></div>
        </div>
        <div class="actions">
          <button id="u-check">Vérifier maintenant</button>
          <button class="primary" id="u-install" ${up.latest && up.latest !== u.current ? '' : 'disabled'}>Installer ${esc(up.latest || '')}</button>
          <button class="danger" id="u-rollback" ${up.previous ? '' : 'disabled'}>Revenir à ${esc(up.previous || 'la version précédente')}</button>
        </div>
        <p class="muted">Les hubs se mettent à jour tout seuls : ils rechargent leur page dès que le serveur a changé de version.</p>
      </div>
      <div class="card"><h2>Historique</h2>${(up.history || []).slice().reverse().map((h) => `<div class="event"><span class="muted">${new Date(h.at * 1000).toLocaleString('fr-BE')}</span> <b>${esc(h.result)}</b> ${esc(h.from || '')} → ${esc(h.to || '')} ${esc(h.message || '')}</div>`).join('') || '<p class="muted">Aucune mise à jour encore.</p>'}</div>
      <div class="card"><h2>Réglages</h2><p>Canal : <b>${esc(u.channel)}</b> · Automatique : <b>${u.auto_update ? 'oui' : 'non'}</b> · Fenêtre : <b>${esc(u.window)}</b></p><p class="muted">Modifiables dans <a href="#settings">Réglages</a>.</p></div>`;
    $('#u-check').addEventListener('click', () => run(() => POST('/api/admin/updates', { action: 'check' }), 'Vérification demandée (quelques secondes)'));
    $('#u-install').addEventListener('click', () => { if (confirm('Installer la mise à jour maintenant ? Nelly redémarrera (~1 min).')) run(() => POST('/api/admin/updates', { action: 'install', version: up.latest }), 'Installation demandée'); });
    $('#u-rollback').addEventListener('click', () => { if (confirm('Revenir à la version précédente ?')) run(() => POST('/api/admin/updates', { action: 'rollback' }), 'Retour arrière demandé'); });
    refreshTimer = setInterval(() => { if (location.hash === '#updates') PAGES.updates(); }, 10000);
  };

  // ================================================================ RÉGLAGES
  const SETTINGS = [
    ['Identité', [
      ['assistant_name', 'Nom de l\'assistante'], ['home_name', 'Nom de la maison (ex : la maison des Dupont)'],
      ['personality', 'Personnalité', 'textarea'],
    ]],
    ['Cerveau (IA)', [
      ['llm_provider', 'Fournisseur d\'IA', 'select', [['anthropic', 'Claude (Anthropic) : le meilleur, payant'], ['openai', 'Gratuit ou autre : Gemini, Groq, OpenRouter, Ollama (compatible OpenAI)']]],
      ['anthropic_api_key', 'Clé API Claude (platform.claude.com)', 'password', null, 'llm_provider=anthropic'],
      ['model_main', 'Modèle principal', 'model', null, 'llm_provider=anthropic'], ['model_fast', 'Modèle rapide (automatisations)', 'model', null, 'llm_provider=anthropic'],
      ['llm_base_url', 'Adresse de l\'API (compatible OpenAI)', 'text', null, 'llm_provider=openai'],
      ['llm_api_key', 'Clé API du fournisseur (vide pour Ollama)', 'password', null, 'llm_provider=openai'],
      ['llm_model_main', 'Modèle principal', 'model', null, 'llm_provider=openai'], ['llm_model_fast', 'Modèle rapide (vide = le même)', 'model', null, 'llm_provider=openai'],
      ['max_tokens', 'Longueur maximale des réponses (tokens)', 'number'],
      ['web_search', 'Autoriser la recherche web (météo, actualités…)', 'bool', null, 'llm_provider=anthropic'],
      ['conversation_timeout_minutes', 'Nouvelle conversation après (minutes sans parler)', 'number'],
      ['history_messages', 'Messages gardés en mémoire dans une conversation', 'number'],
    ]],
    ['Voix de Nelly', [
      ['tts_engine', 'Moteur de voix', 'select', [['elevenlabs', 'ElevenLabs : voix studio (sur Internet, 10 min gratuites par mois)'], ['pocket', 'Pocket TTS de Kyutai : naturelle, sur le PC, gratuite'], ['piper', 'Piper : léger, plus mécanique']]],
      ['elevenlabs_api_key', 'Clé API ElevenLabs (elevenlabs.io → Developers → API Keys)', 'password', null, 'tts_engine=elevenlabs'],
      ['elevenlabs_voice_id', 'Identifiant de la voix (bouton « Mes voix » pour choisir)', 'voice', null, 'tts_engine=elevenlabs'],
      ['elevenlabs_model', 'Modèle ElevenLabs', 'select', [['eleven_multilingual_v2', 'Multilingual v2 : stable, très naturelle'], ['eleven_v4', 'v4 : la plus expressive, un peu plus lente'], ['eleven_flash_v2_5', 'Flash v2.5 : très rapide, moitié moins de crédits']], 'tts_engine=elevenlabs'],
      ['tts_pocket_voice', 'Voix Pocket TTS (estelle = voix féminine française ; sert aussi de secours à ElevenLabs)', 'text', null, 'tts_engine!=piper'],
      ['tts_quality', 'Qualité Pocket TTS', 'select', [['normale', 'Normale (rapide)'], ['haute', 'Haute (plus naturelle, environ 3 fois plus lente)']], 'tts_engine!=piper'],
      ['tts_effect', 'Effet sur la voix', 'select', [['aucun', 'Aucun (voix brute)'], ['piece', 'Pièce (un peu d\'espace)'], ['vaisseau', 'IA de vaisseau'], ['hologramme', 'Hologramme']]],
      ['tts_effect_amount', 'Dosage de l\'effet', 'range'],
      ['tts_speed', 'Vitesse de parole (1 = normale, 0.92 = plus posée)', 'number'],
      ['tts_voice', 'Voix Piper de secours (ex : fr_FR-siwis-medium, fr_FR-upmc-medium)'],
    ]],
    ['Écoute', [
      ['wake_words', 'Mots d\'activation (séparés par des virgules)', 'list'],
      ['wake_sensitivity', 'Tolérance du mot d\'activation (0.6 = tolérant, 0.9 = strict)', 'number'],
      ['stt_model', 'Modèle de transcription (tiny, base, small, medium)'], ['wake_stt_model', 'Modèle pour détecter « Nelly » (tiny, base)'],
      ['stt_threads', 'Cœurs processeur pour la transcription', 'number'],
      ['voice_id_enabled', 'Reconnaître qui parle à la voix', 'bool'], ['voice_id_threshold', 'Seuil de reconnaissance vocale (0.25 à 0.5)', 'number'],
      ['listen_timeout_seconds', 'Durée d\'écoute après « Nelly » (secondes)', 'number'],
      ['vad_aggressiveness', 'Filtrage du bruit (0 à 3)', 'number'],
    ]],
    ['Volume et contexte', [
      ['volume_day', 'Volume de jour par défaut (0 à 1)', 'number'], ['volume_night', 'Volume maximum la nuit', 'number'],
      ['volume_whisper', 'Volume quand on chuchote', 'number'], ['whisper_db_threshold', 'Seuil de chuchotement (dB, ex : -40)', 'number'],
      ['night_start', 'Début de la nuit (HH:MM)'], ['night_end', 'Fin de la nuit (HH:MM)'],
    ]],
    ['Intégrations', [
      ['ntfy_server', 'Serveur ntfy pour les notifications'],
      ['ha_url', 'Home Assistant : adresse (ex : http://192.168.1.10:8123)'], ['ha_token', 'Home Assistant : jeton longue durée', 'password'],
      ['presence_away_minutes', 'Absent(e) après X minutes sans signal du téléphone', 'number'],
      ['unknown_person_min_frames', 'Images avant d\'alerter pour un visage inconnu', 'number'],
    ]],
    ['Personnes inconnues', [
      ['greet_strangers', 'Saluer une personne inconnue vue par la caméra d\'une pièce avec un hub, et faire connaissance', 'bool'],
      ['stranger_cooldown_minutes', 'Délai minimum entre deux accueils dans la même pièce (minutes)', 'number'],
    ]],
    ['Mises à jour', [
      ['update_channel', 'Canal (stable ou beta)'], ['auto_update', 'Installer automatiquement', 'bool'], ['update_window', 'Fenêtre d\'installation (HH:MM-HH:MM)'],
    ]],
  ];

  const PRESET_VALUES = {
    gemini: { base_url: 'https://generativelanguage.googleapis.com/v1beta/openai/', model: 'gemini-3.8-flash', key_url: 'https://aistudio.google.com/apikey' },
    groq: { base_url: 'https://api.groq.com/openai/v1', model: 'llama-3.3-70b-versatile', key_url: 'https://console.groq.com/keys' },
    openrouter: { base_url: 'https://openrouter.ai/api/v1', model: 'openrouter/free', key_url: 'https://openrouter.ai/settings/keys' },
    ollama: { base_url: 'http://host.docker.internal:11434/v1', model: 'qwen3:8b', key_url: '' },
  };
  const AI_PRESETS = `<div data-show="llm_provider=openai"><label>Remplir automatiquement</label>
      <div class="actions" style="margin-top:4px"><button class="small" type="button" data-preset="gemini">Google Gemini (gratuit)</button><button class="small" type="button" data-preset="groq">Groq (gratuit)</button><button class="small" type="button" data-preset="openrouter">OpenRouter (gratuit)</button><button class="small" type="button" data-preset="ollama">Ollama (sur le PC)</button></div>
      <p class="muted" id="ai-preset-info">Les offres gratuites ont des limites par minute et par jour, et le fournisseur peut utiliser ce que Nelly lui envoie pour améliorer ses produits. Parfait pour tester ; pour la vraie maison (caméras, habitants), Claude ou Ollama sont plus discrets.</p></div>
    <div class="actions"><button class="small" id="load-models" type="button">Charger la liste des modèles disponibles</button><span class="muted">(après avoir enregistré la clé)</span></div>`;

  function applyShowRules() {
    $$('[data-show]').forEach((el) => {
      const ok = el.dataset.show.split('&').every((rule) => {
        const m = rule.match(/^(\w+)(!?=)(.+)$/);
        if (!m) return true;
        const input = $(`[data-k="${m[1]}"]`);
        const val = input ? input.value : '';
        return m[2] === '=' ? val === m[3] : val !== m[3];
      });
      el.style.display = ok ? '' : 'none';
    });
  }

  const VOICE_PREVIEW = `<div class="voice-preview">
      <label>Phrase de test (vide = phrase d'exemple)</label>
      <input id="vp-text" placeholder="Bonsoir. Il est 19h30 et la maison est calme…">
      <div class="actions"><button class="small primary" id="vp-play">▶ Écouter</button><button class="small" id="vp-raw">Écouter sans effet</button><span class="muted" id="vp-info"></span></div>
      <p class="muted">L'effet, le dosage et la vitesse s'écoutent tout de suite, sans enregistrer. Le moteur, la voix et la qualité s'appliquent après « Enregistrer » (la première fois, Nelly télécharge la voix : une à deux minutes).</p>
    </div>`;

  function voicePreview() {
    const info = $('#vp-info');
    let audio = null;
    $$('input[type=range][data-k]').forEach((el) => el.addEventListener('input', () => {
      const out = document.getElementById('rv-' + el.dataset.k);
      if (out) out.textContent = Math.round(el.value * 100) + ' %';
    }));
    const play = async (raw) => {
      const val = (k) => { const el = $(`[data-k="${k}"]`); return el ? el.value : undefined; };
      info.textContent = 'Nelly prépare sa phrase…';
      if (audio) audio.pause();
      const body = { text: $('#vp-text').value, speed: parseFloat(val('tts_speed')) || 1 };
      if (raw) body.effect = 'aucun';
      else { body.effect = val('tts_effect'); body.amount = parseFloat(val('tts_effect_amount')); }
      try {
        const r = await POST('/api/admin/voice/preview', body);
        info.textContent = `${r.voice || ''} · ${r.duration} s de voix, préparée en ${r.seconds} s`;
        audio = new Audio('data:audio/wav;base64,' + r.audio);
        audio.play();
      } catch (e) { info.textContent = ''; toast(e.message, true); }
    };
    $('#vp-play').addEventListener('click', () => play(false));
    $('#vp-raw').addEventListener('click', () => play(true));
    GET('/api/admin/status').then((st) => {
      if (st.voice && st.voice.tts_voice && !info.textContent) info.textContent = `Voix actuelle : ${st.voice.tts_voice}`;
    }).catch(() => {});
  }

  PAGES.settings = async () => {
    const s = await GET('/api/admin/settings');
    const field = ([key, label, type, options, show]) => {
      const html = fieldHtml([key, label, type, options]);
      return show ? `<div data-show="${esc(show)}">${html}</div>` : html;
    };
    const fieldHtml = ([key, label, type, options]) => {
      const v = s[key];
      if (type === 'voice') return `<label>${esc(label)}</label><div class="row"><div><input data-k="${key}" value="${esc(v)}" list="el-voices" placeholder="ex : 21m00Tcm4TlvDq8ikWAM"></div><div class="auto"><button class="small" id="el-load" type="button">Mes voix</button></div></div><datalist id="el-voices"></datalist><p class="muted" id="el-info">Crée ta voix sur elevenlabs.io → Voices → Voice Design, ajoute-la à tes voix, puis choisis-la ici.</p>`;
      if (type === 'select') return `<label>${esc(label)}</label><select data-k="${key}">${options.map(([id, name]) => `<option value="${esc(id)}" ${String(v) === id ? 'selected' : ''}>${esc(name)}</option>`).join('')}</select>`;
      if (type === 'range') return `<label>${esc(label)} : <b id="rv-${key}">${Math.round((v || 0) * 100)} %</b></label><input type="range" min="0" max="1" step="0.05" data-k="${key}" data-t="number" value="${esc(v)}">`;
      if (type === 'textarea') return `<label>${esc(label)}</label><textarea data-k="${key}" style="min-height:80px;font-family:inherit">${esc(v)}</textarea>`;
      if (type === 'bool') return `<label class="inline"><input type="checkbox" data-k="${key}" data-t="bool" ${v ? 'checked' : ''}> ${esc(label)}</label>`;
      if (type === 'model') return `<label>${esc(label)}</label><div class="row"><div><input data-k="${key}" value="${esc(v)}" list="models"></div></div>`;
      const inputType = type === 'password' ? 'password' : 'text';
      const value = type === 'list' ? (v || []).join(', ') : v;
      return `<label>${esc(label)}</label><input type="${inputType}" data-k="${key}" data-t="${type || 'text'}" value="${esc(value)}" ${type === 'password' ? 'autocomplete="new-password"' : ''}>`;
    };
    page().innerHTML = `<h1>Réglages</h1><datalist id="models"></datalist>
      ${SETTINGS.map(([title, fields]) => `<div class="card"><h2>${esc(title)}</h2>${fields.map(field).join('')}
        ${title === 'Cerveau (IA)' ? AI_PRESETS : ''}
        ${title === 'Voix de Nelly' ? VOICE_PREVIEW : ''}</div>`).join('')}
      <div class="actions" style="position:sticky;bottom:10px"><button class="primary" id="save-settings">Enregistrer les réglages</button></div>
      <div class="card" style="margin-top:16px"><h2>Mot de passe administrateur</h2>
        <div class="row"><div><label>Actuel</label><input type="password" id="pw-cur"></div><div><label>Nouveau</label><input type="password" id="pw-new"></div>
        <div class="auto"><button id="pw-save">Changer</button></div></div></div>`;
    $('#save-settings').addEventListener('click', () => {
      const out = {};
      $$('[data-k]').forEach((el) => {
        const t = el.dataset.t;
        let v;
        if (t === 'bool') v = el.checked;
        else if (t === 'number') v = parseFloat(el.value);
        else if (t === 'list') v = el.value.split(',').map((x) => x.trim()).filter(Boolean);
        else v = el.value;
        out[el.dataset.k] = v;
      });
      run(() => PUT('/api/admin/settings', out), 'Réglages enregistrés');
    });
    voicePreview();
    applyShowRules();
    $$('select[data-k]').forEach((el) => el.addEventListener('change', applyShowRules));
    $$('[data-preset]').forEach((b) => b.addEventListener('click', () => {
      const p = PRESET_VALUES[b.dataset.preset];
      $('[data-k="llm_provider"]').value = 'openai';
      $('[data-k="llm_base_url"]').value = p.base_url;
      $('[data-k="llm_model_main"]').value = p.model;
      $('[data-k="llm_model_fast"]').value = '';
      applyShowRules();
      $('#ai-preset-info').innerHTML = p.key_url ? `Crée ta clé gratuite ici : <a href="${esc(p.key_url)}" target="_blank" rel="noopener">${esc(p.key_url)}</a>, colle-la dans « Clé API du fournisseur », puis enregistre.` : 'Installe Ollama sur le PC, lance <code>ollama pull ' + esc(p.model) + '</code>, puis enregistre.';
    }));
    const elLoad = $('#el-load');
    if (elLoad) elLoad.addEventListener('click', async () => {
      const r = await run(() => GET('/api/admin/voice/elevenlabs'));
      if (!r) return;
      $('#el-voices').innerHTML = r.voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}${v.category ? ' · ' + esc(v.category) : ''}</option>`).join('');
      const sub = r.subscription;
      $('#el-info').textContent = `${r.voices.length} voix disponibles : clique dans le champ pour choisir.` + (sub && sub.limit ? ` Crédits utilisés ce mois-ci : ${sub.used.toLocaleString('fr-BE')} / ${sub.limit.toLocaleString('fr-BE')}.` : '');
    });
    $('#load-models').addEventListener('click', async () => {
      const r = await run(() => GET('/api/admin/models'));
      if (r) {
        $('#models').innerHTML = r.models.map((m) => `<option value="${esc(m.id)}">${esc(m.name)}</option>`).join('');
        toast(`${r.models.length} modèles disponibles : clique dans un champ « Modèle » pour choisir`);
      }
    });
    $('#pw-save').addEventListener('click', () => run(() => POST('/api/admin/password', { current: $('#pw-cur').value, new: $('#pw-new').value }), 'Mot de passe changé'));
  };

  start();
})();
