# Installation de Nelly, pas à pas

Durée : environ 30 minutes (plus le téléchargement des modèles vocaux, ~1 Go, la première fois).

## Ce qu'il te faut

- Le **PC fixe sous Ubuntu** (22.04 ou plus récent), branché au réseau, idéalement en câble.
  4 cœurs et 8 Go de RAM minimum conseillés (la transcription vocale tourne dessus).
- Une **tablette** Android (recommandé) ou un iPad, sur le même Wi-Fi.
- Une **clé pour le cerveau de Nelly** :
  - soit une clé API Claude, la meilleure (<https://platform.claude.com/settings/keys>, quelques dollars de crédit) ;
  - soit, pour tester gratuitement, une clé Google Gemini (<https://aistudio.google.com/apikey>) : voir [IA.md](IA.md).
- Tes **caméras Reolink** (facultatif) et leur mot de passe.
- Un **téléphone** avec l'application **ntfy** pour les notifications (gratuite, Android et iOS).

---

## Étape 1 — Donner une adresse IP fixe au PC

Les tablettes doivent toujours retrouver le serveur à la même adresse.

1. Sur le PC, note son adresse : `hostname -I` (par exemple `192.168.1.10`).
2. Dans l'interface de ta box internet (Proximus, VOO, Orange…), cherche **DHCP** → **réservation
   d'adresse** (ou « bail statique ») et réserve cette adresse pour le PC.

Fais pareil pour chaque caméra Reolink (ou fixe leur IP dans l'application Reolink).

## Étape 2 — Publier la première version (une seule fois)

Le code est sur GitHub, mais les **images Docker** sont construites par GitHub Actions quand on
publie une version : il suffit de changer le numéro dans le fichier `VERSION` et de pousser sur
`main` (voir [MISES-A-JOUR.md](MISES-A-JOUR.md)).

> La v0.1.0 est déjà publiée : rien à faire pour celle-ci.

Dans l'onglet **Actions** du dépôt, tu peux suivre chaque publication (~15 à 25 minutes, l'image
principale est grosse). Elle apparaît ensuite dans **Releases**.

### Rendre les images publiques (une seule fois)

Par défaut, GitHub crée les images en **privé**, et le PC ne pourrait pas les télécharger.

1. Va sur ton profil GitHub → onglet **Packages**.
2. Pour chacun de `nelly-core`, `nelly-vision` et `nelly-updater` :
   **Package settings** → en bas **Change visibility** → **Public** → confirme.

Les images ne contiennent aucun secret : la clé API, les mots de passe et les visages restent
uniquement sur ton PC.

## Étape 3 — Installer sur le PC

Ouvre un terminal sur le PC Ubuntu :

```bash
curl -fsSL https://raw.githubusercontent.com/matteoels/nelly/main/deploy/install.sh | sudo bash
```

Le script :

1. installe Docker s'il n'est pas là ;
2. crée le dossier `/opt/nelly` ;
3. te pose 4 questions : l'IP du PC, le nom de la maison, la clé API Claude, un mot de passe admin ;
4. télécharge les images et démarre Nelly ;
5. installe la commande `nelly` (`nelly status`, `nelly logs`, `nelly update`…).

À la fin, il affiche les adresses utiles. Au premier démarrage, Nelly télécharge ses modèles
vocaux : la voix est prête après quelques minutes (suivi avec `nelly logs core`).

## Étape 4 — Premier tour dans le panneau d'administration

Depuis n'importe quel ordinateur ou téléphone du réseau : `http://<IP-du-PC>:8000/admin/`
(ou `https://<IP-du-PC>/admin/` une fois le certificat installé).

1. **Accueil** : vérifie que « Transcription » et « Synthèse » passent à **prêt** (quelques minutes).
2. **Réglages → Cerveau (IA)** : avec Claude, clique **Charger la liste des modèles disponibles**,
   puis choisis le
   modèle principal et le modèle rapide (si ceux par défaut ne conviennent pas). Enregistre.
3. **Habitants** → ajoute-toi avec le rôle **Hôte (administrateur)**, puis les autres membres.
4. **Réglages → Voix de Nelly** → clique **▶ Écouter** et règle l'effet et la vitesse à ton goût
   (détails dans [VOIX.md](VOIX.md)).

## Étape 5 — La tablette (Nelly Hub)

Le micro du navigateur exige une connexion **HTTPS**. Le guide détaillé (Android, iPad, mode
kiosque) est dans **[TABLETTE.md](TABLETTE.md)**. En résumé, pour Android :

1. Sur la tablette, ouvre `http://<IP-du-PC>/ca.crt` et installe le certificat
   (Paramètres → Sécurité → Chiffrement et identifiants → Installer un certificat → **Certificat CA**).
2. Ouvre Chrome sur `https://<IP-du-PC>/hub/?id=salon` (remplace `salon` par la pièce).
3. La tablette affiche un **code à 6 chiffres**. Dans le panneau admin → **Hubs**, donne-lui un
   nom et une pièce, puis **Valider**.
4. Autorise le micro. Menu Chrome → **Ajouter à l'écran d'accueil** pour l'ouvrir en plein écran.
5. Dis « **Nelly, quelle heure est-il ?** » 🎉

## Étape 6 — Notifications sur ton téléphone

1. Installe **ntfy** (Play Store / App Store).
2. Panneau admin → **Habitants** : copie ton adresse ntfy (`https://ntfy.sh/nelly-matteo-…`).
3. Dans ntfy : **+** → colle le nom du topic (la partie après `ntfy.sh/`) → S'abonner.
4. Bouton **Tester une notification**.

Le topic est long et aléatoire : c'est lui qui garde tes notifications privées, ne le partage pas.

## Étape 7 — Les caméras Reolink

Voir **[CAMERAS.md](CAMERAS.md)**. En résumé : panneau admin → **Caméras** → ajoute chaque caméra
(IP, utilisateur, mot de passe), **Tester**, puis ajoute 3 à 6 photos de chaque habitant dans
**Habitants → Visage**.

## Étape 8 — Reconnaître les voix

Panneau admin → **Habitants** → choisis un hub → **Apprendre la voix sur ce hub**. Va devant la
tablette et lis les 4 phrases affichées. Tu peux aussi dire : « Nelly, apprends ma voix ».

## Étape 9 (facultatif) — Arrivées et départs

Pour que Nelly sache quand tu rentres (« Bienvenue Matteo ! ») :

- **Le plus simple** : dans **Habitants → Présence par téléphone**, mets `ping:<IP-de-ton-téléphone>`
  (réserve aussi l'IP du téléphone dans ta box). Attention, certains téléphones en veille ne
  répondent pas : Nelly attend 15 minutes sans réponse avant de te considérer parti.
- **Le plus fiable** : Home Assistant avec l'application compagnon → `ha:person.matteo`.

Puis dis : « Nelly, quand je rentre à la maison, dis-moi bienvenue. »

## Étape 10 (facultatif) — Home Assistant

Pour piloter la TV, les lumières, les enceintes… Nelly passe par Home Assistant.

1. Installe Home Assistant (sur le même PC avec Docker, ou un Raspberry Pi).
2. Dans Home Assistant : ton profil → **Sécurité** → **Jetons d'accès longue durée** → Créer.
3. Panneau Nelly → **Réglages** → Intégrations : adresse (`http://192.168.1.10:8123`) et jeton.

---

## Commandes utiles sur le PC

| Commande | Effet |
| --- | --- |
| `nelly status` | état des services et version |
| `nelly logs` / `nelly logs core` | journaux en direct |
| `nelly restart` | redémarrer |
| `nelly check` / `nelly update` | vérifier / installer une mise à jour |
| `nelly rollback` | revenir à la version précédente |
| `nelly backup` | sauvegarder les données |

Les données sont dans `/opt/nelly/data` (base, visages, voix, modules personnalisés), la
configuration dans `/opt/nelly/.env`.

## En cas de problème

| Symptôme | Piste |
| --- | --- |
| La tablette affiche « Micro indisponible » | La page n'est pas en HTTPS ou le certificat n'est pas installé → [TABLETTE.md](TABLETTE.md) |
| « Touchez l'écran pour réveiller Nelly » | Le navigateur bloque le son : touche l'écran, ou installe le hub en appli / Fully Kiosk |
| Nelly n'entend pas « Nelly » | Panneau → Réglages → baisse la tolérance du mot d'activation à 0.65, ou rapproche-toi |
| Nelly répond « clé API refusée » | Réglages → Cerveau (IA) → clé du fournisseur choisi |
| « Limite gratuite de l'IA atteinte » | Offre gratuite (Gemini, Groq…) : attends un peu, ou passe à Claude → [IA.md](IA.md) |
| La voix est en « erreur » | `nelly logs core` : souvent un téléchargement des modèles bloqué (Internet ?) → [VOIX.md](VOIX.md) |
| `docker compose pull` → unauthorized | Rends les images publiques (étape 2) |
| Mot de passe admin oublié | `nelly password` |
