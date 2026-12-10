"""Passerelle Home Assistant (optionnelle).

Home Assistant sait déjà piloter des milliers d'appareils (TV, lumières,
enceintes, prises…). Nelly l'utilise comme « télécommande universelle » :
- API REST pour lire un état ou appeler un service,
- WebSocket pour recevoir les changements d'état (→ événements `ha.state_changed`).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.ha")

# Domaines dont les changements sont transmis au bus d'événements.
WATCHED_DOMAINS = {
    "binary_sensor", "light", "switch", "lock", "cover", "person", "device_tracker",
    "media_player", "alarm_control_panel", "input_boolean", "climate", "fan", "vacuum",
}


class HomeAssistant:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self.connected = False
        self.last_error: str | None = None

    @property
    def url(self) -> str:
        return str(self.app.settings.get("ha_url") or "").rstrip("/")

    @property
    def token(self) -> str:
        return str(self.app.settings.get("ha_token") or "")

    @property
    def configured(self) -> bool:
        return bool(self.url and self.token)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}

    async def _request(self, method: str, path: str, payload: Any = None) -> Any:
        if not self.configured:
            raise RuntimeError("Home Assistant n'est pas configuré (panneau admin → Réglages)")
        async with httpx.AsyncClient(timeout=10, verify=False) as client:
            r = await client.request(method, f"{self.url}{path}", headers=self._headers(), json=payload)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json() if r.content else None

    async def get_state(self, entity_id: str) -> dict[str, Any] | None:
        if not self.configured:
            return None
        try:
            return await self._request("GET", f"/api/states/{entity_id}")
        except Exception as exc:
            self.last_error = str(exc)
            return None

    async def states(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/states") or []

    async def call_service(self, domain: str, service: str, data: dict[str, Any]) -> Any:
        return await self._request("POST", f"/api/services/{domain}/{service}", data)

    # ----------------------------------------------------------- websocket
    def start(self) -> None:
        if self._task:
            self._task.cancel()
        self._task = asyncio.create_task(self._listen_forever())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _listen_forever(self) -> None:
        delay = 5
        while True:
            if not self.configured:
                self.connected = False
                await asyncio.sleep(30)
                continue
            try:
                await self._listen()
                delay = 5
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.connected = False
                self.last_error = str(exc)
                log.warning("Connexion Home Assistant perdue : %s (nouvel essai dans %ss)", exc, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 300)

    async def _listen(self) -> None:
        import ssl

        import websockets

        ws_url = self.url.replace("https://", "wss://").replace("http://", "ws://") + "/api/websocket"
        ssl_ctx = None
        if ws_url.startswith("wss://"):
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE
        async with websockets.connect(ws_url, max_size=16 * 1024 * 1024, ssl=ssl_ctx) as ws:
            await ws.recv()  # auth_required
            await ws.send(json.dumps({"type": "auth", "access_token": self.token}))
            reply = json.loads(await ws.recv())
            if reply.get("type") != "auth_ok":
                raise RuntimeError("Jeton Home Assistant refusé")
            await ws.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": "state_changed"}))
            self.connected = True
            self.last_error = None
            log.info("Connecté à Home Assistant")
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") != "event":
                    continue
                data = msg.get("event", {}).get("data", {})
                entity_id = data.get("entity_id", "")
                if entity_id.split(".")[0] not in WATCHED_DOMAINS:
                    continue
                old = (data.get("old_state") or {}).get("state")
                new_state = data.get("new_state") or {}
                new = new_state.get("state")
                if old == new:
                    continue
                await self.app.events.emit(
                    "ha.state_changed",
                    {
                        "entity_id": entity_id,
                        "name": (new_state.get("attributes") or {}).get("friendly_name", entity_id),
                        "old": old,
                        "new": new,
                    },
                )
