// Géométrie de la maison : pièces, murs, son, champ de vision des caméras.
import { PX_PER_M, store } from './state.js';

export const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
export const meters = (px) => px / PX_PER_M;
export const deg = (rad) => (rad * 180) / Math.PI;
export const rad = (d) => (d * Math.PI) / 180;

export function angleTo(from, to) {
  return deg(Math.atan2(to.y - from.y, to.x - from.x));
}

export function angleDiff(a, b) {
  let d = ((a - b) % 360 + 540) % 360 - 180;
  return Math.abs(d);
}

export function inRect(p, r) {
  return p.x >= r.x && p.x <= r.x + r.w && p.y >= r.y && p.y <= r.y + r.h;
}

/** Pièce qui contient le point (la plus petite si plusieurs se chevauchent). */
export function roomAt(p) {
  const rooms = store.s.rooms.filter((r) => inRect(p, r)).sort((a, b) => a.w * a.h - b.w * b.h);
  return rooms[0] || null;
}

function segmentsIntersect(p1, p2, p3, p4) {
  const d = (p4.y - p3.y) * (p2.x - p1.x) - (p4.x - p3.x) * (p2.y - p1.y);
  if (d === 0) return false;
  const ua = ((p4.x - p3.x) * (p1.y - p3.y) - (p4.y - p3.y) * (p1.x - p3.x)) / d;
  const ub = ((p2.x - p1.x) * (p1.y - p3.y) - (p2.y - p1.y) * (p1.x - p3.x)) / d;
  return ua > 0.001 && ua < 0.999 && ub >= 0 && ub <= 1;
}

/** Nombre de murs traversés entre deux points (les murs mitoyens comptent une fois). */
export function wallsBetween(a, b) {
  const seen = new Set();
  let count = 0;
  for (const r of store.s.rooms) {
    const edges = [
      [{ x: r.x, y: r.y }, { x: r.x + r.w, y: r.y }],
      [{ x: r.x + r.w, y: r.y }, { x: r.x + r.w, y: r.y + r.h }],
      [{ x: r.x, y: r.y + r.h }, { x: r.x + r.w, y: r.y + r.h }],
      [{ x: r.x, y: r.y }, { x: r.x, y: r.y + r.h }],
    ];
    for (const [p, q] of edges) {
      if (!segmentsIntersect(a, b, p, q)) continue;
      // Point de croisement arrondi : deux pièces collées partagent le même mur.
      const t = crossing(a, b, p, q);
      const key = `${Math.round(t.x / 6)}:${Math.round(t.y / 6)}`;
      if (!seen.has(key)) { seen.add(key); count++; }
    }
  }
  return count;
}

function crossing(p1, p2, p3, p4) {
  const d = (p4.y - p3.y) * (p2.x - p1.x) - (p4.x - p3.x) * (p2.y - p1.y);
  const ua = ((p4.x - p3.x) * (p1.y - p3.y) - (p4.y - p3.y) * (p1.x - p3.x)) / d;
  return { x: p1.x + ua * (p2.x - p1.x), y: p1.y + ua * (p2.y - p1.y) };
}

/**
 * Niveau sonore (dBFS) d'une voix entendue par un hub.
 * Voix normale ≈ -20 dBFS à 1 m, chuchotement ≈ -40. On perd 20·log10(distance) et ~10 dB par mur.
 */
export function soundLevel(speaker, hub, whisper) {
  const d = Math.max(0.5, meters(dist(speaker, hub)));
  const walls = wallsBetween(speaker, hub);
  const base = whisper ? -40 : -20;
  return { level: base - 20 * Math.log10(d) - 10 * walls, walls, distance: d };
}

export const HEARING_THRESHOLD = -52; // dBFS minimum pour comprendre « Nelly »

/** La caméra voit-elle cette personne ? Et voit-elle son visage ? */
export function cameraSees(cam, person) {
  const d = meters(dist(cam, person));
  if (d > cam.range) return { visible: false };
  const bearing = angleTo(cam, person);
  if (angleDiff(bearing, cam.angle) > cam.fov / 2) return { visible: false };
  if (wallsBetween(cam, person) > 0) return { visible: false };
  // Le visage est visible si la personne regarde à peu près vers la caméra.
  const toCam = angleTo(person, cam);
  const faceVisible = angleDiff(person.facing, toCam) < 80 && d < cam.range * 0.85;
  return { visible: true, faceVisible, distance: d };
}

/** Points du cône de vision (pour le dessin). */
export function fovPolygon(cam, steps = 24) {
  const pts = [[cam.x, cam.y]];
  const r = cam.range * PX_PER_M;
  for (let i = 0; i <= steps; i++) {
    const a = rad(cam.angle - cam.fov / 2 + (cam.fov * i) / steps);
    pts.push([cam.x + Math.cos(a) * r, cam.y + Math.sin(a) * r]);
  }
  return pts.map((p) => p.map((v) => v.toFixed(1)).join(',')).join(' ');
}

export function insideHouse(p) {
  return !!roomAt(p);
}
