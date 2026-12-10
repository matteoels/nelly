# La voix de Nelly

Nelly a trois voix possibles. Dans les deux cas recommandés, l'effet « IA de vaisseau » s'applique
par-dessus.

- **ElevenLabs** : une voix de qualité studio, créée par l'IA rien que pour toi (Voice Design).
  Elle est calculée sur Internet ; 10 minutes par mois sont gratuites.
- **Pocket TTS** (Kyutai) : une voix naturelle calculée **sur ton PC**, gratuite et illimitée.
- **Piper** : une voix légère, plus mécanique, utilisée en dernier secours.

## Ce qui se passe quand Nelly parle

1. **Le texte est préparé pour l'oral** : « 18h30 » devient « dix-huit heures trente »,
   « 21,5 °C » devient « vingt et un virgule cinq degrés ». Le markdown, les liens et les émojis
   disparaissent. Le code est dans `core/nelly/voice/text.py`.
2. **La réponse est découpée en phrases.** La première part seule : Nelly commence à parler
   pendant que le serveur prépare la suite, que le hub joue ensuite à la file. « Stop » coupe
   aussi ce qui n'a pas encore été envoyé.
3. **Le moteur de voix** génère l'audio. Par défaut, c'est **Pocket TTS**, avec la voix
   française « estelle ».
4. **L'effet** est appliqué (réverbération, voix doublée, égalisation), puis le volume est remis
   au même niveau. Le code est dans `core/nelly/voice/effects.py`.

## Les moteurs

| Moteur | Qualité | Matériel | Remarques |
| --- | --- | --- | --- |
| **ElevenLabs** | Qualité studio, très expressive | Internet | 10 000 crédits gratuits par mois (environ 10 minutes) ; seul le texte à dire est envoyé |
| **Pocket TTS** (Kyutai, labo français) | Naturelle, avec de vraies intonations | Processeur, environ 2 cœurs, pas de carte graphique | Choix par défaut ; le modèle (quelques centaines de Mo) est téléchargé une fois dans `/data/models` |
| **Piper** | Correcte mais mécanique | Tourne partout | Sert de secours si Pocket TTS ne peut pas se charger |

Si Pocket TTS ne se charge pas (pas d'Internet au premier démarrage, image construite sans
PyTorch…), Nelly bascule toute seule sur Piper. Le panneau l'indique alors dans **Accueil →
Synthèse**.

## Une voix d'IA « vraiment clean » avec ElevenLabs

1. Crée un compte gratuit sur <https://elevenlabs.io>.
2. **Voices → Voice Design** : décris la voix que tu veux, en anglais pour de meilleurs
   résultats. Par exemple :

   ```
   Native French (France). Female, early 30s. Studio quality.
   Persona: calm onboard AI assistant. Emotion: serene, warm, attentive.
   Smooth, soft and precise voice, slightly breathy, measured pace, gentle and even intonation.
   ```

   Ne parle pas de « reverb » ni d'« écho » : ElevenLabs déconseille ces mots, qui dégradent la
   voix, et l'effet est ajouté par Nelly. ElevenLabs te propose trois voix : garde celle que tu
   préfères (**Save voice**). C'est une voix inventée qui n'appartient à personne.
3. **Developers → API Keys** : crée une clé.
4. Dans le panneau de Nelly, va dans **Réglages → Voix de Nelly** :
   - Moteur : **ElevenLabs** ;
   - colle la clé, puis **Enregistrer les réglages** ;
   - clique sur **Mes voix**, choisis ta voix, puis **Enregistrer** à nouveau ;
   - clique sur **▶ Écouter**.

**Économiser les crédits :**

- Les phrases courtes qui reviennent souvent (« D'accord », « Bienvenue Matteo ») sont gardées en
  cache sur le PC, dans `/data/tts-cache`, et ne coûtent qu'une fois.
- Le modèle **Flash v2.5** coûte moitié moins de crédits.
- Le bouton **Mes voix** affiche aussi les crédits utilisés ce mois-ci.

**Si les crédits sont épuisés ou qu'Internet tombe,** Nelly continue avec Pocket TTS, sur le PC,
et réessaie ElevenLabs une heure plus tard (une minute plus tard en cas de simple coupure).

Dans le **simulateur** (⚙️ Réglages → Voix → ElevenLabs), c'est la même chose, avec l'effet
calculé par ton navigateur. Tu entends donc la vraie voix de Nelly directement sur ton téléphone.

## Régler la voix

**Panneau admin → Réglages → Voix de Nelly**

| Réglage | Effet |
| --- | --- |
| Moteur de voix | ElevenLabs, Pocket TTS ou Piper |
| Clé, voix et modèle ElevenLabs | Voir plus haut ; Multilingual v2 est le plus stable, v4 le plus expressif |
| Voix Pocket TTS | `estelle` (voix féminine française, par défaut) ; voir « Autres voix » plus bas |
| Qualité | **Normale** (rapide), ou **Haute** : modèle plus gros, plus naturel, environ 3 fois plus lent |
| Effet | Aucun, Pièce, **IA de vaisseau**, Hologramme |
| Dosage de l'effet | 0 % = voix brute, 45 % = réglage par défaut, 100 % = très marqué |
| Vitesse | 1 = normale ; 0,92 donne une voix plus posée, façon IA de film |

Le bouton **▶ Écouter** fait dire une phrase de test avec les réglages affichés. L'effet, le
dosage et la vitesse s'entendent tout de suite, sans enregistrer. Le moteur, la voix et la
qualité changent le modèle chargé : ils s'appliquent après **Enregistrer**, ce qui prend quelques
secondes, ou une à deux minutes la première fois à cause du téléchargement.

Pour une voix d'IA de vaisseau calme et douce, un bon point de départ :

- Effet **IA de vaisseau** ;
- Dosage **40 à 55 %** ;
- Vitesse **0,94** ;
- Qualité **Haute** si le PC suit (regarde le temps de préparation affiché à côté du bouton).

## Autres voix

- **Voix du catalogue Kyutai.** Pocket TTS a un catalogue de voix toutes faites : `estelle`,
  `fantine`, `eponine`, `azelma`, `cosette`, `vera`, `anna`, `eve`, `alba`… Pour le français,
  seule `estelle` est une locutrice francophone. Les autres sont des voix anglaises qui parlent
  français, avec parfois un petit accent. Écris le nom dans « Voix Pocket TTS », enregistre,
  puis écoute. Si le nom n'existe pas, Nelly reprend `estelle` et le signale.
- **Une voix enregistrée** (clonage à partir de quelques secondes d'audio) :
  - Uniquement avec la **voix de quelqu'un qui est d'accord**, par exemple un membre de la
    famille. Imiter la voix d'une vraie personne (acteur, actrice, célébrité…) sans son accord
    est interdit par les conditions d'utilisation de Pocket TTS, et souvent par la loi.
  - Ce modèle-là demande d'accepter ses conditions sur
    [huggingface.co/kyutai/pocket-tts](https://huggingface.co/kyutai/pocket-tts) et de donner un
    jeton Hugging Face au serveur.
  - Ensuite, mets dans « Voix Pocket TTS » le chemin d'un fichier WAV de 10 à 30 secondes, propre
    et sans musique, placé dans `/data`.

## Dans le simulateur

Le simulateur web propose deux voix :

- **ElevenLabs**, avec l'effet, comme sur le serveur ;
- **la voix du navigateur** : choisis-la, avec sa vitesse et sa hauteur, dans **Réglages → Voix**.
  Les plus naturelles sont les voix « Natural » de Microsoft Edge (Denise, Vivienne, Charline) et
  les voix Google de Chrome. Sur iPhone, ce sont les voix du système (Amélie, Thomas…), plus
  robotiques.

Pocket TTS n'existe que sur le vrai serveur.

## En cas de problème

| Symptôme | Piste |
| --- | --- |
| Accueil : Synthèse en « erreur » | `nelly logs core` : souvent le premier téléchargement du modèle (Internet ?) |
| Message « Pocket TTS indisponible… Piper utilisée » | Même cause ; enregistre à nouveau les réglages de voix pour relancer le chargement |
| La voix met du temps à démarrer | Qualité **Normale**, ou libère des cœurs (« Cœurs processeur pour la transcription ») |
| La voix sonne « en boîte » ou trop lointaine | Baisse le dosage, ou passe à l'effet **Pièce** |
| Un mot est mal prononcé | Écris-le autrement dans ta demande, ou signale-le : la préparation du texte est dans `voice/text.py` |
