# Simulateur de Nelly

Une maison virtuelle pour essayer Nelly sans matériel, directement dans le navigateur :
**https://matteoels.github.io/nelly/**

- Dessine les pièces, place les Nelly Hubs et les caméras (angle de vision, portée).
- Déplace des mannequins (les personnes), enregistre-les comme habitants (photos, voix, téléphone).
- Fais-les parler (au clavier ou avec ton micro) : le simulateur montre le niveau sonore reçu par
  chaque hub (distance, murs), le mot d'activation, l'arbitrage, qui parle, le contexte, les outils
  utilisés par Claude et la réponse, avec l'écran de la tablette et les téléphones.
- Inconnus, invités, formulaires, photo par la tablette, lumières, minuteurs, automatisations,
  nuit et chuchotement : tout fonctionne comme sur le vrai serveur.

Avec une clé API (⚙️ Réglages → Cerveau), une vraie IA répond : Claude, ou gratuitement Google
Gemini, Groq ou OpenRouter. Les clés restent dans ton navigateur et ne sont envoyées qu'au
fournisseur choisi. Sans clé, un mode démo comprend quelques phrases.

La voix peut être celle du navigateur, ou une voix ElevenLabs créée par IA (⚙️ Réglages → Voix),
avec l'effet « IA de vaisseau » calculé en WebAudio, comme sur le vrai serveur.

Aucune installation : HTML, CSS et JavaScript (modules ES), sans dépendance. Pour le lancer en local :

```bash
cd simulation && python3 -m http.server 8080   # puis http://localhost:8080
```

Publié automatiquement sur GitHub Pages à chaque modification (`.github/workflows/simulation.yml`).
