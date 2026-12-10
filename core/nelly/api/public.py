"""Routes publiques : santé, connexion admin, certificat, application du hub."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from ..app import App
from ..security import SESSION_COOKIE, SESSION_MAX_AGE, hash_password, tokens_match, verify_password
from .deps import get_app

router = APIRouter()

_login_attempts: dict[str, list[float]] = {}


class PasswordIn(BaseModel):
    password: str


@router.get("/health")
async def health(app: App = Depends(get_app)):
    return {"ok": True, "version": app.config.version, "uptime": round(time.time() - app.started_at)}


@router.get("/")
async def root():
    return RedirectResponse("/admin/")


@router.get("/ca.crt")
async def ca_certificate(app: App = Depends(get_app)):
    """Certificat racine du HTTPS local, à installer sur la tablette."""
    path = app.config.caddy_root_ca
    if not path.exists():
        raise HTTPException(404, "Certificat pas encore généré (Caddy démarre-t-il ?)")
    return FileResponse(path, media_type="application/x-x509-ca-cert", filename="nelly-ca.crt")


# ------------------------------------------------------------------ auth
@router.get("/api/auth/status")
async def auth_status(request: Request, app: App = Depends(get_app)):
    return {
        "setup_needed": not app.settings.get("admin_password_hash"),
        "logged_in": app.sessions.valid(request.cookies.get(SESSION_COOKIE)),
        "version": app.config.version,
        "assistant_name": app.settings.get("assistant_name"),
    }


def _set_session(response: Response, app: App, request: Request) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        app.sessions.create(),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


@router.post("/api/auth/setup")
async def setup(body: PasswordIn, request: Request, response: Response, app: App = Depends(get_app)):
    if app.settings.get("admin_password_hash"):
        raise HTTPException(400, "Le mot de passe est déjà défini")
    if len(body.password) < 8:
        raise HTTPException(400, "8 caractères minimum")
    app.settings.set("admin_password_hash", hash_password(body.password))
    _set_session(response, app, request)
    return {"ok": True}


@router.post("/api/auth/login")
async def login(body: PasswordIn, request: Request, response: Response, app: App = Depends(get_app)):
    ip = request.client.host if request.client else "?"
    now = time.time()
    attempts = [t for t in _login_attempts.get(ip, []) if now - t < 300]
    if len(attempts) >= 10:
        raise HTTPException(429, "Trop d'essais, attends quelques minutes")
    stored = app.settings.get("admin_password_hash")
    if not stored or not verify_password(body.password, stored):
        attempts.append(now)
        _login_attempts[ip] = attempts
        raise HTTPException(401, "Mot de passe incorrect")
    _login_attempts.pop(ip, None)
    _set_session(response, app, request)
    return {"ok": True}


@router.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


# ------------------------------------------------------------------- hubs
@router.websocket("/ws/hub")
async def hub_socket(ws: WebSocket):
    app: App = ws.app.state.nelly
    await app.hubs.handle(ws)


def _hub_allowed(app: App, request: Request, hub_id: str, token: str) -> bool:
    hub = app.hubs.get(hub_id)
    if hub and hub["status"] == "active" and tokens_match(token, hub["token_hash"]):
        return True
    return app.sessions.valid(request.cookies.get(SESSION_COOKIE))


@router.post("/api/hub/upload")
async def hub_upload(request: Request, hub_id: str = "", token: str = "", app: App = Depends(get_app)):
    """Photo envoyée depuis un formulaire de la tablette (corps de la requête = l'image)."""
    if not _hub_allowed(app, request, hub_id, token):
        raise HTTPException(403, "Accès refusé")
    data = await request.body()
    if not data or len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "Image vide ou trop lourde (20 Mo maximum)")
    from ..forms import FormError

    try:
        return {"ref": app.forms.save_upload(data)}
    except FormError as exc:
        raise HTTPException(400, str(exc))


@router.get("/api/hub/upload/{upload_id}.jpg")
async def hub_upload_file(upload_id: str, request: Request, hub_id: str = "", token: str = "", app: App = Depends(get_app)):
    if not _hub_allowed(app, request, hub_id, token):
        raise HTTPException(403, "Accès refusé")
    path = app.forms.upload_path(f"upload:{upload_id}")
    if not path:
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


@router.get("/api/hub/camera/{camera_id}.jpg")
async def hub_camera(camera_id: str, request: Request, hub_id: str = "", token: str = "", app: App = Depends(get_app)):
    if not _hub_allowed(app, request, hub_id, token):
        raise HTTPException(403, "Accès refusé")
    try:
        image = await app.cameras.snapshot(camera_id)
    except Exception as exc:
        raise HTTPException(502, f"Caméra injoignable : {exc}")
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
