"""Créer et gérer les automatisations en langage naturel (Claude écrit le JSON)."""
from ..registry import ActionError, Ctx, Module

module = Module("automations", "Créer, lister, activer et supprimer des automatisations de la maison")

FORMAT_HELP = """Format JSON d'une automatisation :
{
  "name": "Nom court",
  "trigger": UN des déclencheurs :
     {"event": "<type>", "filter": {"clé": "valeur"}}
     {"time": "07:30", "days": ["mon","tue","wed","thu","fri","sat","sun"]}   (days optionnel)
     {"at": "2026-12-24T18:00"}   (une seule fois)
     {"interval": 3600}           (secondes, minimum 60)
  "conditions": [ ... ]   (optionnel, toutes doivent être vraies)
  "actions": [ étapes ... ],
  "cooldown": 300         (optionnel : secondes minimum entre deux exécutions)
}

Événements disponibles (champ "event", jokers * acceptés) et leurs données :
- user.arrived {user, user_name, away_seconds, via, room} : quelqu'un rentre à la maison (via son téléphone ou une caméra)
- user.left {user, user_name}
- user.seen {user, user_name, room, via}
- person.detected {camera, camera_name, room, user, user_name, known, is_entrance, snapshot} : personne vue par une caméra
- person.unknown {camera, camera_name, room, is_entrance, snapshot} : visage NON reconnu (confirmé sur plusieurs images)
- motion.detected {camera, camera_name, room}
- voice.request {user, user_name, hub, room, text}
- hub.connected / hub.disconnected {hub}
- timer.finished {label, user}
- ha.state_changed {entity_id, name, old, new} (si Home Assistant est connecté)

Conditions :
{"type":"time_between","from":"07:00","to":"23:00"} · {"type":"weekday","days":["sat","sun"]} · {"type":"night"} · {"type":"day"}
{"type":"compare","left":"{event.away_seconds}","op":">","right":1800}   (op : == != > >= < <= contains in)
{"type":"user_home","user":"matteo"} · {"type":"user_away","user":"matteo"} · {"type":"someone_home"} · {"type":"nobody_home"}
{"type":"ha_state","entity_id":"light.salon","state":"on"} · {"any":[...]} · {"not":{...}}

Étapes (actions) :
{"action":"module.action","args":{...}}   ex: "talk.speak", "notify.send", "display.show_camera", "homeassistant.call_service"
{"wait": 10} · {"if":[conditions],"then":[...],"else":[...]} · {"script":"nom"}
Dans les textes, {event.xxx} est remplacé par la donnée de l'événement, {now.time} par l'heure.
Pour une phrase personnalisée générée par l'IA : {"action":"talk.say_generated","args":{"prompt":"...","target":"user:matteo"}}
Cibles des hubs : "current" (hub/pièce de l'événement), "all", "<pièce>", "user:<prénom>".

Exemple — alerte personne inconnue :
{"name":"Alerte inconnu","trigger":{"event":"person.unknown"},
 "actions":[{"action":"notify.send","args":{"user":"matteo","title":"Personne inconnue","message":"Quelqu'un d'inconnu est vu par {event.camera_name}","snapshot":"{event.snapshot}","priority":4}}],
 "cooldown":300}
Exemple — accueil :
{"name":"Accueil Matteo","trigger":{"event":"user.arrived","filter":{"user":"matteo"}},
 "conditions":[{"type":"compare","left":"{event.away_seconds}","op":">","right":1800},{"type":"time_between","from":"07:00","to":"23:00"}],
 "actions":[{"action":"talk.speak","args":{"text":"Bienvenue Matteo !","target":"all"}}]}"""


def _find(ctx: Ctx, name_or_id: str) -> dict:
    autos = ctx.app.automations.list()
    for a in autos:
        if a["id"] == name_or_id:
            return a
    for a in autos:
        if a["name"].lower() == name_or_id.lower():
            return a
    for a in autos:
        if name_or_id.lower() in a["name"].lower():
            return a
    raise ActionError(f"Automatisation introuvable : {name_or_id}")


@module.action(
    "create",
    "Créer une automatisation. AVANT d'appeler cet outil, résume l'automatisation à la personne et demande-lui "
    "de confirmer ; n'appelle cet outil qu'après son accord, avec user_confirmed=true.\n\n" + FORMAT_HELP,
    params={
        "definition": {"type": "object", "description": "L'automatisation au format JSON décrit ci-dessus"},
        "user_confirmed": {"type": "boolean", "description": "true uniquement si la personne a explicitement accepté"},
    },
    required=["definition", "user_confirmed"],
    sensitive=True,
)
async def create(ctx: Ctx, definition: dict, user_confirmed: bool):
    if not user_confirmed:
        raise ActionError("Demande d'abord confirmation à la personne")
    if ctx.user and ctx.user.get("role") == "guest" and ctx.source != "admin":
        raise ActionError("Un invité ne peut pas créer d'automatisation")
    try:
        auto = ctx.app.automations.create(definition, ctx.user_id)
    except ValueError as exc:
        raise ActionError(str(exc))
    return {"created": auto["name"], "id": auto["id"]}


@module.action("list", "Lister les automatisations existantes.")
async def list_automations(ctx: Ctx):
    return [
        {"id": a["id"], "name": a["name"], "enabled": a["enabled"], "trigger": a["definition"].get("trigger"), "runs": a["run_count"]}
        for a in ctx.app.automations.list()
    ]


@module.action(
    "get",
    "Voir la définition complète d'une automatisation.",
    params={"name_or_id": {"type": "string"}},
    required=["name_or_id"],
)
async def get(ctx: Ctx, name_or_id: str):
    return _find(ctx, name_or_id)


@module.action(
    "update",
    "Remplacer la définition d'une automatisation existante (après confirmation de la personne).",
    params={"name_or_id": {"type": "string"}, "definition": {"type": "object"}, "user_confirmed": {"type": "boolean"}},
    required=["name_or_id", "definition", "user_confirmed"],
    sensitive=True,
)
async def update(ctx: Ctx, name_or_id: str, definition: dict, user_confirmed: bool):
    if not user_confirmed:
        raise ActionError("Demande d'abord confirmation à la personne")
    auto = _find(ctx, name_or_id)
    try:
        ctx.app.automations.update(auto["id"], definition)
    except ValueError as exc:
        raise ActionError(str(exc))
    return {"updated": definition.get("name")}


@module.action(
    "enable",
    "Activer ou désactiver une automatisation.",
    params={"name_or_id": {"type": "string"}, "enabled": {"type": "boolean"}},
    required=["name_or_id", "enabled"],
    sensitive=True,
)
async def enable(ctx: Ctx, name_or_id: str, enabled: bool):
    auto = _find(ctx, name_or_id)
    ctx.app.automations.set_enabled(auto["id"], enabled)
    return {"name": auto["name"], "enabled": enabled}


@module.action(
    "delete",
    "Supprimer une automatisation (après confirmation).",
    params={"name_or_id": {"type": "string"}},
    required=["name_or_id"],
    sensitive=True,
)
async def delete(ctx: Ctx, name_or_id: str):
    auto = _find(ctx, name_or_id)
    ctx.app.automations.delete(auto["id"])
    return {"deleted": auto["name"]}


@module.action("run", "Exécuter une automatisation tout de suite (pour la tester).", params={"name_or_id": {"type": "string"}}, required=["name_or_id"], sensitive=True)
async def run(ctx: Ctx, name_or_id: str):
    auto = _find(ctx, name_or_id)
    return await ctx.app.automations.run(auto, manual=True)
