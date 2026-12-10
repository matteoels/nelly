"""Demander une information sur l'écran du hub (formulaire) quand la voix ne suffit pas."""
import base64

from ...forms import FormError
from ..registry import ActionError, Ctx, Module

module = Module("input", "Ouvrir un formulaire sur l'écran d'un hub et attendre la réponse (lien, date, couleur, photo…)")

FIELD_HELP = (
    "Chaque champ : {name, type, label, required?, placeholder?, default?, help?, options? (select/multiselect), min/max/step? (number/range)}. "
    "Types : text, textarea, number, range, date, time, datetime, color, select, multiselect, boolean, url, email, phone, "
    "image (photo prise avec la tablette ou choisie dans la galerie ; tu recevras l'image), user (choisir un habitant)."
)


@module.action(
    "ask",
    "Ouvrir un formulaire sur l'écran du hub et ATTENDRE que la personne le remplisse. À utiliser quand une "
    "information est difficile à dicter : un lien, une adresse e-mail, une date et une heure précises, une couleur, "
    "un choix parmi une liste, une photo… Dis d'abord à la personne, dans le texte qui précède l'appel, qu'un "
    "formulaire s'affiche à l'écran (ex : « Bien sûr, tu peux coller le lien sur l'écran »). "
    "Résultat : status = submitted (avec values), cancelled ou timeout. " + FIELD_HELP,
    params={
        "title": {"type": "string", "description": "Titre du formulaire"},
        "fields": {"type": "array", "items": {"type": "object"}, "description": "Liste des champs"},
        "message": {"type": "string", "description": "Petit texte d'explication sous le titre (optionnel)"},
        "submit_label": {"type": "string", "description": "Texte du bouton (défaut : Valider)"},
        "target": {"type": "string", "description": "Hub où afficher le formulaire (défaut : celui qui a reçu la demande)"},
        "timeout_seconds": {"type": "integer", "description": "Délai d'attente (défaut 180, maximum 600)"},
    },
    required=["title", "fields"],
)
async def ask(
    ctx: Ctx,
    title: str,
    fields: list,
    message: str = "",
    submit_label: str = "Valider",
    target: str = "current",
    timeout_seconds: int = 180,
):
    hubs = ctx.app.hubs.resolve(target, ctx) if target != "current" or not ctx.hub_id else [ctx.hub_id]
    hubs = [h for h in hubs if ctx.app.hubs.online(h)]
    if not hubs:
        raise ActionError("Aucun écran disponible pour afficher le formulaire (la demande ne vient pas d'un hub).")
    try:
        result = await ctx.app.forms.ask(hubs[0], title, fields, message, submit_label, timeout_seconds)
    except FormError as exc:
        raise ActionError(str(exc))
    if result.get("status") != "submitted":
        return result
    # Les photos sont jointes pour que Claude puisse les voir.
    images = []
    for value in (result.get("values") or {}).values():
        path = ctx.app.forms.upload_path(value) if isinstance(value, str) else None
        if path:
            images.append(base64.b64encode(path.read_bytes()).decode())
    if images:
        result["_images"] = images
        result["note"] = (
            "Les photos sont jointes ci-dessous. Pour en envoyer une, passe sa valeur « upload:… » "
            "au paramètre image de notify.send, ou à display.show_image."
        )
    return result
