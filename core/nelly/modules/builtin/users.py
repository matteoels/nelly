"""Habitants et invités : identité, rencontre d'une nouvelle personne, apprentissage de la voix."""
import shutil
import time
from pathlib import Path

from ..registry import ActionError, Ctx, Module

module = Module("users", "Habitants et invités : qui parle, faire connaissance, reconnaissance vocale")


@module.action("list", "Lister les personnes connues (habitants et invités).", sensitive=True)
async def list_users(ctx: Ctx):
    return [{"name": u["name"], "role": u["role"]} for u in ctx.app.users.list()]


@module.action("whoami", "Savoir qui Nelly pense être en train de lui parler, et comment elle l'a reconnu.")
async def whoami(ctx: Ctx):
    return {"user": (ctx.user or {}).get("name"), "identity": ctx.env.get("identity")}


@module.action(
    "register_guest",
    "Enregistrer une personne que tu viens de rencontrer (voix ou visage inconnus), dès qu'elle t'a dit son prénom. "
    "Nelly retient alors sa voix (à partir de ce qu'elle a déjà dit) et son visage si une caméra l'a vue, pour la "
    "reconnaître la prochaine fois. La personne est créée comme invitée ; l'hôte pourra changer son rôle.",
    params={
        "name": {"type": "string", "description": "Prénom (ou prénom et nom) de la personne"},
        "relation": {"type": "string", "description": "Qui elle est pour la maison, ex : « amie de Matteo », « grand-mère », « dit habiter ici »"},
        "host": {"type": "string", "description": "Prénom de l'habitant qui l'invite, si connu"},
    },
    required=["name"],
)
async def register_guest(ctx: Ctx, name: str, relation: str = "", host: str = ""):
    app = ctx.app
    name = name.strip()
    if not name:
        raise ActionError("Prénom manquant")
    existing = app.users.find(name)
    if existing and existing["role"] != "guest":
        raise ActionError(
            f"{existing['name']} est déjà un habitant connu. Si c'est bien cette personne, utilise users__i_am."
        )
    if existing:
        user = existing  # invité déjà rencontré une autre fois
    else:
        notes = relation.strip()
        if host:
            notes = (notes + f" (invité(e) de {host})").strip()
        user = app.users.create(name, role="guest", notes=notes)

    session = app.assistant.visitor_session(ctx.hub_id)
    voice_saved = False
    face_saved = False
    if ctx.hub_id:
        app.assistant.bind_visitor(ctx.hub_id, user["id"], claimed=False)
    if session and app.voice:
        voice_saved = await app.voice.enroll_from_samples(user["id"], session.get("samples", []))
    snapshot = app.assistant.latest_unknown_snapshot(ctx.room)
    if snapshot and Path(snapshot).exists():
        folder = app.config.path("faces", user["id"])
        shutil.copy2(snapshot, folder / f"{int(time.time() * 1000)}.jpg")
        face_saved = True

    await app.events.emit("user.registered", {"user": user["id"], "user_name": user["name"], "relation": relation, "room": ctx.room})
    for admin in [u for u in app.users.list() if u["role"] == "admin"]:
        detail = f" ({relation})" if relation else ""
        await app.notify.send(admin, "Nouvelle rencontre", f"Nelly a fait la connaissance de {user['name']}{detail}{' dans ' + ctx.room if ctx.room else ''}.")
    return {
        "registered": user["name"],
        "role": user["role"],
        "voice_remembered": voice_saved,
        "face_remembered": face_saved,
        "tip": None if voice_saved else "Tu peux proposer d'apprendre sa voix avec users__enroll_voice pour la reconnaître à coup sûr.",
    }


@module.action(
    "i_am",
    "La personne dit être quelqu'un que tu connais déjà (ex : « c'est Matteo, tu ne me reconnais pas ? »). "
    "Nelly la considère comme telle pour cette conversation, SANS les droits d'hôte (l'identité n'est pas vérifiée). "
    "Propose-lui ensuite d'apprendre sa voix (users__enroll_voice) pour la reconnaître la prochaine fois.",
    params={"name": {"type": "string"}},
    required=["name"],
)
async def i_am(ctx: Ctx, name: str):
    user = ctx.app.users.find(name)
    if not user:
        raise ActionError(f"Je ne connais personne qui s'appelle {name}. Utilise users__register_guest pour l'enregistrer.")
    if not ctx.hub_id:
        raise ActionError("Il faut le faire depuis un hub")
    ctx.app.assistant.bind_visitor(ctx.hub_id, user["id"], claimed=True)
    await ctx.app.events.emit("user.claimed", {"user": user["id"], "hub": ctx.hub_id})
    return {"now_talking_to": user["name"], "verified": False}


@module.action(
    "enroll_voice",
    "Apprendre la voix d'une personne sur le hub actuel : Nelly lui demande de lire quatre phrases.",
    params={"user": {"type": "string", "description": "Prénom de la personne (par défaut celle qui parle)"}},
)
async def enroll_voice(ctx: Ctx, user: str = ""):
    current = ctx.user or {}
    target = ctx.app.users.find(user) if user else ctx.app.users.get(current.get("id"))
    if not target or target.get("id") == "guest":
        raise ActionError("Je ne sais pas encore qui c'est : enregistre d'abord la personne (users__register_guest).")
    if current.get("claimed"):
        # Sinon quelqu'un pourrait se faire passer pour un habitant puis enregistrer SA voix à sa place.
        raise ActionError("Ton identité n'est pas vérifiée : l'hôte peut lancer l'apprentissage de ta voix depuis le panneau admin.")
    if ctx.restricted and target["id"] != current.get("id"):
        raise ActionError("On ne peut apprendre que sa propre voix.")
    if not ctx.hub_id:
        raise ActionError("Il faut le faire depuis un hub")
    if not ctx.app.voice or not ctx.app.voice.speaker_id_ready:
        raise ActionError("La reconnaissance vocale n'est pas disponible (vérifie le panneau admin)")
    await ctx.app.voice.start_enrollment(target["id"], ctx.hub_id)
    return {"started": True, "note": "Ne dis rien d'autre : Nelly guide la personne elle-même."}
