"""API interne utilisée par le service vision (caméras) et l'updater."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..app import App
from .deps import require_internal

router = APIRouter(prefix="/api/internal")


@router.get("/vision/config")
async def vision_config(app: App = Depends(require_internal)):
    return {
        "cameras": [c for c in app.cameras.list(include_password=True) if c["enabled"]],
        "users": [{"id": u["id"], "name": u["name"]} for u in app.users.list()],
        "faces_dir": str(app.config.path("faces")),
        "snapshots_dir": str(app.config.path("snapshots")),
        "unknown_min_frames": int(app.settings.get("unknown_person_min_frames")),
    }


class VisionEvent(BaseModel):
    type: str  # person.detected | person.unknown | motion.detected
    camera_id: str
    user_id: str | None = None
    confidence: float | None = None
    snapshot: str | None = None
    face_visible: bool = False


@router.post("/vision/event")
async def vision_event(ev: VisionEvent, app: App = Depends(require_internal)):
    cam = app.cameras.get(ev.camera_id)
    if not cam:
        return {"ignored": "camera inconnue"}
    snapshot = None
    if ev.snapshot:
        path = app.config.path("snapshots") / Path(ev.snapshot).name
        snapshot = str(path) if path.exists() else None
    base: dict[str, Any] = {
        "camera": cam["id"],
        "camera_name": cam["name"],
        "room": cam["room"],
        "is_entrance": cam["is_entrance"],
        "snapshot": snapshot,
    }
    if ev.type == "person.detected":
        user = app.users.get(ev.user_id) if ev.user_id else None
        if user:
            await app.presence.seen(user["id"], cam["room"], "caméra")
        await app.events.emit(
            "person.detected",
            {
                **base,
                "user": user["id"] if user else None,
                "user_name": user["name"] if user else None,
                "known": bool(user),
                "face_visible": ev.face_visible,
                "confidence": ev.confidence,
            },
        )
    elif ev.type == "person.unknown":
        await app.events.emit("person.unknown", base)
    elif ev.type == "motion.detected":
        await app.events.emit("motion.detected", base)
    return {"ok": True}


@router.post("/vision/status")
async def vision_status(status: dict[str, Any], app: App = Depends(require_internal)):
    app.vision_status = {**status, "received_at": time.time()}
    return {"ok": True}


class UpdaterNotice(BaseModel):
    state: str
    version: str | None = None
    message: str | None = None


@router.post("/updater/notice")
async def updater_notice(notice: UpdaterNotice, app: App = Depends(require_internal)):
    """L'updater prévient avant de redémarrer : les hubs affichent « mise à jour »."""
    await app.events.emit("update." + notice.state, notice.model_dump())
    if notice.state == "installing":
        await app.hubs.broadcast({"type": "update", "version": notice.version})
    return {"ok": True}
