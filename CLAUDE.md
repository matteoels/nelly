# Nelly — notes pour le développement

Assistante de maison : serveur local (Docker) + tablettes « Nelly Hubs ». Tout est en français
(code commenté en français, textes affichés en français).

## Repères

- Serveur : `core/nelly/` (FastAPI, Python 3.12). Point d'entrée `nelly/main.py`, services dans `nelly/app.py`.
- Modules intégrés : `core/nelly/modules/builtin/*.py`, un objet `module = Module(...)` par fichier,
  actions déclarées avec `@module.action(...)`. Nom Claude de l'outil : `module__action`.
- Application tablette : `core/nelly/web/hub/` (JS sans dépendance). Panneau : `core/nelly/web/admin/`.
- Service vision : `vision/`, updater : `updater/` (bibliothèque standard uniquement).
- Client Reolink partagé : `libs/nelly_common/`.
- Déploiement : `deploy/` (compose, Caddyfile, install.sh, commande `nelly`).
- Documentation utilisateur : `docs/`.

## Règles

- Les hubs restent « bêtes » : la logique va côté serveur. Tout changement de protocole hub ↔ serveur
  doit rester compatible ou être documenté dans `docs/ARCHITECTURE.md`.
- Nouvelle table ou colonne : ajouter une entrée à la fin de `MIGRATIONS` dans `core/nelly/db.py`
  (ne jamais modifier une migration existante).
- Nouveau réglage : l'ajouter à `DEFAULTS` dans `core/nelly/settings.py` et au formulaire `SETTINGS` de `web/admin/admin.js`.
- Les secrets (clé API, mots de passe caméras, jeton HA) sont chiffrés en base via `SecretBox`.

## Tests

```bash
pip install -r core/requirements.txt webrtcvad-wheels pytest
cd core && python -m pytest -q
cd ../vision && python -m pytest -q tests
cd ../updater && python -m pytest -q tests
```

## Publier

Changer le numéro dans `VERSION` et pousser sur `main` (ou pousser un tag `vX.Y.Z`) →
GitHub Actions teste, construit, signe, crée le tag et la Release ; les serveurs se mettent à
jour seuls (voir `docs/MISES-A-JOUR.md`).
