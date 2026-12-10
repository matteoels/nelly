// Modules de Nelly, version simulation : mêmes noms et descriptions que le vrai serveur,
// mais ils agissent sur la maison simulée (écrans, lumières, téléphones…).
import { store, uid, slug } from './state.js';
import * as geo from './geometry.js';
import * as E from './engine.js';
import { cameraView, hubPhoto, b64, outfitText } from './images.js';

const TARGET = { type: 'string', description: "Où agir : 'current' (le hub qui a reçu la demande), 'all', un nom de pièce, 'user:<prénom>' ou le nom d'un hub." };
const tools = [];
export const uploads = {}; // « upload:<id> » → dataURL (photos des formulaires et de la tablette)

function tool(name, description, params, required, run, opts = {}) {
  tools.push({ name, description, params, required, run, sensitive: !!opts.sensitive, adminOnly: !!opts.adminOnly });
}

export function restricted(ctx) {
  if (ctx.source === 'automation' || ctx.source === 'admin') return false;
  const u = ctx.user;
  return !u || u.role === 'guest' || !!u.visitor || !!u.claimed;
}

function isAdmin(ctx) {
  return ctx.source === 'admin' || (ctx.user && ctx.user.role === 'admin' && !ctx.user.claimed);
}

export function toolsFor(ctx) {
  return tools
    .filter((t) => !(t.sensitive && restricted(ctx)) && !(t.adminOnly && !isAdmin(ctx)))
    .map((t) => ({ name: t.name, description: t.description, input_schema: { type: 'object', properties: t.params, required: t.required } }));
}

export async function runTool(name, args, ctx) {
  const t = tools.find((x) => x.name === name);
  if (!t) throw new Error(`Action inconnue : ${name}`);
  if (t.sensitive && restricted(ctx)) throw new Error('Action réservée aux habitants identifiés');
  if (t.adminOnly && !isAdmin(ctx)) throw new Error("Action réservée à l'hôte de la maison");
  for (const r of t.required) if (args[r] == null || args[r] === '') throw new Error(`Paramètre manquant : ${r}`);
  return t.run(args || {}, ctx);
}

const hubsFor = (target, ctx) => {
  const hubs = E.resolveHubs(target, ctx);
  if (!hubs.length) throw new Error('Aucun hub en ligne pour cette cible');
  return hubs;
};

// ------------------------------------------------------------------ talk
tool('talk__speak', "Dire une phrase sur un ou plusieurs hubs (ex : prévenir quelqu'un dans une autre pièce).",
  { text: { type: 'string' }, target: TARGET, volume: { type: 'number' } }, ['text'],
  async (a, ctx) => { const h = hubsFor(a.target, ctx); E.say(a.text, h, { volume: a.volume ?? null, env: ctx.env }); return { spoken_on: h.length }; });
tool('talk__announce', 'Faire une annonce dans toute la maison.', { text: { type: 'string' } }, ['text'],
  async (a) => { const h = store.s.hubs.filter((x) => x.online).map((x) => x.id); E.beep('chime'); E.say(a.text, h); return { spoken_on: h.length }; });
tool('talk__play_sound', 'Jouer un son court sur un hub.', { sound: { type: 'string', enum: ['chime', 'success', 'error', 'alarm'] }, target: TARGET }, ['sound'],
  async (a) => { E.beep(a.sound); return { ok: true }; });

// ------------------------------------------------------------------ display
const DURATION = { type: 'number', description: "Durée d'affichage en secondes (0 = permanent)" };
tool('display__show_text', 'Afficher un texte en grand sur un hub.', { text: { type: 'string' }, title: { type: 'string' }, target: TARGET, duration: DURATION }, ['text'],
  async (a, ctx) => { E.display(hubsFor(a.target, ctx), 'text', { text: a.text, title: a.title || '' }, a.duration ?? 30); return { ok: true }; });
tool('display__show_card', "Afficher une carte : titre, texte, lignes et icône (météo, recette, résumé…).",
  { title: { type: 'string' }, body: { type: 'string' }, items: { type: 'array', items: { type: 'string' } }, icon: { type: 'string' }, target: TARGET, duration: DURATION }, ['title'],
  async (a, ctx) => { E.display(hubsFor(a.target, ctx), 'card', a, a.duration ?? 60); return { ok: true }; });
tool('display__show_list', 'Afficher une liste à cocher (courses, tâches…).', { title: { type: 'string' }, items: { type: 'array', items: { type: 'string' } }, target: TARGET }, ['title', 'items'],
  async (a, ctx) => { E.display(hubsFor(a.target, ctx), 'list', a, 0); return { ok: true }; });
tool('display__show_image', "Afficher une image (URL https ou photo « upload:… »).", { url: { type: 'string' }, caption: { type: 'string' }, target: TARGET }, ['url'],
  async (a, ctx) => { E.display(hubsFor(a.target, ctx), 'image', { src: uploads[a.url] || a.url, caption: a.caption || '' }, 60); return { ok: true }; });
tool('display__show_camera', "Afficher l'image en direct d'une caméra sur un hub.", { camera: { type: 'string' }, target: TARGET, duration: DURATION }, ['camera'],
  async (a, ctx) => { const cam = findCamera(a.camera); E.display(hubsFor(a.target, ctx), 'camera', { camId: cam.id, name: cam.name }, a.duration ?? 60); return { ok: true }; }, { sensitive: true });
tool('display__clear', "Revenir à l'écran d'accueil.", { target: TARGET }, [],
  async (a, ctx) => { E.display(hubsFor(a.target, ctx), 'clear'); return { ok: true }; });

function findCamera(name) {
  const n = E.norm(name);
  const cam = store.s.cameras.find((c) => c.id === name || E.norm(c.name) === n)
    || store.s.cameras.find((c) => E.norm(c.name).includes(n) || n.includes(E.norm(c.name).replace('camera ', '')))
    || store.s.cameras.find((c) => { const r = geo.roomAt(c); return r && E.norm(r.name).includes(n); });
  if (!cam) throw new Error(`Caméra inconnue : ${name}`);
  return cam;
}

// ------------------------------------------------------------------ notify
tool('notify__send', "Envoyer une notification sur le téléphone d'un habitant (ou 'all'), avec éventuellement la photo d'une caméra ou d'un formulaire.",
  { message: { type: 'string' }, title: { type: 'string' }, user: { type: 'string', description: 'Prénom, ou all. Défaut : la personne qui parle.' },
    camera: { type: 'string' }, image: { type: 'string', description: 'Photo « upload:… »' }, snapshot: { type: 'string' } }, ['message'],
  async (a, ctx) => {
    let targets;
    if (a.user && ['all', 'tous', 'tout le monde'].includes(E.norm(a.user))) targets = store.s.users;
    else if (a.user) { const u = store.findUser(a.user); if (!u) throw new Error(`Je ne connais pas ${a.user}`); targets = [u]; }
    else if (ctx.user && store.user(ctx.user.id)) targets = [store.user(ctx.user.id)];
    else throw new Error('À qui faut-il envoyer la notification ?');
    let image = uploads[a.image] || (a.snapshot && String(a.snapshot).startsWith('data:') ? a.snapshot : null);
    if (!image && a.camera) image = cameraView(findCamera(a.camera));
    for (const t of targets) E.notify(t, a.title || 'Nelly', a.message, image);
    return { sent: targets.length };
  });

// ------------------------------------------------------------------ clock
tool('clock__now', "Donner la date et l'heure.", {}, [], async () => ({ iso: store.now().toISOString(), local: store.now().toLocaleString('fr-BE') }));
tool('clock__set_timer', 'Lancer un minuteur (sonne sur le hub, visible à l\'écran).', { seconds: { type: 'integer' }, label: { type: 'string' }, target: TARGET }, ['seconds'],
  async (a, ctx) => { const t = E.addTimer(Number(a.seconds), a.label || '', hubsFor(a.target, ctx)); return { id: t.id, ends_in_seconds: a.seconds }; });
tool('clock__list', 'Lister les minuteurs en cours.', {}, [], async () => store.rt.timers.map((t) => ({ id: t.id, label: t.label, remaining_seconds: Math.round((t.ends - Date.now()) / 1000) })));
tool('clock__cancel', 'Annuler un minuteur (id ou nom).', { id_or_label: { type: 'string' } }, [],
  async (a) => { const t = store.rt.timers.find((x) => !a.id_or_label || x.id === a.id_or_label || E.norm(x.label).includes(E.norm(a.id_or_label)));
    if (!t) throw new Error('Aucun minuteur correspondant'); store.rt.timers = store.rt.timers.filter((x) => x !== t); store.changed('hubs'); return { cancelled: t.label }; });

// ------------------------------------------------------------------ memory
function scope(ctx, about) {
  const a = E.norm(about || 'me');
  if (['home', 'maison', 'la maison'].includes(a)) return 'home';
  if (['me', 'moi', ''].includes(a)) return ctx.user && store.user(ctx.user.id) ? ctx.user.id : 'home';
  const u = store.findUser(about); if (!u) throw new Error(`Je ne connais pas ${about}`); return u.id;
}
tool('memory__remember', "Retenir une information durable (préférence, habitude, info sur la maison).", { text: { type: 'string' }, about: { type: 'string', description: "'me', 'home' ou un prénom" } }, ['text'],
  async (a, ctx) => { const s = scope(ctx, a.about); store.s.memories.push({ id: uid('m'), scope: s, text: a.text }); store.changed('memory'); return { remembered: a.text, scope: s }; });
tool('memory__forget', 'Oublier une information retenue.', { query: { type: 'string' }, about: { type: 'string' } }, ['query'],
  async (a, ctx) => { const s = scope(ctx, a.about); const before = store.s.memories.length;
    store.s.memories = store.s.memories.filter((m) => !(m.scope === s && E.norm(m.text).includes(E.norm(a.query)))); store.changed('memory'); return { forgotten: before - store.s.memories.length }; }, { sensitive: true });
tool('memory__list', 'Lister ce que Nelly a retenu.', { about: { type: 'string' } }, [],
  async (a, ctx) => store.s.memories.filter((m) => m.scope === scope(ctx, a.about)).map((m) => m.text));

// ------------------------------------------------------------------ automations
const AUTO_HELP = `Format : {"name", "trigger": {"event": "<type>", "filter": {...}} ou {"time": "07:30"}, "conditions": [...], "actions": [{"action": "module.action", "args": {...}}], "cooldown": secondes}.
Événements : user.arrived {user, user_name, away_seconds, room} · user.left {user, user_name} · person.detected {camera, camera_name, room, user, user_name, known} · person.unknown {camera, camera_name, room, snapshot} · voice.request {user, hub, room, text} · timer.finished {label}.
Conditions : {"type":"time_between","from":"07:00","to":"23:00"} · {"type":"night"} · {"type":"day"} · {"type":"compare","left":"{event.away_seconds}","op":">","right":1800} · {"type":"user_home","user":"matteo"} · {"type":"nobody_home"}.
Dans les textes, {event.xxx} est remplacé par la donnée de l'événement. Exemple d'action : {"action":"notify.send","args":{"user":"matteo","message":"Inconnu vu par {event.camera_name}","snapshot":"{event.snapshot}"}}.`;
tool('automations__create', "Créer une automatisation. AVANT, résume-la à la personne et demande confirmation ; appelle seulement après son accord avec user_confirmed=true.\n" + AUTO_HELP,
  { definition: { type: 'object' }, user_confirmed: { type: 'boolean' } }, ['definition', 'user_confirmed'],
  async (a, ctx) => {
    if (!a.user_confirmed) throw new Error("Demande d'abord confirmation à la personne");
    const d = a.definition;
    if (!d || !d.name || !d.trigger || !Array.isArray(d.actions)) throw new Error('Automatisation invalide : name, trigger et actions sont obligatoires');
    for (const st of d.actions) if (st.action && !tools.find((t) => t.name === st.action.replace('.', '__'))) throw new Error(`Action inconnue : ${st.action}`);
    const auto = { id: uid('auto'), name: d.name, enabled: true, owner: ctx.user ? ctx.user.id : null, definition: d, runs: 0 };
    store.s.automations.push(auto); store.changed('autos'); return { created: d.name };
  }, { sensitive: true });
tool('automations__list', 'Lister les automatisations.', {}, [], async () => store.s.automations.map((x) => ({ name: x.name, enabled: x.enabled, trigger: x.definition.trigger })));
tool('automations__delete', 'Supprimer une automatisation (après confirmation).', { name_or_id: { type: 'string' } }, ['name_or_id'],
  async (a) => { const n = E.norm(a.name_or_id); const before = store.s.automations.length;
    store.s.automations = store.s.automations.filter((x) => x.id !== a.name_or_id && !E.norm(x.name).includes(n)); store.changed('autos');
    return { deleted: before - store.s.automations.length }; }, { sensitive: true });

// ------------------------------------------------------------------ cameras / look
tool('cameras__list', 'Lister les caméras.', {}, [], async () => store.s.cameras.map((c) => ({ name: c.name, room: geo.roomAt(c) ? geo.roomAt(c).name : 'extérieur' })));
tool('cameras__look', "Regarder l'image actuelle d'une caméra de la maison pour répondre à une question. Tu recevras l'image.",
  { camera: { type: 'string', description: 'Nom de la caméra ou de sa pièce' } }, ['camera'],
  async (a) => { const cam = findCamera(a.camera); const img = cameraView(cam); E.emit('camera.viewed', { camera: cam.id });
    return { camera: cam.name, note: "Image de vidéosurveillance vue de dessus (simulation) : les personnes sont des silhouettes colorées.", _image: b64(img), _preview: img }; }, { sensitive: true });
tool('cameras__hub_photo', "Prendre une photo avec la caméra de la TABLETTE où se trouve la personne, puis la regarder : « tu vois quoi ? », « tu penses quoi de mon outfit ? ». Un compte à rebours s'affiche : annonce-le d'abord en une phrase. Tu recevras l'image.",
  { countdown: { type: 'integer' } }, [],
  async (a, ctx) => {
    if (!ctx.hubId) throw new Error('Il faut être devant une tablette');
    const sc = E.screen(ctx.hubId);
    for (let n = a.countdown ?? 3; n > 0; n--) { sc.capture = String(n); store.changed('hubs'); E.beep('listen'); await new Promise((r) => setTimeout(r, 900)); }
    sc.capture = '📸'; store.changed('hubs'); E.beep('success');
    await new Promise((r) => setTimeout(r, 400));
    sc.capture = null;
    const shot = hubPhoto(store.hub(ctx.hubId), ctx.personId);
    const id = 'upload:' + uid('photo');
    uploads[id] = shot.image;
    E.display([ctx.hubId], 'image', { src: shot.image, caption: 'Photo prise par la tablette' }, 20);
    E.emit('camera.hub_photo', { hub: ctx.hubId });
    return { photo: id, note: 'Photo de la caméra frontale de la tablette (simulation : la personne est un mannequin dessiné).', _image: b64(shot.image), _preview: shot.image,
      _simulation_truth: shot.person ? `tenue : ${outfitText(shot.person)}` : 'personne devant la tablette' };
  });
tool('cameras__who_is_home', 'Savoir qui est à la maison et dans quelle pièce.', {}, [], async () => E.whoIsHome(), { sensitive: true });
tool('cameras__where_is', 'Savoir où se trouve une personne.', { user: { type: 'string' } }, ['user'],
  async (a) => { const u = store.findUser(a.user); if (!u) throw new Error(`Je ne connais pas ${a.user}`); const p = E.presence(u.id); return { name: u.name, state: p.state, room: p.room || null }; }, { sensitive: true });

// ------------------------------------------------------------------ appareils (lumières via « Home Assistant » simulé)
const entityOf = (room) => `light.${slug(room.name)}`;
const COLORS = { rouge: '#ff4d4d', red: '#ff4d4d', bleu: '#4d7cff', blue: '#4d7cff', vert: '#3ddc97', green: '#3ddc97', jaune: '#ffd34d', yellow: '#ffd34d',
  orange: '#ff9f40', violet: '#b06bff', purple: '#b06bff', rose: '#ff7eb6', pink: '#ff7eb6', blanc: '#fff3e0', white: '#fff3e0', chaud: '#ffd27a', warm: '#ffd27a' };
tool('homeassistant__search_entities', 'Chercher des appareils (simulation : une lumière par pièce, entity_id light.<pièce>).', { query: { type: 'string' }, domain: { type: 'string' } }, [],
  async (a) => store.s.rooms.filter((r) => !a.query || E.norm(r.name).includes(E.norm(a.query))).map((r) => ({ entity_id: entityOf(r), name: `Lumière ${r.name}`, state: r.light.on ? 'on' : 'off' })));
tool('homeassistant__get_state', "Lire l'état d'un appareil.", { entity_id: { type: 'string' } }, ['entity_id'],
  async (a) => { const r = store.s.rooms.find((x) => entityOf(x) === a.entity_id); if (!r) throw new Error('Entité introuvable');
    return { entity_id: a.entity_id, state: r.light.on ? 'on' : 'off', attributes: { brightness_pct: r.light.brightness, color: r.light.color } }; });
tool('homeassistant__call_service', "Agir sur un appareil. Lumières : light.turn_on (data : brightness_pct, color_name en anglais ou français, rgb_color), light.turn_off, light.toggle. entity_id 'light.all' pour toute la maison.",
  { domain: { type: 'string' }, service: { type: 'string' }, entity_id: { type: 'string' }, data: { type: 'object' } }, ['domain', 'service'],
  async (a) => {
    if (a.domain !== 'light') throw new Error('Dans la simulation, seules les lumières (domaine light) existent');
    const rooms = a.entity_id === 'light.all' || !a.entity_id ? store.s.rooms : store.s.rooms.filter((r) => entityOf(r) === a.entity_id);
    if (!rooms.length) throw new Error(`Entité introuvable : ${a.entity_id}`);
    const d = a.data || {};
    for (const r of rooms) {
      if (a.service === 'turn_off') r.light.on = false;
      else if (a.service === 'toggle') r.light.on = !r.light.on;
      else {
        r.light.on = true;
        if (d.brightness_pct != null) r.light.brightness = Number(d.brightness_pct);
        if (d.color_name) r.light.color = COLORS[E.norm(d.color_name)] || r.light.color;
        if (Array.isArray(d.rgb_color)) r.light.color = '#' + d.rgb_color.map((v) => Number(v).toString(16).padStart(2, '0')).join('');
      }
    }
    store.changed('map');
    return { ok: true, changed: rooms.map((r) => r.name) };
  });

// ------------------------------------------------------------------ users
tool('users__whoami', 'Savoir qui Nelly pense être en train de lui parler.', {}, [], async (a, ctx) => ({ user: ctx.user && ctx.user.name, identity: ctx.env && ctx.env.identity }));
tool('users__register_guest', "Enregistrer une personne que tu viens de rencontrer, dès qu'elle t'a dit son prénom. Nelly retient sa voix (à partir de ce qu'elle a dit) et son visage si une caméra l'a vue. Elle est créée comme invitée.",
  { name: { type: 'string' }, relation: { type: 'string' }, host: { type: 'string' } }, ['name'],
  async (a, ctx) => {
    const existing = store.findUser(a.name);
    if (existing && existing.role !== 'guest') throw new Error(`${existing.name} est déjà un habitant connu. Si c'est bien cette personne, utilise users__i_am.`);
    const sess = E.visitorSession(ctx.hubId) || {};
    const personId = sess.personId || ctx.personId || null;
    let user = existing;
    if (!user) {
      user = { id: slug(a.name), name: a.name, role: 'guest', personId, photos: [], photosGenerated: 0, voice: false, phonePresence: false,
        notes: [a.relation, a.host ? `invité(e) de ${a.host}` : ''].filter(Boolean).join(' — ') };
      store.s.users.push(user);
    }
    user.personId = user.personId || personId;
    const voice = (sess.samples || 0) >= 2;
    if (voice) user.voice = true;
    const snap = store.rt.unknownSnapshots[E.norm(ctx.room)];
    const face = !!(snap && Date.now() - snap.at < 10 * 60 * 1000 && (!personId || snap.personId === personId));
    if (face) user.photosGenerated = Math.max(user.photosGenerated || 0, 1);
    if (ctx.hubId) E.bindVisitor(ctx.hubId, user.id, false);
    E.emit('user.registered', { user: user.id, user_name: user.name, relation: a.relation || '' });
    for (const ad of store.s.users.filter((u) => u.role === 'admin')) E.notify(ad, 'Nouvelle rencontre', `Nelly a fait la connaissance de ${user.name}${a.relation ? ' (' + a.relation + ')' : ''}.`);
    store.changed('users');
    return { registered: user.name, role: user.role, voice_remembered: voice, face_remembered: face };
  });
tool('users__i_am', "La personne dit être un habitant connu (« c'est Matteo ») : Nelly la considère comme tel pour la conversation, SANS droits d'hôte (identité non vérifiée).",
  { name: { type: 'string' } }, ['name'],
  async (a, ctx) => { const u = store.findUser(a.name); if (!u) throw new Error(`Je ne connais personne qui s'appelle ${a.name}`); E.bindVisitor(ctx.hubId, u.id, true); return { now_talking_to: u.name, verified: false }; });
tool('users__enroll_voice', "Apprendre la voix d'une personne sur le hub actuel (elle lit quatre phrases).", { user: { type: 'string' } }, [],
  async (a, ctx) => {
    if (ctx.user && ctx.user.claimed) throw new Error("Identité non vérifiée : l'hôte peut lancer l'apprentissage de la voix depuis le panneau");
    const u = a.user ? store.findUser(a.user) : store.user(ctx.user && ctx.user.id);
    if (!u) throw new Error("Je ne sais pas encore qui c'est : enregistre d'abord la personne");
    const phrases = [`Bonjour Nelly, je m'appelle ${u.name}.`, 'Le soleil se lève sur la mer.', 'Pourrais-tu allumer la lumière du salon ?', 'Un, deux, trois, quatre, cinq.'];
    (async () => {
      for (let i = 0; i < phrases.length; i++) { E.display([ctx.hubId], 'text', { title: `Phrase ${i + 1} sur 4 — lis-la à voix haute`, text: phrases[i] }, 0); await new Promise((r) => setTimeout(r, 2600)); }
      u.voice = true; E.display([ctx.hubId], 'clear'); E.say(`C'est noté, je reconnaîtrai ta voix, ${u.name}.`, [ctx.hubId]); store.changed('users');
    })();
    return { started: true };
  });

// ------------------------------------------------------------------ input (formulaires)
tool('input__ask', "Ouvrir un formulaire sur l'écran du hub et ATTENDRE la réponse, quand une information est difficile à dicter (lien, e-mail, date et heure, couleur, choix, photo). Dis d'abord qu'il s'affiche. Champs : {name, type, label, required?, options?}. Types : text, textarea, number, range, date, time, datetime, color, select, multiselect, boolean, url, email, phone, image, user.",
  { title: { type: 'string' }, fields: { type: 'array', items: { type: 'object' } }, message: { type: 'string' }, submit_label: { type: 'string' } }, ['title', 'fields'],
  (a, ctx) => new Promise((resolve) => {
    if (!ctx.hubId) throw new Error('Pas d\'écran pour afficher le formulaire');
    const fields = a.fields.map((f) => (f.type === 'user' ? { ...f, type: 'select', options: store.s.users.map((u) => u.name) } : f));
    const sc = E.screen(ctx.hubId);
    const timer = setTimeout(() => { sc.form = null; store.changed('hubs'); resolve({ status: 'timeout' }); }, 180000);
    sc.form = { title: a.title, message: a.message || '', fields, submit: a.submit_label || 'Valider',
      done: (values) => {
        clearTimeout(timer); sc.form = null; store.changed('hubs');
        if (!values) return resolve({ status: 'cancelled' });
        const images = Object.values(values).filter((v) => uploads[v]).map((v) => b64(uploads[v]));
        resolve(images.length ? { status: 'submitted', values, _images: images } : { status: 'submitted', values });
      } };
    store.rt.tabletHub = ctx.hubId;
    store.changed('hubs');
  }));

// ------------------------------------------------------------------ device / system
tool('device__list_hubs', 'Lister les hubs.', {}, [], async () => store.s.hubs.map((h) => ({ name: h.name, room: E.hubRoom(h), online: h.online, volume: h.volume })));
tool('device__set_volume', "Régler le volume normal d'un hub (0 à 1).", { volume: { type: 'number' }, target: TARGET }, ['volume'],
  async (a, ctx) => { for (const id of hubsFor(a.target, ctx)) store.hub(id).volume = Math.max(0.05, Math.min(1, Number(a.volume))); store.changed('map'); return { ok: true }; });
tool('system__status', 'État de Nelly.', {}, [], async () => ({ version: 'simulation', hubs: store.s.hubs.length, cameras: store.s.cameras.length, habitants: store.s.users.length }));
tool('system__new_conversation', 'Commencer une nouvelle conversation.', {}, [], async (a, ctx) => { if (ctx.user) delete store.rt.conversations[ctx.user.id]; return { ok: true }; });
