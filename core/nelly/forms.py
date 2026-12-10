"""Formulaires affichés sur l'écran d'un hub.

Quand la voix ne suffit pas (un lien, une date précise, une couleur, une photo…),
Nelly ouvre un formulaire sur la tablette et ATTEND la réponse avant de continuer.
Côté Claude, c'est un outil qui ne rend la main qu'une fois le formulaire validé,
annulé, ou après un délai.

Protocole :
  serveur → hub  {"type": "form", "id", "title", "message", "fields": [...], "submit_label"}
  hub → serveur  {"type": "form_result", "id", "values": {...}}  ou  {"type": "form_cancel", "id"}
  serveur → hub  {"type": "form_close", "id"}  (délai dépassé)
Les photos sont d'abord envoyées par HTTP (POST /api/hub/upload) puis référencées « upload:<id> ».
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.forms")

FIELD_TYPES = {
    "text", "textarea", "number", "range", "date", "time", "datetime", "color",
    "select", "multiselect", "boolean", "url", "email", "phone", "image", "user",
}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
UPLOAD_RE = re.compile(r"^upload:([a-f0-9]{16})$")
UPLOAD_KEEP_SECONDS = 7 * 24 * 3600
MAX_TIMEOUT = 600


class FormError(Exception):
    pass


class FormManager:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._pending: dict[str, tuple[asyncio.Future, str, list[dict[str, Any]]]] = {}

    # ------------------------------------------------------------ fields
    def normalize_fields(self, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not isinstance(fields, list) or not fields:
            raise FormError("Il faut au moins un champ")
        out = []
        for raw in fields[:20]:
            if not isinstance(raw, dict):
                raise FormError(f"Champ invalide : {raw!r}")
            name = str(raw.get("name", ""))
            ftype = str(raw.get("type", "text"))
            if not NAME_RE.match(name):
                raise FormError(f"Nom de champ invalide : {name!r} (lettres, chiffres, _)")
            if ftype not in FIELD_TYPES:
                raise FormError(f"Type de champ inconnu : {ftype} (possibles : {', '.join(sorted(FIELD_TYPES))})")
            field = {
                "name": name,
                "type": ftype,
                "label": str(raw.get("label") or name),
                "required": bool(raw.get("required", True)),
                "placeholder": str(raw.get("placeholder") or ""),
                "default": raw.get("default"),
                "help": str(raw.get("help") or ""),
            }
            if ftype in {"number", "range"}:
                for key in ("min", "max", "step"):
                    if raw.get(key) is not None:
                        field[key] = float(raw[key])
            if ftype in {"select", "multiselect"}:
                options = [str(o) for o in (raw.get("options") or [])]
                if not options:
                    raise FormError(f"Le champ {name} a besoin d'options")
                field["options"] = options
            if ftype == "user":
                # Liste des habitants fournie par le serveur.
                field["type"] = "select"
                field["options"] = [u["name"] for u in self.app.users.list()]
            out.append(field)
        return out

    def _clean(self, fields: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for f in fields:
            v = values.get(f["name"])
            if v in (None, "", []):
                clean[f["name"]] = None
                continue
            t = f["type"]
            try:
                if t in {"number", "range"}:
                    clean[f["name"]] = float(v) if "." in str(v) else int(v)
                elif t == "boolean":
                    clean[f["name"]] = v in (True, "true", "on", "1", 1)
                elif t == "multiselect":
                    clean[f["name"]] = [str(x) for x in (v if isinstance(v, list) else [v])]
                elif t == "image":
                    clean[f["name"]] = str(v) if UPLOAD_RE.match(str(v)) else None
                else:
                    clean[f["name"]] = str(v)[:5000]
            except (TypeError, ValueError):
                clean[f["name"]] = str(v)[:5000]
        return clean

    # --------------------------------------------------------------- ask
    async def ask(
        self,
        hub_id: str,
        title: str,
        fields: list[dict[str, Any]],
        message: str = "",
        submit_label: str = "Valider",
        timeout: float = 180,
    ) -> dict[str, Any]:
        fields = self.normalize_fields(fields)
        if not self.app.hubs.online(hub_id):
            raise FormError("Ce hub n'est pas en ligne")
        form_id = secrets.token_hex(6)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[form_id] = (future, hub_id, fields)
        await self.app.hubs.send(
            hub_id,
            {
                "type": "form",
                "id": form_id,
                "title": title,
                "message": message,
                "fields": fields,
                "submit_label": submit_label,
                "timeout": timeout,
            },
        )
        await self.app.events.emit("form.opened", {"hub": hub_id, "title": title})
        try:
            return await asyncio.wait_for(future, timeout=min(float(timeout), MAX_TIMEOUT))
        except asyncio.TimeoutError:
            await self.app.hubs.send(hub_id, {"type": "form_close", "id": form_id})
            return {"status": "timeout", "message": "Personne n'a rempli le formulaire à temps"}
        finally:
            self._pending.pop(form_id, None)

    # ------------------------------------------------------------ photo
    async def capture(self, hub_id: str, countdown: int = 3, facing: str = "user", timeout: float = 30) -> dict[str, Any]:
        """Demande au hub de prendre une photo avec sa caméra (compte à rebours visible à l'écran)."""
        if not self.app.hubs.online(hub_id):
            raise FormError("Ce hub n'est pas en ligne")
        capture_id = secrets.token_hex(6)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[capture_id] = (future, hub_id, [])
        await self.app.hubs.send(
            hub_id,
            {"type": "capture", "id": capture_id, "countdown": max(0, min(int(countdown), 10)), "facing": facing},
        )
        try:
            return await asyncio.wait_for(future, timeout=timeout + countdown)
        except asyncio.TimeoutError:
            return {"status": "timeout", "message": "La tablette n'a pas envoyé de photo"}
        finally:
            self._pending.pop(capture_id, None)

    def resolve_capture(self, hub_id: str, capture_id: str, ref: str | None, error: str | None = None) -> bool:
        pending = self._pending.get(capture_id)
        if not pending:
            return False
        future, owner, _ = pending
        if owner != hub_id or future.done():
            return False
        if ref and self.upload_path(ref):
            future.set_result({"status": "ok", "ref": ref})
        else:
            future.set_result({"status": "error", "message": error or "Photo impossible"})
        return True

    def resolve(self, hub_id: str, form_id: str, values: dict[str, Any] | None) -> bool:
        pending = self._pending.get(form_id)
        if not pending:
            return False
        future, owner, fields = pending
        if owner != hub_id or future.done():
            return False
        if values is None:
            future.set_result({"status": "cancelled", "message": "La personne a annulé le formulaire"})
        else:
            future.set_result({"status": "submitted", "values": self._clean(fields, values)})
        return True

    def cancel_all(self, hub_id: str) -> None:
        for form_id, (future, owner, _) in list(self._pending.items()):
            if owner == hub_id and not future.done():
                future.set_result({"status": "cancelled", "message": "Formulaire fermé"})

    # ------------------------------------------------------------ uploads
    def uploads_dir(self) -> Path:
        return self.app.config.path("uploads")

    def save_upload(self, data: bytes) -> str:
        """Enregistre une photo envoyée par un hub (redimensionnée, JPEG). Retourne « upload:<id> »."""
        from PIL import Image, ImageOps

        try:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        except Exception:
            raise FormError("Ce fichier n'est pas une image")
        img.thumbnail((1600, 1600))
        upload_id = secrets.token_hex(8)
        img.save(self.uploads_dir() / f"{upload_id}.jpg", format="JPEG", quality=88)
        self._cleanup()
        return f"upload:{upload_id}"

    def upload_path(self, ref: str) -> Path | None:
        m = UPLOAD_RE.match(str(ref or ""))
        if not m:
            return None
        path = self.uploads_dir() / f"{m.group(1)}.jpg"
        return path if path.exists() else None

    def _cleanup(self) -> None:
        limit = time.time() - UPLOAD_KEEP_SECONDS
        for f in self.uploads_dir().glob("*.jpg"):
            try:
                if f.stat().st_mtime < limit:
                    f.unlink()
            except OSError:
                pass
