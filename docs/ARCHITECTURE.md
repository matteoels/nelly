# Architecture

## Services (Docker)

| Service | Image | Rôle |
| --- | --- | --- |
| `core` | `nelly-core` | Serveur principal : cerveau (Claude), modules, automatisations, voix locale, panneau admin, application des hubs |
| `vision` | `nelly-vision` | Surveille les caméras Reolink, reconnaissance faciale locale |
| `caddy` | `caddy:2` | HTTPS local (certificats auto-signés) devant `core` |
| `updater` | `nelly-updater` | Mises à jour signées, sauvegarde, retour arrière |

## Dépôt

```
core/nelly/
  main.py            point d'entrée FastAPI
  app.py             conteneur des services
  config.py          variables d'environnement
  db.py              SQLite + migrations
  settings.py        réglages modifiables (panneau)
  events.py          bus d'événements
  hubs.py            connexions WebSocket des hubs, appairage
  assistant.py       requête d'un hub → identité → Claude → réponse
  identity.py        qui parle (voix, visiteur, visage, voix inconnue, hub, seul habitant)
  forms.py           formulaires sur l'écran des hubs, photos envoyées
  presence.py        qui est à la maison et où
  speech.py          faire parler un hub (volume selon le contexte)
  brain/             Claude ou IA compatible OpenAI (openai_compat.py) : prompt, conversations, outils
  modules/           registre + modules intégrés + modules personnalisés
  automations/       moteur d'automatisations, conditions, séquences
  voice/             VAD, mot d'activation, Whisper, synthèse (ElevenLabs / Pocket TTS / Piper), effets, empreinte vocale, arbitrage
  integrations/      Reolink (captures), Home Assistant, ntfy
  api/               routes admin, publiques, internes
  web/hub/           application de la tablette
  web/admin/         panneau d'administration
libs/nelly_common/   client Reolink partagé
vision/              service vision
updater/             service de mise à jour
deploy/              docker-compose, Caddyfile, install.sh, commande nelly
```

## Parcours d'une requête vocale

1. La tablette envoie le son du micro en continu (PCM 16 bits, 16 kHz, mono) par WebSocket.
2. `voice/audio.py` découpe le flux en phrases (détection de voix WebRTC).
3. Le début de chaque phrase est transcrit avec un petit modèle Whisper ; `voice/wakeword.py`
   cherche « Nelly » parmi les premiers mots.
4. Si plusieurs hubs ont entendu **la même phrase** (moins de 2 s d'écart et même texte compris),
   l'**arbitrage** garde celui qui l'a entendue le plus fort. Deux phrases différentes dites en
   même temps dans deux pièces sont traitées en parallèle, chacune sur son hub.
5. La phrase complète est transcrite avec le modèle principal.
6. `identity.py` détermine qui parle ; `assistant.py` construit le contexte (pièce, heure,
   chuchotement, personnes présentes) et appelle le cerveau.
7. `brain/brain.py` ouvre (ou reprend) la conversation de cette personne et appelle l'IA (Claude, ou Gemini/Groq/Ollama via `openai_compat.py`) avec
   les modules comme outils, en boucle jusqu'à la réponse finale.
8. La réponse est préparée pour l'oral (`voice/text.py`), découpée en phrases, synthétisée
   (ElevenLabs ou Pocket TTS, avec repli local automatique), colorée par l'effet choisi (`voice/effects.py`) et envoyée
   au hub avec un volume adapté. Chaque morceau est un message `speak` ; le hub les joue à la
   file, et seul le dernier porte `follow_up`. Le protocole n'a pas changé : un ancien hub
   les joue aussi à la suite.
9. Si la réponse est une question, le hub réécoute sans qu'il faille redire « Nelly ».

## Entrée du cerveau

```json
{
  "user": {"id": "matteo", "name": "Matteo", "role": "admin"},
  "room": "salon",
  "hub": "hub-salon",
  "message": "allume la télé",
  "env": {"time": "21:14", "night": false, "voice_level_db": -28.5, "whisper": false,
          "identity": {"method": "voix+visage", "confidence": "haute"}}
}
```

## Protocole WebSocket des hubs (`/ws/hub`)

Hub → serveur (JSON, sauf le son en binaire) :

| Message | Contenu |
| --- | --- |
| `hello` | `hub_id`, `token` (après appairage), `version`, `capabilities` |
| *(binaire)* | son du micro, PCM 16 bits 16 kHz mono |
| `ptt` | bouton « parler » touché |
| `text` | requête écrite |
| `playback_done` | fin de lecture d'une réponse |
| `stop` | bouton stop |
| `form_result` / `form_cancel` | réponse à un formulaire (`id`, `values`) |
| `capture_result` / `capture_error` | photo prise par la tablette (`id`, `ref` « upload:… ») |
| `mic`, `audio_blocked` | état du micro et du son |
| `event` | événement libre (`name`, `data`) |
| `pong` | réponse au ping |

Serveur → hub :

| Message | Contenu |
| --- | --- |
| `pairing` | code à 6 chiffres à afficher |
| `paired` | jeton du hub (à garder) |
| `welcome` | infos du hub, `server_version` (si différente de la page → rechargement) |
| `state` | `idle`, `listening`, `thinking` |
| `speak` | `text`, `audio` (WAV base64 ou vide → voix du navigateur), `volume`, `follow_up` |
| `sound` | `name` (`listen`, `chime`, `success`, `error`, `alarm`, `doorbell`, `notification`), `volume` |
| `display` | `view` (`text`, `card`, `list`, `image`, `camera`, `web`, `timer`, `enroll`, `clear`), `data`, `duration` |
| `transcript` | ce que Nelly a compris, et de qui |
| `form` / `form_close` | ouvrir un formulaire (`id`, `title`, `message`, `fields`, `submit_label`) / le fermer |
| `capture` | prendre une photo avec la caméra de la tablette (`id`, `countdown`, `facing` : `user` ou `environment`) |
| `set_volume`, `stop`, `reload`, `update`, `timer_cancel`, `hub_info`, `voice_ready`, `ping` | contrôle |

Les photos d'un formulaire sont envoyées en HTTP : `POST /api/hub/upload?hub_id=…&token=…`
(corps = l'image) → `{"ref": "upload:<id>"}`, puis référencées dans `form_result`.

Le hub met les phrases `speak` en file d'attente : une phrase dite avant un outil (« Je regarde… »)
n'est pas coupée par la réponse finale.

Un futur boîtier dédié (Raspberry Pi) n'a qu'à parler ce même protocole.

## Données (`/opt/nelly/data`)

| Chemin | Contenu |
| --- | --- |
| `nelly.db` | base SQLite (réglages, habitants, hubs, caméras, automatisations, conversations, mémoire) |
| `faces/<utilisateur>/` | photos de visages |
| `voices/<utilisateur>.npy` | empreintes vocales |
| `modules/<nom>/` | modules personnalisés |
| `models/` | modèles vocaux téléchargés |
| `snapshots/` | captures des caméras (7 jours) |
| `updater/` | état et demandes de l'updater |
