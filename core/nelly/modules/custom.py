"""Modules personnalisés : créés par Nelly (après ton accord) ou écrits à la main.

Structure d'un module dans /data/modules/<nom>/ :

    module.json   description, actions, permissions
    module.py     une fonction Python par action

Chaque appel s'exécute dans un processus Python séparé, avec un délai maximum.
Le module ne peut appeler que les actions Nelly listées dans `permissions`.
Attention : ce n'est pas un bac à sable complet (le code peut lire des fichiers
ou accéder au réseau). C'est pour ça qu'un module proposé par Nelly doit
toujours être relu et approuvé par l'hôte.
"""
from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .registry import Action, ActionError, Ctx, Module, NAME_RE

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.modules.custom")

RUNNER = Path(__file__).with_name("custom_runner.py")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
DEFAULT_TIMEOUT = 30
MAX_TIMEOUT = 120


def validate_manifest(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    name = manifest.get("name", "")
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append("name : lettres minuscules, chiffres et _ uniquement (2 à 31 caractères)")
    if not manifest.get("description"):
        errors.append("description manquante")
    actions = manifest.get("actions")
    if not isinstance(actions, list) or not actions:
        errors.append("actions : au moins une action est nécessaire")
        actions = []
    for a in actions:
        if not isinstance(a, dict) or not ACTION_RE.match(str(a.get("name", ""))):
            errors.append(f"action invalide : {a!r}")
            continue
        if not a.get("description"):
            errors.append(f"action {a['name']} : description manquante")
        if "params" in a and not isinstance(a["params"], dict):
            errors.append(f"action {a['name']} : params doit être un objet (schéma JSON)")
    perms = manifest.get("permissions", [])
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        errors.append("permissions doit être une liste de noms d'actions (ex: talk.speak)")
    return errors


def load_custom_modules(app: "App") -> list[Module]:
    root = app.config.path("modules")
    modules: list[Module] = []
    for folder in sorted(root.iterdir()):
        manifest_file = folder / "module.json"
        if not folder.is_dir() or not manifest_file.exists() or not (folder / "module.py").exists():
            continue
        try:
            manifest = json.loads(manifest_file.read_text())
            errors = validate_manifest(manifest)
            if errors:
                raise ValueError("; ".join(errors))
            modules.append(_build_module(app, folder, manifest))
        except Exception as exc:
            log.error("Module personnalisé %s ignoré : %s", folder.name, exc)
    return modules


def _build_module(app: "App", folder: Path, manifest: dict[str, Any]) -> Module:
    module = Module(manifest["name"], manifest["description"], str(manifest.get("version", "1.0.0")), builtin=False)
    for spec in manifest["actions"]:
        module.actions[spec["name"]] = Action(
            name=spec["name"],
            description=spec["description"],
            handler=_make_handler(app, folder, manifest, spec["name"]),
            params=spec.get("params", {}),
            required=spec.get("required", []),
            admin_only=bool(spec.get("admin_only", False)),
        )
    return module


def _make_handler(app: "App", folder: Path, manifest: dict[str, Any], action: str):
    async def handler(ctx: Ctx, **args: Any) -> Any:
        return await run_custom_action(app, folder, manifest, action, args, ctx)

    return handler


def _allowed(permissions: list[str], action: str) -> bool:
    return any(fnmatch.fnmatch(action, p) for p in permissions)


async def run_custom_action(
    app: "App", folder: Path, manifest: dict[str, Any], action: str, args: dict[str, Any], ctx: Ctx
) -> Any:
    timeout = min(int(manifest.get("timeout", DEFAULT_TIMEOUT)), MAX_TIMEOUT)
    permissions = manifest.get("permissions", [])
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(folder), "LANG": "C.UTF-8"}
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        str(RUNNER),
        str(folder),
        action,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(folder),
        env=env,
        limit=4 * 1024 * 1024,
    )
    assert proc.stdin and proc.stdout
    context = {
        "user": ctx.user["name"] if ctx.user else None,
        "user_id": ctx.user_id,
        "room": ctx.room,
        "hub": ctx.hub_id,
        "source": ctx.source,
    }
    proc.stdin.write((json.dumps({"args": args, "context": context}, default=str) + "\n").encode())
    await proc.stdin.drain()

    async def converse() -> Any:
        assert proc.stdin and proc.stdout
        while True:
            line = await proc.stdout.readline()
            if not line:
                err = (await proc.stderr.read()).decode(errors="replace")[-1500:] if proc.stderr else ""
                raise ActionError(f"Le module s'est arrêté sans réponse. {err}")
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                log.info("[%s] %s", manifest["name"], line.decode(errors="replace").rstrip())
                continue
            kind = msg.get("type")
            if kind == "result":
                return msg.get("value")
            if kind == "error":
                raise ActionError(f"Erreur dans le module {manifest['name']} : {msg.get('message')}")
            if kind == "log":
                log.info("[%s] %s", manifest["name"], msg.get("message"))
                continue
            if kind == "call":
                target = str(msg.get("action", ""))
                if not _allowed(permissions, target):
                    reply = {"id": msg.get("id"), "error": f"Permission refusée pour {target}"}
                else:
                    try:
                        value = await app.registry.call(target, msg.get("args") or {}, ctx.child(source="script"))
                        reply = {"id": msg.get("id"), "value": value}
                    except Exception as exc:
                        reply = {"id": msg.get("id"), "error": str(exc)}
                proc.stdin.write((json.dumps(reply, default=str) + "\n").encode())
                await proc.stdin.drain()

    try:
        return await asyncio.wait_for(converse(), timeout=timeout)
    except asyncio.TimeoutError:
        raise ActionError(f"Le module {manifest['name']} a dépassé le délai de {timeout} s")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


# ------------------------------------------------------------- proposals
def create_proposal(app: "App", manifest: dict[str, Any], code: str, proposed_by: str | None) -> dict[str, Any]:
    errors = validate_manifest(manifest)
    if errors:
        raise ActionError("Module invalide : " + "; ".join(errors))
    if manifest["name"] in app.registry.modules:
        existing = app.registry.modules[manifest["name"]]
        if existing.builtin:
            raise ActionError("Ce nom est déjà utilisé par un module intégré")
    try:
        compile(code, "module.py", "exec")
    except SyntaxError as exc:
        raise ActionError(f"Le code contient une erreur de syntaxe : {exc}")
    pid = uuid.uuid4().hex[:10]
    app.db.insert(
        "module_proposals",
        {
            "id": pid,
            "name": manifest["name"],
            "description": manifest.get("description", ""),
            "manifest": json.dumps(manifest, ensure_ascii=False),
            "code": code,
            "status": "pending",
            "proposed_by": proposed_by,
            "created_at": time.time(),
        },
    )
    return {"id": pid, "name": manifest["name"], "status": "pending"}


def install_proposal(app: "App", proposal_id: str) -> dict[str, Any]:
    row = app.db.one("SELECT * FROM module_proposals WHERE id = ?", (proposal_id,))
    if not row:
        raise ActionError("Proposition introuvable")
    manifest = json.loads(row["manifest"])
    folder = app.config.path("modules") / manifest["name"]
    if folder.exists():
        backup = app.config.path("modules_backup") / f"{manifest['name']}-{int(time.time())}"
        shutil.move(str(folder), str(backup))
    folder.mkdir(parents=True)
    (folder / "module.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    (folder / "module.py").write_text(row["code"])
    app.db.update("module_proposals", "id", proposal_id, {"status": "approved", "decided_at": time.time()})
    app.registry.load_custom()
    return {"installed": manifest["name"]}


def delete_custom_module(app: "App", name: str) -> None:
    module = app.registry.modules.get(name)
    if not module or module.builtin:
        raise ActionError("Seuls les modules personnalisés peuvent être supprimés")
    folder = app.config.path("modules") / name
    if folder.exists():
        backup = app.config.path("modules_backup") / f"{name}-{int(time.time())}"
        shutil.move(str(folder), str(backup))
    app.registry.load_custom()
