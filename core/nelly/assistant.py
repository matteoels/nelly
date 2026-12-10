"""Chef d'orchestre : une phrase arrive d'un hub → qui parle → Claude → réponse."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import TYPE_CHECKING, Any

from .automations.logic import is_night
from .brain import BrainError, Request
from .users import normalize

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.assistant")

# Commandes traitées localement, sans appeler Claude (instantané et gratuit).
STOP_WORDS = {"stop", "arrete", "arrete toi", "tais toi", "silence", "chut", "annule", "laisse tomber", "c est bon", "rien"}
RESET_WORDS = {"nouvelle conversation", "oublie la conversation", "on change de sujet"}


class Assistant:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._locks: dict[str, asyncio.Lock] = {}

    def build_env(self, hub: dict[str, Any] | None, level_db: float | None) -> dict[str, Any]:
        s = self.app.settings
        whisper = level_db is not None and level_db < float(s.get("whisper_db_threshold"))
        return {
            "time": dt.datetime.now().strftime("%H:%M"),
            "night": is_night(s),
            "voice_level_db": round(level_db, 1) if level_db is not None else None,
            "whisper": whisper,
            "hub_name": (hub or {}).get("name"),
        }

    async def handle(
        self,
        hub_id: str | None,
        text: str,
        *,
        pcm: bytes | None = None,
        level_db: float | None = None,
        source: str = "voice",
        user_id: str | None = None,
    ) -> str:
        app = self.app
        hub = app.hubs.get(hub_id) if hub_id else None
        room = (hub or {}).get("room")
        text = text.strip()
        norm = normalize(text)

        if user_id:
            user = app.users.get(user_id) or app.users.find(user_id)
            identity = {"method": "choisi", "confidence": "haute"}
        else:
            user, identity = await app.identity.identify(hub_id or "", room, pcm)
        user = user or {"id": "guest", "name": "Invité", "role": "guest"}
        env = self.build_env(hub, level_db)
        env["identity"] = identity

        if hub_id:
            await app.hubs.send(hub_id, {"type": "transcript", "text": text, "user": user["name"]})
        if user["id"] != "guest":
            await app.presence.seen(user["id"], room, "voix")
        await app.events.emit(
            "voice.request",
            {"user": user["id"], "user_name": user["name"], "hub": hub_id, "room": room, "text": text, "source": source},
        )

        if norm in STOP_WORDS:
            if hub_id:
                await app.hubs.send(hub_id, {"type": "stop"})
                await app.hubs.set_state(hub_id, "idle")
            return ""
        if norm in RESET_WORDS:
            app.brain.reset_conversation(user["id"])
            reply = "D'accord, on repart de zéro."
            if hub_id:
                await app.speech.say(reply, [hub_id], env=env)
            return reply

        lock = self._locks.setdefault(user["id"], asyncio.Lock())
        async with lock:  # une seule requête à la fois par utilisateur
            if hub_id:
                await app.hubs.set_state(hub_id, "thinking")
            try:
                result = await app.brain.handle(
                    Request(text=text, user=user, hub_id=hub_id, room=room, env=env, source=source)
                )
                reply = result.text
            except BrainError as exc:
                reply = str(exc)
            except Exception:
                log.exception("Erreur pendant le traitement de la requête")
                reply = "Désolée, j'ai eu un problème. Réessaie dans un instant."

        await app.events.emit("voice.reply", {"user": user["id"], "hub": hub_id, "text": reply[:500]})
        if hub_id:
            if reply:
                follow_up = reply.rstrip().endswith("?")
                await app.speech.say(reply, [hub_id], env=env, follow_up=follow_up)
            else:
                await app.hubs.set_state(hub_id, "idle")
        return reply
