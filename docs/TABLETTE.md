# Préparer une tablette (Nelly Hub)

Un Nelly Hub, c'est simplement une page web ouverte en permanence :
`https://<IP-du-PC>/hub/?id=<pièce>`. Tout son code vient du serveur, donc **elle se met à jour
toute seule** : quand le serveur change de version, la page se recharge automatiquement.

## Pourquoi HTTPS ?

Les navigateurs n'autorisent le **micro** que sur une page sécurisée (HTTPS). Nelly fournit son
propre HTTPS local grâce à Caddy : il suffit que la tablette fasse confiance au certificat
racine de Nelly (à faire une seule fois).

## Android (recommandé)

### 1. Installer le certificat

1. Ouvre Chrome sur la tablette : `http://<IP-du-PC>/ca.crt` → le fichier `nelly-ca.crt` se télécharge.
2. **Paramètres** → **Sécurité et confidentialité** → **Plus de paramètres de sécurité** →
   **Chiffrement et identifiants** → **Installer un certificat** → **Certificat CA** →
   **Installer quand même** → choisis `nelly-ca.crt`.
   (Le chemin exact varie selon la marque : cherche « certificat » dans les paramètres.)
3. Ouvre `https://<IP-du-PC>/hub/?id=salon` : plus d'avertissement de sécurité.

### 2a. Option gratuite : Chrome en application

1. Ouvre `https://<IP-du-PC>/hub/?id=salon` dans Chrome, autorise le micro.
2. Menu ⋮ → **Ajouter à l'écran d'accueil** → **Installer**.
3. Lance « Nelly » depuis l'écran d'accueil : plein écran, et le son est autorisé sans toucher l'écran.
4. Dans les paramètres Android → Affichage : mets la mise en veille de l'écran au maximum,
   et laisse la tablette branchée.

### 2b. Option « vrai kiosque » : Fully Kiosk Browser

Plus robuste pour une tablette fixée au mur (démarrage automatique, écran toujours allumé,
rechargement en cas de souci). Application **Fully Kiosk Browser** sur le Play Store.

Réglages conseillés :

- **Start URL** : `https://<IP-du-PC>/hub/?id=salon`
- **Web Content Settings** → *Enable Microphone Access* : oui, *Autoplay Videos/Audio* : oui
- **Advanced Web Settings** → *Ignore SSL Errors* : oui (Fully n'utilise pas le certificat installé dans Android)
- **Device Management** → *Keep Screen On* : oui, *Launch on Boot* : oui
- **Web Auto Reload** → *Auto Reload on Network Reconnect* : oui

### Option de dépannage sans certificat

Dans Chrome : `chrome://flags/#unsafely-treat-insecure-origin-as-secure` → active-le et ajoute
`http://<IP-du-PC>:8000` → Relancer. Puis ouvre `http://<IP-du-PC>:8000/hub/?id=salon`.
Pratique pour tester, mais moins propre.

## iPad / iPhone

1. Safari → `http://<IP-du-PC>/ca.crt` → **Autoriser** le profil.
2. **Réglages** → **Profil téléchargé** → **Installer**.
3. **Réglages** → **Général** → **Informations** → **Réglages des certificats** → active la
   confiance totale pour « Caddy Local Authority ».
4. Safari → `https://<IP-du-PC>/hub/?id=salon` → Partager → **Sur l'écran d'accueil**.

Limite d'iOS : après chaque rechargement (par exemple après une mise à jour), il faut toucher
l'écran une fois pour réactiver le son et le micro. Android est donc préférable pour un hub fixe.

## Plusieurs pièces

Chaque tablette a son identifiant dans l'URL : `?id=salon`, `?id=cuisine`, `?id=chambre-matteo`.
Chacune s'appaire une fois (code à 6 chiffres dans le panneau admin → Hubs).

Dans le panneau, tu peux régler pour chaque hub : son volume normal et un **utilisateur par
défaut** (ex : la tablette de ta chambre suppose que c'est toi qui parles si personne n'est reconnu).

## Utiliser le hub

- Dis « **Nelly** » suivi de ta demande, d'une traite ou après le petit son.
- Le gros bouton **micro** : parler sans dire « Nelly ».
- Le bouton **clavier** : écrire à Nelly.
- Le bouton **carré** : arrêter Nelly (ou dis « Nelly, stop »).
- Le point en haut à droite : vert = tout va bien, orange = voix en préparation, rouge = serveur injoignable.

## Le futur hub dédié

Un boîtier dédié (Raspberry Pi avec un micro multi-canaux) pourra remplacer la tablette plus
tard : il lui suffira de parler le même protocole WebSocket que la tablette (voir ARCHITECTURE.md).
