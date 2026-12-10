"""API du panneau d'administration (réservée à l'hôte)."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from ..app import App
from ..brain import BrainError, Request as BrainRequest
from ..modules.custom import delete_custom_module, install_proposal
from ..security import hash_password, verify_password
from ..settings import DEFAULTS, SECRET_KEYS
from ..voice.engines import ELEVENLABS_MODELS, TTS_ENGINES
from .deps import require_admin

router = APIRouter(prefix="/api/admin")


def _ok(**extra: Any) -> dict[str, Any]:
    return {"ok": True, **extra}


# ---------------------------------------------------------------- status
@router.get("/status")
async def status(app: App = Depends(require_admin)):
    pending = app.db.one("SELECT COUNT(*) AS n FROM module_proposals WHERE status = 'pending'")["n"]
    return {
        "version": app.config.version,
        "uptime": round(time.time() - app.started_at),
        "host": app.config.public_host,
        "api_key_set": app.brain.ready(),
        "ai_provider": app.brain.provider,
        "voice": app.voice.status if app.voice else None,
        "hubs": app.hubs.list(),
        "presence": app.presence.snapshot(),
        "home_assistant": {"configured": app.ha.configured, "connected": app.ha.connected, "error": app.ha.last_error},
        "vision": app.vision_status,
        "pending_modules": pending,
        "update": _read_updater_state(app),
    }


# -------------------------------------------------------------- settings
@router.get("/settings")
async def get_settings(app: App = Depends(require_admin)):
    data = app.settings.public()
    data.pop("admin_password_hash", None)
    return data


@router.put("/settings")
async def put_settings(values: dict[str, Any], app: App = Depends(require_admin)):
    clean = {k: v for k, v in values.items() if k in DEFAULTS}
    # On ne recharge que ce qui a vraiment changé (le formulaire renvoie tous les champs).
    changed = {
        k for k, v in clean.items()
        if app.settings.get(k) != v and not (k in SECRET_KEYS and v in (None, "********"))
    }
    app.settings.update(clean)
    write_updater_settings(app)
    if {"ha_url", "ha_token"} & changed:
        app.ha.start()
    restart = sorted({"stt_model", "wake_stt_model", "voice_id_enabled", "stt_threads"} & changed)
    tts_reload = sorted(TTS_RELOAD_KEYS & changed)
    if app.voice:
        if restart:
            asyncio.create_task(app.voice.load_models())
        elif tts_reload:
            asyncio.create_task(app.voice.load_tts())
    return _ok(reloaded_voice=restart + tts_reload)


TTS_RELOAD_KEYS = {
    "tts_engine", "tts_pocket_voice", "tts_quality", "tts_voice",
    "elevenlabs_api_key", "elevenlabs_voice_id", "elevenlabs_model",
}


class VoicePreview(BaseModel):
    text: str = ""
    effect: str | None = None
    amount: float | None = None
    speed: float | None = None


@router.get("/voice/options")
async def voice_options(app: App = Depends(require_admin)):
    from ..voice.effects import EFFECT_NAMES

    return {
        "engines": [{"id": k, "name": v} for k, v in TTS_ENGINES.items()],
        "elevenlabs_models": [{"id": k, "name": v} for k, v in ELEVENLABS_MODELS.items()],
        "effects": [{"id": k, "name": v} for k, v in EFFECT_NAMES.items()],
        "status": app.voice.status if app.voice else None,
    }


@router.post("/voice/preview")
async def voice_preview(body: VoicePreview, app: App = Depends(require_admin)):
    """Fait parler la voix actuelle (avec, éventuellement, un autre effet) pour l'écouter dans le panneau."""
    if not app.voice or not app.voice.tts_ready:
        state = app.voice.status.get("tts") if app.voice else "désactivée"
        raise HTTPException(400, f"La synthèse vocale n'est pas prête (état : {state}).")
    text = (body.text or "").strip()[:400] or DEFAULT_PREVIEW.format(name=app.settings.get("assistant_name") or "Nelly")
    started = time.time()
    try:
        audio, duration = await app.voice.synthesize_b64(
            text, effect=body.effect, amount=body.amount, speed=body.speed
        )
    except Exception as exc:
        raise HTTPException(500, f"Synthèse impossible : {exc}")
    return {
        "audio": audio,
        "duration": round(duration, 2),
        "seconds": round(time.time() - started, 2),
        "voice": app.voice.status.get("tts_voice"),
    }


@router.get("/voice/elevenlabs")
async def elevenlabs_info(app: App = Depends(require_admin)):
    """Voix du compte ElevenLabs et crédits restants (avec la clé enregistrée)."""
    from ..voice.engines import ElevenLabsError, elevenlabs_request

    key = app.settings.get("elevenlabs_api_key")
    if not key:
        raise HTTPException(400, "Enregistre d'abord ta clé API ElevenLabs.")

    def fetch():
        out: dict[str, Any] = {"voices": [], "subscription": None}
        try:
            data = elevenlabs_request("GET", "/v2/voices", key, params={"page_size": 100}).json()
        except ElevenLabsError as exc:
            if exc.status != 404:
                raise
            data = elevenlabs_request("GET", "/v1/voices", key).json()
        for v in data.get("voices", []):
            out["voices"].append({
                "id": v.get("voice_id"), "name": v.get("name"), "category": v.get("category"),
                "labels": v.get("labels") or {},
            })
        try:
            sub = elevenlabs_request("GET", "/v1/user/subscription", key).json()
            out["subscription"] = {
                "used": sub.get("character_count"), "limit": sub.get("character_limit"),
                "reset": sub.get("next_character_count_reset_unix"), "tier": sub.get("tier"),
            }
        except ElevenLabsError:
            pass
        return out

    try:
        return await asyncio.to_thread(fetch)
    except ElevenLabsError as exc:
        raise HTTPException(400, f"ElevenLabs : {exc.message} ({exc.status})")


@router.get("/ai/presets")
async def ai_presets(app: App = Depends(require_admin)):
    from ..brain.openai_compat import PRESETS

    return {"presets": [{"id": k, **v} for k, v in PRESETS.items()], "provider": app.brain.provider}


DEFAULT_PREVIEW = (
    "Bonsoir. Il est 19h30 et la maison est calme. Tu veux que je baisse la lumière du salon ? "
    "Je m'appelle {name}, et je suis là si tu as besoin de moi."
)


class PasswordChange(BaseModel):
    current: str
    new: str


@router.post("/password")
async def change_password(body: PasswordChange, app: App = Depends(require_admin)):
    if not verify_password(body.current, app.settings.get("admin_password_hash") or ""):
        raise HTTPException(400, "Mot de passe actuel incorrect")
    if len(body.new) < 8:
        raise HTTPException(400, "8 caractères minimum")
    app.settings.set("admin_password_hash", hash_password(body.new))
    return _ok()


@router.get("/models")
async def models(app: App = Depends(require_admin)):
    try:
        return {"models": await app.brain.list_models()}
    except BrainError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(400, f"Impossible de lister les modèles : {exc}")


# ------------------------------------------------------------------ hubs
class HubIn(BaseModel):
    name: str | None = None
    room: str | None = None
    volume: float | None = None
    default_user: str | None = None


@router.get("/hubs")
async def hubs(app: App = Depends(require_admin)):
    return app.hubs.list()


@router.post("/hubs/{hub_id}/approve")
async def approve_hub(hub_id: str, body: HubIn, app: App = Depends(require_admin)):
    if not app.hubs.get(hub_id):
        raise HTTPException(404, "Hub inconnu")
    await app.hubs.approve(hub_id, (body.name or "Hub").strip(), (body.room or "").strip())
    return _ok()


@router.put("/hubs/{hub_id}")
async def update_hub(hub_id: str, body: HubIn, app: App = Depends(require_admin)):
    values = {k: v for k, v in body.model_dump().items() if v is not None}
    if body.default_user == "":
        values["default_user"] = None  # « personne » choisi dans le panneau
    app.db.update("hubs", "id", hub_id, values)
    if body.volume is not None:
        await app.hubs.send(hub_id, {"type": "set_volume", "volume": body.volume})
    hub = app.hubs.get(hub_id) or {}
    await app.hubs.send(hub_id, {"type": "hub_info", "hub": {"name": hub.get("name"), "room": hub.get("room")}})
    return _ok()


@router.delete("/hubs/{hub_id}")
async def delete_hub(hub_id: str, app: App = Depends(require_admin)):
    await app.hubs.forget(hub_id)
    return _ok()


@router.post("/hubs/{hub_id}/test")
async def test_hub(hub_id: str, app: App = Depends(require_admin)):
    hub = app.hubs.get(hub_id) or {}
    sent = await app.speech.say(f"Bonjour ! Ici le hub {hub.get('name') or ''}. Tout fonctionne.", [hub_id])
    if not sent:
        raise HTTPException(400, "Hub hors ligne")
    return _ok()


@router.post("/hubs/{hub_id}/reload")
async def reload_hub(hub_id: str, app: App = Depends(require_admin)):
    await app.hubs.send(hub_id, {"type": "reload"})
    return _ok()


# ----------------------------------------------------------------- users
class UserIn(BaseModel):
    name: str | None = None
    role: str | None = None
    aliases: list[str] | None = None
    presence_source: str | None = None
    notes: str | None = None
    ntfy_topic: str | None = None


def _user_out(app: App, user: dict[str, Any]) -> dict[str, Any]:
    faces = sorted(p.name for p in (app.config.path("faces") / user["id"]).glob("*.jpg"))
    face_status = (app.vision_status.get("faces") or {}).get(user["id"], {})
    voices = app.voice.enrolled_voices() if app.voice else []
    return {
        **user,
        "faces": faces,
        "faces_valid": face_status.get("valid"),
        "voice_enrolled": user["id"] in voices,
        "presence": app.presence.state(user["id"]),
        "ntfy_url": f"{str(app.settings.get('ntfy_server')).rstrip('/')}/{user.get('ntfy_topic')}",
    }


@router.get("/users")
async def users(app: App = Depends(require_admin)):
    return [_user_out(app, u) for u in app.users.list()]


@router.post("/users")
async def create_user(body: UserIn, app: App = Depends(require_admin)):
    if not body.name:
        raise HTTPException(400, "Prénom manquant")
    user = app.users.create(
        body.name, role=body.role or "member", aliases=body.aliases, presence_source=body.presence_source, notes=body.notes or ""
    )
    return _user_out(app, user)


@router.put("/users/{user_id}")
async def update_user(user_id: str, body: UserIn, app: App = Depends(require_admin)):
    user = app.users.update(user_id, {k: v for k, v in body.model_dump().items() if v is not None})
    if not user:
        raise HTTPException(404, "Utilisateur inconnu")
    return _user_out(app, user)


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, app: App = Depends(require_admin)):
    app.users.delete(user_id)
    if app.voice:
        app.voice.forget_voice(user_id)
    return _ok()


@router.post("/users/{user_id}/notify-test")
async def notify_test(user_id: str, app: App = Depends(require_admin)):
    user = app.users.get(user_id)
    if not user:
        raise HTTPException(404, "Utilisateur inconnu")
    ok = await app.notify.send(user, "Nelly", f"Bonjour {user['name']} ! Les notifications fonctionnent.")
    if not ok:
        raise HTTPException(400, "Envoi impossible, vérifie le serveur ntfy dans les réglages")
    return _ok()


@router.post("/users/{user_id}/faces")
async def upload_face(user_id: str, file: UploadFile = File(...), app: App = Depends(require_admin)):
    if not app.users.get(user_id):
        raise HTTPException(404, "Utilisateur inconnu")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "Image trop lourde (15 Mo maximum)")
    folder = app.config.path("faces", user_id)
    name = f"{int(time.time() * 1000)}.jpg"
    try:
        from io import BytesIO

        from PIL import Image, ImageOps

        img = ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB")
        img.thumbnail((1600, 1600))
        img.save(folder / name, format="JPEG", quality=90)
    except Exception:
        raise HTTPException(400, "Ce fichier n'est pas une image valide")
    return _ok(file=name)


class FromCamera(BaseModel):
    camera_id: str


@router.post("/users/{user_id}/faces/from-camera")
async def face_from_camera(user_id: str, body: FromCamera, app: App = Depends(require_admin)):
    if not app.users.get(user_id):
        raise HTTPException(404, "Utilisateur inconnu")
    try:
        image = await app.cameras.snapshot(body.camera_id)
    except Exception as exc:
        raise HTTPException(502, f"Caméra injoignable : {exc}")
    name = f"{int(time.time() * 1000)}.jpg"
    (app.config.path("faces", user_id) / name).write_bytes(image)
    return _ok(file=name)


@router.get("/users/{user_id}/faces/{name}")
async def get_face(user_id: str, name: str, app: App = Depends(require_admin)):
    path = app.config.path("faces", user_id) / Path(name).name
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


@router.delete("/users/{user_id}/faces/{name}")
async def delete_face(user_id: str, name: str, app: App = Depends(require_admin)):
    path = app.config.path("faces", user_id) / Path(name).name
    if path.exists():
        path.unlink()
    return _ok()


class EnrollIn(BaseModel):
    hub_id: str


@router.post("/users/{user_id}/enroll-voice")
async def enroll_voice(user_id: str, body: EnrollIn, app: App = Depends(require_admin)):
    if not app.voice or not app.voice.speaker_id_ready:
        raise HTTPException(400, "La reconnaissance vocale n'est pas prête")
    if not app.hubs.online(body.hub_id):
        raise HTTPException(400, "Ce hub est hors ligne")
    await app.voice.start_enrollment(user_id, body.hub_id)
    return _ok()


@router.delete("/users/{user_id}/voice")
async def delete_voice(user_id: str, app: App = Depends(require_admin)):
    if app.voice:
        app.voice.forget_voice(user_id)
    return _ok()


# --------------------------------------------------------------- cameras
@router.get("/cameras")
async def cameras(app: App = Depends(require_admin)):
    status = (app.vision_status.get("cameras") or {}) if app.vision_status else {}
    return [{**c, "vision": status.get(c["id"])} for c in app.cameras.list()]


@router.post("/cameras")
async def create_camera(values: dict[str, Any], app: App = Depends(require_admin)):
    try:
        return app.cameras.save(values)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.put("/cameras/{camera_id}")
async def update_camera(camera_id: str, values: dict[str, Any], app: App = Depends(require_admin)):
    try:
        return app.cameras.save(values, camera_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.delete("/cameras/{camera_id}")
async def delete_camera(camera_id: str, app: App = Depends(require_admin)):
    app.cameras.delete(camera_id)
    return _ok()


@router.post("/cameras/{camera_id}/test")
async def test_camera(camera_id: str, app: App = Depends(require_admin)):
    try:
        return await app.cameras.test(camera_id)
    except Exception as exc:
        raise HTTPException(502, f"Caméra injoignable : {exc}")


@router.get("/snapshots/{name}")
async def snapshot_file(name: str, app: App = Depends(require_admin)):
    path = app.config.path("snapshots") / Path(name).name
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


# ----------------------------------------------------------- automations
@router.get("/automations")
async def automations(app: App = Depends(require_admin)):
    return app.automations.list()


@router.post("/automations")
async def create_automation(definition: dict[str, Any], app: App = Depends(require_admin)):
    try:
        return app.automations.create(definition, None)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.put("/automations/{automation_id}")
async def update_automation(automation_id: str, definition: dict[str, Any], app: App = Depends(require_admin)):
    try:
        return app.automations.update(automation_id, definition)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class EnabledIn(BaseModel):
    enabled: bool


@router.post("/automations/{automation_id}/enabled")
async def enable_automation(automation_id: str, body: EnabledIn, app: App = Depends(require_admin)):
    app.automations.set_enabled(automation_id, body.enabled)
    return _ok()


@router.post("/automations/{automation_id}/run")
async def run_automation(automation_id: str, app: App = Depends(require_admin)):
    auto = app.automations.get(automation_id)
    if not auto:
        raise HTTPException(404)
    return await app.automations.run(auto, manual=True)


@router.delete("/automations/{automation_id}")
async def delete_automation(automation_id: str, app: App = Depends(require_admin)):
    app.automations.delete(automation_id)
    return _ok()


@router.get("/scripts")
async def scripts(app: App = Depends(require_admin)):
    rows = app.db.query("SELECT * FROM scripts ORDER BY name")
    for r in rows:
        r["steps"] = json.loads(r["steps"])
    return rows


@router.delete("/scripts/{name}")
async def delete_script(name: str, app: App = Depends(require_admin)):
    app.db.execute("DELETE FROM scripts WHERE name = ?", (name,))
    return _ok()


# ---------------------------------------------------------------- modules
@router.get("/modules")
async def modules(app: App = Depends(require_admin)):
    return app.registry.list()


@router.post("/modules/{name}/enabled")
async def enable_module(name: str, body: EnabledIn, app: App = Depends(require_admin)):
    if name not in app.registry.modules:
        raise HTTPException(404)
    app.registry.set_enabled(name, body.enabled)
    return _ok()


@router.delete("/modules/{name}")
async def delete_module(name: str, app: App = Depends(require_admin)):
    try:
        delete_custom_module(app, name)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    return _ok()


@router.get("/module-proposals")
async def proposals(app: App = Depends(require_admin)):
    rows = app.db.query("SELECT * FROM module_proposals ORDER BY created_at DESC LIMIT 50")
    for r in rows:
        r["manifest"] = json.loads(r["manifest"])
    return rows


@router.post("/module-proposals/{proposal_id}/approve")
async def approve_proposal(proposal_id: str, app: App = Depends(require_admin)):
    try:
        result = install_proposal(app, proposal_id)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    await app.events.emit("module.installed", result)
    return _ok(**result)


@router.post("/module-proposals/{proposal_id}/reject")
async def reject_proposal(proposal_id: str, app: App = Depends(require_admin)):
    app.db.update("module_proposals", "id", proposal_id, {"status": "rejected", "decided_at": time.time()})
    return _ok()


@router.post("/modules/reload")
async def reload_modules(app: App = Depends(require_admin)):
    app.registry.load_custom()
    return _ok(modules=len(app.registry.modules))


# ---------------------------------------------------------- conversations
@router.get("/conversations")
async def conversations(user_id: str | None = None, app: App = Depends(require_admin)):
    if user_id:
        rows = app.db.query("SELECT * FROM conversations WHERE user_id = ? ORDER BY last_at DESC LIMIT 50", (user_id,))
    else:
        rows = app.db.query("SELECT * FROM conversations ORDER BY last_at DESC LIMIT 50")
    for r in rows:
        first = app.db.one(
            "SELECT content FROM messages WHERE conversation_id = ? AND role = 'user' ORDER BY id LIMIT 1", (r["id"],)
        )
        r["preview"] = (first or {}).get("content", "")[:120]
        user = app.users.get(r["user_id"])
        r["user_name"] = user["name"] if user else r["user_id"]
    return rows


@router.get("/conversations/{conv_id}")
async def conversation(conv_id: str, app: App = Depends(require_admin)):
    rows = app.db.query("SELECT role, content, meta, created_at FROM messages WHERE conversation_id = ? ORDER BY id", (conv_id,))
    for r in rows:
        r["meta"] = json.loads(r["meta"] or "{}")
    return rows


class ChatIn(BaseModel):
    text: str
    user_id: str | None = None
    hub_id: str | None = None


@router.post("/chat")
async def chat(body: ChatIn, app: App = Depends(require_admin)):
    """Parler à Nelly depuis le panneau (pour tester sans micro)."""
    if body.hub_id:
        reply = await app.assistant.handle(body.hub_id, body.text, source="text", user_id=body.user_id)
        return {"reply": reply}
    user = app.users.get(body.user_id) if body.user_id else None
    user = user or {"id": "admin-console", "name": "l'hôte (console)", "role": "admin"}
    try:
        result = await app.brain.handle(
            BrainRequest(text=body.text, user=user, env={"identity": {"method": "console", "confidence": "haute"}}, source="admin")
        )
        return {"reply": result.text, "tools": result.tool_calls}
    except BrainError as exc:
        raise HTTPException(400, str(exc))


# --------------------------------------------------------------- memories
@router.get("/memories")
async def memories(app: App = Depends(require_admin)):
    return app.db.query("SELECT * FROM memories ORDER BY scope, id")


@router.delete("/memories/{memory_id}")
async def delete_memory(memory_id: int, app: App = Depends(require_admin)):
    app.db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    return _ok()


# ----------------------------------------------------------------- events
@router.get("/events")
async def events(limit: int = 200, app: App = Depends(require_admin)):
    rows = app.db.query("SELECT * FROM event_log ORDER BY id DESC LIMIT ?", (min(limit, 1000),))
    for r in rows:
        r["data"] = json.loads(r["data"] or "{}")
    return rows


@router.get("/events/stream")
async def event_stream(request: Request, app: App = Depends(require_admin)):
    queue = app.events.listen()

    async def generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {json.dumps(event.as_dict(), ensure_ascii=False, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            app.events.unlisten(queue)

    return StreamingResponse(generator(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- updates
def _updater_dir(app: App) -> Path:
    return app.config.path("updater")


def _read_updater_state(app: App) -> dict[str, Any]:
    path = _updater_dir(app) / "state.json"
    if not path.exists():
        return {"state": "inconnu", "message": "L'updater n'a pas encore donné de nouvelles."}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return {"state": "inconnu"}


class UpdateRequest(BaseModel):
    action: str  # check | install | rollback
    version: str | None = None


@router.get("/updates")
async def updates(app: App = Depends(require_admin)):
    return {
        "current": app.config.version,
        "channel": app.settings.get("update_channel"),
        "auto_update": app.settings.get("auto_update"),
        "window": app.settings.get("update_window"),
        "updater": _read_updater_state(app),
    }


@router.post("/updates")
async def request_update(body: UpdateRequest, app: App = Depends(require_admin)):
    if body.action not in {"check", "install", "rollback"}:
        raise HTTPException(400, "Action inconnue")
    (_updater_dir(app) / "request.json").write_text(
        json.dumps({"action": body.action, "version": body.version, "at": time.time()})
    )
    return _ok()


def write_updater_settings(app: App) -> None:
    """L'updater lit ses réglages dans un fichier partagé."""
    (_updater_dir(app) / "settings.json").write_text(
        json.dumps(
            {
                "channel": app.settings.get("update_channel"),
                "auto_update": app.settings.get("auto_update"),
                "window": app.settings.get("update_window"),
            }
        )
    )
