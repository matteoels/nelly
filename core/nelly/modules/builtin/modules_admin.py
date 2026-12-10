"""Nelly peut proposer de nouveaux modules (l'hôte doit les approuver)."""
from ..custom import create_proposal
from ..registry import ActionError, Ctx, Module

module = Module("modules", "Lister les modules et proposer la création d'un nouveau module")

CODE_HELP = """Le code Python (module.py) contient une fonction par action, du même nom que l'action.
Chaque fonction reçoit les paramètres de l'action et, si elle a un paramètre `nelly`, un objet permettant :
  nelly.call("talk.speak", text="...")   appeler une action Nelly listée dans permissions
  nelly.log("message")                   écrire dans le journal
  nelly.context                           {"user", "user_id", "room", "hub", "source"}
La fonction retourne un résultat JSON (dict, list, str, nombre). Bibliothèque standard Python et httpx disponibles.
Exemple :
import httpx
def prix_bitcoin(nelly, devise="EUR"):
    r = httpx.get("https://api.coinbase.com/v2/prices/BTC-" + devise + "/spot", timeout=10)
    return {"prix": r.json()["data"]["amount"], "devise": devise}"""


@module.action("list", "Lister les modules installés et leurs actions.")
async def list_modules(ctx: Ctx):
    return [
        {"name": m["name"], "description": m["description"], "enabled": m["enabled"], "builtin": m["builtin"], "actions": [a["name"] for a in m["actions"]]}
        for m in ctx.app.registry.list()
    ]


@module.action(
    "propose",
    "Proposer un nouveau module quand une capacité manque. Il ne sera actif qu'après relecture et approbation "
    "de l'hôte dans le panneau admin. Explique à la personne que l'hôte doit l'approuver.\n\n" + CODE_HELP,
    params={
        "name": {"type": "string", "description": "Nom technique : minuscules, chiffres et _ (ex: meteo_locale)"},
        "description": {"type": "string"},
        "actions": {
            "type": "array",
            "description": "Liste des actions : [{name, description, params (schéma JSON des propriétés), required: [...]}]",
            "items": {"type": "object"},
        },
        "permissions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Actions Nelly que le module pourra appeler, ex: ['talk.speak', 'display.*']",
        },
        "code": {"type": "string", "description": "Contenu complet de module.py"},
        "reason": {"type": "string", "description": "Pourquoi ce module est utile (affiché à l'hôte)"},
    },
    required=["name", "description", "actions", "code"],
    sensitive=True,
)
async def propose(ctx: Ctx, name: str, description: str, actions: list, code: str, permissions: list | None = None, reason: str = ""):
    manifest = {
        "name": name,
        "description": description,
        "version": "1.0.0",
        "actions": actions,
        "permissions": permissions or [],
        "reason": reason,
        "author": f"Nelly (demande de {(ctx.user or {}).get('name', 'inconnu')})",
    }
    proposal = create_proposal(ctx.app, manifest, code, ctx.user_id)
    await ctx.app.events.emit("module.proposed", {"name": name, "id": proposal["id"], "user": ctx.user_id})
    # On prévient les administrateurs sur leur téléphone.
    for admin in [u for u in ctx.app.users.list() if u["role"] == "admin"]:
        await ctx.app.notify.send(admin, "Nouveau module proposé", f"Nelly propose le module « {name} » : {description}. À valider dans le panneau admin.")
    return {"proposal": proposal, "next_step": "L'hôte doit l'approuver dans le panneau admin (rubrique Modules)."}


@module.action(
    "enable",
    "Activer ou désactiver un module.",
    params={"name": {"type": "string"}, "enabled": {"type": "boolean"}},
    required=["name", "enabled"],
    admin_only=True,
)
async def enable(ctx: Ctx, name: str, enabled: bool):
    if name not in ctx.app.registry.modules:
        raise ActionError(f"Module inconnu : {name}")
    if name == "modules" and not enabled:
        raise ActionError("Ce module ne peut pas être désactivé")
    ctx.app.registry.set_enabled(name, enabled)
    return {"name": name, "enabled": enabled}
