"""Module « look » : caméras Reolink et présence."""
import base64
import io
import time

from ..registry import ActionError, Ctx, Module

module = Module("cameras", "Voir par les caméras, savoir qui est à la maison et où")


def _resize_jpeg(data: bytes, max_side: int = 1280) -> bytes:
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(data))
        img.thumbnail((max_side, max_side))
        out = io.BytesIO()
        img.convert("RGB").save(out, format="JPEG", quality=82)
        return out.getvalue()
    except Exception:
        return data


@module.action("list", "Lister les caméras (nom, pièce, entrée ou non).")
async def list_cameras(ctx: Ctx):
    return [
        {"name": c["name"], "room": c["room"], "entrance": c["is_entrance"], "enabled": c["enabled"]}
        for c in ctx.app.cameras.list()
    ]


@module.action(
    "look",
    "Regarder l'image actuelle d'une caméra pour répondre à une question (ex : 'est-ce qu'il y a quelqu'un dans le jardin ?', "
    "'la porte du garage est ouverte ?'). Tu recevras l'image.",
    params={"camera": {"type": "string", "description": "Nom de la caméra ou de sa pièce"}},
    required=["camera"],
    sensitive=True,
)
async def look(ctx: Ctx, camera: str):
    cam = ctx.app.cameras.find(camera)
    if not cam:
        raise ActionError(f"Caméra inconnue : {camera}")
    image = await ctx.app.cameras.snapshot(cam["id"])
    await ctx.app.events.emit("camera.viewed", {"camera": cam["id"], "user": ctx.user_id})
    return {"camera": cam["name"], "room": cam["room"], "_image": base64.b64encode(_resize_jpeg(image)).decode()}


@module.action(
    "hub_photo",
    "Prendre une photo avec la caméra de la TABLETTE (hub) où se trouve la personne, puis la regarder. À utiliser quand on "
    "te demande ce que tu vois, ton avis sur une tenue (« tu penses quoi de mon outfit ? »), de lire ou reconnaître un "
    "objet ou un document montré à la tablette… Un compte à rebours s'affiche à l'écran avant la photo : annonce-le "
    "d'abord en une courte phrase (« Montre-moi ça, je prends une photo dans trois secondes ! »). Tu recevras l'image.",
    params={
        "countdown": {"type": "integer", "description": "Secondes avant la photo (défaut 3)"},
        "camera": {"type": "string", "enum": ["front", "back"], "description": "front = caméra côté écran (défaut), back = caméra arrière"},
    },
)
async def hub_photo(ctx: Ctx, countdown: int = 3, camera: str = "front"):
    if not ctx.hub_id or not ctx.app.hubs.online(ctx.hub_id):
        raise ActionError("Il faut être devant une tablette pour que je prenne une photo")
    from ...forms import FormError

    try:
        result = await ctx.app.forms.capture(ctx.hub_id, countdown, "environment" if camera == "back" else "user")
    except FormError as exc:
        raise ActionError(str(exc))
    if result.get("status") != "ok":
        raise ActionError(result.get("message") or "Photo impossible (la tablette a-t-elle accès à la caméra ?)")
    path = ctx.app.forms.upload_path(result["ref"])
    await ctx.app.events.emit("camera.hub_photo", {"hub": ctx.hub_id, "user": ctx.user_id})
    return {
        "photo": result["ref"],
        "note": "Photo prise par la tablette. Réutilisable dans notify.send (image) ou display.show_image.",
        "_image": base64.b64encode(_resize_jpeg(path.read_bytes())).decode(),
    }


@module.action("who_is_home", "Savoir qui est à la maison et dans quelle pièce (d'après téléphones, caméras et voix).", sensitive=True)
async def who_is_home(ctx: Ctx):
    out = []
    for p in ctx.app.presence.snapshot():
        ago = round((time.time() - p["last_seen"]) / 60) if p.get("last_seen") else None
        out.append({"name": p["name"], "state": p["state"], "room": p["room"], "last_seen_minutes_ago": ago, "via": p["via"]})
    return out


@module.action("where_is", "Savoir où se trouve une personne.", params={"user": {"type": "string"}}, required=["user"], sensitive=True)
async def where_is(ctx: Ctx, user: str):
    found = ctx.app.users.find(user)
    if not found:
        raise ActionError(f"Je ne connais pas {user}")
    p = next((x for x in ctx.app.presence.snapshot() if x["user_id"] == found["id"]), None) or {}
    ago = round((time.time() - p["last_seen"]) / 60) if p.get("last_seen") else None
    return {"name": found["name"], "state": p.get("state"), "room": p.get("room"), "last_seen_minutes_ago": ago}
