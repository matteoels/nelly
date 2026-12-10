"""Contrôle des Nelly Hubs eux-mêmes."""
from ..registry import ActionError, Ctx, Module
from . import TARGET

module = Module("device", "Gérer les hubs : liste, volume, rechargement")


@module.action("list_hubs", "Lister les hubs (nom, pièce, en ligne ou non, volume).")
async def list_hubs(ctx: Ctx):
    return [
        {"id": h["id"], "name": h["name"], "room": h["room"], "online": h["online"], "volume": h["volume"]}
        for h in ctx.app.hubs.list()
        if h["status"] == "active"
    ]


@module.action(
    "set_volume",
    "Régler le volume normal d'un hub (de 0 à 1). La nuit et en chuchotant, Nelly baisse automatiquement.",
    params={"volume": {"type": "number", "minimum": 0, "maximum": 1}, "target": TARGET},
    required=["volume"],
)
async def set_volume(ctx: Ctx, volume: float, target: str = "current"):
    volume = max(0.05, min(1.0, float(volume)))
    hubs = ctx.app.hubs.resolve(target, ctx)
    if not hubs:
        raise ActionError("Aucun hub en ligne pour cette cible")
    for hub_id in hubs:
        ctx.app.db.update("hubs", "id", hub_id, {"volume": volume})
        await ctx.app.hubs.send(hub_id, {"type": "set_volume", "volume": volume})
    return {"volume": volume, "hubs": len(hubs)}


@module.action("reload", "Recharger l'application d'un hub (en cas de souci d'affichage).", params={"target": TARGET}, admin_only=True)
async def reload(ctx: Ctx, target: str = "current"):
    count = await ctx.app.hubs.broadcast({"type": "reload"}, ctx.app.hubs.resolve(target, ctx))
    return {"reloaded": count}
