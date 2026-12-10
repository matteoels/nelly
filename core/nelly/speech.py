"""Faire parler Nelly sur un ou plusieurs hubs, avec le bon volume."""
from __future__ import annotations

import logging
import time
import uuid
from typing import TYPE_CHECKING, Any, Iterable

from .automations.logic import is_night

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.speech")


class Speech:
    def __init__(self, app: "App") -> None:
        self.app = app

    def pick_volume(self, hub_id: str, env: dict[str, Any] | None = None) -> float:
        """Volume adapté au contexte : chuchotement, nuit, ou volume normal du hub."""
        s = self.app.settings
        hub = self.app.hubs.get(hub_id) or {}
        base = float(hub.get("volume") or s.get("volume_day"))
        if env and env.get("whisper"):
            return min(base, float(s.get("volume_whisper")))
        if is_night(s):
            return min(base, float(s.get("volume_night")))
        return base

    async def say(
        self,
        text: str,
        hubs: Iterable[str],
        volume: float | None = None,
        env: dict[str, Any] | None = None,
        follow_up: bool = False,
    ) -> int:
        hubs = [h for h in hubs if h]
        text = (text or "").strip()
        if not hubs or not text:
            return 0
        audio_b64, duration = None, max(1.5, len(text) / 14)
        voice = self.app.voice
        if voice and voice.tts_ready:
            try:
                audio_b64, duration = await voice.synthesize_b64(text)
            except Exception:
                log.exception("Synthèse vocale impossible, le hub utilisera sa voix intégrée")
        sent = 0
        for hub_id in hubs:
            vol = float(volume) if volume is not None else self.pick_volume(hub_id, env)
            ok = await self.app.hubs.send(
                hub_id,
                {
                    "type": "speak",
                    "id": uuid.uuid4().hex[:8],
                    "text": text,
                    "audio": audio_b64,
                    "volume": round(max(0.0, min(1.0, vol)), 2),
                    "follow_up": follow_up,
                },
            )
            if ok:
                sent += 1
                if voice:
                    voice.mark_speaking(hub_id, duration, follow_up=follow_up)
        await self.app.events.emit("speech.said", {"text": text[:200], "hubs": hubs, "at": time.time()})
        return sent
