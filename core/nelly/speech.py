"""Faire parler Nelly sur un ou plusieurs hubs, avec le bon volume."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import TYPE_CHECKING, Any, Iterable

from .automations.logic import is_night
from .voice.text import split_sentences

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.speech")


class Speech:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._generation: dict[str, int] = {}
        self._locks: dict[str, asyncio.Lock] = {}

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

    def cancel(self, hub_id: str) -> None:
        """Le hub a été interrompu (« stop ») : on n'envoie plus la suite de ce qui était en cours."""
        self._generation[hub_id] = self._generation.get(hub_id, 0) + 1

    def _locks_for(self, hubs: list[str]) -> list[asyncio.Lock]:
        return [self._locks.setdefault(h, asyncio.Lock()) for h in sorted(set(hubs))]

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
        voice = self.app.voice
        use_tts = bool(voice and voice.tts_ready)
        # Avec la vraie voix, on découpe en phrases : Nelly commence à parler dès la première,
        # pendant que le serveur prépare la suite (le hub les joue à la file).
        chunks = split_sentences(text) if use_tts else [text]
        chunks = chunks or [text]
        volumes = {h: float(volume) if volume is not None else self.pick_volume(h, env) for h in hubs}
        sent: set[str] = set()
        locks = self._locks_for(hubs)
        for lock in locks:
            await lock.acquire()
        try:
            gens = {h: self._generation.get(h, 0) for h in hubs}
            for i, chunk in enumerate(chunks):
                live = [h for h in hubs if self._generation.get(h, 0) == gens[h]]
                if not live:
                    break
                last = i == len(chunks) - 1
                audio_b64, duration = None, max(1.5, len(chunk) / 14)
                if use_tts:
                    try:
                        audio_b64, duration = await voice.synthesize_b64(chunk)
                    except Exception:
                        log.exception("Synthèse vocale impossible, le hub utilisera sa voix intégrée")
                for hub_id in live:
                    if self._generation.get(hub_id, 0) != gens[hub_id]:
                        continue
                    ok = await self.app.hubs.send(
                        hub_id,
                        {
                            "type": "speak",
                            "id": uuid.uuid4().hex[:8],
                            "text": chunk,
                            "audio": audio_b64,
                            "volume": round(max(0.0, min(1.0, volumes[hub_id])), 2),
                            "follow_up": follow_up and last,
                        },
                    )
                    if ok:
                        sent.add(hub_id)
                        if voice:
                            voice.mark_speaking(hub_id, duration, follow_up=follow_up and last)
        finally:
            for lock in locks:
                lock.release()
        await self.app.events.emit("speech.said", {"text": text[:200], "hubs": hubs, "at": time.time()})
        return len(sent)
