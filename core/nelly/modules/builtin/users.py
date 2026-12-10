"""Habitants : liste, identité, apprentissage de la voix."""
from ..registry import ActionError, Ctx, Module

module = Module("users", "Habitants de la maison et reconnaissance vocale")


@module.action("list", "Lister les habitants connus.")
async def list_users(ctx: Ctx):
    return [{"name": u["name"], "role": u["role"]} for u in ctx.app.users.list()]


@module.action("whoami", "Savoir qui Nelly pense être en train de lui parler, et comment elle l'a reconnu.")
async def whoami(ctx: Ctx):
    return {"user": (ctx.user or {}).get("name"), "identity": ctx.env.get("identity")}


@module.action(
    "enroll_voice",
    "Apprendre la voix d'un habitant sur le hub actuel : Nelly lui demande de lire trois phrases.",
    params={"user": {"type": "string", "description": "Prénom de la personne (par défaut celle qui parle)"}},
)
async def enroll_voice(ctx: Ctx, user: str = ""):
    target = ctx.app.users.find(user) if user else ctx.user
    if not target or target.get("id") == "guest":
        raise ActionError("Je ne sais pas de qui il s'agit. L'hôte doit d'abord créer cette personne dans le panneau admin.")
    if not ctx.hub_id:
        raise ActionError("Il faut le faire depuis un hub")
    if not ctx.app.voice or not ctx.app.voice.speaker_id_ready:
        raise ActionError("La reconnaissance vocale n'est pas disponible (vérifie le panneau admin)")
    await ctx.app.voice.start_enrollment(target["id"], ctx.hub_id)
    return {"started": True, "note": "Ne dis rien d'autre : Nelly guide la personne elle-même."}
