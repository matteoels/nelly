"""Configuration lue au démarrage (variables d'environnement du fichier .env)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from . import __version__


@dataclass
class Config:
    data_dir: Path
    version: str
    secret: str
    internal_token: str
    admin_password: str | None
    public_host: str
    http_port: int
    log_level: str
    enable_voice: bool
    enable_background: bool
    caddy_root_ca: Path
    github_repo: str

    @property
    def db_path(self) -> Path:
        return self.data_dir / "nelly.db"

    def path(self, *parts: str) -> Path:
        p = self.data_dir.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "oui"}


def load_config(**overrides) -> Config:
    data_dir = Path(overrides.pop("data_dir", None) or os.environ.get("NELLY_DATA_DIR", "/data"))
    data_dir.mkdir(parents=True, exist_ok=True)

    secret = os.environ.get("NELLY_SECRET") or ""
    if not secret:
        # Pas de secret fourni : on en génère un et on le garde dans /data.
        secret_file = data_dir / ".secret"
        if secret_file.exists():
            secret = secret_file.read_text().strip()
        else:
            secret = secrets.token_urlsafe(48)
            secret_file.write_text(secret)
            secret_file.chmod(0o600)

    cfg = Config(
        data_dir=data_dir,
        version=__version__,
        secret=secret,
        internal_token=os.environ.get("NELLY_INTERNAL_TOKEN", "") or secret[:32],
        admin_password=os.environ.get("NELLY_ADMIN_PASSWORD") or None,
        public_host=os.environ.get("NELLY_HOST", "localhost"),
        http_port=int(os.environ.get("NELLY_PORT", "8000")),
        log_level=os.environ.get("NELLY_LOG_LEVEL", "INFO"),
        enable_voice=_bool(os.environ.get("NELLY_ENABLE_VOICE"), True),
        enable_background=_bool(os.environ.get("NELLY_ENABLE_BACKGROUND"), True),
        caddy_root_ca=Path(os.environ.get("NELLY_CADDY_ROOT_CA", "/caddy/pki/authorities/local/root.crt")),
        github_repo=os.environ.get("NELLY_GITHUB_REPO", "matteoels/nelly"),
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg
