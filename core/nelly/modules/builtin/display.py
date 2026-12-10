"""Affichage sur l'écran des hubs (tablettes)."""
from ..registry import ActionError, Ctx, Module
from . import TARGET

module = Module("display", "Afficher du contenu sur l'écran des hubs : texte, cartes, listes, images, caméras, horloge")

DURATION = {"type": "number", "description": "Durée d'affichage en secondes (vide = jusqu'au prochain affichage, 0 = permanent)"}


async def _show(ctx: Ctx, target: str, view: str, data: dict, duration: float | None) -> dict:
    hubs = ctx.app.hubs.resolve(target, ctx)
    if not hubs:
        raise ActionError("Aucun hub en ligne pour cette cible")
    count = await ctx.app.hubs.broadcast({"type": "display", "view": view, "data": data, "duration": duration}, hubs)
    return {"shown_on": count}


@module.action(
    "show_text",
    "Afficher un texte en grand (ex: une info, une citation, un mot de passe Wi-Fi invité).",
    params={"text": {"type": "string"}, "title": {"type": "string"}, "target": TARGET, "duration": DURATION},
    required=["text"],
)
async def show_text(ctx: Ctx, text: str, title: str = "", target: str = "current", duration: float | None = 30):
    return await _show(ctx, target, "text", {"text": text, "title": title}, duration)


@module.action(
    "show_card",
    "Afficher une carte : titre, texte, liste de lignes optionnelle et image optionnelle (ex: météo, recette, résumé).",
    params={
        "title": {"type": "string"},
        "body": {"type": "string"},
        "items": {"type": "array", "items": {"type": "string"}, "description": "Lignes à afficher sous le texte"},
        "image_url": {"type": "string", "description": "URL https d'une image (optionnel)"},
        "icon": {"type": "string", "description": "Un émoji décoratif (optionnel)"},
        "target": TARGET,
        "duration": DURATION,
    },
    required=["title"],
)
async def show_card(
    ctx: Ctx,
    title: str,
    body: str = "",
    items: list | None = None,
    image_url: str = "",
    icon: str = "",
    target: str = "current",
    duration: float | None = 60,
):
    data = {"title": title, "body": body, "items": items or [], "image_url": image_url, "icon": icon}
    return await _show(ctx, target, "card", data, duration)


@module.action(
    "show_list",
    "Afficher une liste à cocher (courses, tâches, étapes d'une recette).",
    params={
        "title": {"type": "string"},
        "items": {"type": "array", "items": {"type": "string"}},
        "target": TARGET,
        "duration": DURATION,
    },
    required=["title", "items"],
)
async def show_list(ctx: Ctx, title: str, items: list, target: str = "current", duration: float | None = 0):
    return await _show(ctx, target, "list", {"title": title, "items": items}, duration)


@module.action(
    "show_image",
    "Afficher une image à partir d'une URL https.",
    params={"url": {"type": "string"}, "caption": {"type": "string"}, "target": TARGET, "duration": DURATION},
    required=["url"],
)
async def show_image(ctx: Ctx, url: str, caption: str = "", target: str = "current", duration: float | None = 60):
    if url.startswith("upload:"):
        if not ctx.app.forms.upload_path(url):
            raise ActionError("Photo introuvable")
        return await _show(ctx, target, "image", {"upload": url.split(":", 1)[1], "caption": caption}, duration)
    return await _show(ctx, target, "image", {"url": url, "caption": caption}, duration)


@module.action(
    "show_camera",
    "Afficher l'image en direct (rafraîchie chaque seconde) d'une caméra sur un hub.",
    params={
        "camera": {"type": "string", "description": "Nom de la caméra ou de sa pièce"},
        "target": TARGET,
        "duration": DURATION,
    },
    required=["camera"],
    sensitive=True,
)
async def show_camera(ctx: Ctx, camera: str, target: str = "current", duration: float | None = 60):
    cam = ctx.app.cameras.find(camera)
    if not cam:
        raise ActionError(f"Caméra inconnue : {camera}")
    data = {"camera_id": cam["id"], "name": cam["name"], "refresh": 1}
    return await _show(ctx, target, "camera", data, duration)


@module.action("show_clock", "Revenir à l'écran d'accueil (horloge).", params={"target": TARGET})
async def show_clock(ctx: Ctx, target: str = "current"):
    return await _show(ctx, target, "clear", {}, None)


@module.action("clear", "Effacer ce qui est affiché et revenir à l'écran d'accueil.", params={"target": TARGET})
async def clear(ctx: Ctx, target: str = "current"):
    return await _show(ctx, target, "clear", {}, None)


@module.action(
    "show_web",
    "Ouvrir une page web en plein écran sur un hub (certains sites refusent d'être affichés ainsi).",
    params={"url": {"type": "string"}, "target": TARGET, "duration": DURATION},
    required=["url"],
)
async def show_web(ctx: Ctx, url: str, target: str = "current", duration: float | None = 300):
    if not url.startswith(("https://", "http://")):
        raise ActionError("L'adresse doit commencer par https://")
    return await _show(ctx, target, "web", {"url": url}, duration)
