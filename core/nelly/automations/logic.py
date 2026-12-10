"""Gabarits, conditions et exécution des séquences d'actions.

Utilisé par les automatisations ET par les scripts que Claude écrit.

Une séquence est une liste d'étapes :

    {"action": "talk.speak", "args": {"text": "Bonjour {event.user_name}"}, "save_as": "r"}
    {"wait": 5}
    {"if": [conditions...], "then": [étapes...], "else": [étapes...]}
    {"script": "nom_du_script"}
    {"set": {"compteur": 1}}
    {"stop": true}

Conditions (une liste = toutes doivent être vraies) :

    {"type": "time_between", "from": "07:00", "to": "23:00"}
    {"type": "weekday", "days": ["mon", "tue"]}
    {"type": "night"} / {"type": "day"}
    {"type": "compare", "left": "{event.away_seconds}", "op": ">", "right": 1800}
    {"type": "user_home", "user": "matteo"} / {"type": "user_away", "user": "matteo"}
    {"type": "someone_home"} / {"type": "nobody_home"}
    {"type": "ha_state", "entity_id": "light.salon", "state": "on"}
    {"any": [conditions...]}   au moins une vraie
    {"not": condition}
"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from ..modules import Ctx

TEMPLATE_RE = re.compile(r"\{([a-zA-Z_][\w\.]*)\}")
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS_FR = {"lundi": "mon", "mardi": "tue", "mercredi": "wed", "jeudi": "thu", "vendredi": "fri", "samedi": "sat", "dimanche": "sun"}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MAX_DEPTH = 5
MAX_WAIT = 6 * 3600


class StopSequence(Exception):
    pass


class SequenceError(Exception):
    pass


# ------------------------------------------------------------- templates
def template_data(ctx: "Ctx") -> dict[str, Any]:
    now = dt.datetime.now()
    return {
        "event": ctx.event or {},
        "vars": ctx.vars,
        "user": {"id": ctx.user_id, "name": (ctx.user or {}).get("name")},
        "room": ctx.room,
        "hub": ctx.hub_id,
        "now": {
            "time": now.strftime("%H:%M"),
            "date": now.strftime("%d/%m/%Y"),
            "weekday": JOURS[now.weekday()],
            "hour": now.hour,
        },
    }


def _lookup(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def render(value: Any, data: dict[str, Any]) -> Any:
    if isinstance(value, str):
        whole = TEMPLATE_RE.fullmatch(value.strip())
        if whole:
            found = _lookup(data, whole.group(1))
            return found if found is not None else ""
        return TEMPLATE_RE.sub(lambda m: _fmt(_lookup(data, m.group(1))), value)
    if isinstance(value, list):
        return [render(v, data) for v in value]
    if isinstance(value, dict):
        return {k: render(v, data) for k, v in value.items()}
    return value


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


# ------------------------------------------------------------ conditions
def parse_hhmm(text: str) -> dt.time:
    hours, minutes = str(text).strip().split(":")[:2]
    return dt.time(int(hours), int(minutes))


def time_between(start: str, end: str, now: dt.datetime | None = None) -> bool:
    now_t = (now or dt.datetime.now()).time()
    a, b = parse_hhmm(start), parse_hhmm(end)
    if a <= b:
        return a <= now_t < b
    return now_t >= a or now_t < b  # passe minuit


def is_night(ctx_settings: Any, now: dt.datetime | None = None) -> bool:
    return time_between(ctx_settings.get("night_start"), ctx_settings.get("night_end"), now)


def _num(value: Any) -> Any:
    if isinstance(value, (int, float)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def compare(left: Any, op: str, right: Any) -> bool:
    if op in {"contains", "contient"}:
        return str(right).lower() in str(left).lower()
    if op in {"in", "dans"}:
        items = right if isinstance(right, list) else [right]
        return str(left).lower() in [str(i).lower() for i in items]
    if op in {"==", "="}:
        l, r = _num(left), _num(right)
        if isinstance(l, (int, float)) and isinstance(r, (int, float)):
            return l == r
        return str(left).strip().lower() == str(right).strip().lower()
    if op == "!=":
        return not compare(left, "==", right)
    l, r = _num(left), _num(right)
    if not isinstance(l, (int, float)) or not isinstance(r, (int, float)):
        return False
    return {">": l > r, ">=": l >= r, "<": l < r, "<=": l <= r}.get(op, False)


async def check(conditions: Any, ctx: "Ctx") -> bool:
    if not conditions:
        return True
    if isinstance(conditions, list):
        for cond in conditions:
            if not await check(cond, ctx):
                return False
        return True
    if not isinstance(conditions, dict):
        raise SequenceError(f"Condition invalide : {conditions!r}")
    if "any" in conditions:
        for cond in conditions["any"]:
            if await check(cond, ctx):
                return True
        return False
    if "not" in conditions:
        return not await check(conditions["not"], ctx)

    data = template_data(ctx)
    cond = render(conditions, data)
    kind = cond.get("type")
    app = ctx.app
    if kind == "time_between":
        return time_between(cond["from"], cond["to"])
    if kind == "weekday":
        today = WEEKDAYS[dt.datetime.now().weekday()]
        days = [WEEKDAYS_FR.get(str(d).lower(), str(d).lower()[:3]) for d in cond.get("days", [])]
        return today in days
    if kind == "night":
        return is_night(app.settings)
    if kind == "day":
        return not is_night(app.settings)
    if kind == "compare":
        return compare(cond.get("left"), str(cond.get("op", "==")), cond.get("right"))
    if kind in {"user_home", "user_away"}:
        user = app.users.find(str(cond.get("user", "")))
        if not user:
            return False
        state = app.presence.state(user["id"])
        return state == "home" if kind == "user_home" else state == "away"
    if kind == "someone_home":
        return bool(app.presence.home_users())
    if kind == "nobody_home":
        return not app.presence.home_users()
    if kind == "ha_state":
        state = await app.ha.get_state(str(cond.get("entity_id")))
        return bool(state) and str(state.get("state")).lower() == str(cond.get("state")).lower()
    raise SequenceError(f"Type de condition inconnu : {kind}")


# ------------------------------------------------------------ sequences
async def run_steps(steps: list[dict[str, Any]], ctx: "Ctx", depth: int = 0) -> list[Any]:
    if depth > MAX_DEPTH:
        raise SequenceError("Trop de scripts imbriqués")
    results: list[Any] = []
    for step in steps or []:
        if not isinstance(step, dict):
            raise SequenceError(f"Étape invalide : {step!r}")
        data = template_data(ctx)
        if "action" in step:
            args = render(step.get("args") or {}, data)
            result = await ctx.app.registry.call(str(step["action"]), args, ctx)
            if step.get("save_as"):
                ctx.vars[str(step["save_as"])] = result
            results.append(result)
        elif "wait" in step:
            await asyncio.sleep(min(float(render(step["wait"], data) or 0), MAX_WAIT))
        elif "if" in step:
            branch = "then" if await check(step["if"], ctx) else "else"
            results += await run_steps(step.get(branch) or [], ctx, depth + 1)
        elif "script" in step:
            row = ctx.app.db.one("SELECT steps FROM scripts WHERE name = ?", (str(step["script"]),))
            if not row:
                raise SequenceError(f"Script introuvable : {step['script']}")
            import json

            results += await run_steps(json.loads(row["steps"]), ctx, depth + 1)
        elif "set" in step:
            ctx.vars.update(render(step["set"], data) or {})
        elif "stop" in step:
            raise StopSequence()
        else:
            raise SequenceError(f"Étape inconnue : {step!r}")
    return results


def validate_steps(steps: Any, registry: Any, path: str = "actions") -> list[str]:
    errors: list[str] = []
    if not isinstance(steps, list):
        return [f"{path} doit être une liste d'étapes"]
    for i, step in enumerate(steps):
        where = f"{path}[{i}]"
        if not isinstance(step, dict):
            errors.append(f"{where} n'est pas un objet")
            continue
        if "action" in step:
            try:
                registry.find(str(step["action"]))
            except Exception as exc:
                errors.append(f"{where} : {exc}")
        elif "if" in step:
            errors += validate_steps(step.get("then") or [], registry, where + ".then")
            errors += validate_steps(step.get("else") or [], registry, where + ".else")
        elif not any(k in step for k in ("wait", "script", "set", "stop")):
            errors.append(f"{where} : type d'étape inconnu")
    return errors
