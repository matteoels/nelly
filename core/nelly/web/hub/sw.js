// Service worker minimal : rend le hub installable sur l'écran d'accueil.
// Aucune mise en cache : le hub doit toujours charger la version du serveur.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => { /* passe-plat : réseau uniquement */ });
