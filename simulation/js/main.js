// Point d'entrée du simulateur.
import { store } from './state.js';
import * as E from './engine.js';
import { renderMap, installInteractions, setOnSelect } from './render.js';
import { renderHeader, renderTablet, renderProps, renderTab, showTab, openSettings, openHelp } from './ui.js';

const $ = (s) => document.querySelector(s);
const rt = store.rt;
const HINTS = {
  select: '',
  room: 'Fais glisser sur la carte pour dessiner une pièce',
  hub: 'Clique où placer le Nelly Hub',
  camera: 'Clique où placer la caméra (puis tourne-la avec la poignée bleue)',
  person: 'Clique où placer la personne',
  delete: 'Clique sur un élément pour le supprimer',
};

// Outils
document.querySelectorAll('#tools button').forEach((b) => b.addEventListener('click', () => {
  rt.tool = b.dataset.tool;
  document.querySelectorAll('#tools button').forEach((x) => x.classList.toggle('active', x === b));
  $('#map-hint').textContent = HINTS[rt.tool];
}));

// Onglets
document.querySelectorAll('#tabs button').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));
$('#tablet-hub').addEventListener('change', (e) => { rt.tabletHub = e.target.value; renderTablet(); });
$('#btn-settings').addEventListener('click', openSettings);
$('#btn-help').addEventListener('click', openHelp);
$('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') $('#modal').classList.add('hidden'); });

setOnSelect(() => renderProps());

// Rafraîchissements
store.on((what) => {
  if (['map', 'people', 'hubs', 'presence', 'all', 'tick', 'users'].includes(what)) renderMap();
  if (['hubs', 'tick', 'all', 'map'].includes(what)) renderTablet();
  if (what === 'tick' || what === 'all') renderHeader();
  if (['all', 'users'].includes(what)) renderProps();
  if (what === 'all') renderTab(true);
  else if (what !== 'tick') renderTab(false, what);
  if (what === 'pipeline' && document.querySelector('#tabs button.active').dataset.tab !== 'pipeline') {
    document.querySelector('#tabs [data-tab="pipeline"]').textContent = '🧠 Nelly •';
  }
});
document.querySelector('#tabs [data-tab="pipeline"]').addEventListener('click', (e) => { e.target.textContent = '🧠 Nelly'; });

// Animation des ondes sonores et des bulles
function frame() {
  const now = Date.now();
  const active = (rt.fx || []).some((f) => now - f.at < 1400) || Object.values(rt.bubbles || {}).some((b) => b.until > now);
  if (active) renderMap();
  requestAnimationFrame(frame);
}

installInteractions();
renderHeader();
renderMap();
renderTablet();
showTab('talk');
E.start();
requestAnimationFrame(frame);
try {
  if (!localStorage.getItem('nelly-simulateur-aide')) { localStorage.setItem('nelly-simulateur-aide', '1'); openHelp(); }
} catch (e) { openHelp(); }
