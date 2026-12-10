"""Bus d'événements : relie les modules, la présence, la vision et les automatisations."""
from __future__ import annotations

import asyncio
import fnmatch
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .db import Database

log = logging.getLogger("nelly.events")

Handler = Callable[["Event"], Awaitable[None]]

# Événements trop fréquents pour être journalisés.
QUIET_EVENTS = {"hub.state", "vision.heartbeat"}


@dataclass
class Event:
    type: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, "ts": self.ts, **self.data}


class EventBus:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db
        self._subs: list[tuple[str, Handler]] = []
        self._listeners: set[asyncio.Queue] = set()

    def subscribe(self, pattern: str, handler: Handler) -> None:
        self._subs.append((pattern, handler))

    def listen(self) -> asyncio.Queue:
        """File d'attente recevant tous les événements (panneau admin en direct)."""
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._listeners.add(q)
        return q

    def unlisten(self, q: asyncio.Queue) -> None:
        self._listeners.discard(q)

    async def emit(self, type_: str, data: dict[str, Any] | None = None) -> Event:
        event = Event(type_, dict(data or {}))
        if self.db is not None and type_ not in QUIET_EVENTS:
            try:
                self.db.log_event(type_, event.data)
            except Exception:  # pragma: no cover - le journal ne doit jamais bloquer
                log.exception("Impossible de journaliser l'événement")
        log.debug("event %s %s", type_, event.data)
        for pattern, handler in list(self._subs):
            if fnmatch.fnmatch(type_, pattern):
                asyncio.create_task(self._run(handler, event))
        for q in list(self._listeners):
            if not q.full():
                q.put_nowait(event)
        return event

    @staticmethod
    async def _run(handler: Handler, event: Event) -> None:
        try:
            await handler(event)
        except Exception:
            log.exception("Erreur dans un abonné à %s", event.type)
