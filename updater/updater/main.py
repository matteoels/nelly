"""Updater de Nelly : met à jour toute l'installation sans toucher aux appareils.

1. Regarde régulièrement les versions publiées sur GitHub (Releases).
2. Télécharge les nouvelles images Docker et vérifie leur signature (cosign).
3. Sauvegarde /data, installe, vérifie que le serveur répond (/health).
4. En cas de problème : remet automatiquement la version précédente.
5. Les hubs (tablettes) rechargent leur page dès que le serveur a changé de version.

Bibliothèque standard uniquement : ce programme doit rester simple et robuste.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger("nelly.updater")

NELLY_DIR = Path(os.environ.get("NELLY_DIR", "/opt/nelly"))
DATA_DIR = NELLY_DIR / "data"
STATE_DIR = DATA_DIR / "updater"
BACKUP_DIR = NELLY_DIR / "backups"
ENV_FILE = NELLY_DIR / ".env"
REPO = os.environ.get("NELLY_GITHUB_REPO", "matteoels/nelly")
IMAGE_PREFIX = os.environ.get("NELLY_IMAGE_PREFIX", f"ghcr.io/{REPO.split('/')[0].lower()}")
CORE_URL = os.environ.get("NELLY_CORE_URL", "http://core:8000").rstrip("/")
TOKEN = os.environ.get("NELLY_INTERNAL_TOKEN", "")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
VERIFY = os.environ.get("NELLY_VERIFY_SIGNATURES", "true").lower() in {"1", "true", "yes", "oui"}
CHECK_INTERVAL = int(os.environ.get("NELLY_UPDATE_CHECK_INTERVAL", "3600"))
SERVICES = ["core", "vision", "updater"]
RESTART_SERVICES = ["core", "vision"]
HEALTH_TIMEOUT = 180
KEEP_BACKUPS = 5


# ------------------------------------------------------------------ outils
def parse_version(v: str) -> tuple:
    v = v.strip().lstrip("v")
    main, _, pre = v.partition("-")
    nums = [int(x) if x.isdigit() else 0 for x in main.split(".")[:3]]
    while len(nums) < 3:
        nums.append(0)
    # Une pré-version (1.2.0-beta.1) passe avant la version finale (1.2.0).
    return (*nums, 0 if pre else 1, pre)


def newer(a: str, b: str) -> bool:
    return parse_version(a) > parse_version(b)


def run(cmd: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    log.info("$ %s", " ".join(cmd))
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def compose(*args: str, timeout: int = 900) -> subprocess.CompletedProcess:
    return run(["docker", "compose", "--project-directory", str(NELLY_DIR), *args], timeout=timeout)


def read_env() -> dict[str, str]:
    values = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def set_env(updates: dict[str, str]) -> None:
    lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []
    done = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in updates and not line.lstrip().startswith("#"):
            lines[i] = f"{key}={updates[key]}"
            done.add(key)
    for key, value in updates.items():
        if key not in done:
            lines.append(f"{key}={value}")
    tmp = ENV_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.replace(ENV_FILE)


def http_json(url: str, data: dict | None = None, headers: dict | None = None, timeout: int = 15) -> Any:
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode() or "null")


def in_window(window: str, now: dt.datetime | None = None) -> bool:
    try:
        start, end = window.split("-")
        a = dt.time.fromisoformat(start.strip())
        b = dt.time.fromisoformat(end.strip())
    except ValueError:
        return True
    t = (now or dt.datetime.now()).time()
    return a <= t < b if a <= b else (t >= a or t < b)


# ------------------------------------------------------------------- état
class State:
    def __init__(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.path = STATE_DIR / "state.json"
        self.data: dict[str, Any] = {"state": "prêt", "history": []}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text()))
            except json.JSONDecodeError:
                pass

    def set(self, **values: Any) -> None:
        self.data.update(values)
        self.data["updated_at"] = time.time()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2))
        tmp.replace(self.path)

    def record(self, result: str, from_v: str, to_v: str, message: str = "") -> None:
        history = self.data.get("history", [])[-30:]
        history.append({"at": time.time(), "result": result, "from": from_v, "to": to_v, "message": message})
        self.set(history=history)


def settings() -> dict[str, Any]:
    path = STATE_DIR / "settings.json"
    defaults = {"channel": "stable", "auto_update": True, "window": "03:00-05:00"}
    if path.exists():
        try:
            defaults.update(json.loads(path.read_text()))
        except json.JSONDecodeError:
            pass
    return defaults


def notify_core(state: str, version: str | None = None, message: str | None = None) -> None:
    if not TOKEN:
        return
    try:
        http_json(
            f"{CORE_URL}/api/internal/updater/notice",
            {"state": state, "version": version, "message": message},
            {"x-nelly-internal": TOKEN},
            timeout=5,
        )
    except Exception:
        pass


# ---------------------------------------------------------------- Updater
class Updater:
    def __init__(self) -> None:
        self.state = State()
        self.last_check = 0.0

    @property
    def current(self) -> str:
        return read_env().get("NELLY_VERSION", "0.0.0")

    def check(self) -> str | None:
        channel = settings().get("channel", "stable")
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "nelly-updater"}
        if GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
        try:
            releases = http_json(f"https://api.github.com/repos/{REPO}/releases?per_page=30", headers=headers)
        except urllib.error.HTTPError as exc:
            self.state.set(state="erreur", message=f"GitHub a répondu {exc.code} lors de la vérification", last_check=time.time())
            return None
        except Exception as exc:
            self.state.set(state="erreur", message=f"GitHub injoignable : {exc}", last_check=time.time())
            return None
        versions = []
        for rel in releases or []:
            if rel.get("draft"):
                continue
            if rel.get("prerelease") and channel != "beta":
                continue
            tag = str(rel.get("tag_name", ""))
            if re.match(r"^v?\d+\.\d+\.\d+", tag):
                versions.append(tag.lstrip("v"))
        latest = max(versions, key=parse_version) if versions else None
        self.last_check = time.time()
        current = self.current
        if latest and newer(latest, current):
            message = f"Version {latest} disponible (installée : {current})"
        else:
            message = f"À jour (version {current})"
        self.state.set(state="prêt", latest=latest, current=current, message=message, last_check=self.last_check, channel=channel)
        return latest

    # ------------------------------------------------------------ install
    def images(self, version: str) -> list[str]:
        return [f"{IMAGE_PREFIX}/nelly-{svc}:{version}" for svc in SERVICES]

    def verify(self, image: str) -> bool:
        if not VERIFY:
            return True
        # Images signées par le workflow de publication de TON dépôt (tag ou branche main).
        identity = f"^https://github.com/{re.escape(REPO)}/\\.github/workflows/release\\.yml@refs/(tags/v.+|heads/main)$"
        r = run([
            "cosign", "verify", image,
            "--certificate-identity-regexp", identity,
            "--certificate-oidc-issuer", "https://token.actions.githubusercontent.com",
        ], timeout=180)
        if r.returncode != 0:
            log.error("Signature invalide pour %s : %s", image, r.stderr[-500:])
        return r.returncode == 0

    def backup(self, version: str) -> Path:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        path = BACKUP_DIR / f"data-{version}-{dt.datetime.now():%Y%m%d-%H%M%S}.tar.gz"
        skip = {"models", "snapshots", "updater"}

        def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
            parts = Path(info.name).parts
            return None if len(parts) > 1 and parts[1] in skip else info

        with tarfile.open(path, "w:gz") as tar:
            tar.add(DATA_DIR, arcname="data", filter=keep)
        backups = sorted(BACKUP_DIR.glob("data-*.tar.gz"))
        for old in backups[:-KEEP_BACKUPS]:
            old.unlink()
        return path

    def restore(self, backup: Path) -> None:
        with tarfile.open(backup, "r:gz") as tar:
            tar.extractall(NELLY_DIR, filter="data")

    DEPLOY_FILES = ("docker-compose.yml", "Caddyfile")

    def update_deploy_files(self, current: str, version: str) -> None:
        """Récupère docker-compose.yml et Caddyfile de la nouvelle version (copie de l'ancienne gardée)."""
        saved = BACKUP_DIR / f"deploy-{current}"
        saved.mkdir(parents=True, exist_ok=True)
        for name in self.DEPLOY_FILES:
            target = NELLY_DIR / name
            if target.exists():
                shutil.copy2(target, saved / name)
            url = f"https://raw.githubusercontent.com/{REPO}/v{version}/deploy/{name}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "nelly-updater"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    content = resp.read()
                if content.strip():
                    tmp = target.with_suffix(target.suffix + ".new")
                    tmp.write_bytes(content)
                    tmp.replace(target)
            except Exception as exc:
                log.warning("Impossible de récupérer %s pour la version %s : %s (ancien fichier gardé)", name, version, exc)

    def restore_deploy_files(self, version: str) -> None:
        saved = BACKUP_DIR / f"deploy-{version}"
        for name in self.DEPLOY_FILES:
            if (saved / name).exists():
                shutil.copy2(saved / name, NELLY_DIR / name)

    def services(self) -> list[str]:
        r = compose("config", "--services", timeout=60)
        names = [s.strip() for s in r.stdout.splitlines() if s.strip()] if r.returncode == 0 else []
        return [s for s in names if s != "updater"] or RESTART_SERVICES

    def wait_healthy(self, version: str) -> bool:
        deadline = time.time() + HEALTH_TIMEOUT
        while time.time() < deadline:
            try:
                data = http_json(f"{CORE_URL}/health", timeout=5)
                if data and data.get("ok") and data.get("version") == version:
                    return True
            except Exception:
                pass
            time.sleep(3)
        return False

    def install(self, version: str) -> bool:
        current = self.current
        if version == current:
            self.state.set(state="prêt", message=f"Déjà en version {version}")
            return True
        log.info("Mise à jour %s → %s", current, version)
        self.state.set(state="téléchargement", message=f"Téléchargement de la version {version}…", target=version)
        notify_core("downloading", version)

        for image in self.images(version):
            r = run(["docker", "pull", image], timeout=1800)
            if r.returncode != 0:
                msg = f"Téléchargement impossible de {image} : {r.stderr.strip()[-300:]}"
                self.state.set(state="erreur", message=msg)
                self.state.record("échec", current, version, msg)
                notify_core("failed", version, msg)
                return False
            if not self.verify(image):
                msg = f"Signature invalide pour {image} : mise à jour annulée par sécurité"
                self.state.set(state="erreur", message=msg)
                self.state.record("refusée", current, version, msg)
                notify_core("failed", version, msg)
                return False

        self.state.set(state="sauvegarde", message="Sauvegarde des données…")
        backup = self.backup(current)

        self.state.set(state="installation", message=f"Installation de la version {version}…")
        notify_core("installing", version)
        time.sleep(2)  # laisse aux hubs le temps d'afficher « mise à jour »
        self.update_deploy_files(current, version)
        set_env({"NELLY_VERSION": version, "NELLY_PREVIOUS_VERSION": current})
        r = compose("up", "-d", "--remove-orphans", *self.services())
        if r.returncode != 0:
            log.error("docker compose up a échoué : %s", r.stderr[-800:])
        healthy = r.returncode == 0 and self.wait_healthy(version)
        if not healthy:
            log.error("La nouvelle version ne démarre pas, retour à %s", current)
            self.state.set(state="retour arrière", message=f"La version {version} ne démarre pas, retour à {current}…")
            compose("stop", "core")
            self.restore(backup)
            self.restore_deploy_files(current)
            set_env({"NELLY_VERSION": current, "NELLY_PREVIOUS_VERSION": read_env().get("NELLY_PREVIOUS_VERSION", current)})
            compose("up", "-d", "--remove-orphans", *self.services())
            ok = self.wait_healthy(current)
            msg = f"La version {version} a échoué ; version {current} restaurée" + ("" if ok else " (vérifie le serveur !)")
            self.state.set(state="erreur", message=msg)
            self.state.record("annulée", current, version, msg)
            notify_core("failed", version, msg)
            return False

        self.state.set(state="prêt", current=version, previous=current, message=f"Version {version} installée")
        self.state.record("réussie", current, version)
        notify_core("done", version)
        run(["docker", "image", "prune", "-f"], timeout=300)
        self.self_update(version)
        return True

    def self_update(self, version: str) -> None:
        """L'updater ne peut pas se remplacer lui-même : un conteneur éphémère s'en charge."""
        image = f"{IMAGE_PREFIX}/nelly-updater:{version}"
        run([
            "docker", "run", "-d", "--rm", "--name", f"nelly-updater-swap-{int(time.time())}",
            "-v", "/var/run/docker.sock:/var/run/docker.sock",
            "-v", f"{NELLY_DIR}:{NELLY_DIR}",
            "--entrypoint", "sh", image,
            "-c", f"sleep 5 && docker compose --project-directory {NELLY_DIR} up -d --no-deps updater",
        ])

    def rollback(self) -> bool:
        previous = self.state.data.get("previous") or read_env().get("NELLY_PREVIOUS_VERSION")
        if not previous or previous == self.current:
            self.state.set(message="Pas de version précédente connue")
            return False
        return self.install(previous)

    # ---------------------------------------------------------------- loop
    def handle_request(self) -> None:
        path = STATE_DIR / "request.json"
        if not path.exists():
            return
        try:
            req = json.loads(path.read_text())
        except json.JSONDecodeError:
            req = {}
        path.unlink(missing_ok=True)
        action = req.get("action")
        if action == "check":
            self.check()
        elif action == "install":
            version = req.get("version") or self.check()
            if version:
                self.install(version)
        elif action == "rollback":
            self.rollback()

    def loop(self) -> None:
        self.state.set(state="prêt", current=self.current, message=f"Version {self.current} — updater démarré")
        while True:
            try:
                self.handle_request()
                if time.time() - self.last_check > CHECK_INTERVAL:
                    latest = self.check()
                    s = settings()
                    if latest and s.get("auto_update") and newer(latest, self.current) and in_window(s.get("window", "")):
                        self.install(latest)
                    elif latest and newer(latest, self.current) and s.get("auto_update"):
                        # Version disponible mais hors fenêtre : on revérifie toutes les 10 min.
                        self.last_check = time.time() - CHECK_INTERVAL + 600
            except Exception as exc:
                log.exception("Erreur de l'updater")
                self.state.set(state="erreur", message=str(exc)[:300])
            time.sleep(10)


def main() -> None:
    logging.basicConfig(level=os.environ.get("NELLY_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    if not shutil.which("docker"):
        raise SystemExit("La commande docker est introuvable dans le conteneur de l'updater")
    Updater().loop()


if __name__ == "__main__":
    main()
