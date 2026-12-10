#!/usr/bin/env bash
# =====================================================================
#  Installation de Nelly sur un PC Ubuntu (serveur de la maison)
#
#  curl -fsSL https://raw.githubusercontent.com/matteoels/nelly/main/deploy/install.sh | sudo bash
#
#  Ce script : installe Docker si besoin, crée /opt/nelly, écrit la
#  configuration, télécharge les images et démarre Nelly. On peut le
#  relancer sans risque : il garde la configuration existante.
# =====================================================================
set -euo pipefail

REPO="${NELLY_GITHUB_REPO:-matteoels/nelly}"
DIR="${NELLY_DIR:-/opt/nelly}"
OWNER="$(echo "${REPO%%/*}" | tr '[:upper:]' '[:lower:]')"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ok() { printf '\033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '\033[33m!\033[0m %s\n' "$*"; }
die() { printf '\033[31m✖ %s\033[0m\n' "$*" >&2; exit 1; }
ask() { # ask "question" "défaut" → réponse (lit le clavier même si le script vient de curl)
  local answer
  read -r -p "$1 ${2:+[$2] }" answer </dev/tty || true
  echo "${answer:-$2}"
}
ask_secret() {
  local answer
  read -r -s -p "$1 " answer </dev/tty || true
  echo >&2
  echo "$answer"
}

[ "$(id -u)" -eq 0 ] || die "Lance ce script avec sudo : curl -fsSL … | sudo bash"
command -v apt-get >/dev/null || warn "Ce script est prévu pour Ubuntu/Debian."

bold "=== Installation de Nelly ==="

# --------------------------------------------------------------- Docker
if ! command -v docker >/dev/null 2>&1; then
  bold "Installation de Docker…"
  apt-get update -qq
  apt-get install -y -qq curl ca-certificates python3 >/dev/null
  curl -fsSL https://get.docker.com | sh
fi
docker compose version >/dev/null 2>&1 || die "Docker Compose est introuvable (docker compose version)."
systemctl enable --now docker >/dev/null 2>&1 || true
ok "Docker $(docker --version | awk '{print $3}' | tr -d ,)"
command -v python3 >/dev/null || apt-get install -y -qq python3 >/dev/null

# ------------------------------------------------------------- Version
VERSION="${NELLY_VERSION:-}"
if [ -z "$VERSION" ]; then
  VERSION="$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" \
    | python3 -c 'import sys, json; print(json.load(sys.stdin)["tag_name"].lstrip("v"))' 2>/dev/null || true)"
fi
[ -n "$VERSION" ] || die "Impossible de trouver une version publiée sur github.com/$REPO/releases"
ok "Version à installer : $VERSION"

# ------------------------------------------------------------- Fichiers
mkdir -p "$DIR/data" "$DIR/backups"
cd "$DIR"
RAW="https://raw.githubusercontent.com/$REPO/v$VERSION/deploy"
for f in docker-compose.yml Caddyfile; do
  curl -fsSL "$RAW/$f" -o "$f.tmp" && mv "$f.tmp" "$f"
done
curl -fsSL "$RAW/nelly" -o /usr/local/bin/nelly && chmod +x /usr/local/bin/nelly
ok "Fichiers d'installation dans $DIR"

# --------------------------------------------------------- Configuration
if [ ! -f .env ]; then
  curl -fsSL "$RAW/env.example" -o .env
  DEFAULT_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
  echo
  bold "Quelques questions (Entrée = valeur proposée) :"
  HOST_IP="$(ask "Adresse IP de ce PC sur ton réseau ?" "$DEFAULT_IP")"
  HOME_NAME="$(ask "Nom de la maison ?" "la maison")"
  API_KEY="$(ask_secret "Clé API Claude (sk-ant-…, tu pourras l'ajouter plus tard dans le panneau) :")"
  ADMIN_PW=""
  while [ "${#ADMIN_PW}" -lt 8 ]; do
    ADMIN_PW="$(ask_secret "Mot de passe du panneau d'administration (8 caractères minimum) :")"
  done
  python3 - "$HOST_IP" "$HOME_NAME" "$API_KEY" "$ADMIN_PW" "$VERSION" "$REPO" "$OWNER" "$DIR" <<'PY'
import secrets, sys
host, home, key, pw, version, repo, owner, path = sys.argv[1:9]
values = {
    "NELLY_HOST": host, "NELLY_HOME_NAME": home, "ANTHROPIC_API_KEY": key,
    "NELLY_ADMIN_PASSWORD": pw, "NELLY_VERSION": version, "NELLY_GITHUB_REPO": repo,
    "NELLY_IMAGE_PREFIX": f"ghcr.io/{owner}", "NELLY_DIR": path,
    "NELLY_SECRET": secrets.token_urlsafe(48), "NELLY_INTERNAL_TOKEN": secrets.token_urlsafe(32),
}
lines = open(".env").read().splitlines()
out = []
for line in lines:
    k = line.split("=", 1)[0].strip()
    out.append(f"{k}={values.pop(k)}" if k in values and not line.startswith("#") else line)
out += [f"{k}={v}" for k, v in values.items()]
open(".env", "w").write("\n".join(out) + "\n")
PY
  chmod 600 .env
  ok "Configuration écrite dans $DIR/.env"
else
  sed -i "s/^NELLY_VERSION=.*/NELLY_VERSION=$VERSION/" .env
  ok "Configuration existante conservée"
fi

# ---------------------------------------------------------------- Lancement
bold "Téléchargement des images (première fois : plusieurs minutes)…"
if ! docker compose pull; then
  warn "Le téléchargement des images a échoué."
  warn "Si l'erreur parle de « unauthorized » ou « denied » : sur GitHub, ouvre ton profil → Packages,"
  warn "et pour nelly-core, nelly-vision et nelly-updater : Package settings → Change visibility → Public."
  die "Corrige puis relance ce script."
fi
docker compose up -d --remove-orphans
ok "Nelly démarre…"

HOST_IP="$(grep '^NELLY_HOST=' .env | cut -d= -f2)"
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:8000/health" >/dev/null 2>&1; then break; fi
  sleep 2
done
if curl -fsS "http://127.0.0.1:8000/health" >/dev/null 2>&1; then
  ok "Nelly répond !"
  # Le mot de passe est maintenant enregistré (haché) dans la base : on l'efface du fichier.
  sed -i 's/^NELLY_ADMIN_PASSWORD=.*/NELLY_ADMIN_PASSWORD=/' .env
else
  warn "Nelly ne répond pas encore. Regarde les journaux : nelly logs core"
fi

echo
bold "=== C'est prêt ==="
echo "Panneau d'administration : https://$HOST_IP/admin/  (ou http://$HOST_IP:8000/admin/)"
echo "Sur la tablette          : https://$HOST_IP/hub/?id=salon"
echo "Certificat pour tablette : http://$HOST_IP/ca.crt"
echo "Commandes utiles         : nelly status | nelly logs | nelly update | nelly backup"
echo
echo "Au premier démarrage, Nelly télécharge ses modèles vocaux (~1 Go) : la voix est prête après quelques minutes."
