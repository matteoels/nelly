// IA « compatible OpenAI » (Gemini gratuit, Groq, OpenRouter…) : même traduction que le vrai serveur
// (core/nelly/brain/openai_compat.py). Le simulateur parle « façon Claude » ; on traduit dans les deux sens.
import { store } from './state.js';

export const PRESETS = {
  gemini: { name: 'Google Gemini (gratuit)', baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/', model: 'gemini-3.8-flash', keyUrl: 'https://aistudio.google.com/apikey' },
  groq: { name: 'Groq (gratuit)', baseUrl: 'https://api.groq.com/openai/v1', model: 'llama-3.3-70b-versatile', keyUrl: 'https://console.groq.com/keys' },
  openrouter: { name: 'OpenRouter (modèles gratuits)', baseUrl: 'https://openrouter.ai/api/v1', model: 'openrouter/free', keyUrl: 'https://openrouter.ai/settings/keys' },
};

const GEMINI_KEYS = new Set(['type', 'description', 'properties', 'required', 'items', 'enum', 'format', 'nullable']);
const base = () => (store.s.settings.llmBaseUrl || '').trim().replace(/\/+$/, '') + '/';
const isGemini = () => base().includes('generativelanguage.googleapis.com');

function isFreeForm(s) {
  if (!s || typeof s !== 'object') return true;
  if (s.type === 'object' && !(s.properties && Object.keys(s.properties).length)) return true;
  if (s.type === 'array') return !s.items || isFreeForm(s.items);
  return false;
}

/** Schéma simplifié pour Gemini ; les objets « libres » deviennent du texte JSON (redécodé ensuite). */
export function sanitize(schema, strict) {
  const paths = [];
  if (!strict) return { schema: JSON.parse(JSON.stringify(schema)), paths };
  const clean = (s, p) => {
    let t = s.type;
    if (Array.isArray(t)) t = t.find((x) => x !== 'null') || 'string';
    if (p.length && isFreeForm({ ...s, type: t })) {
      paths.push(p);
      return { type: 'string', description: `${s.description || ''} (Format : ${t === 'array' ? 'liste' : 'objet'} JSON écrit comme du texte.)`.trim() };
    }
    const out = {};
    for (const [k, v] of Object.entries(s)) if (GEMINI_KEYS.has(k)) out[k] = v;
    out.type = t || 'string';
    if (out.enum) out.enum = out.enum.map(String);
    if (out.type === 'object') {
      out.properties = {};
      for (const [k, v] of Object.entries(s.properties || {})) out.properties[k] = clean(v, [...p, k]);
      out.required = (s.required || []).filter((r) => r in out.properties);
      if (!out.required.length) delete out.required;
    }
    if (out.type === 'array' && s.items) out.items = clean(s.items, [...p, '*']);
    return out;
  };
  const out = clean(schema, []);
  if (out.type === 'object' && !Object.keys(out.properties || {}).length) return { schema: null, paths };
  return { schema: out, paths };
}

function decode(args, paths) {
  for (const p of paths || []) {
    if (p.includes('*')) continue;
    let node = args;
    for (const k of p.slice(0, -1)) node = node && typeof node === 'object' ? node[k] : null;
    const last = p[p.length - 1];
    if (node && typeof node[last] === 'string' && /^\s*[[{]/.test(node[last])) {
      try { node[last] = JSON.parse(node[last]); } catch (e) { /* on garde le texte */ }
    }
  }
  return args;
}

const textOf = (content) => (typeof content === 'string' ? content : (content || []).filter((b) => b.type === 'text').map((b) => b.text).filter(Boolean).join('\n'));
const imagePart = (b) => (b.source && b.source.data ? { type: 'image_url', image_url: { url: `data:${b.source.media_type || 'image/jpeg'};base64,${b.source.data}` } } : null);

function toMessages(system, messages) {
  const out = [];
  const sys = typeof system === 'string' ? system : textOf(system);
  if (sys) out.push({ role: 'system', content: sys });
  for (const m of messages) {
    if (typeof m.content === 'string') { out.push({ role: m.role, content: m.content }); continue; }
    if (m.role === 'assistant') {
      const item = { role: 'assistant' };
      const text = textOf(m.content);
      const calls = m.content.filter((b) => b.type === 'tool_use').map((b) => ({ id: b.id, type: 'function', function: { name: b.name, arguments: JSON.stringify(b.input || {}) }, ...(b._extra || {}) }));
      if (text) item.content = text;
      if (calls.length) item.tool_calls = calls;
      if (!text && !calls.length) item.content = '';
      out.push(item);
      continue;
    }
    const images = [];
    const parts = [];
    for (const b of m.content) {
      if (b.type === 'tool_result') {
        let text = typeof b.content === 'string' ? b.content : textOf(b.content);
        if (Array.isArray(b.content)) images.push(...b.content.filter((x) => x.type === 'image').map(imagePart).filter(Boolean));
        if (b.is_error) text = 'ERREUR : ' + (text || '');
        out.push({ role: 'tool', tool_call_id: b.tool_use_id, content: text || 'ok' });
      } else if (b.type === 'text') parts.push({ type: 'text', text: b.text });
      else if (b.type === 'image') { const p = imagePart(b); if (p) parts.push(p); }
    }
    if (images.length) parts.unshift({ type: 'text', text: "Image(s) renvoyée(s) par l'outil :" }, ...images);
    if (parts.length) out.push({ role: 'user', content: parts.every((p) => p.type === 'text') ? parts.map((p) => p.text).join('\n') : parts });
  }
  return out;
}

function toTools(tools, strict) {
  const out = [];
  const fields = {};
  for (const t of tools || []) {
    if (!t.input_schema) continue;
    const { schema, paths } = sanitize(t.input_schema, strict);
    const fn = { name: t.name, description: (t.description || '').slice(0, 1000) };
    if (schema) fn.parameters = schema;
    else if (!strict) fn.parameters = { type: 'object', properties: {} };
    out.push({ type: 'function', function: fn });
    if (paths.length) fields[t.name] = paths;
  }
  return { tools: out, fields };
}

function fromResponse(data, fields) {
  const choice = (data.choices || [])[0];
  if (!choice) throw new Error((data.error && data.error.message) || "Réponse vide de l'IA");
  const msg = choice.message || {};
  const content = [];
  let text = msg.content;
  if (Array.isArray(text)) text = text.map((p) => p.text || '').join('');
  if (text && text.trim()) content.push({ type: 'text', text: text.trim() });
  for (const call of msg.tool_calls || []) {
    const fn = call.function || {};
    let args = {};
    try { args = typeof fn.arguments === 'string' ? JSON.parse(fn.arguments || '{}') : (fn.arguments || {}); } catch (e) { args = {}; }
    if (!args || typeof args !== 'object' || Array.isArray(args)) args = {};
    const extra = Object.fromEntries(Object.entries(call).filter(([k]) => !['id', 'type', 'function', 'index'].includes(k)));
    const block = { type: 'tool_use', id: call.id || 'call_' + Math.random().toString(36).slice(2, 10), name: fn.name || '', input: decode(args, fields[fn.name]) };
    if (Object.keys(extra).length) block._extra = extra;
    content.push(block);
  }
  const hasTools = content.some((b) => b.type === 'tool_use');
  return { content, stop_reason: hasTools ? 'tool_use' : choice.finish_reason === 'length' ? 'max_tokens' : 'end_turn' };
}

async function request(method, path, body) {
  const s = store.s.settings;
  const headers = { 'content-type': 'application/json' };
  if (s.llmKey) headers.authorization = `Bearer ${s.llmKey}`;
  let res;
  try {
    res = await fetch(base() + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch (e) {
    throw new Error("Impossible de joindre l'IA (connexion, ou le navigateur bloque cette adresse).");
  }
  let data = await res.json().catch(() => ({}));
  if (Array.isArray(data)) data = data[0] || {};
  if (!res.ok) {
    const err = data.error;
    const msg = (err && (err.message || err)) || `HTTP ${res.status}`;
    if (res.status === 401 || res.status === 403) throw new Error("Clé de l'IA refusée. Vérifie-la dans les Réglages.");
    if (res.status === 404) throw new Error(`Modèle introuvable (${s.llmModel}). Choisis-en un autre dans les Réglages.`);
    if (res.status === 429) throw new Error('Limite gratuite atteinte pour le moment : réessaie dans une minute.');
    throw new Error(String(msg).slice(0, 200));
  }
  return data;
}

/** Même signature que l'appel à Claude : body = { model, max_tokens, system, tools, messages }. */
export async function callCompat(body) {
  const { tools, fields } = toTools(body.tools, isGemini());
  const req = { model: body.model, messages: toMessages(body.system, body.messages), max_tokens: Math.max(body.max_tokens || 0, 8192) };
  if (tools.length) req.tools = tools;
  return fromResponse(await request('POST', 'chat/completions', req), fields);
}

export async function listCompatModels() {
  const data = await request('GET', 'models');
  return (data.data || data.models || []).map((m) => String(m.id || m.name || '').replace(/^models\//, '')).filter(Boolean);
}
