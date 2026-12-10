"""Utilisateurs de la maison (profils, pas de comptes : seul l'hôte a un mot de passe)."""
from __future__ import annotations

import difflib
import json
import re
import secrets
import time
import unicodedata
from typing import Any

from .db import Database

GUEST = {"id": "guest", "name": "Invité", "role": "guest", "aliases": [], "notes": "", "ntfy_topic": None}
ROLES = ("admin", "member", "child", "guest")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def slugify(text: str) -> str:
    return normalize(text).replace(" ", "-") or "user"


class Users:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _decode(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        row = dict(row)
        try:
            row["aliases"] = json.loads(row.get("aliases") or "[]")
        except json.JSONDecodeError:
            row["aliases"] = []
        return row

    def list(self) -> list[dict[str, Any]]:
        return [self._decode(r) for r in self.db.query("SELECT * FROM users ORDER BY name")]  # type: ignore[misc]

    def get(self, user_id: str | None) -> dict[str, Any] | None:
        if not user_id:
            return None
        if user_id == "guest":
            return dict(GUEST)
        return self._decode(self.db.one("SELECT * FROM users WHERE id = ?", (user_id,)))

    def find(self, name_or_id: str | None) -> dict[str, Any] | None:
        """Retrouve un utilisateur par id, prénom ou surnom (tolère les fautes)."""
        if not name_or_id:
            return None
        direct = self.get(name_or_id)
        if direct:
            return direct
        wanted = normalize(name_or_id)
        best, best_score = None, 0.0
        for user in self.list():
            for candidate in [user["name"], *user["aliases"]]:
                score = difflib.SequenceMatcher(None, wanted, normalize(candidate)).ratio()
                if score > best_score:
                    best, best_score = user, score
        return best if best_score >= 0.8 else None

    def create(self, name: str, role: str = "member", aliases: list[str] | None = None, **extra: Any) -> dict[str, Any]:
        base = slugify(name)
        user_id = base
        while self.db.one("SELECT id FROM users WHERE id = ?", (user_id,)) or user_id == "guest":
            user_id = f"{base}-{secrets.token_hex(2)}"
        self.db.insert(
            "users",
            {
                "id": user_id,
                "name": name.strip(),
                "role": role if role in ROLES else "member",
                "aliases": json.dumps(aliases or [], ensure_ascii=False),
                "ntfy_topic": extra.get("ntfy_topic") or f"nelly-{user_id}-{secrets.token_hex(6)}",
                "presence_source": extra.get("presence_source") or None,
                "notes": extra.get("notes", ""),
                "created_at": time.time(),
            },
        )
        return self.get(user_id)  # type: ignore[return-value]

    def update(self, user_id: str, values: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"name", "role", "aliases", "ntfy_topic", "presence_source", "notes"}
        clean = {k: v for k, v in values.items() if k in allowed}
        if "aliases" in clean:
            clean["aliases"] = json.dumps(clean["aliases"] or [], ensure_ascii=False)
        if "role" in clean and clean["role"] not in ROLES:
            clean.pop("role")
        self.db.update("users", "id", user_id, clean)
        return self.get(user_id)

    def delete(self, user_id: str) -> None:
        self.db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self.db.execute("DELETE FROM presence WHERE user_id = ?", (user_id,))
