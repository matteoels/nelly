// Voix « IA » du simulateur : ElevenLabs (voix studio) + l'effet « IA de vaisseau » en WebAudio,
// réglé comme sur le vrai serveur (core/nelly/voice/effects.py). Sans clé ElevenLabs, le simulateur
// garde la voix du navigateur.
import { store } from './state.js';

const API = 'https://api.elevenlabs.io';
const RATE = 24000;

// Mêmes préréglages que le serveur (intensités maximales, multipliées par le dosage).
const PRESETS = {
  aucun: {},
  piece: { reverb: 0.16, rt60: 0.55, predelay: 0.010, highpass: 70 },
  vaisseau: { highpass: 120, presence: 2.5, air: 3.5, warmth: -1.5, chorus: 0.30, chorusDelay: 0.016, chorusDepth: 0.0022, chorusRate: 0.23, reverb: 0.24, rt60: 1.7, predelay: 0.032, damping: 0.55 },
  hologramme: { highpass: 170, presence: 3.5, air: 5.0, warmth: -3.0, chorus: 0.42, chorusDelay: 0.011, chorusDepth: 0.0030, chorusRate: 0.6, comb: 0.28, combDelay: 0.0045, reverb: 0.20, rt60: 1.1, predelay: 0.018, damping: 0.35 },
};
export const EFFECTS = { aucun: 'Aucun (voix brute)', piece: "Pièce (un peu d'espace)", vaisseau: 'IA de vaisseau', hologramme: 'Hologramme' };
export const MODELS = { eleven_multilingual_v2: 'Multilingual v2 : stable, très naturelle', eleven_v4: 'v4 : la plus expressive', eleven_flash_v2_5: 'Flash v2.5 : rapide, moitié moins de crédits' };

let ctx = null;
let current = null;
const cache = new Map();

export function audioContext() {
  if (!ctx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
  }
  return ctx;
}

// iPhone / iPad : le son ne peut démarrer qu'après un geste de l'utilisateur. On « déverrouille »
// le contexte audio au premier toucher, ensuite Nelly peut parler toute seule.
function unlock() {
  const c = audioContext();
  if (!c) return;
  if (c.state === 'suspended') c.resume();
  const b = c.createBuffer(1, 1, 22050);
  const src = c.createBufferSource();
  src.buffer = b;
  src.connect(c.destination);
  try { src.start(0); } catch (e) { /* rien */ }
}
['pointerdown', 'touchend', 'keydown'].forEach((ev) => document.addEventListener(ev, unlock, { passive: true }));

export function cloudVoiceReady() {
  const s = store.s.settings;
  return s.voiceEngine === 'elevenlabs' && !!s.elKey && !!s.elVoice;
}

/** Texte « à dire » : sans markdown, émojis ni liens. */
function spoken(text) {
  return String(text || '')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/[*_#`~>|]/g, '')
    .replace(/\p{Extended_Pictographic}|️|‍/gu, '')
    .replace(/\s+/g, ' ')
    .trim();
}

async function elevenlabs(path, init = {}) {
  let res;
  try {
    res = await fetch(API + path, { ...init, headers: { 'xi-api-key': store.s.settings.elKey, ...(init.headers || {}) } });
  } catch (e) {
    throw new Error('ElevenLabs injoignable (connexion ?)');
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const d = (await res.json()).detail;
      msg = typeof d === 'object' ? `${d.status || ''} ${d.message || ''}`.trim() : String(d || msg);
    } catch (e) { /* rien */ }
    if (res.status === 401 && /quota/i.test(msg)) msg = 'crédits du mois épuisés';
    else if (res.status === 401) msg = 'clé refusée';
    throw new Error('ElevenLabs : ' + msg);
  }
  return res;
}

export async function listVoices() {
  const data = await (await elevenlabs('/v1/voices')).json();
  return (data.voices || []).map((v) => ({ id: v.voice_id, name: v.name, category: v.category }));
}

export async function credits() {
  try {
    const d = await (await elevenlabs('/v1/user/subscription')).json();
    return { used: d.character_count, limit: d.character_limit };
  } catch (e) { return null; }
}

async function synthesize(text, speed) {
  const s = store.s.settings;
  const key = `${s.elVoice}|${s.elModel}|${speed.toFixed(2)}|${text}`;
  if (cache.has(key)) return cache.get(key);
  const body = { text, model_id: s.elModel || 'eleven_multilingual_v2' };
  if (Math.abs(speed - 1) > 0.01) body.voice_settings = { speed: Math.max(0.7, Math.min(1.2, speed)) };
  const res = await elevenlabs(`/v1/text-to-speech/${encodeURIComponent(s.elVoice)}?output_format=pcm_${RATE}`, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
  });
  const raw = await res.arrayBuffer();
  const pcm = new Int16Array(raw, 0, Math.floor(raw.byteLength / 2));
  const c = audioContext();
  const buffer = c.createBuffer(1, Math.max(1, pcm.length), RATE);
  const ch = buffer.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
  if (text.length <= 160) {
    cache.set(key, buffer);
    if (cache.size > 80) cache.delete(cache.keys().next().value);
  }
  return buffer;
}

// ------------------------------------------------------------ effet WebAudio
function impulse(c, rt60, predelay, damping) {
  const len = Math.floor(c.sampleRate * Math.max(0.2, rt60) * 1.1);
  const pre = Math.floor(c.sampleRate * predelay);
  const ir = c.createBuffer(1, len + pre, c.sampleRate);
  const d = ir.getChannelData(0);
  let seed = 7;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296 * 2 - 1; };
  let smooth = 0;
  let energy = 0;
  for (let i = 0; i < len; i++) {
    const t = i / c.sampleRate;
    const n = rnd();
    smooth = smooth * 0.75 + n * 0.25;
    const mix = Math.min(1, t / Math.max(rt60, 1e-3)) * damping;
    let v = ((1 - mix) * n + mix * smooth) * Math.exp(-6.9 * t / Math.max(rt60, 1e-3));
    if (i < c.sampleRate * 0.004) v *= i / (c.sampleRate * 0.004);
    d[pre + i] = v;
  }
  for (const [delay, gain] of [[0.011, 0.55], [0.019, -0.4], [0.027, 0.32], [0.041, 0.25]]) {
    const i = Math.floor(delay * c.sampleRate);
    if (i < len) d[pre + i] += gain;
  }
  for (let i = 0; i < d.length; i++) energy += d[i] * d[i];
  const norm = 1 / Math.sqrt(energy || 1);
  for (let i = 0; i < d.length; i++) d[i] *= norm;
  return ir;
}

/** Construit la chaîne d'effet : entrée → (égaliseur) → sec + chorus + peigne + réverbération → sortie. */
function effectChain(c, preset, amount) {
  const p = PRESETS[preset] || {};
  const a = Math.max(0, Math.min(1, amount));
  const input = c.createGain();
  const output = c.createGain();
  if (!Object.keys(p).length || a <= 0) { input.connect(output); return { input, output, tail: 0, stop: () => {} }; }
  const eqA = Math.sqrt(a);
  let node = input;
  const chain = (n) => { node.connect(n); node = n; };
  if (p.highpass) { const f = c.createBiquadFilter(); f.type = 'highpass'; f.frequency.value = p.highpass * eqA; f.Q.value = 0.7; chain(f); }
  if (p.warmth) { const f = c.createBiquadFilter(); f.type = 'peaking'; f.frequency.value = 300; f.Q.value = 0.9; f.gain.value = p.warmth * eqA; chain(f); }
  if (p.presence) { const f = c.createBiquadFilter(); f.type = 'peaking'; f.frequency.value = 3000; f.Q.value = 0.9; f.gain.value = p.presence * eqA; chain(f); }
  if (p.air) { const f = c.createBiquadFilter(); f.type = 'highshelf'; f.frequency.value = 7000; f.gain.value = p.air * eqA; chain(f); }
  const eq = node;
  const sum = c.createGain();
  eq.connect(sum); // voix sèche
  const oscs = [];
  const chorusMix = (p.chorus || 0) * a * 2;
  if (chorusMix > 0) {
    for (const [phaseRate, dMult] of [[1, 1], [1.37, 0.72]]) {
      const delay = c.createDelay(0.1);
      delay.delayTime.value = (p.chorusDelay || 0.015) * dMult;
      const lfo = c.createOscillator();
      lfo.frequency.value = (p.chorusRate || 0.3) * phaseRate;
      const depth = c.createGain();
      depth.gain.value = p.chorusDepth || 0.002;
      lfo.connect(depth).connect(delay.delayTime);
      const g = c.createGain();
      g.gain.value = chorusMix * 0.5;
      eq.connect(delay).connect(g).connect(sum);
      lfo.start();
      oscs.push(lfo);
    }
  }
  const combMix = (p.comb || 0) * a * 2;
  if (combMix > 0) {
    const d = c.createDelay(0.05);
    d.delayTime.value = p.combDelay || 0.004;
    const fb = c.createGain();
    fb.gain.value = Math.min(0.6, combMix);
    const g = c.createGain();
    g.gain.value = combMix;
    eq.connect(d); d.connect(fb).connect(d); d.connect(g).connect(sum);
  }
  const reverbMix = (p.reverb || 0) * a * 2;
  if (reverbMix > 0) {
    const conv = c.createConvolver();
    conv.normalize = false;
    conv.buffer = impulse(c, p.rt60 || 1, p.predelay || 0.02, p.damping || 0.5);
    const g = c.createGain();
    g.gain.value = reverbMix;
    sum.connect(conv).connect(g).connect(output);
  }
  // Volume ressenti proche de la voix brute.
  const comp = c.createGain();
  comp.gain.value = 1 / Math.sqrt(1 + chorusMix * 0.5 + combMix * 0.5 + reverbMix * reverbMix);
  sum.connect(comp).connect(output);
  output.gain.value = 1;
  return { input, output, tail: reverbMix > 0 ? Math.min((p.rt60 || 1) * 0.5, 0.8) : 0, stop: () => oscs.forEach((o) => { try { o.stop(); } catch (e) { /* rien */ } }) };
}

/** Dit `text` avec la voix ElevenLabs et l'effet choisi. Résout la promesse à la fin de la phrase. */
export async function speakCloud(text, volume = 1, overrides = {}) {
  const s = { ...store.s.settings, ...overrides };
  const c = audioContext();
  if (!c) throw new Error('WebAudio indisponible');
  if (c.state === 'suspended') await c.resume().catch(() => {});
  const buffer = await synthesize(spoken(text), Number(s.voiceRate) || 1);
  stopCloud();
  const src = c.createBufferSource();
  src.buffer = buffer;
  const fx = effectChain(c, s.voiceEffect || 'aucun', Number(s.voiceEffectAmount) || 0);
  const vol = c.createGain();
  vol.gain.value = volume;
  src.connect(fx.input);
  fx.output.connect(vol).connect(c.destination);
  return new Promise((resolve) => {
    const finish = () => { fx.stop(); if (current && current.src === src) current = null; resolve(); };
    src.onended = () => setTimeout(finish, fx.tail * 1000);
    current = { src, finish };
    src.start();
  });
}

export function stopCloud() {
  if (!current) return;
  const { src, finish } = current;
  current = null;
  src.onended = null;
  try { src.stop(); } catch (e) { /* déjà arrêté */ }
  finish();
}
