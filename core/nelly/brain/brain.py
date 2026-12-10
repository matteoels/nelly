"""Le cerveau de Nelly : Claude + les modules comme outils.

Chaque utilisateur a sa propre conversation (comme un chat séparé sur Claude).
Après `conversation_timeout_minutes` sans échange, une nouvelle conversation
commence ; les souvenirs (module memory) restent.
"""
from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from ..modules import Ctx
from .openai_compat import PRESETS, CompatError, OpenAICompatClient
from .prompts import build_system

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.brain")

MAX_TOOL_ROUNDS = 10


class BrainError(Exception):
    """Erreur à dire à voix haute à l'utilisateur."""


@dataclass
class Request:
    text: str
    user: dict[str, Any]
    hub_id: str | None = None
    room: str | None = None
    env: dict[str, Any] = field(default_factory=dict)
    source: str = "voice"


@dataclass
class Reply:
    text: str
    conversation_id: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class Brain:
    def __init__(self, app: "App") -> None:
        self.app = app
        self._client = None
        self._client_key: tuple | None = None

    # ---------------------------------------------------------------- client
    @property
    def provider(self) -> str:
        """« anthropic » (Claude) ou « openai » (toute API compatible OpenAI : Gemini, Groq, Ollama…)."""
        return "openai" if self.app.settings.get("llm_provider") == "openai" else "anthropic"

    @property
    def ai_name(self) -> str:
        return "Claude" if self.provider == "anthropic" else "l'IA"

    def ready(self) -> bool:
        s = self.app.settings
        if self.provider == "anthropic":
            return bool(s.get("anthropic_api_key"))
        base = str(s.get("llm_base_url") or "")
        return bool(base and (s.get("llm_api_key") or "localhost" in base or "host.docker.internal" in base or "11434" in base))

    def client(self):
        s = self.app.settings
        if self.provider == "openai":
            base, key = str(s.get("llm_base_url") or ""), str(s.get("llm_api_key") or "")
            if not self.ready():
                raise BrainError(
                    "Il me manque l'adresse ou la clé de l'IA. Ajoute-les dans le panneau d'administration, rubrique Réglages."
                )
            ident = ("openai", base, key)
            if self._client is None or ident != self._client_key:
                self._client = OpenAICompatClient(base, key)
                self._client_key = ident
            return self._client
        key = s.get("anthropic_api_key")
        if not key:
            raise BrainError(
                "Je n'ai pas encore de clé API Claude. Ajoute-la dans le panneau d'administration, rubrique Réglages."
            )
        if self._client is None or ("anthropic", key) != self._client_key:
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(api_key=key, max_retries=2, timeout=60)
            self._client_key = ("anthropic", key)
        return self._client

    def model(self, fast: bool = False) -> str:
        s = self.app.settings
        if self.provider == "openai":
            main = s.get("llm_model_main") or PRESETS["gemini"]["model"]
            return (s.get("llm_model_fast") or main) if fast else main
        return s.get("model_fast" if fast else "model_main")

    async def list_models(self) -> list[dict[str, Any]]:
        client = self.client()
        page = await client.models.list(limit=100)
        return [{"id": m.id, "name": getattr(m, "display_name", m.id)} for m in page.data]

    # ---------------------------------------------------------- conversations
    def conversation_for(self, user_id: str) -> str:
        timeout = float(self.app.settings.get("conversation_timeout_minutes")) * 60
        row = self.app.db.one(
            "SELECT id, last_at FROM conversations WHERE user_id = ? ORDER BY last_at DESC LIMIT 1", (user_id,)
        )
        now = time.time()
        if row and now - (row["last_at"] or 0) < timeout:
            return row["id"]
        conv_id = uuid.uuid4().hex[:12]
        self.app.db.insert("conversations", {"id": conv_id, "user_id": user_id, "started_at": now, "last_at": now})
        return conv_id

    def reset_conversation(self, user_id: str) -> None:
        self.app.db.execute("UPDATE conversations SET last_at = 0 WHERE user_id = ?", (user_id,))

    def history(self, conv_id: str) -> list[dict[str, Any]]:
        limit = int(self.app.settings.get("history_messages"))
        rows = self.app.db.query(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?", (conv_id, limit)
        )
        rows.reverse()
        while rows and rows[0]["role"] != "user":
            rows.pop(0)
        # Les messages doivent alterner user / assistant.
        messages: list[dict[str, Any]] = []
        for row in rows:
            if messages and messages[-1]["role"] == row["role"]:
                messages[-1]["content"] += "\n" + row["content"]
            else:
                messages.append({"role": row["role"], "content": row["content"]})
        if messages and messages[-1]["role"] == "user":
            messages.pop()
        return messages

    def _save(self, conv_id: str, role: str, content: str, meta: dict[str, Any] | None = None) -> None:
        now = time.time()
        self.app.db.insert(
            "messages",
            {
                "conversation_id": conv_id,
                "role": role,
                "content": content,
                "meta": json.dumps(meta or {}, ensure_ascii=False, default=str),
                "created_at": now,
            },
        )
        self.app.db.update("conversations", "id", conv_id, {"last_at": now})

    # ------------------------------------------------------------------ tools
    def _tools(self, ctx: Ctx) -> list[dict[str, Any]]:
        tools = self.app.registry.tools_for(ctx)
        if self.provider == "openai":
            return tools  # pas de recherche web « serveur » ni de cache de prompt hors Claude
        if self.app.settings.get("web_search"):
            tools.append(
                {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": 3,
                    "user_location": {"type": "approximate", "country": "BE", "timezone": "Europe/Brussels"},
                }
            )
        if tools:
            tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
        return tools

    @staticmethod
    def _tool_result_content(result: Any) -> Any:
        """Un module peut renvoyer une image (clé _image en base64 JPEG) pour que Claude la voie."""
        if isinstance(result, dict) and (result.get("_image") or result.get("_images")):
            images = ([result["_image"]] if result.get("_image") else []) + list(result.get("_images") or [])
            text = {k: v for k, v in result.items() if k not in {"_image", "_images"}}
            return [
                *({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img}} for img in images[:5]),
                {"type": "text", "text": json.dumps(text, ensure_ascii=False, default=str)},
            ]
        if isinstance(result, str):
            return result or "ok"
        return json.dumps(result if result is not None else {"ok": True}, ensure_ascii=False, default=str)

    # ------------------------------------------------------------------- main
    async def handle(self, req: Request, on_interim: Callable[[str], Awaitable[None]] | None = None) -> Reply:
        """`on_interim` reçoit le texte que Claude écrit AVANT d'utiliser un outil
        (ex : « Bien sûr, tu peux coller le lien sur l'écran ») pour le dire tout de suite."""
        client = self.client()
        user_id = req.user.get("id", "guest")
        conv_id = self.conversation_for(user_id)
        messages: list[dict[str, Any]] = self.history(conv_id)
        messages.append({"role": "user", "content": req.text})
        ctx = Ctx(app=self.app, user=req.user, hub_id=req.hub_id, room=req.room, env=req.env, source=req.source)
        system = build_system(self.app, req)
        tools = self._tools(ctx)
        model = self.model()
        max_tokens = int(self.app.settings.get("max_tokens"))
        calls: list[dict[str, Any]] = []
        self._save(conv_id, "user", req.text, {"hub": req.hub_id, "room": req.room, "source": req.source})

        response = None
        for _ in range(MAX_TOOL_ROUNDS):
            response = await self._create(client, model, max_tokens, system, tools, messages)
            messages.append({"role": "assistant", "content": [_block_param(b) for b in response.content]})
            if response.stop_reason == "pause_turn":
                continue
            if response.stop_reason != "tool_use":
                break
            interim = " ".join(b.text.strip() for b in response.content if b.type == "text" and b.text.strip())
            if interim and on_interim:
                try:
                    await on_interim(interim)
                except Exception:
                    log.exception("Impossible de dire le texte intermédiaire")
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                result, is_error = await self.app.registry.call_tool(block.name, dict(block.input or {}), ctx)
                calls.append({"tool": block.name, "input": block.input, "error": is_error})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": self._tool_result_content(result),
                        "is_error": is_error,
                    }
                )
            messages.append({"role": "user", "content": results})
        else:
            log.warning("Nombre maximum d'appels d'outils atteint")

        text = ""
        if response is not None:
            text = " ".join(b.text.strip() for b in response.content if b.type == "text" and b.text.strip())
        if not text and calls:
            text = "C'est fait."
        self._save(conv_id, "assistant", text or "…", {"tools": calls, "model": model})
        return Reply(text=text, conversation_id=conv_id, tool_calls=calls)

    async def _create(self, client, model, max_tokens, system, tools, messages):
        kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
        if tools:
            kwargs["tools"] = tools
        if isinstance(client, OpenAICompatClient):
            return await self._create_compat(client, model, kwargs)
        import anthropic

        try:
            return await client.messages.create(**kwargs)
        except anthropic.AuthenticationError:
            raise BrainError("Ma clé API Claude est refusée. Vérifie-la dans le panneau d'administration.")
        except anthropic.NotFoundError:
            raise BrainError(f"Le modèle {model} n'existe pas. Choisis-en un autre dans les réglages.")
        except anthropic.BadRequestError as exc:
            # Si la recherche web n'est pas disponible pour ce compte/modèle, on réessaie sans.
            if any(t.get("name") == "web_search" for t in tools) and "web_search" in str(exc):
                log.warning("Recherche web indisponible, désactivée pour cette requête : %s", exc)
                kwargs["tools"] = [t for t in tools if t.get("name") != "web_search"]
                if kwargs["tools"]:
                    kwargs["tools"][-1] = {**kwargs["tools"][-1], "cache_control": {"type": "ephemeral"}}
                return await client.messages.create(**kwargs)
            raise BrainError("Claude a refusé la requête : " + str(exc)[:200])
        except anthropic.RateLimitError:
            raise BrainError("Je suis un peu débordée, réessaie dans quelques secondes.")
        except anthropic.APIConnectionError:
            raise BrainError("Je n'arrive pas à joindre Claude. La connexion Internet fonctionne ?")
        except anthropic.APIStatusError as exc:
            raise BrainError(f"Claude a renvoyé une erreur ({exc.status_code}). Réessaie dans un instant.")

    async def _create_compat(self, client: OpenAICompatClient, model: str, kwargs: dict[str, Any]):
        try:
            return await client.messages.create(**kwargs)
        except CompatError as exc:
            log.warning("IA compatible OpenAI : %s %s", exc.status, exc.message)
            if exc.status in (401, 403):
                raise BrainError("La clé de l'IA est refusée. Vérifie-la dans le panneau d'administration.")
            if exc.status == 404:
                raise BrainError(f"Le modèle {model} n'existe pas chez ce fournisseur. Choisis-en un autre dans les réglages.")
            if exc.status == 429:
                raise BrainError("J'ai atteint la limite gratuite de l'IA pour le moment. Réessaie un peu plus tard.")
            if exc.status == 0:
                raise BrainError("Je n'arrive pas à joindre l'IA. La connexion Internet fonctionne ?")
            if exc.status == 400:
                raise BrainError("L'IA a refusé la requête : " + exc.message[:160])
            raise BrainError(f"L'IA a renvoyé une erreur ({exc.status}). Réessaie dans un instant.")

    async def generate(self, prompt: str, user: dict[str, Any] | None = None, fast: bool = True) -> str:
        """Texte court généré sans outils (utilisé par les automatisations)."""
        client = self.client()
        model = self.model(fast)
        req = Request(text=prompt, user=user or {"id": "guest", "name": "Invité", "role": "guest"}, source="automation")
        response = await self._create(
            client,
            model,
            400,
            build_system(self.app, req),
            [],
            [{"role": "user", "content": prompt}],
        )
        return " ".join(b.text.strip() for b in response.content if b.type == "text").strip()


def _block_param(block: Any) -> dict[str, Any]:
    data = block.model_dump(exclude_none=True)
    if data.get("type") == "text":
        # Les citations de la recherche web ne sont pas utiles à renvoyer.
        data.pop("citations", None)
    return data


def image_b64(data: bytes) -> str:
    return base64.b64encode(data).decode()
