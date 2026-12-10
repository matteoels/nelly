"""Qui parle ? On combine plusieurs indices pour se tromper le moins possible.

Ordre de confiance :
1. la voix reconnue (empreinte vocale) — confirmée si la caméra voit aussi la personne ;
2. une seule personne vue par les caméras dans la pièce du hub ;
3. l'utilisateur par défaut du hub (ex : la tablette de la chambre de Matteo) ;
4. s'il n'y a qu'un seul utilisateur enregistré, c'est lui ;
5. sinon : « Invité ».
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from .users import GUEST

if TYPE_CHECKING:  # pragma: no cover
    from .app import App

log = logging.getLogger("nelly.identity")


class Identifier:
    def __init__(self, app: "App") -> None:
        self.app = app

    async def identify(self, hub_id: str, room: str | None, pcm: bytes | None) -> tuple[dict[str, Any], dict[str, Any]]:
        app = self.app
        seen = app.presence.users_seen_in_room(room, within=120)
        seen_ids = {u["id"] for u in seen}

        voice = app.voice
        if pcm and voice and voice.speaker_id_ready and app.settings.get("voice_id_enabled"):
            user_id, score = await voice.identify_speaker(pcm)
            threshold = float(app.settings.get("voice_id_threshold"))
            if user_id and score >= threshold:
                user = app.users.get(user_id)
                if user:
                    method = "voix+visage" if user_id in seen_ids else "voix"
                    confidence = "haute" if user_id in seen_ids or score >= threshold + 0.15 else "moyenne"
                    return user, {"method": method, "confidence": confidence, "score": round(score, 3)}

        if len(seen) == 1:
            return seen[0], {"method": "visage", "confidence": "moyenne"}

        hub = app.hubs.get(hub_id) or {}
        if hub.get("default_user"):
            user = app.users.get(hub["default_user"])
            if user:
                return user, {"method": "hub", "confidence": "basse"}

        users = app.users.list()
        if len(users) == 1:
            return users[0], {"method": "seul utilisateur", "confidence": "basse"}

        return dict(GUEST), {"method": "inconnu", "confidence": "aucune"}
