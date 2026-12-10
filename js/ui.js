// Panneaux de l'interface : écran du hub, propriétés, onglets, assistant « nouvel habitant », réglages.
import { store, uid, slug } from './state.js';
import * as geo from './geometry.js';
import * as E from './engine.js';
import { cameraView, portrait, hubPhoto, outfitText } from './images.js';
import { uploads } from './tools.js';
import { listModels, aiReady, aiLabel } from './brain.js';
import { PRESETS as AI_PRESETS } from './compat.js';
import { EFFECTS, MODELS as EL_MODELS, listVoices as elVoices, credits as elCredits, speakCloud, stopCloud } from './voice.js';
import { renderMap, remove } from './render.js';

const rt = store.rt;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pill = (t, k = '') => `<span class="pill ${k}">${esc(t)}</span>`;
const fmtTime = (d) => new Date(d).toLocaleTimeString('fr-BE', { hour: '2-digit', minute: '2-digit', second: '2-digit' });

// ==================================================================== en-tête
export function renderHeader() {
  const now = store.now();
  $('#sim-clock').textContent = now.toTimeString().slice(0, 5);
  $('#sim-mode').textContent = E.isNight() ? '🌙 nuit' : '☀️ jour';
  $('#sim-mode').className = 'pill ' + (E.isNight() ? 'acc' : 'warn');
  const key = aiReady();
  $('#brain-mode').textContent = key ? `🧠 ${aiLabel()}` : '🧠 mode démo — ajoute une clé dans Réglages';
  $('#brain-mode').className = 'pill ' + (key ? 'ok' : 'warn');
}

// ==================================================================== écran du hub
let renderedFormRef = null;
let cameraTimer = null;

export function renderTablet() {
  const sel = $('#tablet-hub');
  const hubs = store.s.hubs;
  if (!rt.tabletHub || !store.hub(rt.tabletHub)) rt.tabletHub = hubs[0] ? hubs[0].id : null;
  const opts = hubs.map((h) => `<option value="${h.id}" ${h.id === rt.tabletHub ? 'selected' : ''}>${esc(h.name)}</option>`).join('');
  if (sel.dataset.opts !== opts) { sel.innerHTML = opts; sel.dataset.opts = opts; }
  sel.value = rt.tabletHub || '';
  const hub = store.hub(rt.tabletHub);
  if (!hub) { $('#t-name').textContent = 'Aucun hub : place-en un sur la carte'; return; }
  const sc = E.screen(hub.id);
  const timers = rt.timers.filter((t) => t.hubIds.includes(hub.id));
  $('#t-name').innerHTML = `<b>${esc(hub.name)}</b> · ${esc(E.hubRoom(hub) || 'hors pièce')}${hub.online ? '' : ' · hors ligne'}`;
  $('#t-timers').innerHTML = timers.map((t) => { const s = Math.max(0, Math.round((t.ends - Date.now()) / 1000));
    return `<span class="t-chip">⏱ ${esc(t.label)} ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}</span>`; }).join('');
  $('#t-clock').textContent = store.now().toTimeString().slice(0, 5);
  $('#t-orb').className = 't-orb ' + (rt.hubState[hub.id] || 'idle');
  $('#t-heard').textContent = sc.heard || '';
  $('#t-sub').textContent = sc.sub || '';

  // Affichage (cartes, listes, images, caméra)
  const disp = $('#t-display');
  const d = sc.display;
  const sig = d ? JSON.stringify([d.view, d.data && (d.data.title || d.data.text || d.data.camId || d.data.src || '').slice(0, 80)]) : '';
  if (disp.dataset.sig !== sig) {
    disp.dataset.sig = sig;
    clearInterval(cameraTimer);
    if (!d) disp.classList.add('hidden');
    else {
      disp.classList.remove('hidden');
      const x = d.data || {};
      let html = '<button class="close small">✕</button>';
      if (d.view === 'text') html += `${x.title ? `<h4>${esc(x.title)}</h4>` : ''}<div class="big">${esc(x.text)}</div>`;
      else if (d.view === 'card') html += `<h4>${esc(x.icon || '')} ${esc(x.title)}</h4>${x.body ? `<p>${esc(x.body)}</p>` : ''}${(x.items || []).length ? `<ul>${x.items.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>` : ''}`;
      else if (d.view === 'list') html += `<h4>${esc(x.title)}</h4><ul>${(x.items || []).map((i) => `<li>${esc(i)}</li>`).join('')}</ul>`;
      else if (d.view === 'image') html += `<img src="${esc(x.src)}" alt=""><p class="muted" style="text-align:center">${esc(x.caption || '')}</p>`;
      else if (d.view === 'camera') html += `<p><span class="pill err">EN DIRECT</span> ${esc(x.name)}</p><img id="t-cam" src="${cameraView(store.camera(x.camId))}" alt="">`;
      disp.innerHTML = html;
      $('.close', disp).onclick = () => { sc.display = null; renderTablet(); };
      if (d.view === 'camera') cameraTimer = setInterval(() => { const img = $('#t-cam'); const cam = store.camera(x.camId); if (img && cam) img.src = cameraView(cam); }, 1000);
    }
  }

  // Formulaire (input.ask) : on ne reconstruit que si c'est un nouveau formulaire
  const form = $('#t-form');
  if (renderedFormRef !== sc.form) {
    renderedFormRef = sc.form;
    if (!sc.form) form.classList.add('hidden');
    else buildForm(form, sc.form, hub);
  }

  // Compte à rebours de la photo
  const cap = $('#t-capture');
  cap.classList.toggle('hidden', !sc.capture);
  cap.textContent = sc.capture || '';
}

function buildForm(box, f, hub) {
  box.classList.remove('hidden');
  const field = (x, i) => {
    const id = `tf-${i}`;
    const label = `<label for="${id}">${esc(x.label || x.name)}${x.required === false ? '' : ' *'}</label>`;
    const types = { text: 'text', url: 'url', email: 'email', phone: 'tel', number: 'number', date: 'date', time: 'time', datetime: 'datetime-local', color: 'color', range: 'range' };
    if (types[x.type]) return `${label}<input id="${id}" name="${esc(x.name)}" type="${types[x.type]}" placeholder="${esc(x.placeholder || '')}" value="${esc(x.default ?? (x.type === 'color' ? '#7c9cff' : ''))}">`;
    if (x.type === 'textarea') return `${label}<textarea id="${id}" name="${esc(x.name)}">${esc(x.default || '')}</textarea>`;
    if (x.type === 'boolean') return `<label class="inline"><input type="checkbox" name="${esc(x.name)}"> ${esc(x.label || x.name)}</label>`;
    if (x.type === 'select' || x.type === 'multiselect') {
      const kind = x.type === 'select' ? 'radio' : 'checkbox';
      return `${label}<div class="chips">${(x.options || []).map((o) => `<label><input type="${kind}" name="${esc(x.name)}" value="${esc(o)}" ${o === x.default ? 'checked' : ''}>${esc(o)}</label>`).join('')}</div>`;
    }
    if (x.type === 'image') return `${label}<div class="row"><button type="button" class="small" data-photo="${esc(x.name)}">📷 Prendre une photo</button><input type="file" accept="image/*" data-file="${esc(x.name)}"></div><img data-prev="${esc(x.name)}" style="max-height:70px;display:none">`;
    return `${label}<input name="${esc(x.name)}">`;
  };
  box.innerHTML = `<button class="close small" data-cancel>✕</button><h4>${esc(f.title)}</h4>${f.message ? `<p class="muted">${esc(f.message)}</p>` : ''}
    <form>${f.fields.map(field).join('')}<div class="actions"><button type="button" data-cancel>Annuler</button><button class="primary" type="submit">${esc(f.submit)}</button></div></form>`;
  const values = {};
  $$('[data-photo]', box).forEach((b) => b.onclick = () => {
    const shot = hubPhoto(hub);
    const ref = 'upload:' + uid('photo');
    uploads[ref] = shot.image;
    values[b.dataset.photo] = ref;
    const img = $(`[data-prev="${b.dataset.photo}"]`, box); img.src = shot.image; img.style.display = 'block';
  });
  $$('[data-file]', box).forEach((inp) => inp.onchange = () => {
    const file = inp.files[0]; if (!file) return;
    const r = new FileReader();
    r.onload = () => { const ref = 'upload:' + uid('photo'); uploads[ref] = r.result; values[inp.dataset.file] = ref;
      const img = $(`[data-prev="${inp.dataset.file}"]`, box); img.src = r.result; img.style.display = 'block'; };
    r.readAsDataURL(file);
  });
  $$('[data-cancel]', box).forEach((b) => b.onclick = () => f.done(null));
  $('form', box).onsubmit = (ev) => {
    ev.preventDefault();
    for (const x of f.fields) {
      if (x.type === 'image') { values[x.name] = values[x.name] || null; continue; }
      const els = $$(`[name="${CSS.escape(x.name)}"]`, box);
      if (x.type === 'boolean') values[x.name] = els[0].checked;
      else if (x.type === 'select') values[x.name] = (els.find((e) => e.checked) || {}).value || null;
      else if (x.type === 'multiselect') values[x.name] = els.filter((e) => e.checked).map((e) => e.value);
      else values[x.name] = els[0] ? els[0].value.trim() || null : null;
    }
    const missing = f.fields.filter((x) => x.required !== false && x.type !== 'boolean' && (values[x.name] == null || values[x.name] === ''));
    if (missing.length) return E.toast('À compléter : ' + missing.map((x) => x.label || x.name).join(', '));
    E.beep('success');
    f.done(values);
  };
}

// ==================================================================== propriétés de l'objet sélectionné
export function renderProps() {
  const box = $('#props');
  const sel = rt.selected;
  if (!sel) { box.classList.add('hidden'); return; }
  const obj = { room: store.room, hub: store.hub, camera: store.camera, person: store.person }[sel.kind].call(store, sel.id);
  if (!obj) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');
  let html = `<div class="row" style="align-items:center"><h3 style="flex:1">${{ room: '⬛ Pièce', hub: '📟 Nelly Hub', camera: '📷 Caméra', person: '🧍 Personne' }[sel.kind]}</h3><button class="small ghost auto" data-close>✕</button></div>`;
  html += `<label>Nom</label><input data-f="name" value="${esc(obj.name)}">`;
  if (sel.kind === 'room') {
    html += `<label class="inline"><input type="checkbox" data-f="light.on" ${obj.light.on ? 'checked' : ''}> 💡 Lumière allumée</label>
      <div class="row"><div><label>Couleur</label><input type="color" data-f="light.color" value="${obj.light.color}"></div>
      <div><label>Luminosité ${obj.light.brightness} %</label><input type="range" min="5" max="100" data-f="light.brightness" value="${obj.light.brightness}"></div></div>
      <p class="muted">${(obj.w / 40).toFixed(1)} m × ${(obj.h / 40).toFixed(1)} m · poignée bleue = redimensionner</p>`;
  } else if (sel.kind === 'hub') {
    html += `<label>Volume normal ${Math.round(obj.volume * 100)} %</label><input type="range" min="0.05" max="1" step="0.05" data-f="volume" value="${obj.volume}">
      <label class="inline"><input type="checkbox" data-f="online" ${obj.online ? 'checked' : ''}> En ligne</label>
      <p class="muted">Pièce : ${esc(E.hubRoom(obj) || 'aucune')}</p>
      <div class="row"><button class="small" data-act="ptt">🎙️ Bouton « parler »</button><button class="small" data-act="screen">Voir son écran</button></div>`;
  } else if (sel.kind === 'camera') {
    html += `<label>Direction ${obj.angle}°</label><input type="range" min="-180" max="180" step="5" data-f="angle" value="${obj.angle}">
      <label>Angle de vision ${obj.fov}°</label><input type="range" min="30" max="180" step="5" data-f="fov" value="${obj.fov}">
      <label>Portée ${obj.range} m</label><input type="range" min="2" max="20" step="0.5" data-f="range" value="${obj.range}">
      <p class="muted">Poignée bleue = tourner la caméra. Zone jaune = champ de vision (vert : visage connu, rouge : visage inconnu).</p>
      <img src="${cameraView(obj)}" style="width:100%;border-radius:8px" alt="">`;
  } else if (sel.kind === 'person') {
    const u = store.userOfPerson(obj.id);
    html += `<div class="row"><div><label>Haut</label><input type="color" data-f="top" value="${obj.top}"></div><div><label>Bas</label><input type="color" data-f="bottom" value="${obj.bottom}"></div><div><label>Cheveux</label><input type="color" data-f="hair" value="${obj.hair}"></div></div>
      <label>Accessoire</label><select data-f="accessory">${['aucun', 'lunettes', 'casquette'].map((a) => `<option ${a === obj.accessory ? 'selected' : ''}>${a}</option>`).join('')}</select>
      <label>Regarde vers ${obj.facing}°</label><input type="range" min="-180" max="180" step="5" data-f="facing" value="${obj.facing}">
      <p class="muted">${esc(outfitText(obj))}</p>
      <p>${u ? `Connue de Nelly : <b>${esc(u.name)}</b> ${pill(u.role === 'guest' ? 'invité(e)' : u.role === 'admin' ? 'hôte' : 'membre')} ${u.voice ? pill('voix ✓', 'ok') : pill('voix ✗', 'warn')} ${E.faceEnrolled(u) ? pill('visage ✓', 'ok') : pill('visage ✗', 'warn')}`
        : `${pill('inconnue de Nelly', 'warn')}`}</p>
      <div class="row"><button class="small primary" data-act="speak">🎤 Faire parler</button><button class="small" data-act="enroll">${u ? '✏️ Profil' : '➕ Enregistrer comme habitant'}</button></div>`;
  }
  html += `<div class="row" style="margin-top:10px"><button class="small danger" data-act="delete">🗑️ Supprimer</button></div>`;
  box.innerHTML = html;
  $('[data-close]', box).onclick = () => { rt.selected = null; renderProps(); renderMap(); };
  $$('[data-f]', box).forEach((inp) => inp.addEventListener(inp.type === 'range' || inp.type === 'color' ? 'input' : 'change', () => {
    const path = inp.dataset.f.split('.');
    const val = inp.type === 'checkbox' ? inp.checked : inp.type === 'range' ? Number(inp.value) : inp.value;
    let o = obj; for (const k of path.slice(0, -1)) o = o[k];
    o[path[path.length - 1]] = val;
    store.changed(sel.kind === 'person' ? 'people' : 'map');
    if (inp.type !== 'range' && inp.type !== 'color') renderProps();
    else { const lab = inp.previousElementSibling; if (lab && lab.tagName === 'LABEL') lab.textContent = lab.textContent.replace(/[-\d.]+( ?[°%m])/, (inp.dataset.f === 'volume' ? Math.round(val * 100) : val) + '$1'); }
  }));
  const act = (name, fn) => { const b = $(`[data-act="${name}"]`, box); if (b) b.onclick = fn; };
  act('delete', () => remove(sel.kind, sel.id));
  act('ptt', () => { rt.awaiting[obj.id] = Date.now() + 12000; E.setHubState(obj.id, 'listening'); E.beep('listen'); rt.tabletHub = obj.id; E.toast('Ce hub écoute : fais parler quelqu\'un à côté sans dire « Nelly ».'); });
  act('screen', () => { rt.tabletHub = obj.id; renderTablet(); });
  act('speak', () => { rt.speakerId = obj.id; showTab('talk'); $('#talk-text') && $('#talk-text').focus(); });
  act('enroll', () => openWizard(obj.id));
}

// ==================================================================== onglets
let currentTab = 'talk';
export function showTab(name) {
  currentTab = name;
  $$('#tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  renderTab(true);
}

export function renderTab(force = false, what = 'all') {
  const body = $('#tab-body');
  const map = { talk: renderTalk, pipeline: renderPipeline, users: renderUsers, phones: renderPhones, autos: renderAutos, events: renderEvents };
  const relevant = { talk: ['people', 'all'], pipeline: ['pipeline', 'all'], users: ['users', 'people', 'all'], phones: ['phones', 'users', 'all'], autos: ['autos', 'memory', 'all'], events: ['events', 'all'] };
  if (!force && !relevant[currentTab].includes(what)) return;
  map[currentTab](body, force);
}

// ----------------------------------------------------------------- Parler
const EXAMPLES = [
  'Nelly, quelle heure est-il ?',
  'Nelly, allume la lumière du salon en bleu',
  'Nelly, tu penses quoi de mon outfit ?',
  'Nelly, envoie un lien à Sophie',
  'Nelly, qui est à la maison ?',
  'Nelly, montre-moi la caméra de l\'entrée',
  'Nelly, lance un minuteur de 10 secondes',
  'Nelly, quand je rentre à la maison, dis-moi bienvenue',
  'Nelly, éteins toutes les lumières',
  'Nelly',
];

function speakerOptions(selected) {
  return store.s.people.map((p) => {
    const u = store.userOfPerson(p.id);
    return `<option value="${p.id}" ${p.id === selected ? 'selected' : ''}>${esc(p.name)}${u ? '' : ' (inconnue de Nelly)'} — ${esc(E.personRoom(p) || 'dehors')}</option>`;
  }).join('');
}

function renderTalk(body, force) {
  if (!force && $('#talk-text')) {
    // Mise à jour légère : la liste des personnes, sans effacer ce qui est tapé.
    const a = $('#talk-who'), b = $('#talk-who2');
    a.innerHTML = speakerOptions(rt.speakerId || a.value);
    b.innerHTML = speakerOptions(b.value);
    return;
  }
  if (!rt.speakerId && store.s.people[0]) rt.speakerId = store.s.people[0].id;
  body.innerHTML = `
    <h3>Faire parler un mannequin</h3>
    <label>Qui parle ? (ou clique sur une personne de la carte)</label>
    <select id="talk-who">${speakerOptions(rt.speakerId)}</select>
    <label>Ce qu'il ou elle dit</label>
    <div class="row"><div><input id="talk-text" placeholder="Nelly, …" autocomplete="off"></div>
      <button class="auto" id="talk-mic" title="Parler avec ton vrai micro">🎙️</button>
      <button class="primary auto" id="talk-send">Dire</button></div>
    <div class="row"><label class="inline"><input type="checkbox" id="talk-whisper"> 🤫 Chuchoter</label>
      <label class="inline"><input type="checkbox" id="talk-two"> 👥 Une 2ᵉ personne parle en même temps</label></div>
    <div id="talk-second" class="hidden">
      <select id="talk-who2">${speakerOptions(store.s.people[1] && store.s.people[1].id)}</select>
      <input id="talk-text2" placeholder="Nelly, …" style="margin-top:6px">
    </div>
    <label>Exemples</label>
    <div class="chips">${EXAMPLES.map((e) => `<span class="chip" data-ex="${esc(e)}">${esc(e)}</span>`).join('')}</div>
    <p class="muted">💡 À essayer : fais entrer <b>Lisa</b> (inconnue) du jardin dans l'entrée : Nelly va faire connaissance. Sors <b>Matteo</b> de la maison puis fais-le rentrer. Mets l'heure la nuit (⚙️) et chuchote.</p>`;
  const go = () => {
    const items = [{ personId: $('#talk-who').value, text: $('#talk-text').value, whisper: $('#talk-whisper').checked }];
    if ($('#talk-two').checked && $('#talk-text2').value.trim()) items.push({ personId: $('#talk-who2').value, text: $('#talk-text2').value, whisper: false });
    if (!items[0].text.trim()) return;
    rt.speakerId = items[0].personId;
    $('#talk-text').value = '';
    $('#talk-text2').value = '';
    E.speakMany(items);
    renderMap();
  };
  $('#talk-send').onclick = go;
  $('#talk-text').onkeydown = (e) => { if (e.key === 'Enter') go(); };
  $('#talk-who').onchange = () => { rt.speakerId = $('#talk-who').value; renderMap(); };
  $('#talk-two').onchange = () => $('#talk-second').classList.toggle('hidden', !$('#talk-two').checked);
  $$('[data-ex]', body).forEach((c) => c.onclick = () => { $('#talk-text').value = c.dataset.ex; $('#talk-text').focus(); });
  $('#talk-mic').onclick = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return E.toast('Ton navigateur ne sait pas reconnaître la voix (essaie Chrome).');
    const rec = new SR();
    rec.lang = 'fr-FR';
    rec.interimResults = true;
    $('#talk-mic').textContent = '🔴';
    rec.onresult = (e) => { $('#talk-text').value = [...e.results].map((r) => r[0].transcript).join(' '); if (e.results[e.results.length - 1].isFinal) { $('#talk-mic').textContent = '🎙️'; go(); } };
    rec.onerror = rec.onend = () => { $('#talk-mic').textContent = '🎙️'; };
    rec.start();
  };
}

// ----------------------------------------------------------------- Ce que fait Nelly
function renderPipeline(body) {
  if (!rt.utterances.length) {
    body.innerHTML = '<h3>Ce que fait Nelly</h3><p class="muted">Fais parler quelqu\'un : chaque étape apparaîtra ici (son capté par chaque hub, mot d\'activation, arbitrage, identité, contexte, outils utilisés par Claude, réponse).</p>';
    return;
  }
  body.innerHTML = '<h3>Ce que fait Nelly</h3>' + rt.utterances.map((u) => `
    <div class="utter"><div class="q">${u.person ? `🧍 ${esc(u.person)} : ` : ''}« ${esc(u.text)} » <span class="muted">${fmtTime(u.at)}</span></div>
    ${u.steps.map((s) => `<div class="step ${s.kind}"><b>${esc(s.title)}</b><div class="detail">${String(s.detail).startsWith('data:image') ? `<img src="${s.detail}" style="max-width:100%;border-radius:8px">` : esc(s.detail)}</div></div>`).join('')}
    </div>`).join('');
}

// ----------------------------------------------------------------- Habitants
function renderUsers(body) {
  body.innerHTML = `<div class="row" style="align-items:center"><h3 style="flex:1">Habitants connus de Nelly</h3><button class="primary auto small" id="add-user">➕ Nouvel habitant</button></div>
    ${store.s.users.map((u) => {
      const p = store.person(u.personId);
      const pr = E.presence(u.id);
      const faces = (u.photos || []).slice(0, 4).map((src) => `<img src="${src}">`).join('') || (u.photosGenerated && p ? `<img src="${portrait(p, 0)}">` : '');
      return `<div class="user-card"><div class="row" style="align-items:center"><div><b>${esc(u.name)}</b> ${pill(u.role === 'admin' ? 'hôte' : u.role === 'guest' ? 'invité(e)' : u.role === 'child' ? 'enfant' : 'membre', u.role === 'guest' ? 'warn' : 'acc')}
        ${pr.state === 'home' ? pill('à la maison' + (pr.room ? ' · ' + pr.room : ''), 'ok') : pr.state === 'away' ? pill('absent(e)') : ''}</div>
        <button class="small auto" data-edit="${u.id}">✏️</button><button class="small danger auto" data-del="${u.id}">🗑️</button></div>
        <div class="muted">Mannequin : ${p ? esc(p.name) : 'aucun'} · ${u.voice ? 'voix ✓' : 'voix ✗'} · ${E.faceEnrolled(u) ? 'visage ✓' : 'visage ✗'} · ${u.phonePresence ? 'présence par téléphone' : 'sans téléphone'}${u.notes ? ' · ' + esc(u.notes) : ''}</div>
        <div class="faces" style="margin-top:4px">${faces}</div></div>`;
    }).join('')}
    <h3>Mémoire de Nelly</h3>${store.s.memories.length ? store.s.memories.map((m) => `<div class="event">${esc(m.scope === 'home' ? 'Maison' : (store.user(m.scope) || {}).name || m.scope)} : ${esc(m.text)} <button class="small ghost" data-mem="${m.id}">✕</button></div>`).join('') : '<p class="muted">Rien pour l\'instant (« Nelly, retiens que… »).</p>'}`;
  $('#add-user').onclick = () => openWizard(null);
  $$('[data-edit]', body).forEach((b) => b.onclick = () => openWizard(null, b.dataset.edit));
  $$('[data-del]', body).forEach((b) => b.onclick = () => { if (confirm('Supprimer cet habitant ?')) { store.s.users = store.s.users.filter((u) => u.id !== b.dataset.del); store.changed('users'); } });
  $$('[data-mem]', body).forEach((b) => b.onclick = () => { store.s.memories = store.s.memories.filter((m) => m.id !== b.dataset.mem); store.changed('memory'); renderTab(true); });
}

// ----------------------------------------------------------------- Téléphones
function renderPhones(body) {
  body.innerHTML = '<h3>Téléphones (notifications ntfy simulées)</h3>' + store.s.users.map((u) => {
    const list = rt.notifications[u.id] || [];
    return `<div class="user-card"><b>📱 ${esc(u.name)}</b> <span class="muted">${list.length} notification(s)</span>
      ${list.slice(0, 6).map((n) => `<div class="notif"><b>${esc(n.title)}</b> <span class="muted">${new Date(n.at).toTimeString().slice(0, 5)}</span><br>${esc(n.message)}${n.image ? `<img src="${n.image}">` : ''}</div>`).join('')}</div>`;
  }).join('');
}

// ----------------------------------------------------------------- Automatisations
const AUTO_TEMPLATES = {
  'Accueil à l\'arrivée': { name: 'Accueil de Matteo', trigger: { event: 'user.arrived', filter: { user: 'matteo' } }, actions: [{ action: 'talk.speak', args: { text: 'Bienvenue à la maison {event.user_name} !', target: 'all' } }] },
  'Alerte inconnu': { name: 'Alerte inconnu', trigger: { event: 'person.unknown' }, actions: [{ action: 'notify.send', args: { user: 'matteo', title: 'Personne inconnue', message: 'Quelqu\'un d\'inconnu est vu par {event.camera_name}', snapshot: '{event.snapshot}' } }], cooldown: 60 },
  'Lumière en entrant (nuit)': { name: 'Veilleuse', trigger: { event: 'person.detected' }, conditions: [{ type: 'night' }], actions: [{ action: 'homeassistant.call_service', args: { domain: 'light', service: 'turn_on', entity_id: 'light.entree', data: { brightness_pct: 20 } } }] },
};

function renderAutos(body) {
  body.innerHTML = `<h3>Automatisations</h3>
    <p class="muted">Demande-les à Nelly (« Nelly, préviens-moi si un inconnu entre ») ou ajoute un modèle :</p>
    <div class="chips">${Object.keys(AUTO_TEMPLATES).map((k) => `<span class="chip" data-tpl="${esc(k)}">➕ ${esc(k)}</span>`).join('')}</div>
    ${store.s.automations.map((a) => `<div class="user-card"><div class="row" style="align-items:center"><div><b>${esc(a.name)}</b> ${a.enabled ? pill('active', 'ok') : pill('désactivée')} <span class="muted">${a.runs || 0} exécution(s)</span></div>
      <button class="small auto" data-run="${a.id}">▶️</button><button class="small auto" data-tog="${a.id}">${a.enabled ? '⏸' : '✅'}</button><button class="small danger auto" data-del="${a.id}">🗑️</button></div>
      <pre>${esc(JSON.stringify(a.definition, null, 2))}</pre></div>`).join('') || '<p class="muted">Aucune automatisation.</p>'}`;
  $$('[data-tpl]', body).forEach((c) => c.onclick = () => { store.s.automations.push({ id: uid('auto'), name: AUTO_TEMPLATES[c.dataset.tpl].name, enabled: true, owner: 'matteo', definition: JSON.parse(JSON.stringify(AUTO_TEMPLATES[c.dataset.tpl])), runs: 0 }); store.changed('autos'); });
  $$('[data-run]', body).forEach((b) => b.onclick = () => E.runAutomation(store.s.automations.find((a) => a.id === b.dataset.run), null, true));
  $$('[data-tog]', body).forEach((b) => b.onclick = () => { const a = store.s.automations.find((x) => x.id === b.dataset.tog); a.enabled = !a.enabled; store.changed('autos'); });
  $$('[data-del]', body).forEach((b) => b.onclick = () => { store.s.automations = store.s.automations.filter((x) => x.id !== b.dataset.del); store.changed('autos'); });
}

// ----------------------------------------------------------------- Journal
function renderEvents(body) {
  body.innerHTML = '<h3>Journal des événements</h3>' + (rt.events.slice(0, 120).map((e) => {
    const d = { ...e.data }; if (d.snapshot) d.snapshot = '(image)';
    return `<div class="event"><span class="muted">${fmtTime(e.at)}</span> <b>${esc(e.type)}</b> ${esc(JSON.stringify(d))}</div>`;
  }).join('') || '<p class="muted">Rien pour l\'instant.</p>');
}

// ==================================================================== assistant « nouvel habitant »
const PHRASES = ['Bonjour Nelly, je m\'appelle {name} et j\'habite ici.', 'Le soleil se lève sur la mer, et les oiseaux chantent.', 'Pourrais-tu allumer la lumière du salon ?', 'Un, deux, trois, quatre, cinq, six, sept.'];

export function openWizard(personId, userId = null) {
  const existing = userId ? store.user(userId) : store.userOfPerson(personId);
  const w = {
    step: 0,
    personId: existing ? existing.personId : personId || (store.s.people.find((p) => !store.userOfPerson(p.id)) || {}).id || null,
    name: existing ? existing.name : (store.person(personId) || {}).name || '',
    role: existing ? existing.role : 'member',
    photos: existing ? [...(existing.photos || [])] : [],
    generated: existing ? existing.photosGenerated || 0 : 0,
    voiceDone: existing && existing.voice ? [true, true, true, true] : [false, false, false, false],
    phonePresence: existing ? existing.phonePresence : true,
    notes: existing ? existing.notes || '' : '',
  };
  const box = $('#modal-box');
  const close = () => $('#modal').classList.add('hidden');
  const draw = () => {
    const person = store.person(w.personId);
    const steps = ['Qui ?', 'Visage', 'Voix', 'Téléphone'];
    let html = `<h2>${existing ? 'Profil de ' + esc(existing.name) : 'Nouvel habitant'}</h2><div class="wizard-steps">${steps.map((s, i) => `<span class="${i <= w.step ? 'on' : ''}" title="${s}"></span>`).join('')}</div><h3>${w.step + 1}. ${steps[w.step]}</h3>`;
    if (w.step === 0) {
      html += `<label>Mannequin qui représente cette personne dans la maison</label>
        <select id="wz-person"><option value="">— créer un nouveau mannequin à l'entrée —</option>${store.s.people.map((p) => `<option value="${p.id}" ${p.id === w.personId ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>
        <label>Prénom</label><input id="wz-name" value="${esc(w.name)}">
        <label>Rôle</label><select id="wz-role">${[['admin', 'Hôte (administrateur)'], ['member', 'Membre'], ['child', 'Enfant'], ['guest', 'Invité(e)']].map(([v, l]) => `<option value="${v}" ${v === w.role ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <label>Notes pour Nelly</label><input id="wz-notes" value="${esc(w.notes)}" placeholder="Aime le jazz, se lève tôt…">`;
    } else if (w.step === 1) {
      const imgs = [...w.photos, ...Array.from({ length: w.generated }, (_, i) => person ? portrait(person, i) : '')].filter(Boolean);
      html += `<p class="muted">Comme dans le vrai panneau : 3 à 6 photos nettes du visage. Ici, la « caméra » photographie le mannequin, ou tu peux envoyer de vraies images.</p>
        <div class="photos">${imgs.map((s) => `<img src="${s}">`).join('') || '<span class="muted">Aucune photo</span>'}</div>
        <div class="row"><button id="wz-snap" ${person ? '' : 'disabled'}>📸 Prendre 3 photos avec la caméra</button><div><input type="file" id="wz-upload" accept="image/*" multiple></div></div>
        ${imgs.length ? pill(`${imgs.length} photo(s) : Nelly reconnaîtra ce visage sur les caméras`, 'ok') : pill('Sans photo, Nelly ne reconnaîtra pas ce visage', 'warn')}`;
    } else if (w.step === 2) {
      html += `<p class="muted">Lis chaque phrase à voix normale. Avec ton vrai micro, la barre montre le niveau ; sinon l'enregistrement est simulé.</p>
        ${PHRASES.map((p, i) => `<div class="phrase ${w.voiceDone[i] ? 'done' : ''}"><div class="text">« ${esc(p.replace('{name}', w.name || '…'))} »<div class="meter"><div id="wz-meter-${i}" style="width:${w.voiceDone[i] ? 100 : 0}%"></div></div></div>
          <button class="small" data-rec="${i}">${w.voiceDone[i] ? '✅' : '🎙️ Lire'}</button></div>`).join('')}
        ${w.voiceDone.every(Boolean) ? pill('Empreinte vocale prête', 'ok') : pill(`${w.voiceDone.filter(Boolean).length}/4 phrases`, 'warn')}`;
    } else {
      html += `<label class="inline"><input type="checkbox" id="wz-phone" ${w.phonePresence ? 'checked' : ''}> 📱 Présence par téléphone (Nelly sait quand la personne part ou rentre)</label>
        <p class="muted">Dans la vraie maison : <code>ping:IP-du-téléphone</code> ou Home Assistant, et l'application ntfy pour les notifications. Ici, les notifications arrivent dans l'onglet 📱 Téléphones.</p>`;
    }
    html += `<div class="row" style="margin-top:16px"><button class="auto" id="wz-cancel">Annuler</button><div></div>
      ${w.step > 0 ? '<button class="auto" id="wz-prev">← Retour</button>' : ''}
      <button class="primary auto" id="wz-next">${w.step < 3 ? 'Suivant →' : (existing ? 'Enregistrer' : 'Créer l\'habitant')}</button></div>`;
    box.innerHTML = html;
    $('#wz-cancel').onclick = close;
    const saveStep0 = () => {
      if (w.step !== 0) return true;
      w.personId = $('#wz-person').value || null;
      w.name = $('#wz-name').value.trim();
      w.role = $('#wz-role').value;
      w.notes = $('#wz-notes').value;
      if (!w.name) { E.toast('Prénom manquant'); return false; }
      if (!w.personId) {
        const p = { id: uid('p'), name: w.name, x: 100, y: 470, facing: 0, top: '#b06bff', bottom: '#333333', hair: '#5a3a22', accessory: 'aucun' };
        store.s.people.push(p);
        w.personId = p.id;
      }
      return true;
    };
    if ($('#wz-prev')) $('#wz-prev').onclick = () => { w.step--; draw(); };
    $('#wz-next').onclick = () => {
      if (!saveStep0()) return;
      if (w.step === 3) {
        w.phonePresence = $('#wz-phone').checked;
        let u = existing;
        if (!u) { u = { id: slug(w.name) }; while (store.user(u.id)) u.id += '_2'; store.s.users.push(u); }
        Object.assign(u, { name: w.name, role: w.role, personId: w.personId, photos: w.photos, photosGenerated: w.generated, voice: w.voiceDone.every(Boolean), phonePresence: w.phonePresence, notes: w.notes });
        // Le mannequin porte le même prénom que l'habitant.
        const p = store.person(w.personId); if (p) p.name = w.name;
        store.changed('users');
        renderMap();
        close();
        E.toast(`${w.name} est maintenant connu(e) de Nelly.`);
        return;
      }
      w.step++;
      draw();
    };
    if (w.step === 1) {
      const snapBtn = $('#wz-snap');
      if (snapBtn) snapBtn.onclick = async () => { for (let i = 0; i < 3; i++) { E.beep('success'); w.generated++; draw(); await new Promise((r) => setTimeout(r, 350)); } };
      $('#wz-upload').onchange = (e) => {
        for (const file of e.target.files) {
          const r = new FileReader();
          r.onload = () => { shrink(r.result, 160).then((small) => { w.photos.push(small); draw(); }); };
          r.readAsDataURL(file);
        }
      };
    }
    if (w.step === 2) $$('[data-rec]', box).forEach((b) => b.onclick = () => record(Number(b.dataset.rec), w, draw));
  };
  $('#modal').classList.remove('hidden');
  draw();
}

async function record(i, w, draw) {
  const meter = $(`#wz-meter-${i}`);
  let stream = null, analyser = null, ctx = null;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    analyser = ctx.createAnalyser();
    ctx.createMediaStreamSource(stream).connect(analyser);
  } catch (e) { /* pas de micro : simulation */ }
  const buf = new Uint8Array(256);
  const t0 = Date.now();
  await new Promise((resolve) => {
    const tick = () => {
      const k = (Date.now() - t0) / 2500;
      let level = 0.3 + 0.5 * Math.abs(Math.sin(k * 14));
      if (analyser) { analyser.getByteTimeDomainData(buf); level = Math.min(1, buf.reduce((m, v) => Math.max(m, Math.abs(v - 128)), 0) / 60); }
      if (meter) meter.style.width = Math.round(Math.max(k * 100 * 0.4, level * 100)) + '%';
      if (k < 1) requestAnimationFrame(tick); else resolve();
    };
    tick();
  });
  if (stream) stream.getTracks().forEach((t) => t.stop());
  if (ctx) ctx.close();
  w.voiceDone[i] = true;
  E.beep('success');
  draw();
}

function shrink(dataUrl, size) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      const k = size / Math.max(img.width, img.height);
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      resolve(c.toDataURL('image/jpeg', 0.8));
    };
    img.src = dataUrl;
  });
}

// ==================================================================== réglages et aide
export function openSettings() {
  const s = store.s.settings;
  const box = $('#modal-box');
  const now = store.now();
  box.innerHTML = `<h2>⚙️ Réglages de la simulation</h2>
    <h3>Cerveau (IA)</h3>
    <label>Fournisseur</label>
    <select id="st-provider"><option value="anthropic" ${s.provider !== 'openai' ? 'selected' : ''}>Claude (Anthropic) : le meilleur, payant</option><option value="openai" ${s.provider === 'openai' ? 'selected' : ''}>Gratuit : Gemini, Groq ou OpenRouter</option></select>
    <div data-p="anthropic">
      <label>Clé API Claude (gardée uniquement dans ton navigateur)</label>
      <input type="password" id="st-key" value="${esc(s.apiKey)}" placeholder="sk-ant-…" autocomplete="off">
      <label>Modèle</label><input id="st-model" value="${esc(s.model)}" list="st-model-list">
      <label class="inline"><input type="checkbox" id="st-web" ${s.webSearch ? 'checked' : ''}> Autoriser la recherche web (météo, actualités…)</label>
    </div>
    <div data-p="openai">
      <div class="row" style="flex-wrap:wrap">${Object.entries(AI_PRESETS).map(([id, p]) => `<button class="auto" type="button" data-ai-preset="${id}">${esc(p.name)}</button>`).join('')}</div>
      <p class="muted" id="st-ai-info">Choisis un fournisseur ci-dessus, crée ta clé gratuite sur son site et colle-la ici. Gemini est le plus complet (il voit aussi les images).</p>
      <label>Adresse de l'API</label><input id="st-base" value="${esc(s.llmBaseUrl)}">
      <label>Clé API (gardée uniquement dans ton navigateur)</label><input type="password" id="st-llmkey" value="${esc(s.llmKey)}" autocomplete="off">
      <label>Modèle</label><input id="st-llmmodel" value="${esc(s.llmModel)}" list="st-model-list">
      <p class="muted">Gratuit, mais limité (requêtes par minute et par jour), et le fournisseur peut utiliser ce qui lui est envoyé pour améliorer ses produits. Parfait pour tester.</p>
    </div>
    <datalist id="st-model-list"></datalist>
    <div class="row"><div class="muted">Sans clé : « mode démo » (quelques phrases reconnues).</div><button class="auto" id="st-models">Charger les modèles</button></div>
    <h3>Maison</h3>
    <div class="row"><div><label>Nom de l'assistante</label><input id="st-name" value="${esc(s.assistantName)}"></div><div><label>Nom de la maison</label><input id="st-home" value="${esc(s.homeName)}"></div></div>
    <h3>Heure</h3>
    <div class="row"><div><label>Heure de la simulation</label><input type="time" id="st-time" value="${now.toTimeString().slice(0, 5)}"></div><button class="auto" id="st-real">Heure réelle</button></div>
    <div class="row"><div><label>Début de la nuit</label><input type="time" id="st-ns" value="${s.nightStart}"></div><div><label>Fin de la nuit</label><input type="time" id="st-ne" value="${s.nightEnd}"></div></div>
    <h3>Comportement</h3>
    <label>Quel hub répond quand plusieurs entendent ?</label>
    <select id="st-sel"><option value="loudest" ${s.hubSelection === 'loudest' ? 'selected' : ''}>Celui qui a entendu le plus fort</option><option value="gaze" ${s.hubSelection === 'gaze' ? 'selected' : ''}>Celui que la personne regarde (sinon le plus fort)</option></select>
    <label class="inline"><input type="checkbox" id="st-greet" ${s.greetStrangers ? 'checked' : ''}> Saluer les personnes inconnues vues par une caméra</label>
    <label class="inline"><input type="checkbox" id="st-tts" ${s.tts ? 'checked' : ''}> Faire parler Nelly à voix haute</label>
    <h3>Voix</h3>
    <label>Moteur de voix</label>
    <select id="st-vengine"><option value="browser" ${s.voiceEngine !== 'elevenlabs' ? 'selected' : ''}>Voix du navigateur (gratuite, assez robotique)</option><option value="elevenlabs" ${s.voiceEngine === 'elevenlabs' ? 'selected' : ''}>ElevenLabs : voix studio créée par IA (10 min gratuites par mois)</option></select>
    <div data-v="elevenlabs">
      <label>Clé API ElevenLabs (elevenlabs.io → Developers → API Keys)</label><input type="password" id="st-elkey" value="${esc(s.elKey)}" autocomplete="off">
      <label>Ta voix</label>
      <div class="row"><div><select id="st-elvoice">${s.elVoice ? `<option value="${esc(s.elVoice)}" selected>Voix enregistrée (${esc(s.elVoice)})</option>` : '<option value="">Clique sur « Mes voix »</option>'}</select></div><button class="auto" type="button" id="st-elload">Mes voix</button></div>
      <p class="muted" id="st-elinfo">Crée ta voix sur elevenlabs.io → Voices → Voice Design (décris-la : « Native French. Female, early 30s. Calm onboard AI assistant… »), ajoute-la à tes voix, puis clique sur « Mes voix ».</p>
      <div class="row"><div><label>Modèle</label><select id="st-elmodel">${Object.entries(EL_MODELS).map(([id, n]) => `<option value="${id}" ${s.elModel === id ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div>
        <div><label>Effet</label><select id="st-effect">${Object.entries(EFFECTS).map(([id, n]) => `<option value="${id}" ${s.voiceEffect === id ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div></div>
      <label>Dosage de l'effet : <b id="st-amount-v"></b></label><input type="range" id="st-amount" min="0" max="1" step="0.05" value="${s.voiceEffectAmount ?? 0.45}">
    </div>
    <div data-v="browser">
      <label>Voix du navigateur</label>
      <select id="st-voice"></select>
      <label>Hauteur : <b id="st-pitch-v"></b></label><input type="range" id="st-pitch" min="0.7" max="1.4" step="0.02" value="${s.voicePitch || 1}">
      <p class="muted">Les voix « Natural » de Microsoft Edge (Denise, Vivienne, Charline) sont les meilleures voix de navigateur. Pour une vraie voix d'IA, choisis ElevenLabs.</p>
    </div>
    <div class="row"><div><label>Vitesse : <b id="st-rate-v"></b></label><input type="range" id="st-rate" min="0.7" max="1.3" step="0.02" value="${s.voiceRate || 1}"></div>
      <button class="auto" id="st-listen">▶ Écouter</button></div>
    <h3>Données</h3>
    <div class="row"><button class="auto" id="st-export">💾 Exporter la maison</button><div><input type="file" id="st-import" accept="application/json"></div><button class="danger auto" id="st-reset">↺ Maison de démonstration</button></div>
    <div class="row" style="margin-top:16px"><div></div><button class="auto" id="st-cancel">Fermer</button><button class="primary auto" id="st-save">Enregistrer</button></div>`;
  $('#modal').classList.remove('hidden');
  const close = () => $('#modal').classList.add('hidden');
  $('#st-cancel').onclick = close;
  const fillVoices = () => {
    const voices = E.frenchVoices();
    const best = E.pickVoice();
    $('#st-voice').innerHTML = `<option value="">Automatique : la plus naturelle${best && !s.voiceName ? ` (${esc(best.name)})` : ''}</option>`
      + voices.map((v) => `<option value="${esc(v.name)}" ${v.name === s.voiceName ? 'selected' : ''}>${esc(v.name)} · ${esc(v.lang)}</option>`).join('')
      + (voices.length ? '' : '<option disabled>Aucune voix française trouvée dans ce navigateur</option>');
  };
  fillVoices();
  if (window.speechSynthesis) speechSynthesis.onvoiceschanged = fillVoices;
  const showSliders = () => {
    $('#st-rate-v').textContent = '×' + Number($('#st-rate').value).toFixed(2);
    $('#st-pitch-v').textContent = '×' + Number($('#st-pitch').value).toFixed(2);
    $('#st-amount-v').textContent = Math.round(Number($('#st-amount').value) * 100) + ' %';
  };
  showSliders();
  ['#st-rate', '#st-pitch', '#st-amount'].forEach((id) => { $(id).oninput = showSliders; });
  const showRules = () => {
    box.querySelectorAll('[data-p]').forEach((el) => { el.style.display = el.dataset.p === $('#st-provider').value ? '' : 'none'; });
    box.querySelectorAll('[data-v]').forEach((el) => { el.style.display = el.dataset.v === $('#st-vengine').value ? '' : 'none'; });
  };
  showRules();
  $('#st-provider').onchange = showRules;
  $('#st-vengine').onchange = showRules;
  box.querySelectorAll('[data-ai-preset]').forEach((b) => {
    b.onclick = () => {
      const p = AI_PRESETS[b.dataset.aiPreset];
      $('#st-base').value = p.baseUrl;
      $('#st-llmmodel').value = p.model;
      $('#st-ai-info').innerHTML = `Crée ta clé gratuite ici : <a href="${esc(p.keyUrl)}" target="_blank" rel="noopener">${esc(p.keyUrl)}</a>, puis colle-la ci-dessous.`;
    };
  });
  // Valeurs du formulaire (sans enregistrer), pour « Écouter » et « Charger ».
  const formVoice = () => ({
    voiceEngine: $('#st-vengine').value, elKey: $('#st-elkey').value.trim(), elVoice: $('#st-elvoice').value,
    elModel: $('#st-elmodel').value, voiceEffect: $('#st-effect').value, voiceEffectAmount: Number($('#st-amount').value),
    voiceName: $('#st-voice').value, voiceRate: Number($('#st-rate').value), voicePitch: Number($('#st-pitch').value),
  });
  const withForm = async (values, fn) => {
    const keep = Object.fromEntries(Object.keys(values).map((k) => [k, s[k]]));
    Object.assign(s, values);
    try { return await fn(); } finally { Object.assign(s, keep); }
  };
  $('#st-elload').onclick = async () => {
    const v = formVoice();
    if (!v.elKey) { E.toast("Colle d'abord ta clé API ElevenLabs"); return; }
    try {
      const [voices, cr] = await withForm(v, () => Promise.all([elVoices(), elCredits()]));
      $('#st-elvoice').innerHTML = voices.map((x) => `<option value="${esc(x.id)}" ${x.id === v.elVoice ? 'selected' : ''}>${esc(x.name)}${x.category ? ' · ' + esc(x.category) : ''}</option>`).join('') || '<option value="">Aucune voix : crée-en une avec Voice Design</option>';
      $('#st-elinfo').textContent = `${voices.length} voix trouvées.` + (cr && cr.limit ? ` Crédits utilisés ce mois-ci : ${cr.used.toLocaleString('fr-BE')} / ${cr.limit.toLocaleString('fr-BE')}.` : '');
    } catch (e) { E.toast(e.message); }
  };
  $('#st-listen').onclick = async () => {
    const v = formVoice();
    const phrase = `Bonsoir. Il est dix-neuf heures trente et la maison est calme. Je m'appelle ${$('#st-name').value || 'Nelly'}, et je suis là si tu as besoin de moi.`;
    if (v.voiceEngine === 'elevenlabs') {
      if (!v.elKey || !v.elVoice) { E.toast('Il faut ta clé ElevenLabs et une voix (bouton « Mes voix »)'); return; }
      $('#st-listen').textContent = '… prépare';
      try { await withForm(v, () => { stopCloud(); const p = speakCloud(phrase, 1); $('#st-listen').textContent = '▶ Écouter'; return p; }); } catch (e) { E.toast(e.message); }
      $('#st-listen').textContent = '▶ Écouter';
      return;
    }
    if (!window.speechSynthesis) { E.toast('Ce navigateur ne sait pas parler'); return; }
    await withForm(v, () => { speechSynthesis.cancel(); speechSynthesis.speak(E.utterance(phrase, 1)); });
  };
  $('#st-real').onclick = () => { s.timeOffsetMs = 0; $('#st-time').value = new Date().toTimeString().slice(0, 5); };
  $('#st-models').onclick = async () => {
    try {
      const ids = await withForm({
        provider: $('#st-provider').value, apiKey: $('#st-key').value.trim(),
        llmBaseUrl: $('#st-base').value.trim(), llmKey: $('#st-llmkey').value.trim(),
      }, () => listModels());
      $('#st-model-list').innerHTML = ids.map((id) => `<option value="${esc(id)}">`).join('');
      E.toast(`${ids.length} modèles disponibles : clique dans le champ « Modèle ».`);
    } catch (e) { E.toast('Erreur : ' + e.message); }
  };
  $('#st-export').onclick = () => {
    const blob = new Blob([JSON.stringify({ ...store.s, settings: { ...store.s.settings, apiKey: '', llmKey: '', elKey: '' } }, null, 2)], { type: 'application/json' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'nelly-maison.json'; a.click();
  };
  $('#st-import').onchange = (e) => {
    const f = e.target.files[0]; if (!f) return;
    const r = new FileReader();
    r.onload = () => { try { const data = JSON.parse(r.result); Object.assign(store.s, data, { settings: { ...store.s.settings, ...data.settings, apiKey: store.s.settings.apiKey, llmKey: store.s.settings.llmKey, elKey: store.s.settings.elKey } }); store.changed('all'); close(); E.toast('Maison importée'); } catch (err) { E.toast('Fichier invalide'); } };
    r.readAsText(f);
  };
  $('#st-reset').onclick = () => { if (confirm('Remettre la maison de démonstration ? (ta maison actuelle sera effacée)')) { const keys = { apiKey: s.apiKey, llmKey: s.llmKey, elKey: s.elKey, elVoice: s.elVoice, provider: s.provider, voiceEngine: s.voiceEngine }; store.reset(); Object.assign(store.s.settings, keys); store.changed('all'); close(); } };
  $('#st-save').onclick = () => {
    s.provider = $('#st-provider').value;
    s.apiKey = $('#st-key').value.trim();
    s.model = $('#st-model').value.trim() || s.model;
    s.llmBaseUrl = $('#st-base').value.trim() || s.llmBaseUrl;
    s.llmKey = $('#st-llmkey').value.trim();
    s.llmModel = $('#st-llmmodel').value.trim() || s.llmModel;
    Object.assign(s, formVoice());
    s.webSearch = $('#st-web').checked;
    s.assistantName = $('#st-name').value.trim() || 'Nelly';
    s.homeName = $('#st-home').value.trim() || 'la maison';
    const [h, m] = $('#st-time').value.split(':').map(Number);
    const target = new Date(); target.setHours(h, m, 0, 0);
    if ($('#st-time').value !== new Date(Date.now() + s.timeOffsetMs).toTimeString().slice(0, 5)) s.timeOffsetMs = target - new Date();
    s.nightStart = $('#st-ns').value; s.nightEnd = $('#st-ne').value;
    s.hubSelection = $('#st-sel').value;
    s.greetStrangers = $('#st-greet').checked;
    s.tts = $('#st-tts').checked;
    store.changed('all');
    close();
  };
}

export function openHelp() {
  $('#modal-box').innerHTML = `<h2>❓ Comment utiliser le simulateur</h2>
    <p>C'est une copie de Nelly qui tourne dans ton navigateur : la maison, les hubs, les caméras et les personnes sont simulés, mais la logique est la même que celle du vrai serveur.</p>
    <h3>Construire la maison</h3>
    <p>⬛ <b>Pièce</b> : fais glisser pour dessiner un rectangle, puis donne-lui un nom. 📟 <b>Hub</b>, 📷 <b>Caméra</b>, 🧍 <b>Personne</b> : clique sur la carte pour en placer. 🖐️ <b>Déplacer</b> : fais glisser les éléments ; la poignée bleue tourne une caméra ou une personne, ou redimensionne une pièce. Clique sur un élément pour voir ses réglages (angle de vision, portée, lumière, tenue…).</p>
    <h3>Les personnes</h3>
    <p>Chaque mannequin est une personne. 🏠 = habitant connu de Nelly, 🧳 = invité(e), ❔ = inconnu(e). Pour qu'il devienne un habitant : sélectionne-le → « Enregistrer comme habitant » (prénom, photos du visage, lecture de 4 phrases pour la voix, téléphone). Le petit nez indique où la personne regarde : une caméra ne voit le visage que si la personne est tournée vers elle.</p>
    <h3>Parler</h3>
    <p>Choisis qui parle (ou clique sur un mannequin) et écris une phrase qui commence par « Nelly ». Tu peux aussi utiliser ton vrai micro 🎙️. L'onglet 🧠 <b>Nelly</b> montre chaque étape : le niveau sonore reçu par chaque hub (distance et murs), le mot d'activation, quel hub répond, qui parle et comment Nelly l'a reconnu, les outils utilisés par Claude, et la réponse.</p>
    <h3>Scénarios à essayer</h3>
    <p>• Fais entrer Lisa (inconnue) du jardin dans l'entrée : la caméra voit un visage inconnu, Nelly la salue et fait connaissance (réponds-lui sans dire « Nelly »).<br>
    • Fais sortir Matteo de la maison puis rentrer (avec l'automatisation « Accueil à l'arrivée »).<br>
    • Mets l'heure à 23 h et chuchote : Nelly répond tout bas.<br>
    • Deux personnes dans deux pièces parlent en même temps (case 👥).<br>
    • « Nelly, envoie un lien à Sophie » → un formulaire s'ouvre sur l'écran du hub.<br>
    • « Nelly, tu penses quoi de mon outfit ? » → la tablette prend une photo (avec la clé API, Claude la regarde vraiment).</p>
    <div class="row"><div></div><button class="primary auto" id="help-close">C'est parti</button></div>`;
  $('#modal').classList.remove('hidden');
  $('#help-close').onclick = () => $('#modal').classList.add('hidden');
}
