from ..registry import ActionError, Ctx, Module
from . import TARGET

module = Module("talk", "Parler, annoncer et jouer des sons sur les hubs")

SOUNDS = ["chime", "success", "error", "alarm", "doorbell", "notification"]


@module.action(
    "speak",
    "Dire une phrase à voix haute sur un ou plusieurs hubs (autre que la réponse en cours, ex: prévenir quelqu'un dans une autre pièce).",
    params={
        "text": {"type": "string", "description": "Ce qu'il faut dire"},
        "target": TARGET,
        "volume": {"type": "number", "description": "Volume de 0 à 1 (optionnel, sinon automatique selon l'heure)"},
    },
    required=["text"],
)
async def speak(ctx: Ctx, text: str, target: str = "current", volume: float | None = None):
    hubs = ctx.app.hubs.resolve(target, ctx)
    if not hubs:
        raise ActionError("Aucun hub en ligne pour cette cible")
    sent = await ctx.app.speech.say(text, hubs, volume=volume, env=ctx.env)
    return {"spoken_on": sent}


@module.action(
    "announce",
    "Faire une annonce dans toute la maison (son + message sur tous les hubs).",
    params={"text": {"type": "string"}, "volume": {"type": "number"}},
    required=["text"],
)
async def announce(ctx: Ctx, text: str, volume: float | None = None):
    hubs = ctx.app.hubs.online_ids()
    await ctx.app.hubs.broadcast({"type": "sound", "name": "chime", "volume": volume or 0.7}, hubs)
    sent = await ctx.app.speech.say(text, hubs, volume=volume)
    return {"spoken_on": sent}


@module.action(
    "play_sound",
    "Jouer un son court sur un hub.",
    params={
        "sound": {"type": "string", "enum": SOUNDS},
        "target": TARGET,
        "volume": {"type": "number"},
    },
    required=["sound"],
)
async def play_sound(ctx: Ctx, sound: str, target: str = "current", volume: float | None = None):
    hubs = ctx.app.hubs.resolve(target, ctx)
    vol = volume if volume is not None else (ctx.app.speech.pick_volume(hubs[0], ctx.env) if hubs else 0.7)
    count = await ctx.app.hubs.broadcast({"type": "sound", "name": sound, "volume": vol}, hubs)
    return {"played_on": count}


@module.action(
    "say_generated",
    "Faire générer une phrase par l'IA puis la dire (utile dans les automatisations : accueil personnalisé, résumé…).",
    params={"prompt": {"type": "string", "description": "Consigne pour l'IA"}, "target": TARGET},
    required=["prompt"],
    ai=False,
)
async def say_generated(ctx: Ctx, prompt: str, target: str = "current"):
    text = await ctx.app.brain.generate(prompt, user=ctx.user)
    hubs = ctx.app.hubs.resolve(target, ctx)
    await ctx.app.speech.say(text, hubs, env=ctx.env)
    return {"text": text}


@module.action("stop", "Arrêter immédiatement ce qu'un hub est en train de dire ou de jouer.", params={"target": TARGET})
async def stop(ctx: Ctx, target: str = "current"):
    count = await ctx.app.hubs.broadcast({"type": "stop"}, ctx.app.hubs.resolve(target, ctx))
    return {"stopped": count}
