"""Informations sur Nelly elle-même."""
import time

from ..registry import Ctx, Module

module = Module("system", "État de Nelly (version, hubs, voix) et gestion de la conversation")


@module.action("status", "Donner l'état de Nelly : version, hubs en ligne, état de la voix et des caméras.")
async def status(ctx: Ctx):
    app = ctx.app
    return {
        "version": app.config.version,
        "uptime_minutes": round((time.time() - app.started_at) / 60),
        "hubs_online": len(app.hubs.online_ids()),
        "voice": app.voice.status if app.voice else "désactivée",
        "home_assistant": "connecté" if app.ha.connected else ("configuré" if app.ha.configured else "non configuré"),
        "cameras": len(app.cameras.list()),
    }


@module.action("new_conversation", "Commencer une nouvelle conversation (oublier le fil de la discussion actuelle).")
async def new_conversation(ctx: Ctx):
    if ctx.user:
        ctx.app.brain.reset_conversation(ctx.user["id"])
    return {"ok": True}
