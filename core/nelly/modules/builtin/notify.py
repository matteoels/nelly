"""Notifications sur les téléphones (via ntfy)."""
from ..registry import ActionError, Ctx, Module

module = Module("notify", "Envoyer des notifications sur le téléphone des habitants")


@module.action(
    "send",
    "Envoyer une notification sur le téléphone d'un habitant (ou de tous), avec éventuellement la photo d'une caméra.",
    params={
        "message": {"type": "string"},
        "title": {"type": "string"},
        "user": {"type": "string", "description": "Prénom du destinataire, 'all' pour tout le monde. Par défaut : la personne qui parle."},
        "priority": {"type": "integer", "minimum": 1, "maximum": 5, "description": "1 = discret, 3 = normal, 5 = urgent"},
        "camera": {"type": "string", "description": "Nom d'une caméra pour joindre sa photo (optionnel)"},
        "snapshot": {"type": "string", "description": "Chemin d'une capture déjà prise (fourni par un événement de caméra)"},
        "image": {"type": "string", "description": "Photo reçue par un formulaire (valeur « upload:… ») à joindre"},
    },
    required=["message"],
)
async def send(
    ctx: Ctx,
    message: str,
    title: str = "Nelly",
    user: str = "",
    priority: int = 3,
    camera: str = "",
    snapshot: str = "",
    image: str = "",
):
    app = ctx.app
    if user.lower() in {"all", "tous", "tout le monde"}:
        targets = app.users.list()
    elif user:
        found = app.users.find(user)
        if not found:
            raise ActionError(f"Je ne connais pas {user}")
        targets = [found]
    elif ctx.user and ctx.user.get("id") != "guest":
        targets = [ctx.user]
    else:
        raise ActionError("À qui faut-il envoyer la notification ?")

    upload = app.forms.upload_path(image) if image else None
    image = upload.read_bytes() if upload else None
    if snapshot and image is None:
        from pathlib import Path

        path = Path(snapshot)
        snapshots = app.config.path("snapshots").resolve()
        if path.resolve().parent == snapshots and path.exists():
            image = path.read_bytes()
    if image is None and camera:
        cam = app.cameras.find(camera)
        if not cam:
            raise ActionError(f"Caméra inconnue : {camera}")
        image = await app.cameras.snapshot(cam["id"])

    sent = 0
    for target in targets:
        if await app.notify.send(target, title or "Nelly", message, priority=priority, image=image):
            sent += 1
    if not sent:
        raise ActionError("La notification n'a pas pu être envoyée (vérifie ntfy dans le panneau admin)")
    return {"sent": sent}
