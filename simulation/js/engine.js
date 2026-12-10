// Moteur de la simulation : reproduit la logique du vrai serveur Nelly
// (son → hubs, mot d'activation, arbitrage, identité, présence, caméras, visiteurs,
// minuteurs, automatisations) en JavaScript dans le navigateur.
import { store, uid, slug } from './state.js';
import { cloudVoiceReady, speakCloud, stopCloud } from './voice.js';
import * as geo from './geometry.js';
import { cameraView, portrait } from './images.js';
import { think } from './brain.js';
import { runTool } from './tools.js';

const rt = store.rt;
const LISTEN_MS = 25000; // plus long que sur la vraie tablette : le temps de taper la réponse
const VISITOR_TTL = 10 * 60 * 1000;
const STRANGER_COOLDOWN = 5 * 60 * 1000;
const STOP_WORDS = new Set(['stop', 'arrete', 'arrete toi', 'tais toi', 'silence', 'chut', 'annule', 'laisse tomber', 'c est bon']);

export const GUEST = { id: 'guest', name: 'Invité', role: 'guest' };

// ------------------------------------------------------------------ outils
export function norm(text) {
  return String(text || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
}

function similarity(a, b) {
  // Ratio simple sur les bigrammes (suffisant pour comparer deux phrases).
  const grams = (s) => { const out = []; for (let i = 0; i < s.length - 1; i++) out.push(s.slice(i, i + 2)); return out; };
  const ga = grams(a), gb = grams(b);
  if (!ga.length || !gb.length) return a === b ? 1 : 0;
  const pool = [...gb];
  let hit = 0;
  for (const g of ga) { const i = pool.indexOf(g); if (i >= 0) { hit++; pool.splice(i, 1); } }
  return (2 * hit) / (ga.length + gb.length);
}

const FILLERS = new Set(['hey', 'he', 'eh', 'ok', 'okay', 'dis', 'salut', 'bonjour', 'coucou', 'allo', 'hello', 'oh', 'euh', 'et', 'ah']);
const phon = (w) => w.replace(/(ie|y|ee|ey)$/, 'i').replace(/y/g, 'i').replace(/h/g, '').replace(/(.)\1+/g, '$1');

/** Cherche « Nelly » parmi les premiers mots (même logique que le serveur). */
export function matchWake(text) {
  const name = norm(store.s.settings.assistantName || 'Nelly').split(' ')[0] || 'nelly';
  const words = [...String(text).matchAll(/[\p{L}\p{N}'’-]+/gu)];
  let pos = 0;
  for (const m of words) {
    const w = norm(m[0]).replace(/ /g, '');
    if (!w || FILLERS.has(w)) continue;
    if (w.length >= 3 && Math.max(similarity(w, name), similarity(phon(w), phon(name))) >= 0.75) {
      return { ok: true, rest: text.slice(m.index + m[0].length).replace(/^[\s,.;:!?—–-]+/, '').trim() };
    }
    if (++pos >= 3) break;
  }
  return { ok: false, rest: '' };
}

export function isNight(date = store.now()) {
  const t = date.getHours() * 60 + date.getMinutes();
  const p = (s) => { const [h, m] = s.split(':').map(Number); return h * 60 + m; };
  const a = p(store.s.settings.nightStart), b = p(store.s.settings.nightEnd);
  return a <= b ? t >= a && t < b : t >= a || t < b;
}

export function hubRoom(hub) { const r = geo.roomAt(hub); return r ? r.name : null; }
export function personRoom(p) { const r = geo.roomAt(p); return r ? r.name : null; }

// ------------------------------------------------------------------ journal et événements
export function emit(type, data = {}) {
  const ev = { type, data, at: Date.now() };
  rt.events.unshift(ev);
  rt.events.length = Math.min(rt.events.length, 300);
  store.changed('events');
  runAutomations(ev);
  return ev;
}

export function toast(text) {
  const el = document.getElementById('toast');
  el.textContent = text;
  el.classList.remove('hidden');
  clearTimeout(toast.t);
  toast.t = setTimeout(() => el.classList.add('hidden'), 3200);
}

// ------------------------------------------------------------------ écrans des hubs
export function screen(hubId) {
  if (!rt.hubScreen[hubId]) rt.hubScreen[hubId] = { heard: '', sub: '', display: null, form: null, capture: null };
  return rt.hubScreen[hubId];
}

export function setHubState(hubId, state) {
  rt.hubState[hubId] = state;
  store.changed('hubs');
}

export function pickVolume(hubId, env = {}) {
  const hub = store.hub(hubId) || { volume: 0.8 };
  if (env.whisper) return Math.min(hub.volume, 0.2);
  if (isNight()) return Math.min(hub.volume, 0.35);
  return hub.volume;
}

let speechChain = Promise.resolve();

// ------------------------------------------------------------ voix du navigateur
// La vraie Nelly parle avec Pocket TTS + l'effet « IA de vaisseau ». Ici, on prend la plus belle
// voix féminine française que le navigateur propose (sur Edge : Denise, Vivienne ou Charline « Natural »).
const FEMALE = /denise|vivienne|eloise|éloise|hortense|julie|am[ée]lie|audrey|aur[ée]lie|marie|c[ée]line|l[ée]a|charline|sylvie|brigitte|ariane|josephine|joséphine|coralie|yvette|virginie|chantal|sabine|clara|female|femme/i;
const MALE = /henri|paul|thomas|r[ée]my|antoine|j[ée]r[ôo]me|claude|guillaume|daniel|nicolas|fabrice|g[ée]rard|alain|jean|yves|louis|mathieu|maxime|gerard|male\b|homme/i;

export function frenchVoices() {
  if (!window.speechSynthesis) return [];
  return speechSynthesis.getVoices().filter((v) => /^fr/i.test(v.lang));
}

function voiceScore(v) {
  let score = 0;
  if (/natural|neural|online|premium|enhanced|wavenet|studio/i.test(v.name)) score += 50;
  if (/google/i.test(v.name)) score += 15;
  if (FEMALE.test(v.name)) score += 25;
  if (MALE.test(v.name) && !FEMALE.test(v.name)) score -= 40;
  if (/fr[-_]FR/i.test(v.lang)) score += 6;
  if (/fr[-_]BE/i.test(v.lang)) score += 5;
  if (!v.localService) score += 4;
  return score;
}

export function pickVoice() {
  const voices = frenchVoices();
  const wanted = store.s.settings.voiceName;
  if (wanted) {
    const v = voices.find((x) => x.name === wanted);
    if (v) return v;
  }
  return voices.slice().sort((a, b) => voiceScore(b) - voiceScore(a))[0] || null;
}

export function utterance(text, vol = 1) {
  const s = store.s.settings;
  const u = new SpeechSynthesisUtterance(text);
  const v = pickVoice();
  if (v) { u.voice = v; u.lang = v.lang; } else u.lang = 'fr-FR';
  u.volume = vol;
  u.rate = s.voiceRate || 1;
  u.pitch = s.voicePitch || 1;
  return u;
}
if (window.speechSynthesis) speechSynthesis.getVoices();

/** Faire parler un ou plusieurs hubs. La voix du navigateur lit la phrase (une seule fois). */
export function say(text, hubIds, { env = {}, followUp = false, volume = null } = {}) {
  text = String(text || '').trim();
  if (!text) return Promise.resolve();
  hubIds = hubIds.filter((h) => store.hub(h));
  if (!hubIds.length) return Promise.resolve();
  const vol = volume != null ? volume : pickVolume(hubIds[0], env);
  speechChain = speechChain.then(() => new Promise((resolve) => {
    for (const h of hubIds) {
      screen(h).sub = text;
      screen(h).volume = vol;
      rt.hubState[h] = 'speaking';
    }
    if (hubIds.length) rt.tabletHub = hubIds.includes(rt.tabletHub) ? rt.tabletHub : hubIds[0];
    store.changed('hubs');
    const finish = () => {
      for (const h of hubIds) {
        if (followUp) { rt.awaiting[h] = Date.now() + LISTEN_MS; rt.hubState[h] = 'listening'; } else rt.hubState[h] = 'idle';
      }
      store.changed('hubs');
      resolve();
    };
    const estimate = Math.max(1500, text.length * 65);
    const browser = () => {
      if (store.s.settings.tts && window.speechSynthesis) {
        const u = utterance(text, vol);
        let done = false;
        const end = () => { if (!done) { done = true; finish(); } };
        u.onend = end;
        u.onerror = end;
        speechSynthesis.speak(u);
        setTimeout(end, estimate + 4000);
      } else {
        setTimeout(finish, estimate);
      }
    };
    if (store.s.settings.tts && cloudVoiceReady()) {
      speakCloud(text, vol).then(finish).catch((e) => {
        if (!say.warned) { toast(`${e.message} : voix du navigateur utilisée.`); say.warned = true; setTimeout(() => { say.warned = false; }, 60000); }
        browser();
      });
    } else {
      browser();
    }
  }));
  return speechChain;
}

export function stopSpeech() {
  stopCloud();
  if (window.speechSynthesis) speechSynthesis.cancel();
}

export function display(hubIds, view, data = {}, duration = 60) {
  for (const h of hubIds) {
    const sc = screen(h);
    sc.display = view === 'clear' ? null : { view, data, until: duration ? Date.now() + duration * 1000 : null };
  }
  if (hubIds.length && view !== 'clear') rt.tabletHub = hubIds[0];
  store.changed('hubs');
}

let audioCtx = null;
export function beep(name = 'chime') {
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const notes = { listen: [[880, 0, 0.08], [1320, 0.08, 0.1]], chime: [[784, 0, 0.15], [1047, 0.14, 0.3]], success: [[660, 0, 0.08], [990, 0.08, 0.15]],
      alarm: Array.from({ length: 8 }, (_, i) => [i % 2 ? 988 : 1319, i * 0.22, 0.18]), error: [[330, 0, 0.15], [247, 0.15, 0.25]] }[name] || [[784, 0, 0.15]];
    const t0 = audioCtx.currentTime + 0.02;
    for (const [f, s, d] of notes) {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.frequency.value = f;
      g.gain.setValueAtTime(0.12, t0 + s);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + s + d);
      o.connect(g); g.connect(audioCtx.destination);
      o.start(t0 + s); o.stop(t0 + s + d + 0.05);
    }
  } catch (e) { /* pas de son */ }
}

/** Cibles : current, all, nom de pièce, user:<prénom>, nom de hub. */
export function resolveHubs(target, ctx = {}) {
  const hubs = store.s.hubs.filter((h) => h.online);
  const t = target == null || target === '' ? 'current' : String(target);
  const low = norm(t);
  if (Array.isArray(target)) return [...new Set(target.flatMap((x) => resolveHubs(x, ctx)))];
  if (['all', 'tous', 'partout', 'toute la maison'].includes(low)) return hubs.map((h) => h.id);
  const inRoom = (room) => hubs.filter((h) => norm(hubRoom(h)) === norm(room)).map((h) => h.id);
  if (['current', 'ici', 'here'].includes(low)) {
    if (ctx.hubId && store.hub(ctx.hubId)) return [ctx.hubId];
    if (ctx.event && ctx.event.hub) return [ctx.event.hub];
    if (ctx.room && inRoom(ctx.room).length) return inRoom(ctx.room);
    return hubs.map((h) => h.id);
  }
  if (low.startsWith('room ')) return inRoom(t.slice(5));
  if (low.startsWith('user ')) {
    const u = store.findUser(t.slice(5));
    const p = u && store.person(u.personId);
    const room = p ? personRoom(p) : null;
    return (room && inRoom(room).length) ? inRoom(room) : hubs.map((h) => h.id);
  }
  const byId = hubs.find((h) => h.id === t || norm(h.name) === low);
  if (byId) return [byId.id];
  const room = store.findRoomByName(t);
  return room ? inRoom(room.name) : [];
}

// ------------------------------------------------------------------ notifications (téléphones)
export function notify(user, title, message, image = null) {
  if (!user) return false;
  (rt.notifications[user.id] = rt.notifications[user.id] || []).unshift({ title, message, image, at: store.now() });
  toast(`📱 ${user.name} : ${title}`);
  emit('notify.sent', { user: user.id, title });
  store.changed('phones');
  return true;
}

// ------------------------------------------------------------------ présence
export function presence(userId) {
  return rt.presence[userId] || { state: 'unknown' };
}

export function seen(userId, room, via) {
  const user = store.user(userId);
  if (!user) return;
  const prev = rt.presence[userId] || { state: 'unknown' };
  rt.presence[userId] = { ...prev, room, lastSeen: Date.now(), via, state: 'home', since: prev.state === 'home' ? prev.since : Date.now() };
  if (prev.state === 'away') {
    emit('user.arrived', { user: userId, user_name: user.name, away_seconds: Math.round((Date.now() - (prev.since || Date.now())) / 1000), via, room });
  }
}

function tickPresence() {
  for (const user of store.s.users) {
    const p = store.person(user.personId);
    if (!p || !user.phonePresence) continue;
    const home = geo.insideHouse(p);
    const prev = rt.presence[user.id] || { state: 'unknown' };
    if (home && prev.state !== 'home') {
      rt.presence[user.id] = { ...prev, state: 'home', since: Date.now(), lastSeen: Date.now(), via: 'téléphone', room: personRoom(p) };
      if (prev.state === 'away') emit('user.arrived', { user: user.id, user_name: user.name, away_seconds: Math.round((Date.now() - prev.since) / 1000), via: 'téléphone', room: personRoom(p) });
      store.changed('presence');
    } else if (!home && prev.state !== 'away') {
      rt.presence[user.id] = { ...prev, state: 'away', since: Date.now(), room: null };
      if (prev.state === 'home') emit('user.left', { user: user.id, user_name: user.name });
      store.changed('presence');
    } else if (home && prev.room !== personRoom(p) && prev.via === 'téléphone') {
      rt.presence[user.id] = { ...prev, room: personRoom(p) };
    }
  }
}

export function whoIsHome() {
  return store.s.users.map((u) => {
    const pr = presence(u.id);
    return { name: u.name, state: pr.state, room: pr.room || null, via: pr.via || null };
  });
}

// ------------------------------------------------------------------ caméras et vision
function cooldown(key, ms) {
  const now = Date.now();
  if (now - (rt.cooldowns[key] || 0) < ms) return false;
  rt.cooldowns[key] = now;
  return true;
}

export function faceEnrolled(user) {
  return !!(user && ((user.photos && user.photos.length) || user.photosGenerated));
}

function tickCameras() {
  for (const cam of store.s.cameras) {
    const status = {};
    for (const p of store.s.people) {
      const s = geo.cameraSees(cam, p);
      if (!s.visible) continue;
      const user = store.userOfPerson(p.id);
      let kind = 'silhouette';
      if (s.faceVisible) kind = user && faceEnrolled(user) ? 'known' : 'unknown';
      status[p.id] = { kind, user: user ? user.id : null };
      const room = geo.roomAt(cam) ? geo.roomAt(cam).name : 'extérieur';
      if (kind === 'known' && cooldown(`seen:${cam.id}:${p.id}`, 20000)) {
        seen(user.id, geo.roomAt(p) ? geo.roomAt(p).name : room, 'caméra');
        emit('person.detected', { camera: cam.id, camera_name: cam.name, room, user: user.id, user_name: user.name, known: true });
      } else if (kind === 'unknown' && cooldown(`unknown:${cam.id}:${p.id}`, 180000)) {
        const snapshot = cameraView(cam);
        rt.unknownSnapshots[norm(room)] = { image: snapshot, at: Date.now(), personId: p.id };
        emit('person.unknown', { camera: cam.id, camera_name: cam.name, room, snapshot, person_hint: p.id });
        maybeGreetStranger(room);
      } else if (kind === 'silhouette' && cooldown(`person:${cam.id}:${p.id}`, 60000)) {
        emit('person.detected', { camera: cam.id, camera_name: cam.name, room, user: null, known: false, face_visible: false });
      }
    }
    const before = JSON.stringify(rt.cameraSeen[cam.id] || {});
    rt.cameraSeen[cam.id] = status;
    if (before !== JSON.stringify(status)) store.changed('map');
  }
}

/** Utilisateurs reconnus par une caméra dans cette pièce récemment (visage connu). */
function usersSeenInRoom(room) {
  if (!room) return [];
  const out = new Set();
  for (const cam of store.s.cameras) {
    for (const [pid, st] of Object.entries(rt.cameraSeen[cam.id] || {})) {
      const p = store.person(pid);
      if (st.kind === 'known' && p && norm(personRoom(p)) === norm(room)) out.add(st.user);
    }
  }
  return [...out].map((id) => store.user(id)).filter(Boolean);
}

// ------------------------------------------------------------------ visiteurs
export function visitorSession(hubId) {
  const s = rt.visitors[hubId];
  if (s && Date.now() - s.last > VISITOR_TTL) { delete rt.visitors[hubId]; return null; }
  return s || null;
}

export function startVisitor(hubId, personId = null) {
  rt.visitors[hubId] = { id: uid('visiteur'), userId: null, claimed: false, personId, room: hubRoom(store.hub(hubId)), last: Date.now() };
  return rt.visitors[hubId];
}

export function visitorUser(hubId) {
  const s = visitorSession(hubId);
  if (!s) return null;
  if (s.userId) {
    const u = store.user(s.userId);
    if (u) return s.claimed ? { ...u, claimed: true } : u;
  }
  return { id: s.id, name: 'Visiteur', role: 'guest', visitor: true };
}

export function bindVisitor(hubId, userId, claimed) {
  const s = visitorSession(hubId) || startVisitor(hubId);
  s.userId = userId;
  s.claimed = claimed;
  s.last = Date.now();
}

function maybeGreetStranger(room) {
  if (!store.s.settings.greetStrangers || isNight()) return;
  const hubs = store.s.hubs.filter((h) => h.online && norm(hubRoom(h)) === norm(room));
  if (!hubs.length) return;
  if (!cooldown(`greet:${norm(room)}`, STRANGER_COOLDOWN) || visitorSession(hubs[0].id)) return;
  greetStranger(hubs[0].id);
}

export async function greetStranger(hubId) {
  const hub = store.hub(hubId);
  const snap = rt.unknownSnapshots[norm(hubRoom(hub))];
  startVisitor(hubId, snap ? snap.personId : null);
  const user = visitorUser(hubId);
  const env = buildEnv(hub, null);
  env.identity = { method: 'caméra (visage inconnu)', confidence: 'aucune' };
  const u = newUtterance(null, '(événement) visage inconnu vu par la caméra', hubId);
  step(u, 'acc', '👀 Initiative de Nelly', `Un visage inconnu est vu dans « ${hubRoom(hub)} » : Nelly va faire connaissance.`);
  const reply = await think({
    text: "[Événement de la maison, ce n'est pas une phrase de la personne : la caméra de cette pièce vient de voir quelqu'un que tu ne connais pas. Cette personne ne t'a encore rien dit. Salue-la chaleureusement, dis que tu ne crois pas la connaître, et demande-lui gentiment qui elle est. Une ou deux phrases.]",
    user, hubId, room: hubRoom(hub), env, source: 'event',
  }, u);
  step(u, 'ok', '🔊 Réponse', reply);
  await say(reply, [hubId], { env, followUp: true });
  emit('visitor.greeted', { hub: hubId, room: hubRoom(hub) });
}

// ------------------------------------------------------------------ identité
export function identify(hubId, person) {
  const hub = store.hub(hubId);
  const room = hubRoom(hub);
  const seenUsers = usersSeenInRoom(room);
  const voiceUsers = store.s.users.filter((u) => u.voice);
  const linked = person ? store.userOfPerson(person.id) : null;
  if (voiceUsers.length && person) {
    if (linked && linked.voice) {
      const withFace = seenUsers.some((u) => u.id === linked.id);
      return [linked, { method: withFace ? 'voix+visage' : 'voix', confidence: withFace ? 'haute' : 'moyenne', score: 0.62 }];
    }
  }
  // Comme le vrai serveur : une conversation visiteur en cours sur ce hub prend la suite.
  const visitor = visitorUser(hubId);
  if (visitor) return [visitor, { method: 'conversation en cours', confidence: visitor.visitor ? 'moyenne' : 'basse' }];
  if (seenUsers.length === 1) return [seenUsers[0], { method: 'visage', confidence: 'moyenne' }];
  if (voiceUsers.length && person) return [{ ...GUEST }, { method: 'voix inconnue', confidence: 'aucune', stranger: true, score: 0.08 }];
  const residents = store.s.users.filter((u) => u.role !== 'guest');
  if (residents.length === 1) return [residents[0], { method: 'seul habitant', confidence: 'basse' }];
  return [{ ...GUEST }, { method: 'inconnu', confidence: 'aucune' }];
}

export function buildEnv(hub, level, whisper = false) {
  return {
    time: store.now().toTimeString().slice(0, 5),
    night: isNight(),
    voice_level_db: level == null ? null : Math.round(level * 10) / 10,
    whisper: !!whisper,
    hub_name: hub ? hub.name : null,
  };
}

// ------------------------------------------------------------------ pipeline (affichage)
export function newUtterance(person, text, hubId = null) {
  const u = { id: uid('u'), at: store.now(), person: person ? person.name : null, text, hubId, steps: [] };
  rt.utterances.unshift(u);
  rt.utterances.length = Math.min(rt.utterances.length, 40);
  store.changed('pipeline');
  return u;
}

export function step(u, kind, title, detail = '') {
  if (!u) return;
  u.steps.push({ kind, title, detail });
  store.changed('pipeline');
}

// ------------------------------------------------------------------ parole
/** Une ou plusieurs personnes parlent en même temps. */
export async function speakMany(items) {
  await Promise.all(items.map((it) => speak(it.personId, it.text, { whisper: it.whisper })));
}

export async function speak(personId, text, { whisper = false } = {}) {
  const person = store.person(personId);
  text = String(text || '').trim();
  if (!person || !text) return;
  const u = newUtterance(person, text);
  rt.fx = (rt.fx || []).concat([{ type: 'wave', x: person.x, y: person.y, at: Date.now() }]);
  rt.bubbles = { ...(rt.bubbles || {}), [person.id]: { text, until: Date.now() + 4000 } };

  // 1) Qui entend ?
  const heard = [];
  const links = [];
  for (const hub of store.s.hubs.filter((h) => h.online)) {
    const s = geo.soundLevel(person, hub, whisper);
    const ok = s.level > geo.HEARING_THRESHOLD;
    links.push({ hubId: hub.id, level: s.level, ok });
    if (ok) heard.push({ hub, ...s });
  }
  step(u, heard.length ? 'ok' : 'err', '🎤 Son capté par les hubs',
    links.map((l) => { const h = store.hub(l.hubId); const s = geo.soundLevel(person, h, whisper);
      return `${h.name} : ${l.level.toFixed(0)} dB (${s.distance.toFixed(1)} m, ${s.walls} mur${s.walls > 1 ? 's' : ''}) ${l.ok ? '✅' : '❌ trop faible'}`; }).join('\n') || 'aucun hub');
  if (!heard.length) { rt.fx.push({ type: 'links', from: person, links, winner: null, at: Date.now() }); store.changed('map'); return; }

  // 2) « Nelly » ? Ou un hub attendait-il une réponse ?
  const wake = matchWake(text);
  const awaitingHub = heard.filter((h) => (rt.awaiting[h.hub.id] || 0) > Date.now()).sort((a, b) => b.level - a.level)[0];
  let winner, request;
  if (!wake.ok) {
    if (!awaitingHub) {
      step(u, 'warn', '🔑 Mot d\'activation', 'Pas de « Nelly » au début de la phrase : Nelly ignore (elle n\'écoute pas les conversations).');
      rt.fx.push({ type: 'links', from: person, links, winner: null, at: Date.now() });
      store.changed('map');
      return;
    }
    winner = awaitingHub;
    request = text;
    step(u, 'ok', '👂 Réponse attendue', `${winner.hub.name} écoutait déjà (Nelly venait de poser une question) : pas besoin de dire « Nelly ».`);
  } else {
    step(u, 'ok', '🔑 Mot d\'activation', `« Nelly » détecté${wake.rest ? ` — demande : « ${wake.rest} »` : ' seul : le hub se met à écouter'}`);
    // 3) Arbitrage
    heard.sort((a, b) => b.level - a.level);
    winner = heard[0];
    let reason = 'le plus fort';
    if (store.s.settings.hubSelection === 'gaze') {
      const looked = heard.find((h) => geo.angleDiff(person.facing, geo.angleTo(person, h.hub)) < 35);
      if (looked) { winner = looked; reason = 'regardé par la personne'; }
    }
    step(u, 'acc', '⚖️ Arbitrage', heard.length > 1 ? `${heard.length} hubs ont entendu → ${winner.hub.name} répond (${reason}, ${winner.level.toFixed(0)} dB)` : `${winner.hub.name} est le seul à avoir entendu`);
    request = wake.rest;
  }
  rt.fx.push({ type: 'links', from: person, links, winner: winner.hub.id, at: Date.now() });
  rt.awaiting[winner.hub.id] = 0;
  u.hubId = winner.hub.id;
  rt.tabletHub = winner.hub.id;
  store.changed('map');

  if (!request || request.replace(/[^\p{L}]/gu, '').length < 3) {
    beep('listen');
    rt.awaiting[winner.hub.id] = Date.now() + LISTEN_MS;
    setHubState(winner.hub.id, 'listening');
    screen(winner.hub.id).heard = 'Je t\'écoute…';
    return;
  }
  beep('listen');
  await handleRequest(winner.hub.id, request, { person, level: winner.level, whisper, u });
}

export async function handleRequest(hubId, text, { person = null, level = null, whisper = false, u = null, userId = null } = {}) {
  const hub = store.hub(hubId);
  const room = hubRoom(hub);
  let user, identity;
  if (userId) { user = store.user(userId); identity = { method: 'choisi', confidence: 'haute' }; }
  else [user, identity] = identify(hubId, person);
  if (identity.stranger) {
    startVisitor(hubId, person ? person.id : null);
    user = visitorUser(hubId);
  }
  const env = buildEnv(hub, level, whisper);
  env.identity = identity;
  const sess = visitorSession(hubId);
  if (sess && (user.visitor || user.id === sess.userId)) {
    sess.last = Date.now();
    if (person && !sess.personId) sess.personId = person.id;
    sess.samples = (sess.samples || 0) + (person ? 1 : 0); // phrases dites : serviront à apprendre sa voix
  }

  step(u, identity.stranger || user.visitor ? 'warn' : 'ok', '🪪 Qui parle ?',
    `${user.visitor ? 'Personne inconnue (visiteur)' : user.name}${user.claimed ? ' (identité déclarée, non vérifiée)' : ''} — par ${identity.method}, confiance ${identity.confidence}` +
    (person && !user.visitor && store.userOfPerson(person.id)?.id !== user.id ? `\n⚠️ En réalité c'est ${person.name}` : ''));
  step(u, 'acc', '🌙 Contexte', `Pièce : ${room || '?'} · ${env.time}${env.night ? ' (nuit)' : ''}${whisper ? ' · chuchotement' : ''} · volume de réponse : ${Math.round(pickVolume(hubId, env) * 100)} %`);

  const sc = screen(hubId);
  sc.heard = `${user.visitor ? '' : user.name + ' : '}« ${text} »`;
  sc.sub = '';
  if (!user.visitor && user.id !== 'guest' && !user.claimed) seen(user.id, room, 'voix');
  emit('voice.request', { user: user.id, user_name: user.name, hub: hubId, room, text });

  if (STOP_WORDS.has(norm(text))) {
    stopSpeech();
    sc.form = null;
    setHubState(hubId, 'idle');
    step(u, 'ok', '⏹️ Stop', 'Commande locale, sans appeler Claude.');
    return '';
  }
  setHubState(hubId, 'thinking');
  const reply = await think({ text, user, hubId, room, env, source: 'voice', personId: person ? person.id : null }, u, async (interim) => {
    step(u, 'acc', '💬 Dit pendant l\'action', interim);
    await say(interim, [hubId], { env });
    setHubState(hubId, 'thinking');
  });
  step(u, 'ok', '🔊 Réponse', reply || '(rien)');
  emit('voice.reply', { hub: hubId, text: reply });
  if (reply) await say(reply, [hubId], { env, followUp: /\?\s*$/.test(reply) });
  else setHubState(hubId, 'idle');
  return reply;
}

// ------------------------------------------------------------------ minuteurs
export function addTimer(seconds, label, hubIds) {
  const t = { id: uid('t'), label, ends: Date.now() + seconds * 1000, hubIds };
  rt.timers.push(t);
  store.changed('hubs');
  return t;
}

function tickTimers() {
  const now = Date.now();
  const due = rt.timers.filter((t) => t.ends <= now);
  if (!due.length) return;
  rt.timers = rt.timers.filter((t) => t.ends > now);
  for (const t of due) {
    beep('alarm');
    say(t.label ? `Le minuteur ${t.label} est terminé.` : 'Le minuteur est terminé.', t.hubIds);
    emit('timer.finished', { label: t.label });
  }
  store.changed('hubs');
}

// ------------------------------------------------------------------ automatisations
function render(value, data) {
  if (typeof value === 'string') {
    const whole = value.match(/^\{([\w.]+)\}$/);
    const get = (path) => path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), data);
    if (whole) { const v = get(whole[1]); return v == null ? '' : v; }
    return value.replace(/\{([\w.]+)\}/g, (_, p) => { const v = get(p); return v == null ? '' : String(v); });
  }
  if (Array.isArray(value)) return value.map((v) => render(v, data));
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, render(v, data)]));
  return value;
}

function checkConditions(conds, data) {
  for (const raw of conds || []) {
    if (raw.any) { if (!raw.any.some((c) => checkConditions([c], data))) return false; continue; }
    if (raw.not) { if (checkConditions([raw.not], data)) return false; continue; }
    const c = render(raw, data);
    const t = store.now();
    const mins = t.getHours() * 60 + t.getMinutes();
    const pm = (s) => { const [h, m] = String(s).split(':').map(Number); return h * 60 + m; };
    let ok = true;
    if (c.type === 'time_between') { const a = pm(c.from), b = pm(c.to); ok = a <= b ? mins >= a && mins < b : mins >= a || mins < b; }
    else if (c.type === 'night') ok = isNight();
    else if (c.type === 'day') ok = !isNight();
    else if (c.type === 'compare') {
      const l = Number(c.left), r = Number(c.right);
      const num = !isNaN(l) && !isNaN(r) && c.left !== '' && c.right !== '';
      ok = { '==': num ? l === r : norm(c.left) === norm(c.right), '!=': num ? l !== r : norm(c.left) !== norm(c.right),
        '>': l > r, '>=': l >= r, '<': l < r, '<=': l <= r, contains: norm(c.left).includes(norm(c.right)) }[c.op || '=='] ?? false;
    } else if (c.type === 'user_home' || c.type === 'user_away') {
      const u = store.findUser(c.user);
      ok = !!u && presence(u.id).state === (c.type === 'user_home' ? 'home' : 'away');
    } else if (c.type === 'someone_home') ok = store.s.users.some((u) => presence(u.id).state === 'home');
    else if (c.type === 'nobody_home') ok = !store.s.users.some((u) => presence(u.id).state === 'home');
    if (!ok) return false;
  }
  return true;
}

function filterMatches(filter, data) {
  for (const [k, expected] of Object.entries(filter || {})) {
    const opts = Array.isArray(expected) ? expected : [expected];
    const v = data[k];
    const ok = opts.some((o) => norm(o) === norm(v) || (k === 'user' && store.findUser(String(o))?.id === v));
    if (!ok) return false;
  }
  return true;
}

function eventMatches(pattern, type) {
  const re = new RegExp('^' + String(pattern).split('*').map((s) => s.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$');
  return re.test(type);
}

function runAutomations(ev) {
  if (ev.type.startsWith('automation.') || ev.type === 'notify.sent') return;
  for (const a of store.s.automations) {
    if (!a.enabled || !a.definition.trigger || !a.definition.trigger.event) continue;
    if (!eventMatches(a.definition.trigger.event, ev.type) || !filterMatches(a.definition.trigger.filter, ev.data)) continue;
    runAutomation(a, ev);
  }
}

export async function runAutomation(a, ev = null, manual = false) {
  const now = Date.now();
  if (!manual && a.definition.cooldown && a.lastRun && now - a.lastRun < a.definition.cooldown * 1000) return { skipped: 'cooldown' };
  const data = { event: ev ? { type: ev.type, ...ev.data } : {}, now: { time: store.now().toTimeString().slice(0, 5) }, vars: {} };
  if (!manual && !checkConditions(a.definition.conditions, data)) return { skipped: 'conditions' };
  a.lastRun = now;
  a.runs = (a.runs || 0) + 1;
  const owner = store.user(a.owner) || null;
  const ctx = { user: owner, hubId: ev && ev.data.hub, room: ev && ev.data.room, event: data.event, source: 'automation', env: {} };
  try {
    for (const st of a.definition.actions || []) {
      if (st.wait) { await new Promise((r) => setTimeout(r, Math.min(Number(st.wait), 60) * 1000)); continue; }
      if (!st.action) continue;
      const res = await runTool(st.action.replace('.', '__'), render(st.args || {}, data), ctx);
      if (st.save_as) data.vars[st.save_as] = res;
    }
    emit('automation.ran', { name: a.name });
  } catch (e) {
    emit('automation.failed', { name: a.name, error: String(e.message || e) });
  }
  store.changed('autos');
  return { ran: true };
}

let lastMinute = '';
function tickTimeTriggers() {
  const t = store.now();
  const key = t.toISOString().slice(0, 16);
  if (key === lastMinute) return;
  lastMinute = key;
  const hhmm = t.toTimeString().slice(0, 5);
  for (const a of store.s.automations) {
    const trig = a.definition.trigger || {};
    if (a.enabled && trig.time === hhmm) runAutomation(a, { type: 'time', data: {} });
  }
}

// ------------------------------------------------------------------ boucle
export function start() {
  tickPresence();
  setInterval(() => {
    tickPresence();
    tickCameras();
    tickTimers();
    tickTimeTriggers();
    // Fin d'écoute
    for (const [hubId, until] of Object.entries(rt.awaiting)) {
      if (until && until < Date.now()) { rt.awaiting[hubId] = 0; if (rt.hubState[hubId] === 'listening') setHubState(hubId, 'idle'); }
    }
    // Affichages expirés
    for (const [hubId, sc] of Object.entries(rt.hubScreen)) {
      if (sc.display && sc.display.until && sc.display.until < Date.now()) { sc.display = null; store.changed('hubs'); }
    }
    store.changed('tick');
  }, 700);
}

export { portrait };
