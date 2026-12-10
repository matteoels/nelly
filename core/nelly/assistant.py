"""Chef d'orchestre : une phrase arrive d'un hub → qui parle → Claude → réponse.

Gère aussi les « visiteurs » : quand Nelly ne reconnaît pas quelqu'un (voix ou visage
inconnus), elle ouvre une conversation visiteur sur ce hub, fait connaissance comme
le ferait un humain, puis enregistre la personne (users.register_guest).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import secrets
import time
from typing import TYPE_CHECKING, Any

from .automations.logic import is_night
from .brain import BrainError, Request
from .events import Event
from .users import normalize
from .voice.audio import duration_seconds

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.assistant")

# Commandes traitées localement, sans appeler Claude (instantané et gratuit).
STOP_WORDS = {"stop", "arrete", "arrete toi", "tais toi", "silence", "chut", "annule", "laisse tomber", "c est bon", "rien"}
RESET_WORDS = {"nouvelle conversation", "oublie la conversation", "on change de sujet"}

VISITOR_TTL = 10 * 60  # une conversation visiteur s'arrête après 10 min sans échange
UNKNOWN_SNAPSHOT_TTL = 10 * 60
GREETING_EVENT = (
    "[Événement de la maison, ce n'est pas une phrase de la personne : la caméra de cette pièce vient de voir "
    "quelqu'un que tu ne connais pas. Cette personne ne t'a encore rien dit. Salue-la chaleureusement, dis que "
    "tu ne crois pas la connaître, et demande-lui gentiment qui elle est. Une ou deux phrases.]"
)


class Assistant:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._locks: dict[str, asyncio.Lock] = {}
        self.visitors: dict[str, dict[str, Any]] = {}
        self._last_greeting: dict[str, float] = {}
        self._unknown_snapshots: dict[str, tuple[str, float]] = {}
        app.events.subscribe("person.unknown", self._on_unknown_person)

    # ------------------------------------------------------------ visiteurs
    def visitor_session(self, hub_id: str | None) -> dict[str, Any] | None:
        if not hub_id:
            return None
        session = self.visitors.get(hub_id)
        if session and time.time() - session["last"] > VISITOR_TTL:
            self.visitors.pop(hub_id, None)
            return None
        return session

    def start_visitor(self, hub_id: str) -> dict[str, Any]:
        hub = self.app.hubs.get(hub_id) or {}
        session = {
            "id": "visitor-" + secrets.token_hex(4),
            "user_id": None,
            "claimed": False,
            "samples": [],
            "room": hub.get("room"),
            "started": time.time(),
            "last": time.time(),
        }
        self.visitors[hub_id] = session
        return session

    def visitor_user(self, hub_id: str | None) -> dict[str, Any] | None:
        """La personne avec qui Nelly fait connaissance sur ce hub (ou None)."""
        session = self.visitor_session(hub_id)
        if not session:
            return None
        if session["user_id"]:
            user = self.app.users.get(session["user_id"])
            if user:
                user = dict(user)
                if session["claimed"]:
                    user["claimed"] = True
                return user
        return {"id": session["id"], "name": "Visiteur", "role": "guest", "visitor": True, "aliases": [], "notes": ""}

    def bind_visitor(self, hub_id: str, user_id: str, claimed: bool) -> None:
        session = self.visitor_session(hub_id) or self.start_visitor(hub_id)
        session["user_id"] = user_id
        session["claimed"] = claimed
        session["last"] = time.time()

    def end_visitor(self, hub_id: str) -> None:
        self.visitors.pop(hub_id, None)

    def latest_unknown_snapshot(self, room: str | None) -> str | None:
        if not room:
            return None
        found = self._unknown_snapshots.get(room.strip().lower())
        if found and time.time() - found[1] < UNKNOWN_SNAPSHOT_TTL:
            return found[0]
        return None

    async def _on_unknown_person(self, event: Event) -> None:
        room = event.data.get("room")
        if room and event.data.get("snapshot"):
            self._unknown_snapshots[room.strip().lower()] = (event.data["snapshot"], time.time())
        s = self.app.settings
        if not room or not s.get("greet_strangers") or is_night(s):
            return
        hubs = self.app.hubs.in_room(room)
        if not hubs:
            return  # caméra extérieure ou pièce sans hub : on ne salue pas dans le vide
        key = room.strip().lower()
        cooldown = float(s.get("stranger_cooldown_minutes")) * 60
        if time.time() - self._last_greeting.get(key, 0) < cooldown or self.visitor_session(hubs[0]):
            return
        self._last_greeting[key] = time.time()
        await self.greet_stranger(hubs[0])

    async def greet_stranger(self, hub_id: str) -> str:
        """Nelly prend l'initiative de saluer une personne inconnue."""
        app = self.app
        hub = app.hubs.get(hub_id) or {}
        self.start_visitor(hub_id)
        user = self.visitor_user(hub_id) or {}
        env = self.build_env(hub, None)
        env["identity"] = {"method": "caméra (visage inconnu)", "confidence": "aucune"}
        try:
            result = await app.brain.handle(
                Request(text=GREETING_EVENT, user=user, hub_id=hub_id, room=hub.get("room"), env=env, source="event")
            )
            reply = result.text
        except BrainError as exc:
            log.warning("Accueil impossible : %s", exc)
            return ""
        if reply:
            await app.speech.say(reply, [hub_id], env=env, follow_up=True)
        await app.events.emit("visitor.greeted", {"hub": hub_id, "room": hub.get("room")})
        return reply

    # ------------------------------------------------------------- requêtes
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
            identity: dict[str, Any] = {"method": "choisi", "confidence": "haute"}
        else:
            user, identity = await app.identity.identify(hub_id or "", room, pcm)
            if identity.get("stranger") and hub_id:
                # Voix inconnue : Nelly va faire connaissance.
                self.start_visitor(hub_id)
                user = self.visitor_user(hub_id)
        user = user or {"id": "guest", "name": "Invité", "role": "guest"}
        env = self.build_env(hub, level_db)
        env["identity"] = identity

        session = self.visitor_session(hub_id)
        if session and (user.get("visitor") or user.get("id") == session.get("user_id")):
            session["last"] = time.time()
            if pcm and duration_seconds(pcm) >= 1.2:
                session["samples"] = (session["samples"] + [pcm])[-5:]

        if hub_id:
            await app.hubs.send(hub_id, {"type": "transcript", "text": text, "user": user["name"]})
        if user["id"] != "guest" and not user.get("visitor") and not user.get("claimed"):
            await app.presence.seen(user["id"], room, "voix")
        await app.events.emit(
            "voice.request",
            {"user": user["id"], "user_name": user["name"], "hub": hub_id, "room": room, "text": text, "source": source},
        )

        if norm in STOP_WORDS:
            if hub_id:
                await app.hubs.send(hub_id, {"type": "stop"})
                await app.hubs.set_state(hub_id, "idle")
                app.forms.cancel_all(hub_id)
            return ""
        if norm in RESET_WORDS:
            app.brain.reset_conversation(user["id"])
            reply = "D'accord, on repart de zéro."
            if hub_id:
                await app.speech.say(reply, [hub_id], env=env)
            return reply

        async def say_interim(interim: str) -> None:
            if hub_id:
                await app.speech.say(interim, [hub_id], env=env)
                await app.hubs.set_state(hub_id, "thinking")

        lock = self._locks.setdefault(user["id"], asyncio.Lock())
        async with lock:  # une seule requête à la fois par personne
            if hub_id:
                await app.hubs.set_state(hub_id, "thinking")
            try:
                result = await app.brain.handle(
                    Request(text=text, user=user, hub_id=hub_id, room=room, env=env, source=source),
                    on_interim=say_interim,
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
