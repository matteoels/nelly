"""Qui est à la maison, et dans quelle pièce.

Sources de présence :
- les caméras (visage reconnu) et la voix (utilisateur identifié) : la personne
  est à la maison, dans la pièce de la caméra ou du hub ;
- le téléphone de l'utilisateur (`presence_source`) :
    * `ping:192.168.1.23`  le téléphone répond sur le Wi-Fi
    * `ha:person.matteo`   entité Home Assistant (application compagnon)
  C'est cette source qui permet de détecter les départs et les arrivées
  (événements `user.left` et `user.arrived`).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.presence")

CHECK_INTERVAL = 30
ROOM_MEMORY = 30 * 60  # on retient la pièce d'une personne pendant 30 min


class PresenceTracker:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self._last_signal: dict[str, float] = {}
        self._started = time.time()

    # ----------------------------------------------------------------- read
    def row(self, user_id: str) -> dict[str, Any] | None:
        return self.app.db.one("SELECT * FROM presence WHERE user_id = ?", (user_id,))

    def state(self, user_id: str) -> str:
        row = self.row(user_id)
        return row["state"] if row else "unknown"

    def room_of(self, user_id: str) -> str | None:
        row = self.row(user_id)
        if not row or not row["room"] or not row["last_seen"]:
            return None
        if time.time() - row["last_seen"] > ROOM_MEMORY:
            return None
        return row["room"]

    def users_seen_in_room(self, room: str | None, within: float = 90) -> list[dict[str, Any]]:
        if not room:
            return []
        rows = self.app.db.query(
            "SELECT user_id FROM presence WHERE lower(room) = lower(?) AND last_seen >= ?",
            (room, time.time() - within),
        )
        users = [self.app.users.get(r["user_id"]) for r in rows]
        return [u for u in users if u]

    def home_users(self) -> list[dict[str, Any]]:
        rows = self.app.db.query("SELECT user_id FROM presence WHERE state = 'home'")
        users = [self.app.users.get(r["user_id"]) for r in rows]
        return [u for u in users if u]

    def snapshot(self) -> list[dict[str, Any]]:
        out = []
        for user in self.app.users.list():
            row = self.row(user["id"]) or {}
            out.append(
                {
                    "user_id": user["id"],
                    "name": user["name"],
                    "state": row.get("state", "unknown"),
                    "room": self.room_of(user["id"]),
                    "last_seen": row.get("last_seen"),
                    "via": row.get("via"),
                }
            )
        return out

    # ---------------------------------------------------------------- write
    def _upsert(self, user_id: str, **values: Any) -> None:
        if self.row(user_id) is None:
            self.app.db.insert("presence", {"user_id": user_id, "state": "unknown"})
        self.app.db.update("presence", "user_id", user_id, values)

    async def seen(self, user_id: str, room: str | None, via: str) -> None:
        """Une personne a été vue ou entendue."""
        if not user_id or user_id == "guest":
            return
        now = time.time()
        previous = self.row(user_id)
        values: dict[str, Any] = {"last_seen": now, "via": via}
        if room:
            values["room"] = room
        self._upsert(user_id, **values)
        self._last_signal[user_id] = now
        user = self.app.users.get(user_id)
        await self.app.events.emit(
            "user.seen", {"user": user_id, "user_name": user["name"] if user else user_id, "room": room, "via": via}
        )
        if not previous or previous["state"] != "home":
            await self._set_home(user_id, via, room, previous)

    async def _set_home(self, user_id: str, via: str, room: str | None, previous: dict[str, Any] | None) -> None:
        now = time.time()
        self._upsert(user_id, state="home", since=now)
        if previous and previous["state"] == "away":
            user = self.app.users.get(user_id) or {"name": user_id}
            away = now - (previous["since"] or now)
            log.info("%s est arrivé(e) (absent %d min)", user["name"], away / 60)
            await self.app.events.emit(
                "user.arrived",
                {"user": user_id, "user_name": user["name"], "away_seconds": round(away), "via": via, "room": room},
            )

    async def _set_away(self, user_id: str) -> None:
        previous = self.row(user_id)
        if previous and previous["state"] == "away":
            return
        self._upsert(user_id, state="away", since=time.time(), room=None)
        user = self.app.users.get(user_id) or {"name": user_id}
        log.info("%s est parti(e)", user["name"])
        await self.app.events.emit("user.left", {"user": user_id, "user_name": user["name"]})

    # ------------------------------------------------------------- polling
    def start(self) -> None:
        self._started = time.time()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        while True:
            try:
                await self.check_all()
            except Exception:
                log.exception("Erreur de détection de présence")
            await asyncio.sleep(CHECK_INTERVAL)

    async def check_all(self) -> None:
        away_after = float(self.app.settings.get("presence_away_minutes")) * 60
        for user in self.app.users.list():
            source = (user.get("presence_source") or "").strip()
            if not source:
                continue
            present = await self._probe(source)
            now = time.time()
            if present is None:
                continue
            if present:
                self._last_signal[user["id"]] = now
                if self.state(user["id"]) != "home":
                    previous = self.row(user["id"])
                    self._upsert(user["id"], last_seen=now, via="phone")
                    await self._set_home(user["id"], "phone", None, previous)
            else:
                # Un téléphone en veille ne répond pas toujours : on attend
                # `presence_away_minutes` sans aucun signal avant de déclarer un départ.
                last = self._last_signal.get(user["id"])
                if last is None:
                    row = self.row(user["id"])
                    last = max((row or {}).get("last_seen") or 0, self._started)
                if self.state(user["id"]) != "away" and now - last > away_after:
                    await self._set_away(user["id"])

    async def _probe(self, source: str) -> bool | None:
        kind, _, target = source.partition(":")
        kind = kind.strip().lower()
        target = target.strip()
        if kind == "ping" and target:
            return await ping(target)
        if kind == "ha" and target:
            state = await self.app.ha.get_state(target)
            if state is None:
                return None
            return state.get("state") == "home"
        return None


async def ping(host: str, timeout: float = 1.5) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ping", "-c", "1", "-W", str(int(max(1, timeout))), host,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        return await asyncio.wait_for(proc.wait(), timeout + 2) == 0
    except Exception:
        return False
