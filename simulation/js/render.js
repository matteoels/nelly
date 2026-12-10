// Dessin de la maison (SVG) et interactions : déplacer, dessiner des pièces, placer, tourner.
import { store, WORLD, uid, PX_PER_M } from './state.js';
import * as geo from './geometry.js';
import * as E from './engine.js';

const NS = 'http://www.w3.org/2000/svg';
const svg = () => document.getElementById('map');
const rt = store.rt;
const SNAP = 10;
const snap = (v) => Math.round(v / SNAP) * SNAP;
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let drag = null;     // { kind, id, dx, dy, mode, moved, start }
let drawing = null;  // { x0, y0, x1, y1 }
export let onSelect = () => {};
export function setOnSelect(fn) { onSelect = fn; }

function lightFill(room) {
  if (!room.light || !room.light.on) return '#1a1e2a';
  const a = 0.18 + (room.light.brightness / 100) * 0.42;
  return hexA(room.light.color, a);
}
function hexA(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a.toFixed(2)})`;
}

const STATE_COLOR = { idle: '#3a4260', listening: '#7c9cff', thinking: '#c38bff', speaking: '#3ddc97' };

export function renderMap() {
  const el = svg();
  if (!el) return;
  el.setAttribute('viewBox', `0 0 ${WORLD.w} ${WORLD.h}`);
  const sel = rt.selected || {};
  const parts = [];
  parts.push('<defs>');
  for (const r of store.s.rooms) parts.push(`<clipPath id="clip-${r.id}"><rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}"/></clipPath>`);
  parts.push('</defs>');
  // Jardin + grille (1 carré = 1 m)
  parts.push(`<rect x="0" y="0" width="${WORLD.w}" height="${WORLD.h}" fill="#142017"/>`);
  let grid = '';
  for (let x = 0; x <= WORLD.w; x += PX_PER_M) grid += `M${x} 0V${WORLD.h}`;
  for (let y = 0; y <= WORLD.h; y += PX_PER_M) grid += `M0 ${y}H${WORLD.w}`;
  parts.push(`<path d="${grid}" stroke="#ffffff0d" stroke-width="1"/>`);
  parts.push(`<text x="${WORLD.w - 8}" y="${WORLD.h - 8}" text-anchor="end" class="label" style="font-size:11px;fill:#8b93a7">1 carreau = 1 m · extérieur = jardin</text>`);

  // Pièces
  for (const r of store.s.rooms) {
    const s = sel.kind === 'room' && sel.id === r.id;
    parts.push(`<g class="room" data-kind="room" data-id="${r.id}">
      <rect class="floor ${s ? 'sel' : ''}" x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" fill="${lightFill(r)}"/>
      <text x="${r.x + 10}" y="${r.y + 22}">${esc(r.name)}</text>
      ${r.light && r.light.on ? `<text class="sub" x="${r.x + 10}" y="${r.y + 38}">💡 ${r.light.brightness}%</text>` : ''}
      ${s ? `<circle class="handle" data-handle="resize" cx="${r.x + r.w}" cy="${r.y + r.h}" r="8"/>` : ''}
    </g>`);
  }

  // Champs de vision des caméras
  for (const c of store.s.cameras) {
    const room = geo.roomAt(c);
    const seen = Object.values(rt.cameraSeen[c.id] || {});
    const cls = seen.some((x) => x.kind === 'unknown') ? 'alert' : seen.some((x) => x.kind === 'known') ? 'known' : '';
    parts.push(`<polygon class="fov ${cls}" points="${geo.fovPolygon(c)}" ${room ? `clip-path="url(#clip-${room.id})"` : ''}/>`);
  }

  // Liens son → hubs (5 s après une phrase)
  const now = Date.now();
  rt.fx = (rt.fx || []).filter((f) => now - f.at < (f.type === 'wave' ? 1300 : 6000));
  for (const f of rt.fx) {
    if (f.type === 'wave') {
      const k = Math.min(1, (now - f.at) / 1300);
      for (const d of [0, 0.3]) {
        const kk = Math.max(0, k - d);
        if (kk > 0) parts.push(`<circle class="wave" cx="${f.x}" cy="${f.y}" r="${(10 + kk * 170).toFixed(1)}" opacity="${(1 - kk).toFixed(2)}"/>`);
      }
    }
    if (f.type === 'links') {
      for (const l of f.links) {
        const h = store.hub(l.hubId);
        if (!h) continue;
        const cls = l.hubId === f.winner ? 'win' : l.ok ? 'heard' : 'lost';
        parts.push(`<line class="link ${cls}" x1="${f.from.x}" y1="${f.from.y}" x2="${h.x}" y2="${h.y}"/>`);
        parts.push(`<text class="label" x="${(f.from.x + h.x) / 2}" y="${(f.from.y + h.y) / 2 - 4}" text-anchor="middle" style="font-size:11px">${l.level.toFixed(0)} dB</text>`);
      }
    }
  }

  // Caméras
  for (const c of store.s.cameras) {
    const s = sel.kind === 'camera' && sel.id === c.id;
    const a = geo.rad(c.angle);
    const hx = c.x + Math.cos(a) * 34, hy = c.y + Math.sin(a) * 34;
    parts.push(`<g data-kind="camera" data-id="${c.id}" style="cursor:move">
      <line x1="${c.x}" y1="${c.y}" x2="${c.x + Math.cos(a) * 16}" y2="${c.y + Math.sin(a) * 16}" stroke="#ffd34d" stroke-width="5" stroke-linecap="round"/>
      <circle cx="${c.x}" cy="${c.y}" r="9" fill="#2a2f40" stroke="${s ? '#7c9cff' : '#ffd34d'}" stroke-width="${s ? 3 : 2}"/>
      <text class="label" x="${c.x}" y="${c.y - 14}" text-anchor="middle">📷 ${esc(c.name.replace(/^Caméra /i, ''))}</text>
      ${s ? `<circle class="handle" data-handle="rotate" cx="${hx}" cy="${hy}" r="8"/>` : ''}
    </g>`);
  }

  // Hubs
  for (const h of store.s.hubs) {
    const s = sel.kind === 'hub' && sel.id === h.id;
    const st = h.online ? (rt.hubState[h.id] || 'idle') : 'off';
    const color = h.online ? STATE_COLOR[st] : '#552222';
    parts.push(`<g data-kind="hub" data-id="${h.id}" style="cursor:move">
      ${st === 'listening' ? `<circle cx="${h.x}" cy="${h.y}" r="22" class="hub-ring" stroke="#7c9cff"><animate attributeName="r" values="16;28;16" dur="1.2s" repeatCount="indefinite"/></circle>` : ''}
      ${st === 'speaking' ? `<circle cx="${h.x}" cy="${h.y}" r="20" class="hub-ring" stroke="#3ddc97" opacity=".7"><animate attributeName="r" values="16;24;16" dur=".5s" repeatCount="indefinite"/></circle>` : ''}
      <rect x="${h.x - 15}" y="${h.y - 11}" width="30" height="22" rx="4" fill="#0b0d12" stroke="${s ? '#7c9cff' : '#8b93a7'}" stroke-width="${s ? 3 : 1.5}"/>
      <rect x="${h.x - 11}" y="${h.y - 7}" width="22" height="14" rx="2" fill="${color}"/>
      <text class="label" x="${h.x}" y="${h.y + 25}" text-anchor="middle">📟 ${esc(h.name.replace(/^Hub /i, ''))}</text>
    </g>`);
  }

  // Personnes (mannequins)
  for (const p of store.s.people) {
    const s = sel.kind === 'person' && sel.id === p.id;
    const speaker = rt.speakerId === p.id;
    const user = store.userOfPerson(p.id);
    const a = geo.rad(p.facing);
    const hx = p.x + Math.cos(a) * 34, hy = p.y + Math.sin(a) * 34;
    const tag = user ? (user.role === 'guest' ? '🧳' : '🏠') : '❔';
    parts.push(`<g data-kind="person" data-id="${p.id}" style="cursor:grab">
      ${speaker ? `<circle cx="${p.x}" cy="${p.y}" r="22" fill="none" stroke="#7c9cff" stroke-width="2" stroke-dasharray="4 3"/>` : ''}
      <g transform="translate(${p.x} ${p.y}) rotate(${p.facing})">
        <ellipse cx="0" cy="0" rx="10" ry="17" fill="${p.top}" stroke="${s ? '#7c9cff' : '#0b0d12'}" stroke-width="${s ? 3 : 1.5}"/>
        <circle cx="2" cy="0" r="8.5" fill="#e9c3a0" stroke="#0b0d12" stroke-width="1"/>
        <path d="M-6 -6 A8.5 8.5 0 0 1 -6 6 Z" fill="${p.hair}"/>
        <path d="M9 -3 L15 0 L9 3 Z" fill="#e9c3a0" stroke="#0b0d12" stroke-width=".8"/>
      </g>
      <text class="label" x="${p.x}" y="${p.y + 31}" text-anchor="middle">${tag} ${esc(p.name)}</text>
      ${s ? `<circle class="handle" data-handle="rotate" cx="${hx}" cy="${hy}" r="7"/>` : ''}
    </g>`);
    const b = (rt.bubbles || {})[p.id];
    if (b && b.until > now) {
      const text = b.text.length > 46 ? b.text.slice(0, 44) + '…' : b.text;
      const w = Math.min(320, 14 + text.length * 6.4);
      parts.push(`<g class="bubble" transform="translate(${Math.min(WORLD.w - w - 4, Math.max(4, p.x - w / 2))} ${p.y - 58})"><rect width="${w}" height="24" rx="8"/><text x="8" y="16">${esc(text)}</text></g>`);
    }
  }

  if (drawing) {
    const x = Math.min(drawing.x0, drawing.x1), y = Math.min(drawing.y0, drawing.y1);
    parts.push(`<rect x="${x}" y="${y}" width="${Math.abs(drawing.x1 - drawing.x0)}" height="${Math.abs(drawing.y1 - drawing.y0)}" fill="#7c9cff22" stroke="#7c9cff" stroke-dasharray="6 4" stroke-width="2"/>`);
  }
  el.innerHTML = parts.join('');
}

// ------------------------------------------------------------------ interactions
function point(ev) {
  const el = svg();
  const pt = el.createSVGPoint();
  pt.x = ev.clientX; pt.y = ev.clientY;
  const p = pt.matrixTransform(el.getScreenCTM().inverse());
  return { x: Math.max(0, Math.min(WORLD.w, p.x)), y: Math.max(0, Math.min(WORLD.h, p.y)) };
}

function objectOf(kind, id) {
  return { room: store.room, hub: store.hub, camera: store.camera, person: store.person }[kind].call(store, id);
}

export function installInteractions() {
  const el = svg();
  el.addEventListener('pointerdown', (ev) => {
    const p = point(ev);
    const target = ev.target.closest('[data-kind]');
    const handle = ev.target.dataset && ev.target.dataset.handle;
    const tool = rt.tool;
    el.setPointerCapture(ev.pointerId);

    if (tool === 'room') { drawing = { x0: snap(p.x), y0: snap(p.y), x1: snap(p.x), y1: snap(p.y) }; return; }
    if (tool === 'hub' || tool === 'camera' || tool === 'person') { place(tool, p); return; }
    if (tool === 'delete') { if (target) remove(target.dataset.kind, target.dataset.id); return; }

    if (!target) { rt.selected = null; onSelect(null); renderMap(); return; }
    const kind = target.dataset.kind, id = target.dataset.id;
    // Les personnes et objets passent devant les pièces : priorité aux petits éléments.
    const obj = objectOf(kind, id);
    if (!obj) return;
    rt.selected = { kind, id };
    if (kind === 'person') rt.speakerId = id;
    drag = { kind, id, dx: p.x - obj.x, dy: p.y - obj.y, mode: handle || 'move', moved: false };
    onSelect(rt.selected);
    renderMap();
  });

  el.addEventListener('pointermove', (ev) => {
    const p = point(ev);
    if (drawing) { drawing.x1 = snap(p.x); drawing.y1 = snap(p.y); renderMap(); return; }
    if (!drag) return;
    const obj = objectOf(drag.kind, drag.id);
    if (!obj) return;
    drag.moved = true;
    if (drag.mode === 'rotate') {
      const ang = Math.round(geo.angleTo(obj, p) / 5) * 5;
      if (drag.kind === 'camera') obj.angle = ang; else obj.facing = ang;
    } else if (drag.mode === 'resize') {
      obj.w = Math.max(60, snap(p.x - obj.x));
      obj.h = Math.max(60, snap(p.y - obj.y));
    } else {
      const nx = drag.kind === 'person' ? Math.round(p.x - drag.dx) : snap(p.x - drag.dx);
      const ny = drag.kind === 'person' ? Math.round(p.y - drag.dy) : snap(p.y - drag.dy);
      if (drag.kind === 'person') {
        // On regarde là où on marche.
        drag.trail = drag.trail || { x: obj.x, y: obj.y };
        if (Math.hypot(nx - drag.trail.x, ny - drag.trail.y) > 14) {
          obj.facing = Math.round(geo.angleTo(drag.trail, { x: nx, y: ny }) / 5) * 5;
          drag.trail = { x: nx, y: ny };
        }
      }
      obj.x = nx;
      obj.y = ny;
    }
    renderMap();
  });

  const end = () => {
    if (drawing) {
      const x = Math.min(drawing.x0, drawing.x1), y = Math.min(drawing.y0, drawing.y1);
      const w = Math.abs(drawing.x1 - drawing.x0), h = Math.abs(drawing.y1 - drawing.y0);
      drawing = null;
      if (w >= 60 && h >= 60) {
        const name = prompt('Nom de la pièce ?', `Pièce ${store.s.rooms.length + 1}`);
        if (name) {
          const r = { id: uid('r'), name: name.trim(), x, y, w, h, light: { on: false, color: '#ffd27a', brightness: 80 } };
          store.s.rooms.push(r);
          rt.selected = { kind: 'room', id: r.id };
          onSelect(rt.selected);
        }
      } else E.toast('Fais glisser pour dessiner une pièce (au moins 1,5 m × 1,5 m).');
      store.changed('map');
      return;
    }
    if (drag) {
      if (drag.moved) store.changed(drag.kind === 'person' ? 'people' : 'map');
      drag = null;
    }
  };
  el.addEventListener('pointerup', end);
  el.addEventListener('pointercancel', end);
}

function place(kind, p) {
  const x = snap(p.x), y = snap(p.y);
  let obj;
  if (kind === 'hub') {
    const room = geo.roomAt({ x, y });
    obj = { id: uid('hub'), name: `Hub ${room ? room.name.toLowerCase() : store.s.hubs.length + 1}`, x, y, volume: 0.8, online: true };
    store.s.hubs.push(obj);
  } else if (kind === 'camera') {
    const room = geo.roomAt({ x, y });
    obj = { id: uid('cam'), name: `Caméra ${room ? room.name.toLowerCase() : 'jardin'}`, x, y, angle: 45, fov: 90, range: 7 };
    store.s.cameras.push(obj);
  } else {
    const palette = ['#e0483e', '#1f6feb', '#3ddc97', '#f4c430', '#b06bff', '#ff9f40', '#eeeeee'];
    const name = prompt('Prénom de cette personne (mannequin) ?', `Personne ${store.s.people.length + 1}`);
    if (!name) return;
    obj = { id: uid('p'), name: name.trim(), x: Math.round(p.x), y: Math.round(p.y), facing: -90,
      top: palette[store.s.people.length % palette.length], bottom: '#2d3b66', hair: '#3a2a1e', accessory: 'aucun' };
    store.s.people.push(obj);
    rt.speakerId = obj.id;
  }
  rt.selected = { kind, id: obj.id };
  rt.tool = 'select';
  document.querySelectorAll('#tools button').forEach((b) => b.classList.toggle('active', b.dataset.tool === 'select'));
  onSelect(rt.selected);
  store.changed(kind === 'person' ? 'people' : 'map');
}

export function remove(kind, id) {
  if (kind === 'room' && !confirm('Supprimer cette pièce ?')) return;
  const key = { room: 'rooms', hub: 'hubs', camera: 'cameras', person: 'people' }[kind];
  store.s[key] = store.s[key].filter((o) => o.id !== id);
  if (kind === 'person') store.s.users.forEach((u) => { if (u.personId === id) u.personId = null; });
  if (rt.selected && rt.selected.id === id) { rt.selected = null; onSelect(null); }
  store.changed(kind === 'person' ? 'people' : 'map');
}
