# Nelly — l'assistante de la maison

Nelly est une assistante vocale façon « Jarvis » qui tourne **chez toi**, sur un PC allumé
24 h/24. Elle utilise Claude (API Anthropic) comme cerveau, et des **Nelly Hubs** (des tablettes
pour commencer) dans chaque pièce comme oreilles, bouche et écran.

> « Nelly, affiche la caméra de l'entrée. »
> « Nelly, envoie-moi une notif dès qu'une personne inconnue entre dans la maison. »
> « Nelly, quand je rentre, dis-moi bienvenue. »

## Ce qu'elle sait faire

| Domaine | Détails |
| --- | --- |
| **Écouter** | Mot d'activation « Nelly » détecté en local, transcription en local (Whisper), on peut dire « Nelly, allume la télé » d'une traite |
| **Choisir le bon hub** | Si plusieurs tablettes entendent, c'est celle qui a le mieux entendu qui répond |
| **Reconnaître qui parle** | Empreinte vocale + visages vus par les caméras dans la pièce |
| **Faire connaissance** | Une voix ou un visage inconnu ? « Bonjour ! Je ne crois pas qu'on se connaît… » : Nelly demande qui c'est et retient la personne comme invitée |
| **Poser des questions** | Si la demande est floue, Nelly demande une précision ; le hub réécoute sans redire « Nelly » |
| **Voir** | Les caméras Reolink, et la caméra de la tablette : « tu penses quoi de mon outfit ? » |
| **Formulaires** | Quand la voix ne suffit pas (lien, date, couleur, photo…), un formulaire s'ouvre sur la tablette |
| **Comprendre le contexte** | Heure, pièce, qui est là, chuchotement : la nuit ou si tu chuchotes, elle répond tout bas |
| **Parler** | Voix d'IA de qualité studio (ElevenLabs, voix créée par Voice Design) ou voix naturelle calculée en local (Pocket TTS de Kyutai), effet « IA de vaisseau » réglable, volume adapté automatiquement |
| **Cerveau au choix** | Claude, ou une IA gratuite pour tester (Google Gemini, Groq, OpenRouter, Ollama sur le PC) |
| **Afficher** | Cartes, listes, images, caméras en direct, minuteurs, textes sur l'écran des hubs |
| **Voir** | Caméras Reolink : détection de personnes, reconnaissance faciale locale, « regarde dans le jardin » |
| **Agir** | Notifications sur téléphone (ntfy), appareils via Home Assistant (TV, lumières, enceintes…) |
| **Automatiser** | Automatisations créées en parlant, exécutées par le serveur sans appeler l'IA |
| **Scripts** | Nelly compose des séquences d'actions et de conditions avec ses modules |
| **Créer des modules** | Nelly peut écrire un nouveau module ; il ne s'active qu'après ton accord |
| **Se souvenir** | Une conversation par personne, et une mémoire durable (maison + chaque habitant) |
| **Se mettre à jour** | Un `git tag` → toute la maison se met à jour seule, avec retour arrière automatique |

## Architecture en bref

```
                 GitHub (versions signées)          API Claude
                          │                              ▲
                          ▼                              │ texte seulement
 ┌──────────────── PC serveur (Docker) ───────────────────────────────┐
 │  updater ──▶  core (cerveau, modules, automatisations, voix, admin) │
 │                 ▲        ▲                                         │
 │        vision ──┘        │ WebSocket (son, affichage, actions)     │
 │   (caméras Reolink)      │                                         │
 │                 caddy (HTTPS local)                                │
 └──────────────────────────┼─────────────────────────────────────────┘
                            ▼
            Nelly Hub salon · Nelly Hub cuisine · …  (tablettes)
```

Règle d'or : **les hubs sont simples, le serveur est intelligent.** La tablette ne fait qu'ouvrir
une page servie par le serveur : mettre à jour le serveur met à jour toutes les tablettes.

## Simulateur en ligne

**👉 https://matteoels.github.io/nelly/** — une maison virtuelle vue de dessus pour essayer Nelly
sans matériel : dessine les pièces, place les hubs et les caméras (avec leur angle de vision),
déplace des mannequins, fais-les parler et regarde chaque étape (son capté par chaque hub,
arbitrage, identification, outils utilisés par Claude). Avec ta clé API, c'est le vrai Claude
qui répond ; sans clé, un mode démo. Code dans [`simulation/`](simulation/).

## Installation rapide

Sur le PC Ubuntu :

```bash
curl -fsSL https://raw.githubusercontent.com/matteoels/nelly/main/deploy/install.sh | sudo bash
```

Le guide complet, pas à pas : **[docs/INSTALLATION.md](docs/INSTALLATION.md)**.

## Documentation

- [Installation et configuration](docs/INSTALLATION.md)
- [Préparer la tablette (HTTPS, micro, mode kiosque)](docs/TABLETTE.md)
- [Caméras Reolink et reconnaissance faciale](docs/CAMERAS.md)
- [Automatisations et scripts](docs/AUTOMATISATIONS.md)
- [Modules : liste et création](docs/MODULES.md)
- [Inconnus, invités et identités](docs/PERSONNES.md)
- [La voix de Nelly : moteurs, effets, réglages](docs/VOIX.md)
- [Le cerveau : Claude ou une IA gratuite](docs/IA.md)
- [Feuille de route : applications téléphone et ordinateur](docs/FEUILLE-DE-ROUTE.md)
- [Mises à jour et publication d'une version](docs/MISES-A-JOUR.md)
- [Architecture et protocole](docs/ARCHITECTURE.md)

## Développement

```bash
# Tests
pip install -r core/requirements.txt webrtcvad-wheels pytest
cd core && python -m pytest -q

# Lancer le serveur sans Docker (voix désactivée)
cd core && NELLY_DATA_DIR=/tmp/nelly NELLY_ENABLE_VOICE=false NELLY_ADMIN_PASSWORD=motdepasse \
  PYTHONPATH=.:../libs python -m nelly.main
# → http://localhost:8000/admin/  et  http://localhost:8000/hub/

# Construire les images localement
cd deploy && cp env.example .env && docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Licence : MIT.
