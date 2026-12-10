"""Heure, minuteurs et rappels."""
import datetime as dt
import json
import time
import uuid

from ..registry import ActionError, Ctx, Module
from . import TARGET

module = Module("clock", "Heure, minuteurs et rappels")


@module.action("now", "Donner la date et l'heure exactes.")
async def now(ctx: Ctx):
    n = dt.datetime.now()
    return {"iso": n.isoformat(timespec="minutes"), "weekday": n.strftime("%A")}


@module.action(
    "set_timer",
    "Lancer un minuteur. Il sonne sur le hub choisi et s'affiche à l'écran.",
    params={
        "seconds": {"type": "integer", "description": "Durée totale en secondes"},
        "label": {"type": "string", "description": "Nom du minuteur, ex: 'les pâtes'"},
        "target": TARGET,
    },
    required=["seconds"],
)
async def set_timer(ctx: Ctx, seconds: int, label: str = "", target: str = "current"):
    seconds = int(seconds)
    if seconds <= 0 or seconds > 24 * 3600:
        raise ActionError("Durée invalide (maximum 24 heures)")
    hubs = ctx.app.hubs.resolve(target, ctx)
    timer_id = uuid.uuid4().hex[:8]
    due = time.time() + seconds
    payload = {"label": label, "target": hubs or target, "user": ctx.user_id, "hub": ctx.hub_id, "room": ctx.room}
    ctx.app.db.insert(
        "timers",
        {"id": timer_id, "kind": "timer", "due": due, "payload": json.dumps(payload, ensure_ascii=False), "created_at": time.time()},
    )
    await ctx.app.hubs.broadcast(
        {"type": "display", "view": "timer", "data": {"id": timer_id, "label": label, "ends_at": due}, "duration": 0},
        hubs,
    )
    return {"id": timer_id, "ends_at": dt.datetime.fromtimestamp(due).strftime("%H:%M:%S")}


@module.action(
    "set_reminder",
    "Programmer un rappel à une date/heure précise. Il est dit sur le hub de la pièce où se trouve la personne, ou envoyé sur son téléphone si elle est absente.",
    params={
        "at": {"type": "string", "description": "Date et heure locales ISO, ex: 2026-12-11T08:30"},
        "message": {"type": "string"},
        "user": {"type": "string", "description": "Pour qui (prénom). Par défaut : la personne qui parle."},
        "notify_phone": {"type": "boolean", "description": "Envoyer aussi sur le téléphone"},
    },
    required=["at", "message"],
)
async def set_reminder(ctx: Ctx, at: str, message: str, user: str = "", notify_phone: bool = False):
    try:
        when = dt.datetime.fromisoformat(at)
    except ValueError:
        raise ActionError("Date invalide, format attendu : 2026-12-11T08:30")
    if when.timestamp() < time.time() - 60:
        raise ActionError("Cette date est déjà passée")
    target_user = ctx.app.users.find(user) if user else ctx.user
    user_id = target_user["id"] if target_user and target_user.get("id") != "guest" else None
    reminder_id = uuid.uuid4().hex[:8]
    payload = {
        "message": message,
        "user": user_id,
        "target": f"user:{user_id}" if user_id else "current",
        "hub": ctx.hub_id,
        "notify": notify_phone,
    }
    ctx.app.db.insert(
        "timers",
        {"id": reminder_id, "kind": "reminder", "due": when.timestamp(), "payload": json.dumps(payload, ensure_ascii=False), "created_at": time.time()},
    )
    return {"id": reminder_id, "at": when.isoformat(timespec="minutes")}


@module.action("list", "Lister les minuteurs et rappels en cours.")
async def list_timers(ctx: Ctx):
    out = []
    for row in ctx.app.db.query("SELECT * FROM timers ORDER BY due"):
        payload = json.loads(row["payload"])
        out.append(
            {
                "id": row["id"],
                "kind": row["kind"],
                "label": payload.get("label") or payload.get("message"),
                "due": dt.datetime.fromtimestamp(row["due"]).isoformat(timespec="seconds"),
                "remaining_seconds": max(0, round(row["due"] - time.time())),
            }
        )
    return out


@module.action(
    "cancel",
    "Annuler un minuteur ou un rappel (par id ou par nom). Sans précision : le prochain minuteur.",
    params={"id_or_label": {"type": "string"}},
)
async def cancel(ctx: Ctx, id_or_label: str = ""):
    rows = ctx.app.db.query("SELECT * FROM timers ORDER BY due")
    for row in rows:
        payload = json.loads(row["payload"])
        label = (payload.get("label") or payload.get("message") or "").lower()
        if not id_or_label and row["kind"] == "timer" or id_or_label and (
            row["id"] == id_or_label or id_or_label.lower() in label
        ):
            ctx.app.db.execute("DELETE FROM timers WHERE id = ?", (row["id"],))
            await ctx.app.hubs.broadcast({"type": "timer_cancel", "id": row["id"]})
            return {"cancelled": row["id"], "label": label}
    raise ActionError("Aucun minuteur ou rappel correspondant")
