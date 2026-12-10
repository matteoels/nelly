// État du simulateur : la maison, les appareils, les personnes et ce que Nelly sait.
// Unités : 40 px = 1 mètre. Angles en degrés (0 = vers la droite, 90 = vers le bas).

export const PX_PER_M = 40;
export const WORLD = { w: 920, h: 640 };
const KEY = 'nelly-simulateur-v2';

let seq = Date.now() % 100000;
export const uid = (p) => `${p}-${(seq++).toString(36)}`;

export function slug(text) {
  return String(text || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'x';
}

function demoHouse() {
  const rooms = [
    { id: 'r-salon', name: 'Salon', x: 160, y: 240, w: 360, h: 320 },
    { id: 'r-cuisine', name: 'Cuisine', x: 520, y: 320, w: 280, h: 240 },
    { id: 'r-entree', name: 'Entrée', x: 40, y: 400, w: 120, h: 160 },
    { id: 'r-chambre', name: 'Chambre de Matteo', x: 520, y: 40, w: 280, h: 280 },
    { id: 'r-sdb', name: 'Salle de bain', x: 160, y: 40, w: 200, h: 200 },
    { id: 'r-bureau', name: 'Bureau', x: 360, y: 40, w: 160, h: 200 },
  ].map((r) => ({ ...r, light: { on: false, color: '#ffd27a', brightness: 80 } }));
  return {
    rooms,
    hubs: [
      { id: 'hub-salon', name: 'Hub salon', x: 340, y: 262, volume: 0.8, online: true },
      { id: 'hub-cuisine', name: 'Hub cuisine', x: 778, y: 440, volume: 0.8, online: true },
      { id: 'hub-chambre', name: 'Hub chambre', x: 778, y: 70, volume: 0.6, online: true },
      { id: 'hub-entree', name: 'Hub entrée', x: 140, y: 470, volume: 0.8, online: true },
    ],
    cameras: [
      { id: 'cam-entree', name: 'Caméra entrée', x: 52, y: 412, angle: 45, fov: 95, range: 7 },
      { id: 'cam-salon', name: 'Caméra salon', x: 172, y: 548, angle: -40, fov: 100, range: 10 },
      { id: 'cam-jardin', name: 'Caméra jardin', x: 52, y: 572, angle: 70, fov: 110, range: 6 },
    ],
    people: [
      { id: 'p-matteo', name: 'Matteo', x: 330, y: 420, facing: -90, top: '#e0483e', bottom: '#2d3b66', hair: '#3a2a1e', accessory: 'aucun' },
      { id: 'p-maman', name: 'Sophie', x: 650, y: 470, facing: 180, top: '#3ddc97', bottom: '#444444', hair: '#c9a26b', accessory: 'lunettes' },
      { id: 'p-lisa', name: 'Lisa', x: 120, y: 610, facing: 90, top: '#f4c430', bottom: '#1f6feb', hair: '#111111', accessory: 'casquette' },
    ],
  };
}

export function defaultState() {
  const house = demoHouse();
  return {
    ...house,
    users: [
      { id: 'matteo', name: 'Matteo', role: 'admin', personId: 'p-matteo', photos: [], photosGenerated: 3, voice: true, phonePresence: true, notes: 'Étudiant en ingénierie informatique.' },
      { id: 'sophie', name: 'Sophie', role: 'member', personId: 'p-maman', photos: [], photosGenerated: 0, voice: true, phonePresence: true, notes: '' },
    ],
    automations: [
      { id: 'auto-accueil', name: 'Accueil de Matteo', enabled: true, owner: 'matteo', runs: 0,
        definition: { name: 'Accueil de Matteo', trigger: { event: 'user.arrived', filter: { user: 'matteo' } },
          actions: [{ action: 'talk.speak', args: { text: 'Bienvenue à la maison {event.user_name} !', target: 'all' } }] } },
      { id: 'auto-inconnu', name: 'Alerte inconnu', enabled: true, owner: 'matteo', runs: 0,
        definition: { name: 'Alerte inconnu', trigger: { event: 'person.unknown' }, cooldown: 60,
          actions: [{ action: 'notify.send', args: { user: 'matteo', title: 'Personne inconnue', message: "Quelqu'un d'inconnu est vu par la {event.camera_name}", snapshot: '{event.snapshot}' } }] } },
    ],
    memories: [],
    settings: {
      provider: 'anthropic',
      apiKey: '',
      model: 'claude-sonnet-5-5',
      llmBaseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/',
      llmKey: '',
      llmModel: 'gemini-3.8-flash',
      assistantName: 'Nelly',
      homeName: 'la maison de Matteo',
      timeOffsetMs: 0,
      nightStart: '22:00',
      nightEnd: '07:00',
      hubSelection: 'loudest',
      greetStrangers: true,
      tts: true,
      voiceEngine: 'browser',
      elKey: '',
      elVoice: '',
      elModel: 'eleven_multilingual_v2',
      voiceEffect: 'vaisseau',
      voiceEffectAmount: 0.45,
      voiceName: '',
      voiceRate: 0.98,
      voicePitch: 1.04,
      webSearch: false,
    },
  };
}

class Store {
  constructor() {
    this.listeners = new Set();
    this.load();
    this.rt = {
      // État d'exécution (non sauvegardé)
      tool: 'select',
      selected: null,
      speakerId: null,
      tabletHub: null,
      hubState: {},       // hubId → idle | listening | thinking | speaking
      hubScreen: {},      // hubId → { heard, sub, display, form, timers, capture }
      conversations: {},  // userId → messages
      notifications: {},  // userId → [...]
      visitors: {},       // hubId → session
      presence: {},       // userId → { state, room, since, lastSeen, via }
      timers: [],
      events: [],
      utterances: [],
      awaiting: {},       // hubId → timestamp de fin d'écoute sans « Nelly »
      lastGreet: {},
      cameraSeen: {},     // camId → { personId: status }
      cooldowns: {},
      unknownSnapshots: {},
    };
  }

  load() {
    let data = null;
    try { data = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { data = null; }
    const base = defaultState();
    this.s = data ? { ...base, ...data, settings: { ...base.settings, ...(data.settings || {}) } } : base;
  }

  save() {
    clearTimeout(this._t);
    this._t = setTimeout(() => {
      try { localStorage.setItem(KEY, JSON.stringify(this.s)); } catch (e) { /* quota */ }
    }, 300);
  }

  reset() {
    this.s = defaultState();
    try { localStorage.removeItem(KEY); } catch (e) { /* ignore */ }
    this.rt.conversations = {};
    this.rt.notifications = {};
    this.rt.visitors = {};
    this.rt.presence = {};
    this.rt.events = [];
    this.rt.utterances = [];
    this.rt.hubScreen = {};
    this.rt.timers = [];
    this.changed('all');
  }

  on(fn) { this.listeners.add(fn); }

  changed(what = 'all') {
    this.save();
    for (const fn of this.listeners) fn(what);
  }

  // ---------------------------------------------------------------- accès
  room(id) { return this.s.rooms.find((r) => r.id === id); }
  hub(id) { return this.s.hubs.find((h) => h.id === id); }
  camera(id) { return this.s.cameras.find((c) => c.id === id); }
  person(id) { return this.s.people.find((p) => p.id === id); }
  user(id) { return this.s.users.find((u) => u.id === id); }
  userOfPerson(personId) { return this.s.users.find((u) => u.personId === personId); }

  findUser(name) {
    if (!name) return null;
    const n = slug(name);
    return this.s.users.find((u) => u.id === name || slug(u.name) === n) || this.s.users.find((u) => slug(u.name).startsWith(n) || n.startsWith(slug(u.name))) || null;
  }

  findRoomByName(name) {
    if (!name) return null;
    const n = slug(name);
    return this.s.rooms.find((r) => slug(r.name) === n) || this.s.rooms.find((r) => slug(r.name).includes(n) || n.includes(slug(r.name))) || null;
  }

  now() { return new Date(Date.now() + (this.s.settings.timeOffsetMs || 0)); }
}

export const store = new Store();
