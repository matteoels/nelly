"""Caméras Reolink côté serveur : captures pour Claude, l'écran des hubs et
l'enregistrement des visages. La détection en continu est faite par le
service `vision` (conteneur séparé)."""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nelly_common.reolink import ReolinkCamera

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.cameras")

SNAPSHOT_KEEP_SECONDS = 7 * 24 * 3600


class CameraService:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._clients: dict[str, tuple[str, ReolinkCamera]] = {}
        self._lock = asyncio.Lock()

    # ----------------------------------------------------------------- CRUD
    def list(self, include_password: bool = False) -> list[dict[str, Any]]:
        rows = self.app.db.query("SELECT * FROM cameras ORDER BY room, name")
        out = []
        for row in rows:
            row = dict(row)
            row["use_https"] = bool(row["use_https"])
            row["is_entrance"] = bool(row["is_entrance"])
            row["enabled"] = bool(row["enabled"])
            if include_password:
                row["password"] = self.app.box.decrypt(row["password"])
            else:
                row["password"] = "********" if row["password"] else ""
            out.append(row)
        return out

    def get(self, camera_id: str, include_password: bool = False) -> dict[str, Any] | None:
        for cam in self.list(include_password):
            if cam["id"] == camera_id:
                return cam
        return None

    def find(self, name_or_id: str | None) -> dict[str, Any] | None:
        if not name_or_id:
            return None
        wanted = name_or_id.strip().lower()
        cams = self.list()
        for cam in cams:
            if cam["id"] == name_or_id or cam["name"].lower() == wanted:
                return cam
        for cam in cams:
            if (cam["room"] or "").lower() == wanted or wanted in cam["name"].lower():
                return cam
        return None

    def save(self, values: dict[str, Any], camera_id: str | None = None) -> dict[str, Any]:
        fields = {
            "name": str(values.get("name") or "Caméra").strip(),
            "room": (values.get("room") or "").strip() or None,
            "host": str(values.get("host") or "").strip(),
            "port": int(values["port"]) if values.get("port") else None,
            "use_https": int(bool(values.get("use_https"))),
            "username": (values.get("username") or "admin").strip(),
            "channel": int(values.get("channel") or 0),
            "is_entrance": int(bool(values.get("is_entrance"))),
            "enabled": int(values.get("enabled", True) not in (False, 0, "0")),
        }
        if not fields["host"]:
            raise ValueError("Adresse IP de la caméra manquante")
        password = values.get("password")
        if password and password != "********":
            fields["password"] = self.app.box.encrypt(password)
        if camera_id:
            self.app.db.update("cameras", "id", camera_id, fields)
        else:
            camera_id = "cam-" + secrets.token_hex(3)
            self.app.db.insert("cameras", {"id": camera_id, "created_at": time.time(), "password": "", **fields})
        self._clients.pop(camera_id, None)
        return self.get(camera_id)  # type: ignore[return-value]

    def delete(self, camera_id: str) -> None:
        self.app.db.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
        self._clients.pop(camera_id, None)

    # ------------------------------------------------------------ snapshots
    async def _client(self, camera_id: str) -> ReolinkCamera:
        cam = self.get(camera_id, include_password=True)
        if not cam:
            raise ValueError(f"Caméra inconnue : {camera_id}")
        signature = f"{cam['host']}|{cam['port']}|{cam['use_https']}|{cam['username']}|{cam['password']}|{cam['channel']}"
        cached = self._clients.get(camera_id)
        if cached and cached[0] == signature:
            return cached[1]
        client = ReolinkCamera(
            cam["host"], cam["username"] or "admin", cam["password"], cam["port"], cam["use_https"], cam["channel"]
        )
        self._clients[camera_id] = (signature, client)
        return client

    async def snapshot(self, camera_id: str) -> bytes:
        client = await self._client(camera_id)
        return await client.snapshot()

    async def save_snapshot(self, camera_id: str, image: bytes | None = None) -> Path:
        image = image or await self.snapshot(camera_id)
        folder = self.app.config.path("snapshots")
        path = folder / f"{camera_id}-{int(time.time() * 1000)}.jpg"
        path.write_bytes(image)
        self.cleanup()
        return path

    def cleanup(self) -> None:
        folder = self.app.config.path("snapshots")
        limit = time.time() - SNAPSHOT_KEEP_SECONDS
        for f in folder.glob("*.jpg"):
            try:
                if f.stat().st_mtime < limit:
                    f.unlink()
            except OSError:
                pass

    async def test(self, camera_id: str) -> dict[str, Any]:
        client = await self._client(camera_id)
        info = await client.device_info()
        state = await client.detection_state()
        return {"model": info.get("model"), "name": info.get("name"), "ai_person_detection": state.ai_supported}

    async def close(self) -> None:
        for _, client in self._clients.values():
            await client.close()
