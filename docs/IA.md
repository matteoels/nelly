# Le cerveau de Nelly : Claude ou une IA gratuite

Nelly a besoin d'une IA pour comprendre, décider et utiliser ses modules. Deux possibilités :

| Fournisseur | Prix | Qualité | Vie privée |
| --- | --- | --- | --- |
| **Claude** (Anthropic) | Payant à l'usage (environ 5 $ pour bien tester) | La meilleure : questions de clarification, automatisations, vision | Pas d'utilisation de tes données pour entraîner les modèles |
| **Google Gemini** (offre gratuite) | Gratuit, avec des limites par minute et par jour | Très bonne, voit aussi les images | Google peut utiliser ce que tu envoies pour améliorer ses produits |
| **Groq** (offre gratuite) | Gratuit, avec des limites | Bonne, très rapide | Voir les conditions de Groq |
| **OpenRouter** (`openrouter/free`) | Gratuit, modèle choisi au hasard parmi les modèles gratuits | Variable | Selon le modèle choisi |
| **Ollama** (sur ton PC) | Gratuit, illimité | Dépend de ton PC | Rien ne sort de la maison |

**Conseil :** utilise Gemini pour tester. Pour la vraie maison, avec les caméras et les habitants,
prends Claude ou Ollama.

## Utiliser Gemini gratuitement

1. Va sur <https://aistudio.google.com/apikey>, connecte-toi avec ton compte Google et clique
   **Create API key**. Tu n'as besoin d'aucune carte bancaire.
2. Dans le panneau de Nelly, va dans **Réglages → Cerveau (IA)** :
   - Fournisseur : **Gratuit ou autre** ;
   - clique sur **Google Gemini (gratuit)** : l'adresse et le modèle se remplissent tout seuls ;
   - colle ta clé dans **Clé API du fournisseur** ;
   - clique sur **Enregistrer les réglages**.
3. Si le modèle proposé n'existe plus, clique sur **Charger la liste des modèles disponibles**,
   puis choisis un modèle « flash ».

Le simulateur web a les mêmes réglages : **⚙️ Réglages → Cerveau (IA) → Gratuit**.

## Ollama (IA sur ton PC)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen3:8b          # environ 5 Go ; prends un modèle plus petit si ton PC est modeste
```

Ensuite, dans le panneau : **Gratuit ou autre** → **Ollama (sur le PC)** → **Enregistrer**. Le
conteneur de Nelly joint Ollama par `host.docker.internal`. Pour que ça marche, Ollama doit écouter
sur toutes les interfaces : ajoute `OLLAMA_HOST=0.0.0.0` dans son service systemd
(`sudo systemctl edit ollama`), puis redémarre-le.

## Comment ça marche

Nelly est écrite pour l'API de Claude. Pour les autres IA, `core/nelly/brain/openai_compat.py`
traduit dans les deux sens vers le format « chat/completions » d'OpenAI, que presque tout le monde
comprend :

- **Messages et outils :** les messages, les outils (les modules de Nelly), les résultats et les
  images sont convertis.
- **Spécificités de Gemini :** la « signature de pensée » de Gemini est conservée d'un tour à
  l'autre. Les paramètres libres (une automatisation, un script…) passent en texte JSON, parce que
  Gemini n'accepte qu'une partie de JSON Schema.
- **Limites hors Claude :** la recherche web intégrée et le cache de prompt n'existent que chez
  Claude.

Le simulateur utilise la même traduction, dans `simulation/js/compat.js`.
