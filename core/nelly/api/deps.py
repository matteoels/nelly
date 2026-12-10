from __future__ import annotations

import hmac

from fastapi import HTTPException, Request

from ..app import App
from ..security import SESSION_COOKIE


def get_app(request: Request) -> App:
    return request.app.state.nelly


def require_admin(request: Request) -> App:
    app = get_app(request)
    if not app.sessions.valid(request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(status_code=401, detail="Connexion requise")
    return app


def require_internal(request: Request) -> App:
    app = get_app(request)
    token = request.headers.get("x-nelly-internal", "")
    if not token or not hmac.compare_digest(token, app.config.internal_token):
        raise HTTPException(status_code=403, detail="Accès interne refusé")
    return app
