"""Exécute une action d'un module personnalisé dans un processus isolé.

Lancé par custom.py : python -I custom_runner.py <dossier_module> <action>
Communication en JSON, une ligne par message, via stdin/stdout.
Ce fichier n'importe rien de Nelly volontairement.
"""
import asyncio
import importlib.util
import inspect
import json
import sys
import traceback


class NellyBridge:
    """Objet `nelly` passé aux fonctions du module."""

    def __init__(self, context):
        self.context = context
        self._next_id = 0

    def call(self, action, **args):
        """Appelle une action Nelly autorisée, ex: nelly.call('talk.speak', text='Bonjour')."""
        self._next_id += 1
        _send({"type": "call", "id": self._next_id, "action": action, "args": args})
        line = sys.stdin.readline()
        if not line:
            raise RuntimeError("Nelly ne répond plus")
        reply = json.loads(line)
        if reply.get("error"):
            raise RuntimeError(reply["error"])
        return reply.get("value")

    def log(self, message):
        _send({"type": "log", "message": str(message)})


def _send(msg):
    sys.stdout.write(json.dumps(msg, default=str) + "\n")
    sys.stdout.flush()


def main():
    folder, action = sys.argv[1], sys.argv[2]
    first = json.loads(sys.stdin.readline() or "{}")
    try:
        spec = importlib.util.spec_from_file_location("nelly_custom_module", f"{folder}/module.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, action, None)
        if fn is None:
            raise RuntimeError(f"La fonction {action} n'existe pas dans module.py")
        nelly = NellyBridge(first.get("context", {}))
        args = first.get("args", {})
        params = inspect.signature(fn).parameters
        if "nelly" in params:
            args = {"nelly": nelly, **args}
        result = fn(**args)
        if inspect.isawaitable(result):
            result = asyncio.run(_await(result))
        _send({"type": "result", "value": result})
    except Exception as exc:
        _send({"type": "error", "message": f"{exc}\n{traceback.format_exc(limit=3)}"})


async def _await(coro):
    return await coro


if __name__ == "__main__":
    main()
