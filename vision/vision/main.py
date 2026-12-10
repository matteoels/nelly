"""Service vision : surveille les caméras Reolink et reconnaît les visages.

Pour chaque caméra :
1. On interroge la caméra chaque seconde : « vois-tu une personne ? » (IA Reolink),
   ou « y a-t-il du mouvement ? » pour les modèles sans IA.
2. Si oui, on prend quelques images et on cherche les visages connus.
3. On prévient le serveur Nelly : personne reconnue, visage inconnu, mouvement.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx

from nelly_common.reolink import ReolinkCamera

from .faces import FaceEngine

log = logging.getLogger("nelly.vision")

CORE_URL = os.environ.get("NELLY_CORE_URL", "http://core:8000").rstrip("/")
TOKEN = os.environ.get("NELLY_INTERNAL_TOKEN", "")
DATA_DIR = Path(os.environ.get("NELLY_DATA_DIR", "/data"))
MODELS_DIR = Path(os.environ.get("NELLY_VISION_MODELS", "/app/models"))
POLL_SECONDS = float(os.environ.get("NELLY_VISION_POLL", "1.0"))
FACE_THRESHOLD = float(os.environ.get("NELLY_FACE_THRESHOLD", "0.40"))
BURST_FRAMES = 3
BURST_GAP = 0.6
RECHECK_SECONDS = 5  # personne toujours présente : nouvelle analyse toutes les 5 s
SEEN_COOLDOWN = 30  # même personne, même caméra : un événement toutes les 30 s max
UNKNOWN_COOLDOWN = 90
MOTION_COOLDOWN = 30


class CoreClient:
    def __init__(self) -> None:
        self.http = httpx.AsyncClient(base_url=CORE_URL, headers={"x-nelly-internal": TOKEN}, timeout=10)

    async def config(self) -> dict[str, Any]:
        r = await self.http.get("/api/internal/vision/config")
        r.raise_for_status()
        return r.json()

    async def event(self, payload: dict[str, Any]) -> None:
        try:
            await self.http.post("/api/internal/vision/event", json=payload)
        except httpx.HTTPError as exc:
            log.warning("Événement non transmis au serveur : %s", exc)

    async def status(self, payload: dict[str, Any]) -> None:
        try:
            await self.http.post("/api/internal/vision/status", json=payload)
        except httpx.HTTPError:
            pass


class CameraWorker:
    def __init__(self, service: "VisionService", cam: dict[str, Any]) -> None:
        self.service = service
        self.cam = cam
        self.id = cam["id"]
        self.client = ReolinkCamera(
            cam["host"], cam.get("username") or "admin", cam.get("password") or "", cam.get("port"),
            bool(cam.get("use_https")), cam.get("channel") or 0,
        )
        self.status: dict[str, Any] = {"ok": False, "error": None, "ai": None, "last_detection": None}
        self._last_sent: dict[str, float] = {}
        self._active_since: float | None = None
        self._last_analysis = 0.0
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self.client.close()

    def _cooldown(self, key: str, seconds: float) -> bool:
        now = time.time()
        if now - self._last_sent.get(key, 0) < seconds:
            return False
        self._last_sent[key] = now
        return True

    async def run(self) -> None:
        backoff = 5
        while True:
            try:
                state = await self.client.detection_state()
                self.status.update(ok=True, error=None, ai=state.ai_supported)
                backoff = 5
                active = state.person or (not state.ai_supported and state.motion)
                now = time.time()
                if active:
                    if self._active_since is None:
                        self._active_since = now
                        self.status["last_detection"] = now
                        await self.analyze(person_by_ai=state.person)
                    elif now - self._last_analysis > RECHECK_SECONDS:
                        await self.analyze(person_by_ai=state.person)
                else:
                    self._active_since = None
                await asyncio.sleep(POLL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status.update(ok=False, error=str(exc)[:200])
                log.warning("Caméra %s : %s (nouvel essai dans %ss)", self.cam["name"], exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 120)

    async def analyze(self, person_by_ai: bool) -> None:
        self._last_analysis = time.time()
        engine = self.service.engine
        recognized: dict[str, float] = {}
        unknown_frames = 0
        any_face = False
        best_frame: bytes | None = None
        for i in range(BURST_FRAMES):
            try:
                jpeg = await self.client.snapshot()
            except Exception as exc:
                log.debug("Capture impossible : %s", exc)
                break
            best_frame = best_frame or jpeg
            results = await asyncio.to_thread(engine.analyze, jpeg) if engine else []
            if results:
                any_face = True
                best_frame = jpeg
            for r in results:
                if r.user_id:
                    recognized[r.user_id] = max(recognized.get(r.user_id, 0), r.score)
                else:
                    unknown_frames += 1
            if recognized:
                break
            if i < BURST_FRAMES - 1:
                await asyncio.sleep(BURST_GAP)

        snapshot = self.service.save_snapshot(self.id, best_frame) if best_frame else None
        core = self.service.core
        for user_id, score in recognized.items():
            if self._cooldown(f"user:{user_id}", SEEN_COOLDOWN):
                await core.event({"type": "person.detected", "camera_id": self.id, "user_id": user_id,
                                  "confidence": round(score, 3), "snapshot": snapshot, "face_visible": True})
        if recognized:
            return
        min_frames = self.service.unknown_min_frames
        if any_face and unknown_frames >= min_frames and self._cooldown("unknown", UNKNOWN_COOLDOWN):
            await core.event({"type": "person.unknown", "camera_id": self.id, "snapshot": snapshot, "face_visible": True})
        if person_by_ai and self._cooldown("person", SEEN_COOLDOWN):
            await core.event({"type": "person.detected", "camera_id": self.id, "snapshot": snapshot, "face_visible": any_face})
        elif not person_by_ai and self._cooldown("motion", MOTION_COOLDOWN):
            await core.event({"type": "motion.detected", "camera_id": self.id, "snapshot": snapshot})


class VisionService:
    def __init__(self) -> None:
        self.core = CoreClient()
        self.workers: dict[str, tuple[str, CameraWorker]] = {}
        self.engine: FaceEngine | None = None
        self.unknown_min_frames = 2
        self.snapshots_dir = DATA_DIR / "snapshots"

    def save_snapshot(self, camera_id: str, jpeg: bytes) -> str:
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        name = f"{camera_id}-{int(time.time() * 1000)}.jpg"
        (self.snapshots_dir / name).write_bytes(jpeg)
        return name

    async def sync(self) -> None:
        cfg = await self.core.config()
        self.unknown_min_frames = int(cfg.get("unknown_min_frames", 2))
        self.snapshots_dir = Path(cfg.get("snapshots_dir") or self.snapshots_dir)
        faces_dir = Path(cfg.get("faces_dir") or DATA_DIR / "faces")
        if self.engine is None:
            try:
                self.engine = FaceEngine(MODELS_DIR, faces_dir, FACE_THRESHOLD)
            except Exception as exc:
                log.error("Reconnaissance faciale indisponible : %s", exc)
        if self.engine:
            await asyncio.to_thread(self.engine.reload_if_changed, [u["id"] for u in cfg.get("users", [])])

        wanted = {c["id"]: c for c in cfg.get("cameras", [])}
        for cam_id in list(self.workers):
            signature, worker = self.workers[cam_id]
            if cam_id not in wanted or _signature(wanted[cam_id]) != signature:
                await worker.stop()
                del self.workers[cam_id]
        for cam_id, cam in wanted.items():
            if cam_id not in self.workers:
                worker = CameraWorker(self, cam)
                worker.start()
                self.workers[cam_id] = (_signature(cam), worker)
                log.info("Surveillance de la caméra %s (%s)", cam["name"], cam["host"])

    async def run(self) -> None:
        while True:
            try:
                await self.sync()
            except Exception as exc:
                log.warning("Serveur Nelly injoignable : %s", exc)
            await self.core.status(
                {
                    "cameras": {cid: w.status for cid, (_, w) in self.workers.items()},
                    "faces": self.engine.status if self.engine else {},
                    "face_engine": bool(self.engine),
                }
            )
            await asyncio.sleep(30)


def _signature(cam: dict[str, Any]) -> str:
    keys = ("host", "port", "use_https", "username", "password", "channel", "name", "room")
    return "|".join(str(cam.get(k)) for k in keys)


def main() -> None:
    logging.basicConfig(level=os.environ.get("NELLY_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not TOKEN:
        raise SystemExit("NELLY_INTERNAL_TOKEN manquant")
    asyncio.run(VisionService().run())


if __name__ == "__main__":
    main()
