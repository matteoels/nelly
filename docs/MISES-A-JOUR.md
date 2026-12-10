# Mises à jour

## Pour publier une nouvelle version

Change le numéro dans le fichier **`VERSION`** (par exemple `0.2.0`) et pousse sur `main` :

```bash
echo 0.2.0 > VERSION
git commit -am "Version 0.2.0"
git push
```

(Tu peux aussi le faire directement sur github.com en modifiant le fichier `VERSION`, ou pousser
un tag : `git tag v0.2.0 && git push origin v0.2.0`.)

C'est tout. GitHub Actions :

1. lance les tests ;
2. construit les 3 images Docker (`nelly-core`, `nelly-vision`, `nelly-updater`) ;
3. les **signe** avec cosign (signature liée à ton dépôt et à ce workflow) ;
4. publie la version dans **Releases** (et crée le tag `v0.2.0`).

Numérotation : `MAJEUR.MINEUR.CORRECTIF`. Une version avec un tiret (`0.3.0-beta.1`) est une
**pré-version** : seuls les serveurs réglés sur le canal `beta` l'installent.

## Ce qui se passe à la maison

L'updater (conteneur `nelly-updater`) vérifie GitHub toutes les heures. Quand une nouvelle
version existe :

1. il attend la **fenêtre de mise à jour** (par défaut 3 h–5 h du matin) si l'installation
   automatique est activée — ou tout de suite si tu cliques « Installer » dans le panneau ;
2. il télécharge les images et **vérifie leur signature** : une image non signée par ton dépôt
   est refusée ;
3. il **sauvegarde** `/opt/nelly/data` dans `/opt/nelly/backups` (5 dernières gardées) ;
4. les hubs affichent « Mise à jour… » ;
5. il met à jour `docker-compose.yml` et `Caddyfile` depuis la nouvelle version, change
   `NELLY_VERSION` dans `.env` et redémarre les services ;
6. il attend que le serveur réponde avec la nouvelle version (`/health`, 3 minutes maximum) ;
   - si oui : terminé, l'updater se remplace lui-même par sa nouvelle version ;
   - si non : **retour automatique** à l'ancienne version et aux anciennes données ;
7. les tablettes se reconnectent, voient que le serveur a changé de version et **rechargent
   leur page** : elles sont à jour, sans que personne n'y touche.

Les migrations de la base de données s'appliquent automatiquement au démarrage du serveur.

## Commandes

| Où | Action |
| --- | --- |
| Panneau → Mises à jour | Vérifier, installer, revenir en arrière, historique |
| Panneau → Réglages | Canal (`stable`/`beta`), installation automatique, fenêtre horaire |
| `nelly check` | vérifier maintenant |
| `nelly update` | installer la dernière version |
| `nelly update 0.2.0` | installer une version précise |
| `nelly rollback` | revenir à la version précédente |
| `nelly logs updater` | suivre l'updater |

## Dépôt privé

Si tu rends le dépôt privé : crée un jeton GitHub (Settings → Developer settings → Personal
access tokens → *classic*, droits `read:packages` et `repo`), mets-le dans `/opt/nelly/.env`
(`GITHUB_TOKEN=…`), puis sur le PC : `echo <jeton> | sudo docker login ghcr.io -u matteoels --password-stdin`
et `nelly restart updater`.
