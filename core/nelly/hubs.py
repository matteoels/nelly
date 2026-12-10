"""Gestion des Nelly Hubs (tablettes, et plus tard boîtiers dédiés).

Chaque hub garde une connexion WebSocket ouverte :
- texte JSON pour les messages de contrôle,
- binaire pour le son du micro (PCM 16 bits, 16 kHz, mono).

Appairage : un hub inconnu reçoit un code à 6 chiffres qu'il affiche ; l'hôte
le valide dans le panneau admin, le hub reçoit alors un jeton personnel.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from typing import TYPE_CHECKING, Any, Iterable

from fastapi import WebSocket, WebSocketDisconnect

from .security import hash_token, new_token, tokens_match

if TYPE_CHECKING:  # pragma: no cover
    from .app import App
    from .modules import Ctx

log = logging.getLogger("nelly.hubs")

HUB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
PING_INTERVAL = 20


class HubConnection:
    def __init__(self, hub_id: str, ws: WebSocket) -> None:
        self.id = hub_id
        self.ws = ws
        self.authenticated = False
        self.state = "idle"
        self.version: str | None = None
        self.capabilities: dict[str, Any] = {}
        self.audio_blocked = False
        self.mic_enabled = False
        self.connected_at = time.time()
        self._lock = asyncio.Lock()

    async def send(self, message: dict[str, Any]) -> bool:
        try:
            async with self._lock:
                await self.ws.send_text(json.dumps(message, ensure_ascii=False, default=str))
            return True
        except Exception:
            return False


class HubManager:
    def __init__(self, app: "App") -> None:
        self.app = app
        self.conns: dict[str, HubConnection] = {}

    # ------------------------------------------------------------- queries
    def get(self, hub_id: str | None) -> dict[str, Any] | None:
        if not hub_id:
            return None
        return self.app.db.one("SELECT * FROM hubs WHERE id = ?", (hub_id,))

    def online(self, hub_id: str) -> bool:
        conn = self.conns.get(hub_id)
        return bool(conn and conn.authenticated)

    def online_ids(self) -> list[str]:
        return [h for h, c in self.conns.items() if c.authenticated]

    def list(self) -> list[dict[str, Any]]:
        rows = self.app.db.query("SELECT * FROM hubs ORDER BY status, room, name")
        out = []
        for row in rows:
            row = dict(row)
            row.pop("token_hash", None)
            conn = self.conns.get(row["id"])
            row["online"] = bool(conn and (conn.authenticated or row["status"] == "pending"))
            row["state"] = conn.state if conn else "offline"
            row["audio_blocked"] = conn.audio_blocked if conn else False
            row["mic_enabled"] = conn.mic_enabled if conn else False
            out.append(row)
        return out

    def rooms(self) -> list[str]:
        rooms = {r["room"] for r in self.app.db.query("SELECT room FROM hubs WHERE room IS NOT NULL AND room != ''")}
        rooms |= {r["room"] for r in self.app.db.query("SELECT room FROM cameras WHERE room IS NOT NULL AND room != ''")}
        return sorted(rooms)

    def in_room(self, room: str | None) -> list[str]:
        if not room:
            return []
        wanted = room.strip().lower()
        rows = self.app.db.query("SELECT id, room FROM hubs WHERE status = 'active'")
        return [r["id"] for r in rows if (r["room"] or "").strip().lower() == wanted and self.online(r["id"])]

    def resolve(self, target: Any, ctx: "Ctx | None" = None) -> list[str]:
        """Transforme une cible (hub, pièce, utilisateur, 'all'…) en liste de hubs en ligne."""
        if isinstance(target, (list, tuple)):
            out: list[str] = []
            for t in target:
                out += [h for h in self.resolve(t, ctx) if h not in out]
            return out
        online = self.online_ids()
        t = (str(target).strip() if target not in (None, "") else "current")
        low = t.lower()
        if low in {"all", "tous", "partout", "toute la maison"}:
            return online
        if low in {"current", "ici", "here"}:
            if ctx and ctx.hub_id and ctx.hub_id in online:
                return [ctx.hub_id]
            if ctx and ctx.event and ctx.event.get("hub") in online:
                return [ctx.event["hub"]]
            if ctx and ctx.room and self.in_room(ctx.room):
                return self.in_room(ctx.room)
            if ctx and ctx.user and ctx.user.get("id") != "guest":
                room = self.app.presence.room_of(ctx.user["id"])
                if room and self.in_room(room):
                    return self.in_room(room)
            return online
        if low.startswith("room:"):
            return self.in_room(t[5:])
        if low.startswith("user:"):
            user = self.app.users.find(t[5:])
            room = self.app.presence.room_of(user["id"]) if user else None
            return self.in_room(room) or online
        if t in online:
            return [t]
        # Nom de hub, puis nom de pièce.
        for row in self.app.db.query("SELECT id, name, room FROM hubs WHERE status = 'active'"):
            if (row["name"] or "").lower() == low and row["id"] in online:
                return [row["id"]]
        return self.in_room(t)

    # ------------------------------------------------------------ messages
    async def send(self, hub_id: str, message: dict[str, Any]) -> bool:
        if message.get("type") == "stop":
            self.app.speech.cancel(hub_id)
        conn = self.conns.get(hub_id)
        if not conn or not conn.authenticated:
            return False
        return await conn.send(message)

    async def broadcast(self, message: dict[str, Any], hubs: Iterable[str] | None = None) -> int:
        targets = list(hubs) if hubs is not None else self.online_ids()
        results = await asyncio.gather(*(self.send(h, message) for h in targets))
        return sum(1 for r in results if r)

    async def set_state(self, hub_id: str, state: str) -> None:
        conn = self.conns.get(hub_id)
        if conn:
            conn.state = state
        await self.send(hub_id, {"type": "state", "state": state})

    # -------------------------------------------------------------- pairing
    async def approve(self, hub_id: str, name: str, room: str) -> None:
        token = new_token()
        self.app.db.update(
            "hubs",
            "id",
            hub_id,
            {"name": name, "room": room, "status": "active", "token_hash": hash_token(token), "pairing_code": None},
        )
        conn = self.conns.get(hub_id)
        if conn:
            await conn.send({"type": "paired", "token": token})
            await self._authenticate(conn)
        await self.app.events.emit("hub.paired", {"hub": hub_id, "name": name, "room": room})

    async def forget(self, hub_id: str) -> None:
        conn = self.conns.get(hub_id)
        self.app.db.execute("DELETE FROM hubs WHERE id = ?", (hub_id,))
        if conn:
            await conn.send({"type": "unpaired"})
            try:
                await conn.ws.close()
            except Exception:
                pass

    # ------------------------------------------------------------ lifecycle
    async def handle(self, ws: WebSocket) -> None:
        await ws.accept()
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=15))
        except Exception:
            await ws.close(code=4000)
            return
        hub_id = str(hello.get("hub_id", ""))
        if hello.get("type") != "hello" or not HUB_ID_RE.match(hub_id):
            await ws.close(code=4001)
            return

        old = self.conns.get(hub_id)
        if old:
            try:
                await old.ws.close(code=4002)
            except Exception:
                pass
        conn = HubConnection(hub_id, ws)
        conn.version = str(hello.get("version") or "")
        conn.capabilities = hello.get("capabilities") or {}
        self.conns[hub_id] = conn

        row = self.get(hub_id)
        if row and row["status"] == "active" and tokens_match(hello.get("token"), row["token_hash"]):
            await self._authenticate(conn)
        else:
            await self._start_pairing(conn, row)

        pinger = asyncio.create_task(self._ping(conn))
        try:
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    if conn.authenticated and self.app.voice:
                        self.app.voice.feed(hub_id, message["bytes"])
                elif message.get("text") is not None:
                    await self._on_text(conn, message["text"])
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            pinger.cancel()
            if self.conns.get(hub_id) is conn:
                del self.conns[hub_id]
                self.app.forms.cancel_all(hub_id)
                if self.app.voice:
                    self.app.voice.drop(hub_id)
                if conn.authenticated:
                    self.app.db.update("hubs", "id", hub_id, {"last_seen": time.time()})
                    await self.app.events.emit("hub.disconnected", {"hub": hub_id})

    async def _start_pairing(self, conn: HubConnection, row: dict[str, Any] | None) -> None:
        code = f"{secrets.randbelow(1_000_000):06d}"
        if row is None:
            self.app.db.insert(
                "hubs",
                {
                    "id": conn.id,
                    "status": "pending",
                    "pairing_code": code,
                    "version": conn.version,
                    "last_seen": time.time(),
                    "created_at": time.time(),
                },
            )
        else:
            # Hub connu mais jeton invalide (tablette réinitialisée) : nouvel appairage.
            self.app.db.update(
                "hubs", "id", conn.id, {"status": "pending", "pairing_code": code, "token_hash": None, "last_seen": time.time()}
            )
        await conn.send({"type": "pairing", "code": code, "server_version": self.app.config.version})
        await self.app.events.emit("hub.pairing", {"hub": conn.id, "code": code})

    async def _authenticate(self, conn: HubConnection) -> None:
        conn.authenticated = True
        self.app.db.update("hubs", "id", conn.id, {"version": conn.version, "last_seen": time.time()})
        row = self.get(conn.id) or {}
        settings = self.app.settings
        await conn.send(
            {
                "type": "welcome",
                "server_version": self.app.config.version,
                "hub": {"id": conn.id, "name": row.get("name"), "room": row.get("room"), "volume": row.get("volume")},
                "assistant_name": settings.get("assistant_name"),
                "home_name": settings.get("home_name"),
                "voice_ready": bool(self.app.voice and self.app.voice.ready),
            }
        )
        await self.app.events.emit("hub.connected", {"hub": conn.id, "room": row.get("room"), "version": conn.version})

    async def _ping(self, conn: HubConnection) -> None:
        while True:
            await asyncio.sleep(PING_INTERVAL)
            if not await conn.send({"type": "ping", "t": time.time()}):
                return

    async def _on_text(self, conn: HubConnection, text: str) -> None:
        try:
            msg = json.loads(text)
        except json.JSONDecodeError:
            return
        kind = msg.get("type")
        if kind == "pong":
            return
        if not conn.authenticated:
            return
        voice = self.app.voice
        if kind == "ptt":
            if voice:
                await voice.start_listening(conn.id)
        elif kind == "text":
            content = str(msg.get("text", "")).strip()
            if content:
                asyncio.create_task(self.app.assistant.handle(conn.id, content, source="text"))
        elif kind == "playback_done":
            if voice:
                voice.playback_done(conn.id)
        elif kind == "mic":
            conn.mic_enabled = bool(msg.get("enabled"))
        elif kind == "audio_blocked":
            conn.audio_blocked = bool(msg.get("blocked"))
        elif kind == "stop":
            self.app.speech.cancel(conn.id)
            if voice:
                voice.cancel_listening(conn.id)
            self.app.forms.cancel_all(conn.id)
        elif kind == "form_result":
            values = msg.get("values")
            self.app.forms.resolve(conn.id, str(msg.get("id", "")), values if isinstance(values, dict) else {})
        elif kind == "form_cancel":
            self.app.forms.resolve(conn.id, str(msg.get("id", "")), None)
        elif kind == "capture_result":
            self.app.forms.resolve_capture(conn.id, str(msg.get("id", "")), str(msg.get("ref", "")))
        elif kind == "capture_error":
            self.app.forms.resolve_capture(conn.id, str(msg.get("id", "")), None, str(msg.get("message", ""))[:200])
        elif kind == "event":
            await self.app.events.emit(
                f"hub.{str(msg.get('name', 'event'))[:40]}", {"hub": conn.id, **(msg.get("data") or {})}
            )
