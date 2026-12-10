"""Moteur d'automatisations.

Une automatisation est créée une fois (par Claude à partir d'une phrase, ou
dans le panneau admin), puis exécutée par le serveur tout seul, sans appeler
l'API. Format :

    {
      "name": "Accueil Matteo",
      "trigger": {"event": "user.arrived", "filter": {"user": "matteo"}},
      "conditions": [{"type": "compare", "left": "{event.away_seconds}", "op": ">", "right": 1800}],
      "actions": [{"action": "talk.speak", "args": {"text": "Bienvenue Matteo !", "target": "user:matteo"}}],
      "cooldown": 300
    }

Déclencheurs possibles :
    {"event": "<type>", "filter": {...}}           un événement du bus (jokers * acceptés)
    {"time": "07:30", "days": ["mon", "fri"]}      tous les jours (ou certains) à heure fixe
    {"at": "2026-12-24T18:00"}                     une seule fois
    {"interval": 600}                              toutes les N secondes (minimum 60)
"""
from __future__ import annotations

import asyncio
import datetime as dt
import fnmatch
import json
import logging
import time
import uuid
from typing import TYPE_CHECKING, Any

from ..events import Event
from ..modules import Ctx
from ..users import normalize
from .logic import (
    WEEKDAYS,
    WEEKDAYS_FR,
    SequenceError,
    StopSequence,
    check,
    parse_hhmm,
    run_steps,
    validate_steps,
)

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.automations")

IGNORED_EVENTS = ("automation.", "action.executed", "hub.state", "user.seen")


class AutomationEngine:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._task: asyncio.Task | None = None
        self._fired_minutes: dict[str, str] = {}
        app.events.subscribe("*", self._on_event)

    # ----------------------------------------------------------------- CRUD
    def _decode(self, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        row["definition"] = json.loads(row["definition"])
        row["enabled"] = bool(row["enabled"])
        return row

    def list(self) -> list[dict[str, Any]]:
        return [self._decode(r) for r in self.app.db.query("SELECT * FROM automations ORDER BY created_at")]

    def get(self, automation_id: str) -> dict[str, Any] | None:
        row = self.app.db.one("SELECT * FROM automations WHERE id = ?", (automation_id,))
        return self._decode(row) if row else None

    def validate(self, definition: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        if not isinstance(definition, dict):
            return ["La définition doit être un objet JSON"]
        if not definition.get("name"):
            errors.append("name manquant")
        trigger = definition.get("trigger")
        if not isinstance(trigger, dict):
            errors.append("trigger manquant")
        else:
            keys = [k for k in ("event", "time", "at", "interval") if k in trigger]
            if len(keys) != 1:
                errors.append("trigger doit contenir exactement un de : event, time, at, interval")
            if "time" in trigger:
                try:
                    parse_hhmm(trigger["time"])
                except Exception:
                    errors.append("trigger.time doit être au format HH:MM")
            if "at" in trigger:
                try:
                    dt.datetime.fromisoformat(str(trigger["at"]))
                except ValueError:
                    errors.append("trigger.at doit être une date ISO, ex: 2026-12-24T18:00")
            if "interval" in trigger:
                try:
                    if float(trigger["interval"]) < 60:
                        errors.append("trigger.interval minimum : 60 secondes")
                except (TypeError, ValueError):
                    errors.append("trigger.interval doit être un nombre de secondes")
        if not isinstance(definition.get("conditions", []), list):
            errors.append("conditions doit être une liste")
        errors += validate_steps(definition.get("actions"), self.app.registry)
        return errors

    def create(self, definition: dict[str, Any], owner: str | None) -> dict[str, Any]:
        errors = self.validate(definition)
        if errors:
            raise ValueError("Automatisation invalide : " + " ; ".join(errors))
        automation_id = uuid.uuid4().hex[:10]
        self.app.db.insert(
            "automations",
            {
                "id": automation_id,
                "name": definition["name"],
                "owner": owner,
                "enabled": 1,
                "definition": json.dumps(definition, ensure_ascii=False),
                "created_at": time.time(),
            },
        )
        return self.get(automation_id)  # type: ignore[return-value]

    def update(self, automation_id: str, definition: dict[str, Any]) -> dict[str, Any]:
        errors = self.validate(definition)
        if errors:
            raise ValueError("Automatisation invalide : " + " ; ".join(errors))
        self.app.db.update(
            "automations",
            "id",
            automation_id,
            {"name": definition["name"], "definition": json.dumps(definition, ensure_ascii=False)},
        )
        return self.get(automation_id)  # type: ignore[return-value]

    def set_enabled(self, automation_id: str, enabled: bool) -> None:
        self.app.db.update("automations", "id", automation_id, {"enabled": int(enabled)})

    def delete(self, automation_id: str) -> None:
        self.app.db.execute("DELETE FROM automations WHERE id = ?", (automation_id,))

    # ------------------------------------------------------------- running
    async def _on_event(self, event: Event) -> None:
        if event.type.startswith(IGNORED_EVENTS):
            return
        for auto in self.list():
            if not auto["enabled"]:
                continue
            trigger = auto["definition"].get("trigger", {})
            pattern = trigger.get("event")
            if not pattern or not fnmatch.fnmatch(event.type, pattern):
                continue
            if not self._filter_matches(trigger.get("filter") or {}, event.data):
                continue
            asyncio.create_task(self.run(auto, event))

    def _filter_matches(self, filters: dict[str, Any], data: dict[str, Any]) -> bool:
        for key, expected in filters.items():
            actual = data.get(key)
            options = expected if isinstance(expected, list) else [expected]
            ok = False
            for option in options:
                if option is None and actual is None:
                    ok = True
                elif isinstance(option, bool):
                    ok = bool(actual) == option
                elif actual is not None and normalize(str(actual)) == normalize(str(option)):
                    ok = True
                elif key == "user":
                    # Un filtre "user" accepte l'id ou le prénom.
                    user = self.app.users.find(str(option))
                    ok = bool(user and user["id"] == actual)
                if ok:
                    break
            if not ok:
                return False
        return True

    async def run(self, auto: dict[str, Any], event: Event | None = None, manual: bool = False) -> dict[str, Any]:
        definition = auto["definition"]
        now = time.time()
        cooldown = float(definition.get("cooldown", 0) or 0)
        if not manual and cooldown and auto.get("last_run") and now - auto["last_run"] < cooldown:
            return {"skipped": "cooldown"}
        owner = self.app.users.get(auto.get("owner")) if auto.get("owner") else None
        event_data = event.as_dict() if event else {"type": "manual" if manual else "schedule"}
        ctx = Ctx(
            app=self.app,
            user=owner,
            hub_id=event_data.get("hub"),
            room=event_data.get("room"),
            source="automation",
            event=event_data,
        )
        try:
            if not manual and not await check(definition.get("conditions") or [], ctx):
                return {"skipped": "conditions"}
            # On note l'exécution avant de lancer les actions (évite les doublons rapprochés).
            self.app.db.execute(
                "UPDATE automations SET last_run = ?, run_count = run_count + 1 WHERE id = ?", (now, auto["id"])
            )
            auto["last_run"] = now
            try:
                await run_steps(definition.get("actions") or [], ctx)
            except StopSequence:
                pass
            await self.app.events.emit("automation.ran", {"id": auto["id"], "name": auto["name"]})
            return {"ran": True}
        except (SequenceError, Exception) as exc:  # noqa: B014
            log.exception("Automatisation %s en erreur", auto["name"])
            await self.app.events.emit("automation.failed", {"id": auto["id"], "name": auto["name"], "error": str(exc)})
            return {"error": str(exc)}

    # ------------------------------------------------------------ scheduler
    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Erreur du planificateur")
            await asyncio.sleep(1)

    async def tick(self, now: dt.datetime | None = None) -> None:
        now = now or dt.datetime.now()
        minute_key = now.strftime("%Y-%m-%d %H:%M")
        today = WEEKDAYS[now.weekday()]
        for auto in self.list():
            if not auto["enabled"]:
                continue
            trigger = auto["definition"].get("trigger", {})
            if "time" in trigger:
                if now.strftime("%H:%M") != parse_hhmm(trigger["time"]).strftime("%H:%M"):
                    continue
                days = trigger.get("days")
                if days:
                    days = [WEEKDAYS_FR.get(str(d).lower(), str(d).lower()[:3]) for d in days]
                    if today not in days:
                        continue
                if self._fired_minutes.get(auto["id"]) == minute_key:
                    continue
                self._fired_minutes[auto["id"]] = minute_key
                asyncio.create_task(self.run(auto))
            elif "at" in trigger:
                due = dt.datetime.fromisoformat(str(trigger["at"]))
                if now >= due:
                    self.set_enabled(auto["id"], False)  # une seule fois
                    asyncio.create_task(self.run(auto))
            elif "interval" in trigger:
                last = auto.get("last_run") or auto.get("created_at") or 0
                if time.time() - last >= max(60.0, float(trigger["interval"])):
                    asyncio.create_task(self.run(auto))
        await self._timers()

    # ------------------------------------------------------ timers/reminders
    async def _timers(self) -> None:
        due = self.app.db.query("SELECT * FROM timers WHERE due <= ?", (time.time(),))
        for row in due:
            self.app.db.execute("DELETE FROM timers WHERE id = ?", (row["id"],))
            payload = json.loads(row["payload"])
            asyncio.create_task(self._fire_timer(row["kind"], payload))

    async def _fire_timer(self, kind: str, payload: dict[str, Any]) -> None:
        app = self.app
        user = app.users.get(payload.get("user"))
        ctx = Ctx(app=app, user=user, hub_id=payload.get("hub"), room=payload.get("room"), source="automation")
        target = payload.get("target") or "current"
        hubs = app.hubs.resolve(target, ctx)
        if kind == "timer":
            label = payload.get("label") or "Le minuteur"
            text = f"{label} est terminé." if payload.get("label") else "Le minuteur est terminé."
            await app.hubs.broadcast({"type": "sound", "name": "alarm", "volume": 0.9}, hubs)
            await app.hubs.broadcast({"type": "display", "view": "clear"}, hubs)
            await app.speech.say(text, hubs)
            await app.events.emit("timer.finished", {"label": payload.get("label"), "user": payload.get("user")})
        elif kind == "reminder":
            message = payload.get("message", "")
            text = f"Rappel{(' pour ' + user['name']) if user else ''} : {message}"
            at_home = user is None or app.presence.state(user["id"]) != "away"
            if hubs and at_home:
                await app.hubs.broadcast({"type": "sound", "name": "chime", "volume": 0.8}, hubs)
                await app.speech.say(text, hubs)
            if user and (payload.get("notify") or not at_home or not hubs):
                await app.notify.send(user, "Rappel", message)
            await app.events.emit("reminder.fired", {"message": message, "user": payload.get("user")})
