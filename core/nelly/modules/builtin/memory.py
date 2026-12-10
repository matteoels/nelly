"""Mémoire à long terme : ce que Nelly doit retenir sur la maison ou sur une personne."""
import time

from ..registry import ActionError, Ctx, Module

module = Module("memory", "Retenir et oublier des informations durables (préférences, habitudes, infos sur la maison)")


def _scope(ctx: Ctx, about: str) -> str:
    about = (about or "me").strip().lower()
    if about in {"home", "maison", "la maison"}:
        return "home"
    if about in {"me", "moi", ""}:
        if not ctx.user or ctx.user.get("id") == "guest":
            return "home"
        return ctx.user["id"]
    user = ctx.app.users.find(about)
    if not user:
        raise ActionError(f"Je ne connais pas {about}")
    return user["id"]


@module.action(
    "remember",
    "Retenir une information durable. Ex : 'Matteo est végétarien', 'le code du portail est dans le tiroir'.",
    params={
        "text": {"type": "string", "description": "L'information, en une phrase"},
        "about": {"type": "string", "description": "'me' (la personne qui parle, défaut), 'home' (toute la maison) ou un prénom"},
    },
    required=["text"],
)
async def remember(ctx: Ctx, text: str, about: str = "me"):
    scope = _scope(ctx, about)
    ctx.app.db.insert("memories", {"scope": scope, "text": text.strip(), "created_by": ctx.user_id, "created_at": time.time()})
    return {"remembered": text, "scope": scope}


@module.action(
    "forget",
    "Oublier une information retenue (recherche par mots-clés).",
    params={"query": {"type": "string"}, "about": {"type": "string"}},
    required=["query"],
    sensitive=True,
)
async def forget(ctx: Ctx, query: str, about: str = "me"):
    scope = _scope(ctx, about)
    rows = ctx.app.db.query("SELECT id, text FROM memories WHERE scope = ?", (scope,))
    matches = [r for r in rows if query.lower() in r["text"].lower()]
    if not matches:
        raise ActionError("Je n'ai rien retenu qui corresponde")
    for r in matches:
        ctx.app.db.execute("DELETE FROM memories WHERE id = ?", (r["id"],))
    return {"forgotten": [r["text"] for r in matches]}


@module.action("list", "Lister ce que Nelly a retenu.", params={"about": {"type": "string"}})
async def list_memories(ctx: Ctx, about: str = "me"):
    scope = _scope(ctx, about)
    return [r["text"] for r in ctx.app.db.query("SELECT text FROM memories WHERE scope = ? ORDER BY id", (scope,))]
