// Images « photo » générées pour la simulation : portraits des mannequins et vues des caméras.
// Ce sont ces images que Claude reçoit quand Nelly « regarde ».
import { PX_PER_M, store } from './state.js';
import { cameraSees, dist, rad } from './geometry.js';

const SKIN = '#e9c3a0';

function canvas(w, h) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  return [c, c.getContext('2d')];
}

export function colorName(hex) {
  const names = [
    ['rouge', [224, 72, 62]], ['bleu', [31, 111, 235]], ['bleu marine', [45, 59, 102]], ['vert', [61, 220, 151]],
    ['jaune', [244, 196, 48]], ['noir', [20, 20, 20]], ['blanc', [240, 240, 240]], ['gris', [110, 110, 110]],
    ['orange', [240, 140, 40]], ['violet', [150, 80, 200]], ['rose', [240, 120, 170]], ['marron', [120, 80, 50]], ['beige', [210, 190, 150]],
  ];
  const n = parseInt(String(hex).replace('#', ''), 16);
  const rgb = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  let best = names[0], bd = Infinity;
  for (const nm of names) {
    const d = nm[1].reduce((s, v, i) => s + (v - rgb[i]) ** 2, 0);
    if (d < bd) { bd = d; best = nm; }
  }
  return best[0];
}

export function outfitText(p) {
  const acc = p.accessory && p.accessory !== 'aucun' ? `, ${p.accessory === 'casquette' ? 'une casquette' : 'des lunettes'}` : '';
  return `haut ${colorName(p.top)}, pantalon ${colorName(p.bottom)}, cheveux ${colorName(p.hair)}${acc}`;
}

/** Portrait en pied d'un mannequin, comme pris par la caméra d'une tablette. */
export function portrait(person, variant = 0, bg = null) {
  const [c, g] = canvas(360, 480);
  const grad = g.createLinearGradient(0, 0, 0, 480);
  grad.addColorStop(0, bg || ['#d9d4cc', '#c9d6e3', '#e3d9c9'][variant % 3]);
  grad.addColorStop(1, '#8f8a82');
  g.fillStyle = grad;
  g.fillRect(0, 0, 360, 480);
  // Sol
  g.fillStyle = '#7a6a58';
  g.fillRect(0, 400, 360, 80);
  const cx = 180 + (variant % 3 - 1) * 18;
  // Jambes
  g.fillStyle = person.bottom;
  g.fillRect(cx - 38, 285, 32, 125);
  g.fillRect(cx + 6, 285, 32, 125);
  g.fillStyle = '#222';
  g.fillRect(cx - 42, 405, 40, 14);
  g.fillRect(cx + 4, 405, 40, 14);
  // Torse et bras
  g.fillStyle = person.top;
  roundRect(g, cx - 55, 160, 110, 135, 26);
  roundRect(g, cx - 80, 170, 28, 110, 14);
  roundRect(g, cx + 52, 170, 28, 110, 14);
  g.fillStyle = SKIN;
  g.beginPath(); g.arc(cx - 66, 288, 13, 0, Math.PI * 2); g.fill();
  g.beginPath(); g.arc(cx + 66, 288, 13, 0, Math.PI * 2); g.fill();
  // Cou et tête
  g.fillRect(cx - 12, 140, 24, 26);
  g.beginPath(); g.ellipse(cx, 105, 44, 52, 0, 0, Math.PI * 2); g.fill();
  // Cheveux
  g.fillStyle = person.hair;
  g.beginPath(); g.ellipse(cx, 72, 47, 28, 0, Math.PI, 0); g.fill();
  // Yeux et sourire
  g.fillStyle = '#222';
  g.beginPath(); g.arc(cx - 15, 102, 4, 0, Math.PI * 2); g.fill();
  g.beginPath(); g.arc(cx + 15, 102, 4, 0, Math.PI * 2); g.fill();
  g.strokeStyle = '#7a3b2e'; g.lineWidth = 3;
  g.beginPath(); g.arc(cx, 118, 14, 0.15 * Math.PI, 0.85 * Math.PI); g.stroke();
  if (person.accessory === 'lunettes') {
    g.strokeStyle = '#111'; g.lineWidth = 3;
    g.strokeRect(cx - 27, 93, 22, 17); g.strokeRect(cx + 5, 93, 22, 17);
    g.beginPath(); g.moveTo(cx - 5, 100); g.lineTo(cx + 5, 100); g.stroke();
  }
  if (person.accessory === 'casquette') {
    g.fillStyle = '#c0392b';
    g.beginPath(); g.ellipse(cx, 64, 48, 24, 0, Math.PI, 0); g.fill();
    g.fillRect(cx - 5, 58, 70, 10);
  }
  return c.toDataURL('image/jpeg', 0.85);
}

function roundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.fill();
}

/** Image de vidéosurveillance : vue de dessus de ce que couvre la caméra. */
export function cameraView(cam) {
  const [c, g] = canvas(640, 480);
  const r = cam.range * PX_PER_M;
  const cx = cam.x, cy = cam.y;
  // Zone couverte
  const minX = cx - r, minY = cy - r;
  const scale = 640 / (2 * r);
  g.fillStyle = '#1a1a1a';
  g.fillRect(0, 0, 640, 480);
  g.save();
  g.translate(0, (480 - 640) / 2);
  g.scale(scale, scale);
  g.translate(-minX, -minY);
  // Extérieur (jardin)
  g.fillStyle = '#3d5a2a';
  g.fillRect(minX, minY, 2 * r, 2 * r);
  for (const room of store.s.rooms) {
    const lit = room.light && room.light.on;
    g.fillStyle = lit ? mix('#cfc3ad', room.light.color, 0.35) : '#8d8578';
    g.fillRect(room.x, room.y, room.w, room.h);
    g.strokeStyle = '#2b2b2b';
    g.lineWidth = 6;
    g.strokeRect(room.x, room.y, room.w, room.h);
  }
  for (const p of store.s.people) {
    const seen = cameraSees(cam, p);
    if (!seen.visible) continue;
    // Silhouette vue de dessus : épaules (haut), tête (cheveux)
    g.save();
    g.translate(p.x, p.y);
    g.rotate(rad(p.facing));
    g.fillStyle = p.top;
    g.beginPath(); g.ellipse(0, 0, 9, 17, 0, 0, Math.PI * 2); g.fill();
    g.fillStyle = p.hair;
    g.beginPath(); g.arc(2, 0, 8, 0, Math.PI * 2); g.fill();
    if (p.accessory === 'casquette') { g.fillStyle = '#c0392b'; g.fillRect(6, -4, 8, 8); }
    g.restore();
  }
  g.restore();
  // Assombrit hors du champ
  g.save();
  g.translate(320, 240);
  g.fillStyle = 'rgba(0,0,0,0.72)';
  g.beginPath();
  g.rect(-320, -240, 640, 480);
  g.moveTo(0, 0);
  g.arc(0, 0, 400, rad(cam.angle + cam.fov / 2), rad(cam.angle - cam.fov / 2), true);
  g.closePath();
  g.fill('evenodd');
  g.restore();
  // Bandeau vidéosurveillance
  g.fillStyle = 'rgba(0,0,0,.55)';
  g.fillRect(0, 0, 640, 30);
  g.fillStyle = '#fff';
  g.font = '16px monospace';
  g.fillText(`${cam.name.toUpperCase()}  ${store.now().toLocaleString('fr-BE')}`, 10, 21);
  g.fillStyle = '#e33';
  g.beginPath(); g.arc(620, 15, 6, 0, Math.PI * 2); g.fill();
  return c.toDataURL('image/jpeg', 0.82);
}

function mix(a, b, t) {
  const pa = parseInt(a.slice(1), 16), pb = parseInt(b.slice(1), 16);
  const ch = (n, s) => (n >> s) & 255;
  const m = (s) => Math.round(ch(pa, s) * (1 - t) + ch(pb, s) * t);
  return `rgb(${m(16)},${m(8)},${m(0)})`;
}

/** Photo prise par la caméra frontale d'une tablette : la personne la plus proche devant le hub. */
export function hubPhoto(hub, preferredId = null) {
  let best = null, bd = Infinity;
  const preferred = preferredId && store.s.people.find((p) => p.id === preferredId);
  if (preferred && dist(preferred, hub) / PX_PER_M < 6) best = preferred;
  else for (const p of store.s.people) {
    const d = dist(p, hub) / PX_PER_M;
    if (d < 5 && d < bd) { best = p; bd = d; }
  }
  if (!best) {
    const [c, g] = canvas(360, 480);
    g.fillStyle = '#cfc8bd'; g.fillRect(0, 0, 360, 480);
    g.fillStyle = '#7a6a58'; g.fillRect(0, 400, 360, 80);
    g.fillStyle = '#555'; g.font = '20px sans-serif'; g.fillText('(pièce vide)', 120, 240);
    return { image: c.toDataURL('image/jpeg', 0.8), person: null };
  }
  return { image: portrait(best, 1), person: best };
}

export const b64 = (dataUrl) => String(dataUrl).split(',')[1] || '';
