// Le cerveau de Nelly dans la simulation.
// - Avec une clé API : le vrai Claude, appelé directement depuis ton navigateur, avec les modules comme outils.
// - Sans clé : un « mode démo » qui comprend quelques phrases pour montrer le fonctionnement.
import { store } from './state.js';
import * as E from './engine.js';
import { toolsFor, runTool, restricted } from './tools.js';
import { outfitText } from './images.js';
import { callCompat, listCompatModels, PRESETS } from './compat.js';

/** L'IA est-elle configurée ? (Claude avec sa clé, ou une IA compatible OpenAI avec la sienne) */
export function aiReady() {
  const s = store.s.settings;
  if (s.provider === 'openai') return !!(s.llmBaseUrl && s.llmKey);
  return !!s.apiKey;
}

export function aiLabel() {
  const s = store.s.settings;
  if (s.provider !== 'openai') return `Claude (${s.model})`;
  const preset = Object.values(PRESETS).find((p) => (s.llmBaseUrl || '').startsWith(p.baseUrl.replace(/\/$/, '')));
  return `${preset ? preset.name.replace(/ \(.*\)$/, '') : 'IA'} (${s.llmModel})`;
}

const callAI = (body) => (store.s.settings.provider === 'openai' ? callCompat(body) : callClaude(body));

const API = 'https://api.anthropic.com/v1/messages';
const JOURS = ['dimanche', 'lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi'];

function systemPrompt(req) {
  const s = store.s.settings;
  const now = store.now();
  const user = req.user || {};
  const env = req.env || {};
  const ident = env.identity || {};
  const isRestricted = restricted({ user, source: req.source });
  const lines = [];
  lines.push(`Date et heure : ${JOURS[now.getDay()]} ${now.toLocaleDateString('fr-BE')}, ${now.toTimeString().slice(0, 5)}${env.night ? ' (nuit)' : ''}.`);
  if (req.source === 'event') lines.push(`Situation : un événement de la maison dans la pièce ${req.room || '?'} (hub « ${env.hub_name} »).`);
  else lines.push(`Requête vocale reçue par le hub « ${env.hub_name} » dans la pièce : ${req.room || 'inconnue'}.`);
  if (env.whisper) lines.push('La personne CHUCHOTE : réponds très brièvement.');
  if (user.visitor) lines.push(`Personne qui parle : INCONNUE de toi (${ident.method}). Fais connaissance : réponds, et demande naturellement qui elle est. Dès que tu as son prénom, appelle users__register_guest.`);
  else if (user.claimed) lines.push(`Personne qui parle : dit être ${user.name}, mais sa voix n'est pas reconnue (identité NON vérifiée, aucun droit d'hôte).`);
  else if (user.id === 'guest') lines.push('Personne qui parle : non identifiée.');
  else if (user.role === 'guest') lines.push(`Personne qui parle : ${user.name}, invité(e) déjà rencontré(e) (${user.notes || 'pas de détail'}). Sois accueillante ; pas d'action sensible.`);
  else lines.push(`Personne qui parle : ${user.name} (${user.role === 'admin' ? 'hôte' : 'membre'}), identifiée par ${ident.method}, confiance ${ident.confidence}.`);
  if (!isRestricted) {
    lines.push('Habitants : ' + E.whoIsHome().map((p) => `${p.name} : ${p.state === 'home' ? 'à la maison' + (p.room ? ', ' + p.room : '') : p.state === 'away' ? 'absent(e)' : 'inconnu'}`).join(' ; ') + '.');
    lines.push('Caméras : ' + store.s.cameras.map((c) => c.name).join(', ') + '.');
    const mem = store.s.memories.filter((m) => m.scope === 'home' || (!user.claimed && m.scope === user.id));
    if (mem.length) lines.push('À savoir :\n' + mem.map((m) => `- ${m.text}`).join('\n'));
  }
  lines.push('Pièces : ' + store.s.rooms.map((r) => `${r.name} (lumière light.${r.name.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '_')} ${r.light.on ? 'allumée' : 'éteinte'})`).join(', ') + '.');
  lines.push('Hubs : ' + store.s.hubs.map((h) => `${h.name} (${E.hubRoom(h) || '?'})`).join(', ') + '.');

  const fixed = `Tu es ${s.assistantName}, l'assistante de ${s.homeName}. Tu parles aux habitants via des « Nelly Hubs » (tablettes) dans les pièces. Ceci est une SIMULATION de la maison, mais comporte-toi exactement comme dans la vraie.
Personnalité : chaleureuse, efficace, un peu d'humour. Tu es une vraie présence dans la maison.
Règles :
- Ta réponse finale est lue à voix haute : phrases courtes et naturelles en français, jamais de markdown, de listes ni d'émojis.
- Si une demande est ambiguë ou qu'il manque une information importante, pose UNE question courte avant d'agir. Après ta question, le hub réécoute tout seul.
- Quand une information est difficile à dicter (lien, e-mail, date précise, couleur, choix, photo), utilise input__ask : écris d'abord une courte phrase qui l'annonce, puis appelle l'outil.
- Le texte écrit juste avant un outil est dit tout de suite : garde-le court.
- Tu peux voir : « tu vois quoi ? », avis sur une tenue → cameras__hub_photo (caméra de la tablette). Une autre pièce → cameras__look.
- Quand tu ne connais pas la personne, fais connaissance comme un humain (une question à la fois) puis users__register_guest. Si elle dit être un habitant → users__i_am.
- Avec un inconnu, un invité ou une identité non vérifiée : ne révèle pas qui est à la maison, refuse les actions sensibles.
- Automatisation : résume-la, demande confirmation, puis automations__create avec user_confirmed=true.
- Lumières : homeassistant__call_service (domain light).
- Ne devine jamais l'état d'un appareil : vérifie avec un outil.`;
  return [
    { type: 'text', text: fixed, cache_control: { type: 'ephemeral' } },
    { type: 'text', text: 'Contexte actuel :\n' + lines.join('\n') },
  ];
}

function toolResult(result) {
  if (result && typeof result === 'object' && (result._image || result._images)) {
    const imgs = [...(result._image ? [result._image] : []), ...(result._images || [])];
    const text = Object.fromEntries(Object.entries(result).filter(([k]) => !k.startsWith('_')));
    return [...imgs.slice(0, 4).map((data) => ({ type: 'image', source: { type: 'base64', media_type: 'image/jpeg', data } })), { type: 'text', text: JSON.stringify(text) }];
  }
  if (result && typeof result === 'object' && !Array.isArray(result)) {
    return JSON.stringify(Object.fromEntries(Object.entries(result).filter(([k]) => !k.startsWith('_'))));
  }
  return typeof result === 'string' ? result || 'ok' : JSON.stringify(result ?? { ok: true });
}

async function callClaude(body) {
  const res = await fetch(API, {
    method: 'POST',
    headers: {
      'content-type': 'application/json',
      'x-api-key': store.s.settings.apiKey,
      'anthropic-version': '2023-06-01',
      'anthropic-dangerous-direct-browser-access': 'true',
    },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = (data.error && data.error.message) || `HTTP ${res.status}`;
    if (res.status === 401) throw new Error('Clé API refusée. Vérifie-la dans les Réglages.');
    if (res.status === 404) throw new Error(`Modèle introuvable (${store.s.settings.model}). Choisis-en un autre dans les Réglages.`);
    throw new Error(msg);
  }
  return data;
}

export async function listModels() {
  if (store.s.settings.provider === 'openai') return listCompatModels();
  const res = await fetch('https://api.anthropic.com/v1/models?limit=100', {
    headers: { 'x-api-key': store.s.settings.apiKey, 'anthropic-version': '2023-06-01', 'anthropic-dangerous-direct-browser-access': 'true' },
  });
  const data = await res.json();
  if (!res.ok) throw new Error((data.error && data.error.message) || `HTTP ${res.status}`);
  return data.data.map((m) => m.id);
}

/** Traite une requête. `u` = carte du pipeline à compléter, `onInterim` = parole intermédiaire. */
export async function think(req, u, onInterim = null) {
  const ctx = { user: req.user, hubId: req.hubId, room: req.room, env: req.env, source: req.source, personId: req.personId };
  if (!aiReady()) return demo(req, ctx, u, onInterim);
  const openai = store.s.settings.provider === 'openai';
  const model = openai ? store.s.settings.llmModel : store.s.settings.model;

  const convId = req.user.id;
  const history = store.rt.conversations[convId] = store.rt.conversations[convId] || [];
  const messages = [...history.slice(-20), { role: 'user', content: req.text }];
  const tools = toolsFor(ctx);
  if (store.s.settings.webSearch && !openai) tools.push({ type: 'web_search_20250305', name: 'web_search', max_uses: 3 });
  if (tools.length) tools[tools.length - 1] = { ...tools[tools.length - 1], cache_control: { type: 'ephemeral' } };
  E.step(u, 'acc', '🧠 ' + aiLabel(), `${tools.length} outils disponibles${restricted(ctx) ? ' (actions sensibles masquées)' : ''}`);
  let final = '';
  try {
    for (let i = 0; i < 10; i++) {
      const resp = await callAI({ model, max_tokens: 1024, system: systemPrompt(req), tools, messages });
      messages.push({ role: 'assistant', content: resp.content });
      const text = resp.content.filter((b) => b.type === 'text').map((b) => b.text.trim()).filter(Boolean).join(' ');
      if (resp.stop_reason === 'pause_turn') continue;
      if (resp.stop_reason !== 'tool_use') { final = text; break; }
      if (text && onInterim) await onInterim(text);
      const results = [];
      for (const b of resp.content.filter((x) => x.type === 'tool_use')) {
        let result, isError = false;
        try { result = await runTool(b.name, b.input || {}, ctx); } catch (e) { result = { error: String(e.message || e) }; isError = true; }
        E.step(u, isError ? 'err' : 'acc', `🧩 ${b.name.replace('__', '.')}`, JSON.stringify(b.input) + '\n→ ' + (isError ? result.error : JSON.stringify(Object.fromEntries(Object.entries(result || {}).filter(([k]) => !k.startsWith('_')))).slice(0, 300)));
        if (result && result._preview) E.step(u, 'acc', "🖼️ Image envoyée à l'IA", result._preview);
        results.push({ type: 'tool_result', tool_use_id: b.id, content: toolResult(result), is_error: isError });
      }
      messages.push({ role: 'user', content: results });
    }
  } catch (e) {
    E.step(u, 'err', "⚠️ Erreur de l'IA", String(e.message || e));
    return `Désolée, je n'arrive pas à réfléchir : ${e.message || e}`;
  }
  history.push({ role: 'user', content: req.text }, { role: 'assistant', content: final || "C'est fait." });
  return final || "C'est fait.";
}

// =====================================================================
// Mode démo (sans clé API) : quelques phrases reconnues pour montrer le fonctionnement.
async function demo(req, ctx, u, onInterim) {
  E.step(u, 'warn', '🧠 Mode démo', 'Pas de clé API : réponses préprogrammées. Ajoute une clé Claude, ou une clé Gemini gratuite, dans ⚙️ Réglages pour une vraie conversation.');
  const t = E.norm(req.text);
  const call = async (name, args) => {
    try {
      const r = await runTool(name, args, ctx);
      E.step(u, 'acc', `🧩 ${name.replace('__', '.')}`, JSON.stringify(args));
      if (r && r._preview) E.step(u, 'acc', '🖼️ Image', r._preview);
      return r;
    } catch (e) {
      E.step(u, 'err', `🧩 ${name.replace('__', '.')}`, String(e.message || e));
      return { error: e.message };
    }
  };
  const user = req.user || {};

  if (req.source === 'event') return "Bonjour ! Je ne crois pas qu'on se connaît… je me trompe ? Comment tu t'appelles ?";
  let m = t.match(/(?:je m appelle|je suis|moi c est|c est) ([a-z]+)/);
  if (m && (user.visitor || user.id === 'guest')) {
    const name = m[1][0].toUpperCase() + m[1].slice(1);
    const known = store.findUser(name);
    if (known && known.role !== 'guest') { await call('users__i_am', { name }); return `Oh, pardon ${known.name} ! Je n'ai pas reconnu ta voix. Tu pourras la faire apprendre depuis le panneau.`; }
    const r = await call('users__register_guest', { name, relation: 'rencontré(e) dans la simulation' });
    return r.error ? `Enchantée ${name} !` : `Enchantée ${name} ! Je retiendrai ta voix${r.face_remembered ? ' et ton visage' : ''}. Bienvenue à la maison !`;
  }
  if (user.visitor) return "Bonjour ! Je ne crois pas qu'on se connaît. Comment tu t'appelles ?";
  if (/heure/.test(t)) return `Il est ${store.now().toTimeString().slice(0, 5).replace(':', ' h ')}.`;
  if (/(allume|eteins|eteint|lumiere)/.test(t)) {
    const room = store.s.rooms.find((r) => t.includes(E.norm(r.name))) || store.s.rooms.find((r) => E.norm(r.name) === E.norm(req.room));
    const color = Object.keys({ rouge: 1, bleu: 1, vert: 1, jaune: 1, orange: 1, violet: 1, rose: 1, blanc: 1 }).find((c) => t.includes(c));
    const off = /eteins|eteint/.test(t);
    if (!room) return 'Dans quelle pièce ?';
    await call('homeassistant__call_service', { domain: 'light', service: off ? 'turn_off' : 'turn_on', entity_id: `light.${room.name.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '_')}`, data: color ? { color_name: color } : {} });
    return off ? `J'ai éteint la lumière ${room.name.toLowerCase().startsWith('salle') || room.name.toLowerCase().startsWith('cuisine') || room.name.toLowerCase().startsWith('chambre') || room.name.toLowerCase().startsWith('entrée') ? 'de la ' : 'du '}${room.name.toLowerCase()}.` : `C'est allumé${color ? ' en ' + color : ''}.`;
  }
  m = t.match(/minuteur (?:de )?(\d+) ?(minute|min|seconde|sec)?/);
  if (m) { const n = Number(m[1]) * (/sec/.test(m[2] || '') ? 1 : 60); await call('clock__set_timer', { seconds: n, label: '' }); return `C'est parti pour ${m[1]} ${/sec/.test(m[2] || '') ? 'secondes' : 'minutes'}.`; }
  if (/qui est (a|à) la maison|qui est la/.test(t)) {
    const r = await call('cameras__who_is_home', {});
    if (r.error) return "Désolée, je ne peux pas te le dire.";
    const home = r.filter((p) => p.state === 'home');
    return home.length ? `À la maison : ${home.map((p) => p.name + (p.room ? ' dans ' + p.room.toLowerCase() : '')).join(', ')}.` : "Il n'y a personne à la maison.";
  }
  if (/(outfit|tenue|habille|tu vois quoi|tu me vois|qu est ce que tu vois)/.test(t)) {
    if (onInterim) await onInterim('Montre-toi, je prends une photo dans trois secondes !');
    const r = await call('cameras__hub_photo', { countdown: 3 });
    if (r.error) return 'Je ne peux pas prendre de photo ici.';
    return r._simulation_truth ? `Je vois quelqu'un avec ${r._simulation_truth.replace('tenue : ', '')}. (En mode démo je décris seulement ; avec ta clé API, Claude regarde vraiment la photo et te donne son avis !)` : 'Je ne vois personne devant la tablette.';
  }
  if (/camera/.test(t)) {
    const cam = store.s.cameras.find((c) => t.includes(E.norm(c.name).replace('camera ', ''))) || store.s.cameras[0];
    const r = await call('display__show_camera', { camera: cam.name, target: 'current' });
    return r.error ? "Désolée, je ne peux pas afficher les caméras pour toi." : `Voici la ${cam.name.toLowerCase()}.`;
  }
  if (/(lien|link)/.test(t)) {
    const who = store.s.users.find((x) => t.includes(E.norm(x.name)));
    if (onInterim) await onInterim("Bien sûr, tu peux coller le lien sur l'écran.");
    const r = await call('input__ask', { title: `Lien à envoyer${who ? ' à ' + who.name : ''}`, fields: [{ name: 'lien', type: 'url', label: 'Lien', required: true }, ...(who ? [] : [{ name: 'pour', type: 'user', label: 'Pour qui', required: true }])] });
    if (r.status !== 'submitted') return "D'accord, j'annule.";
    const dest = who ? who.name : r.values.pour;
    await call('notify__send', { user: dest, title: `Lien de ${user.name || 'Nelly'}`, message: r.values.lien });
    return `C'est envoyé sur le téléphone de ${dest}.`;
  }
  if (/(retiens|souviens)/.test(t)) {
    const what = req.text.replace(/.*?(retiens que|souviens-toi que|retiens)\s*/i, '');
    await call('memory__remember', { text: what });
    return "C'est noté.";
  }
  if (/(bonjour|salut|coucou|hello)/.test(t)) return `Bonjour ${user.name && user.id !== 'guest' ? user.name : ''} ! Comment je peux t'aider ?`.replace(' !', ' !');
  return "En mode démo, je ne comprends que quelques phrases : l'heure, les lumières, un minuteur, qui est à la maison, une caméra, mon avis sur ta tenue, envoyer un lien. Ajoute ta clé API Claude dans les Réglages pour me parler librement.";
}

export { outfitText };
