"""Notifications sur les téléphones via ntfy (https://ntfy.sh).

Chaque utilisateur a un « topic » ntfy secret. Il installe l'application ntfy
sur son téléphone et s'abonne à ce topic (affiché dans le panneau admin).
"""
from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.notify")


def _header(value: str) -> str:
    """Encode un texte UTF-8 pour un en-tête HTTP (RFC 2047, supporté par ntfy)."""
    try:
        value.encode("ascii")
        return value
    except UnicodeEncodeError:
        return "=?UTF-8?B?" + base64.b64encode(value.encode()).decode() + "?="


class Notifier:
    def __init__(self, app: "App") -> None:
        self.app = app

    async def send(
        self,
        user: dict[str, Any],
        title: str,
        message: str,
        priority: int = 3,
        image: bytes | None = None,
        tags: list[str] | None = None,
    ) -> bool:
        topic = (user or {}).get("ntfy_topic")
        if not topic:
            log.warning("Pas de topic ntfy pour %s", (user or {}).get("name"))
            return False
        server = str(self.app.settings.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
        priority = max(1, min(5, int(priority)))
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                if image:
                    headers = {
                        "Title": _header(title),
                        "Message": _header(message.replace("\n", "\\n")),
                        "Filename": "nelly.jpg",
                        "Priority": str(priority),
                    }
                    if tags:
                        headers["Tags"] = ",".join(tags)
                    r = await client.put(f"{server}/{topic}", content=image, headers=headers)
                else:
                    r = await client.post(
                        server,
                        json={"topic": topic, "title": title, "message": message, "priority": priority, "tags": tags or []},
                    )
            if r.status_code >= 400:
                log.error("ntfy a refusé la notification (%s) : %s", r.status_code, r.text[:200])
                return False
            await self.app.events.emit("notify.sent", {"user": user.get("id"), "title": title})
            return True
        except httpx.HTTPError as exc:
            log.error("Notification impossible : %s", exc)
            return False
