# Caméras Reolink et reconnaissance faciale

## Comment ça marche

Le service **vision** (conteneur `nelly-vision`) surveille chaque caméra :

1. Chaque seconde, il demande à la caméra si elle voit une **personne** (détection IA intégrée
   aux Reolink récentes). Pour les modèles sans IA, il utilise la **détection de mouvement**.
2. Quand quelqu'un est là, il prend 3 images et cherche les **visages** (OpenCV YuNet + SFace,
   en local sur le PC — aucune image ne part sur Internet).
3. Il prévient le serveur :
   - `person.detected` avec la personne reconnue (ou sans nom si le visage n'est pas visible) ;
   - `person.unknown` si un visage est bien visible mais ne correspond à personne, sur
     plusieurs images (évite les fausses alertes) ;
   - `motion.detected` pour les caméras sans IA.
4. Une personne reconnue est marquée « à la maison, dans la pièce de la caméra ». Nelly s'en
   sert pour savoir **qui lui parle** et **où sont les gens**.

## Préparer les caméras

1. Dans l'application Reolink : donne une **adresse IP fixe** à chaque caméra (ou réserve-la
   dans ta box).
2. Vérifie que l'accès **HTTP** (ou HTTPS) est activé :
   application Reolink → caméra → ⚙️ → **Réseau** → **Avancé** → **Configuration des ports**
   → HTTP (port 80) ou HTTPS (port 443) activé.
3. Idéalement, crée un **utilisateur dédié** pour Nelly (droits « invité » suffisent pour les images).

Pour un **NVR** ou un **Home Hub** Reolink : mets l'IP du NVR et le numéro de **canal** (0 pour
la première caméra, 1 pour la deuxième…).

## Ajouter une caméra

Panneau admin → **Caméras** :

| Champ | Exemple |
| --- | --- |
| Nom | Entrée |
| Pièce | entrée (le même nom que la pièce d'un hub si la caméra filme cette pièce) |
| Adresse IP | 192.168.1.50 |
| Utilisateur / mot de passe | admin / ••••• |
| HTTPS | coché si tu as activé HTTPS sur la caméra |
| Caméra d'entrée | coché pour la caméra de la porte d'entrée |

Puis **Tester** (affiche le modèle et si la détection de personnes est disponible) et
**Voir l'image**.

## Enregistrer les visages

Panneau admin → **Habitants** → **Visage** :

- ajoute **3 à 6 photos** nettes : de face, un peu de profil, avec et sans lunettes, sous
  différents éclairages ;
- ou bien mets-toi devant une caméra et clique **Prendre une photo avec la caméra**.

Une pastille indique combien de photos contiennent un visage exploitable (mis à jour par le
service vision toutes les 30 secondes).

## Ce que tu peux demander

- « Nelly, montre-moi la caméra de l'entrée » → image en direct sur le hub.
- « Nelly, est-ce qu'il y a quelqu'un dans le jardin ? » → Claude regarde l'image et répond.
- « Nelly, qui est à la maison ? », « Où est Matteo ? »
- « Nelly, envoie-moi une notif avec la photo si une personne inconnue entre. »

## Réglages avancés

Variables du fichier `/opt/nelly/.env` (puis `nelly restart vision`) :

| Variable | Défaut | Rôle |
| --- | --- | --- |
| `NELLY_FACE_THRESHOLD` | `0.40` | seuil de ressemblance d'un visage (plus haut = plus strict) |
| `NELLY_VISION_POLL` | `1.0` | intervalle d'interrogation des caméras, en secondes |

Le nombre d'images avant une alerte « visage inconnu » se règle dans le panneau (Réglages).

## La caméra de la tablette

« Nelly, tu penses quoi de mon outfit ? », « Nelly, tu vois quoi ? », « Nelly, c'est quoi cette
plante ? » : Nelly utilise la **caméra frontale de la tablette** (action `cameras.hub_photo`).
Un compte à rebours de 3 secondes s'affiche en plein écran, la photo est prise, puis Claude la
regarde et te répond. Il faut autoriser la caméra pour la page du hub (comme le micro ; dans
Fully Kiosk : *Web Content Settings → Enable Camera Access*).

## Vie privée

- Les images ne sont envoyées à Claude que dans deux cas, et seulement quand **tu le demandes** :
  Nelly regarde une caméra de la maison (`cameras.look`), ou prend une photo avec la tablette
  (`cameras.hub_photo`, toujours annoncée par un compte à rebours à l'écran). L'image sert
  uniquement à répondre à ta question.
- La reconnaissance des visages se fait entièrement sur le PC : aucun flux vidéo ne part sur Internet.
- Les captures sont gardées 7 jours dans `/opt/nelly/data/snapshots`, puis supprimées.
- Les visages enregistrés sont dans `/opt/nelly/data/faces`.
