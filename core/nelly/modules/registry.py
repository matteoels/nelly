"""Registre des modules.

Un module = un ensemble d'actions. Chaque action :
- est un outil que Claude peut appeler (nom `module__action`),
- est utilisable dans les automatisations et scripts (nom `module.action`).

Les modules intégrés sont dans `nelly/modules/builtin/`. Les modules
personnalisés (créés par Nelly ou par toi) sont dans `/data/modules/<nom>/`
et tournent dans un processus séparé (voir custom.py).
"""
from __future__ import annotations

import importlib
import inspect
import json
import logging
import pkgutil
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.modules")

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")


@dataclass
class Ctx:
    """Contexte d'exécution d'une action : qui, où, et à partir de quoi."""

    app: "App"
    user: dict[str, Any] | None = None
    hub_id: str | None = None
    room: str | None = None
    env: dict[str, Any] = field(default_factory=dict)
    source: str = "voice"  # voice | text | automation | script | admin
    event: dict[str, Any] | None = None
    vars: dict[str, Any] = field(default_factory=dict)

    @property
    def user_id(self) -> str | None:
        return self.user["id"] if self.user else None

    @property
    def is_admin(self) -> bool:
        if self.source == "admin":
            return True
        # Une identité seulement déclarée (« c'est Matteo ») n'a jamais les droits d'hôte.
        return bool(self.user and self.user.get("role") == "admin" and not self.user.get("claimed"))

    @property
    def restricted(self) -> bool:
        """Invité, inconnu ou identité non vérifiée : pas d'action sensible."""
        if self.source in {"admin", "automation"}:
            return False
        if not self.user:
            return True
        return self.user.get("role") == "guest" or bool(self.user.get("visitor") or self.user.get("claimed"))

    def child(self, **changes: Any) -> "Ctx":
        data = {**self.__dict__, **changes}
        return Ctx(**data)


Handler = Callable[..., Awaitable[Any]]


@dataclass
class Action:
    name: str
    description: str
    handler: Handler
    params: dict[str, Any] = field(default_factory=dict)
    required: list[str] = field(default_factory=list)
    admin_only: bool = False
    ai: bool = True  # exposée à Claude
    sensitive: bool = False  # refusée aux invités et aux personnes non identifiées

    def schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.params, "required": self.required}


class Module:
    def __init__(self, name: str, description: str, version: str = "1.0.0", builtin: bool = True) -> None:
        if not NAME_RE.match(name):
            raise ValueError(f"Nom de module invalide : {name}")
        self.name = name
        self.description = description
        self.version = version
        self.builtin = builtin
        self.actions: dict[str, Action] = {}
        self.on_start: Callable[["App"], Awaitable[None]] | None = None

    def action(
        self,
        name: str,
        description: str,
        params: dict[str, Any] | None = None,
        required: list[str] | None = None,
        admin_only: bool = False,
        ai: bool = True,
        sensitive: bool = False,
    ) -> Callable[[Handler], Handler]:
        def decorator(fn: Handler) -> Handler:
            self.actions[name] = Action(
                name=name,
                description=description,
                handler=fn,
                params=params or {},
                required=required or [],
                admin_only=admin_only,
                ai=ai,
                sensitive=sensitive,
            )
            return fn

        return decorator

    def startup(self, fn: Callable[["App"], Awaitable[None]]) -> Callable[["App"], Awaitable[None]]:
        self.on_start = fn
        return fn

    def info(self, enabled: bool) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "builtin": self.builtin,
            "enabled": enabled,
            "actions": [
                {
                    "name": a.name,
                    "full_name": f"{self.name}.{a.name}",
                    "description": a.description,
                    "params": a.params,
                    "required": a.required,
                    "admin_only": a.admin_only,
                    "sensitive": a.sensitive,
                }
                for a in self.actions.values()
            ],
        }


class ActionError(Exception):
    pass


class ModuleRegistry:
    def __init__(self, app: "App") -> None:
        self.app = app
        self.modules: dict[str, Module] = {}

    # ------------------------------------------------------------- loading
    def load(self) -> None:
        from . import builtin

        for info in pkgutil.iter_modules(builtin.__path__):
            mod = importlib.import_module(f"{builtin.__name__}.{info.name}")
            module = getattr(mod, "module", None)
            if isinstance(module, Module):
                self.modules[module.name] = module
        self.load_custom()
        log.info("Modules chargés : %s", ", ".join(sorted(self.modules)))

    def load_custom(self) -> None:
        from .custom import load_custom_modules

        for name in [n for n, m in self.modules.items() if not m.builtin]:
            del self.modules[name]
        for module in load_custom_modules(self.app):
            if module.name in self.modules:
                log.warning("Module personnalisé %s ignoré : nom déjà utilisé", module.name)
                continue
            self.modules[module.name] = module

    async def start(self) -> None:
        for module in self.modules.values():
            if module.on_start:
                try:
                    await module.on_start(self.app)
                except Exception:
                    log.exception("Démarrage du module %s impossible", module.name)

    # -------------------------------------------------------------- state
    def enabled(self, name: str) -> bool:
        row = self.app.db.one("SELECT enabled FROM module_state WHERE name = ?", (name,))
        return True if row is None else bool(row["enabled"])

    def set_enabled(self, name: str, enabled: bool) -> None:
        self.app.db.execute(
            "INSERT INTO module_state (name, enabled) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET enabled = excluded.enabled",
            (name, int(enabled)),
        )

    def list(self) -> list[dict[str, Any]]:
        return [m.info(self.enabled(m.name)) for m in sorted(self.modules.values(), key=lambda m: m.name)]

    # ---------------------------------------------------------- AI tools
    def tools_for(self, ctx: Ctx) -> list[dict[str, Any]]:
        tools = []
        for module in self.modules.values():
            if not self.enabled(module.name):
                continue
            for action in module.actions.values():
                if not action.ai or (action.admin_only and not ctx.is_admin):
                    continue
                if action.sensitive and ctx.restricted:
                    continue
                tools.append(
                    {
                        "name": f"{module.name}__{action.name}",
                        "description": f"[{module.name}] {action.description}",
                        "input_schema": action.schema(),
                    }
                )
        return tools

    def find(self, full_name: str) -> tuple[Module, Action]:
        name = full_name.replace("__", ".")
        if "." not in name:
            raise ActionError(f"Action inconnue : {full_name}")
        module_name, action_name = name.split(".", 1)
        module = self.modules.get(module_name)
        if not module or action_name not in module.actions:
            raise ActionError(f"Action inconnue : {full_name}")
        if not self.enabled(module_name):
            raise ActionError(f"Le module {module_name} est désactivé")
        return module, module.actions[action_name]

    async def call(self, full_name: str, args: dict[str, Any] | None, ctx: Ctx) -> Any:
        module, action = self.find(full_name)
        args = dict(args or {})
        if action.admin_only and not ctx.is_admin:
            raise ActionError("Action réservée à l'hôte de la maison")
        if action.sensitive and ctx.restricted:
            raise ActionError("Action réservée aux habitants identifiés")
        missing = [p for p in action.required if p not in args or args[p] in (None, "")]
        if missing:
            raise ActionError(f"Paramètres manquants pour {full_name} : {', '.join(missing)}")
        # On ne passe que les paramètres connus (Claude peut en inventer).
        sig = inspect.signature(action.handler)
        accepts_kwargs = any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
        if not accepts_kwargs:
            args = {k: v for k, v in args.items() if k in sig.parameters}
        log.info("action %s.%s %s", module.name, action.name, _short(args))
        result = await action.handler(ctx, **args)
        await self.app.events.emit(
            "action.executed",
            {"action": f"{module.name}.{action.name}", "user": ctx.user_id, "source": ctx.source},
        )
        return result

    async def call_tool(self, tool_name: str, args: dict[str, Any], ctx: Ctx) -> tuple[Any, bool]:
        """Appel depuis Claude. Retourne (résultat, est_une_erreur)."""
        try:
            return await self.call(tool_name, args, ctx), False
        except ActionError as exc:
            return {"error": str(exc)}, True
        except Exception as exc:  # une action ne doit jamais faire planter la conversation
            log.exception("Erreur dans l'action %s", tool_name)
            return {"error": f"{type(exc).__name__}: {exc}"}, True


def _short(value: Any, limit: int = 200) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "…"
