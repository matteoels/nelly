"""Scripts : séquences d'actions et de conditions écrites par Claude.

C'est la « page vierge » de Nelly : elle compose les modules entre eux.
"""
import json
import time

from ...automations.logic import SequenceError, StopSequence, run_steps, validate_steps
from ..registry import ActionError, Ctx, Module

module = Module("scripts", "Exécuter des séquences d'actions et de conditions, et les enregistrer pour les réutiliser")

STEPS_HELP = (
    "Liste d'étapes JSON. Types d'étapes : "
    '{"action":"module.action","args":{...},"save_as":"nom"} · {"wait":secondes} · '
    '{"if":[conditions],"then":[...],"else":[...]} · {"script":"nom"} · {"set":{"var":valeur}} · {"stop":true}. '
    "Conditions : time_between, weekday, night, day, compare, user_home, user_away, someone_home, nobody_home, ha_state "
    "(même format que les automatisations). {vars.nom} réutilise un résultat enregistré avec save_as."
)


@module.action(
    "run",
    "Exécuter tout de suite une séquence d'actions (ex : afficher la caméra de l'entrée, attendre 30 s, puis revenir à l'horloge). " + STEPS_HELP,
    params={"steps": {"type": "array", "items": {"type": "object"}}},
    required=["steps"],
)
async def run(ctx: Ctx, steps: list):
    errors = validate_steps(steps, ctx.app.registry, "steps")
    if errors:
        raise ActionError("; ".join(errors))
    try:
        results = await run_steps(steps, ctx.child(source="script" if ctx.source != "admin" else "admin"))
    except StopSequence:
        results = []
    except SequenceError as exc:
        raise ActionError(str(exc))
    return {"ok": True, "results": results[-5:]}


@module.action(
    "save",
    "Enregistrer une séquence sous un nom pour la relancer plus tard (« lance le mode cinéma »). " + STEPS_HELP,
    params={"name": {"type": "string"}, "description": {"type": "string"}, "steps": {"type": "array", "items": {"type": "object"}}},
    required=["name", "steps"],
    sensitive=True,
)
async def save(ctx: Ctx, name: str, steps: list, description: str = ""):
    errors = validate_steps(steps, ctx.app.registry, "steps")
    if errors:
        raise ActionError("; ".join(errors))
    name = name.strip().lower()
    ctx.app.db.execute(
        "INSERT INTO scripts (name, description, steps, owner, created_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(name) DO UPDATE SET description = excluded.description, steps = excluded.steps",
        (name, description, json.dumps(steps, ensure_ascii=False), ctx.user_id, time.time()),
    )
    return {"saved": name}


@module.action("run_saved", "Lancer un script enregistré.", params={"name": {"type": "string"}}, required=["name"])
async def run_saved(ctx: Ctx, name: str):
    row = ctx.app.db.one("SELECT steps FROM scripts WHERE name = ?", (name.strip().lower(),))
    if not row:
        raise ActionError(f"Script introuvable : {name}")
    try:
        await run_steps(json.loads(row["steps"]), ctx.child(source="script"))
    except StopSequence:
        pass
    except SequenceError as exc:
        raise ActionError(str(exc))
    return {"ok": True}


@module.action("list", "Lister les scripts enregistrés.")
async def list_scripts(ctx: Ctx):
    return [{"name": r["name"], "description": r["description"]} for r in ctx.app.db.query("SELECT name, description FROM scripts ORDER BY name")]


@module.action("delete", "Supprimer un script enregistré.", params={"name": {"type": "string"}}, required=["name"], sensitive=True)
async def delete(ctx: Ctx, name: str):
    ctx.app.db.execute("DELETE FROM scripts WHERE name = ?", (name.strip().lower(),))
    return {"deleted": name}
