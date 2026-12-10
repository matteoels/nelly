"""Faire parler le cerveau de Nelly à une IA « compatible OpenAI » (Gemini, Groq, OpenRouter, Ollama…).

Le cerveau est écrit pour l'API Messages d'Anthropic. Ce client imite juste ce qu'il utilise
(`client.messages.create(...)`, `client.models.list(...)`) et traduit dans les deux sens :

- messages Claude (blocs text / image / tool_use / tool_result) → chat/completions OpenAI ;
- réponse OpenAI (content + tool_calls) → blocs Claude (text / tool_use) et stop_reason.

Gemini accepte un sous-ensemble de JSON Schema : on simplifie les schémas des outils et on transforme
les objets « libres » (sans propriétés) en texte JSON, qu'on redécode avant d'appeler le module.
"""
from __future__ import annotations

import copy
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger("nelly.brain.compat")

# Fournisseurs connus : adresse, modèle conseillé, remarque (affichés dans le panneau).
PRESETS: dict[str, dict[str, str]] = {
    "gemini": {
        "name": "Google Gemini (gratuit)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-3.8-flash",
        "key_url": "https://aistudio.google.com/apikey",
    },
    "groq": {
        "name": "Groq (gratuit, très rapide)",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "key_url": "https://console.groq.com/keys",
    },
    "openrouter": {
        "name": "OpenRouter (modèles gratuits)",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openrouter/free",
        "key_url": "https://openrouter.ai/settings/keys",
    },
    "ollama": {
        "name": "Ollama (sur ton PC)",
        "base_url": "http://host.docker.internal:11434/v1",
        "model": "qwen3:8b",
        "key_url": "",
    },
}

GEMINI_SCHEMA_KEYS = {"type", "description", "properties", "required", "items", "enum", "format", "nullable"}


class CompatError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# ------------------------------------------------------- réponses « façon Claude »
@dataclass
class TextBlock:
    text: str
    type: str = "text"

    def model_dump(self, exclude_none: bool = True) -> dict[str, Any]:
        return {"type": "text", "text": self.text}


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict[str, Any]
    extra: dict[str, Any] = field(default_factory=dict)  # ex : signature de pensée de Gemini 3
    type: str = "tool_use"

    def model_dump(self, exclude_none: bool = True) -> dict[str, Any]:
        data = {"type": "tool_use", "id": self.id, "name": self.name, "input": self.input}
        if self.extra:
            data["_extra"] = self.extra
        return data


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Message:
    content: list[Any]
    stop_reason: str
    model: str = ""
    usage: Usage = field(default_factory=Usage)


@dataclass
class ModelInfo:
    id: str
    display_name: str


@dataclass
class ModelPage:
    data: list[ModelInfo]


# ------------------------------------------------------------- schémas d'outils
def _is_free_form(schema: dict[str, Any]) -> bool:
    t = schema.get("type")
    if t == "object" and not schema.get("properties"):
        return True
    if t == "array":
        items = schema.get("items")
        return not isinstance(items, dict) or _is_free_form(items) or (items.get("type") == "object" and _has_free_form(items))
    return False


def _has_free_form(schema: dict[str, Any]) -> bool:
    if _is_free_form(schema):
        return True
    return any(isinstance(v, dict) and _has_free_form(v) for v in (schema.get("properties") or {}).values())


def sanitize_schema(schema: dict[str, Any], strict: bool, path: tuple[str, ...] = ()) -> tuple[dict[str, Any] | None, list[tuple[str, ...]]]:
    """Retourne (schéma simplifié ou None si aucun paramètre, chemins des champs passés en texte JSON)."""
    json_paths: list[tuple[str, ...]] = []
    if not strict:
        out = copy.deepcopy(schema)
        out.pop("$schema", None)
        return out, json_paths

    def clean(s: dict[str, Any], p: tuple[str, ...]) -> dict[str, Any]:
        t = s.get("type")
        if isinstance(t, list):  # ["string", "null"] → "string"
            t = next((x for x in t if x != "null"), "string")
        if p and _is_free_form({**s, "type": t}):
            json_paths.append(p)
            desc = (s.get("description") or "").strip()
            hint = "liste" if t == "array" else "objet"
            return {"type": "string", "description": f"{desc} (Format : {hint} JSON écrit comme du texte.)".strip()}
        out: dict[str, Any] = {k: v for k, v in s.items() if k in GEMINI_SCHEMA_KEYS}
        out["type"] = t or "string"
        if "enum" in out:
            out["enum"] = [str(e) for e in out["enum"]]
        if out["type"] == "object":
            props = {k: clean(v, p + (k,)) for k, v in (s.get("properties") or {}).items() if isinstance(v, dict)}
            out["properties"] = props
            out["required"] = [r for r in s.get("required", []) if r in props]
            if not out["required"]:
                out.pop("required")
        if out["type"] == "array" and isinstance(s.get("items"), dict):
            out["items"] = clean(s["items"], p + ("*",))
        return out

    out = clean(schema, path)
    if out.get("type") == "object" and not out.get("properties"):
        return None, json_paths
    return out, json_paths


def decode_json_fields(args: dict[str, Any], paths: list[tuple[str, ...]]) -> dict[str, Any]:
    """Redécode les champs envoyés en texte JSON (voir sanitize_schema)."""
    for p in paths:
        if "*" in p:
            continue
        node = args
        for key in p[:-1]:
            node = node.get(key) if isinstance(node, dict) else None
            if node is None:
                break
        if not isinstance(node, dict):
            continue
        value = node.get(p[-1])
        if isinstance(value, str) and value.strip()[:1] in "{[":
            try:
                node[p[-1]] = json.loads(value)
            except json.JSONDecodeError:
                pass
    return args


# --------------------------------------------------------------- conversion
def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", ""))
    return "\n".join(p for p in parts if p)


def _image_part(block: dict[str, Any]) -> dict[str, Any] | None:
    src = block.get("source") or {}
    if src.get("type") == "base64" and src.get("data"):
        return {"type": "image_url", "image_url": {"url": f"data:{src.get('media_type', 'image/jpeg')};base64,{src['data']}"}}
    if src.get("type") == "url" and src.get("url"):
        return {"type": "image_url", "image_url": {"url": src["url"]}}
    return None


def to_openai_messages(system: Any, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    sys_text = system if isinstance(system, str) else _text_of(system)
    if sys_text:
        out.append({"role": "system", "content": sys_text})
    for msg in messages:
        role, content = msg["role"], msg["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            text = _text_of(content)
            calls = []
            for b in content:
                if b.get("type") == "tool_use":
                    call = {
                        "id": b["id"],
                        "type": "function",
                        "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)},
                    }
                    call.update(b.get("_extra") or {})
                    calls.append(call)
            item: dict[str, Any] = {"role": "assistant"}
            if text:
                item["content"] = text
            if calls:
                item["tool_calls"] = calls
            if "content" not in item and not calls:
                item["content"] = ""
            out.append(item)
            continue
        # Message « user » : résultats d'outils (→ messages role=tool) puis texte et images.
        images: list[dict[str, Any]] = []
        parts: list[dict[str, Any]] = []
        for b in content:
            kind = b.get("type")
            if kind == "tool_result":
                inner = b.get("content")
                text = _text_of(inner) if not isinstance(inner, str) else inner
                if isinstance(inner, list):
                    images += [p for p in (_image_part(x) for x in inner if x.get("type") == "image") if p]
                if b.get("is_error"):
                    text = "ERREUR : " + (text or "")
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": text or "ok"})
            elif kind == "text":
                parts.append({"type": "text", "text": b.get("text", "")})
            elif kind == "image":
                part = _image_part(b)
                if part:
                    parts.append(part)
        if images:
            parts = [{"type": "text", "text": "Image(s) renvoyée(s) par l'outil :"}, *images, *parts]
        if parts:
            if all(p["type"] == "text" for p in parts):
                out.append({"role": "user", "content": "\n".join(p["text"] for p in parts)})
            else:
                out.append({"role": "user", "content": parts})
    return out


def to_openai_tools(tools: list[dict[str, Any]], strict: bool) -> tuple[list[dict[str, Any]], dict[str, list[tuple[str, ...]]]]:
    out, json_fields = [], {}
    for t in tools or []:
        if "input_schema" not in t:  # outils « serveur » de Claude (recherche web…) : pas ici
            continue
        params, paths = sanitize_schema(t["input_schema"], strict)
        fn: dict[str, Any] = {"name": t["name"], "description": (t.get("description") or "")[:1000]}
        if params is not None:
            fn["parameters"] = params
        elif not strict:
            fn["parameters"] = {"type": "object", "properties": {}}
        out.append({"type": "function", "function": fn})
        if paths:
            json_fields[t["name"]] = paths
    return out, json_fields


def from_openai_response(data: dict[str, Any], json_fields: dict[str, list[tuple[str, ...]]]) -> Message:
    choices = data.get("choices") or []
    if not choices:
        err = data.get("error") or {}
        raise CompatError(502, err.get("message") or "Réponse vide de l'IA")
    choice = choices[0]
    msg = choice.get("message") or {}
    blocks: list[Any] = []
    content = msg.get("content")
    if isinstance(content, list):  # certains fournisseurs renvoient des morceaux
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    if content and content.strip():
        blocks.append(TextBlock(content.strip()))
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except (json.JSONDecodeError, TypeError, ValueError):
            args = {}
        if not isinstance(args, dict):
            args = {}
        name = fn.get("name") or ""
        args = decode_json_fields(args, json_fields.get(name, []))
        extra = {k: v for k, v in call.items() if k not in {"id", "type", "function", "index"}}
        blocks.append(ToolUseBlock(id=call.get("id") or f"call_{uuid.uuid4().hex[:10]}", name=name, input=args, extra=extra))
    finish = choice.get("finish_reason")
    if any(isinstance(b, ToolUseBlock) for b in blocks):
        stop = "tool_use"
    elif finish == "length":
        stop = "max_tokens"
    else:
        stop = "end_turn"
    usage = data.get("usage") or {}
    return Message(
        content=blocks,
        stop_reason=stop,
        model=data.get("model", ""),
        usage=Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)),
    )


# ------------------------------------------------------------------- client
class _Messages:
    def __init__(self, client: "OpenAICompatClient") -> None:
        self.client = client

    async def create(self, *, model: str, max_tokens: int, system: Any = None, messages: list[dict[str, Any]],
                     tools: list[dict[str, Any]] | None = None, **_: Any) -> Message:
        strict = self.client.is_gemini
        oa_tools, json_fields = to_openai_tools(tools or [], strict)
        body: dict[str, Any] = {
            "model": model,
            "messages": to_openai_messages(system, messages),
            # Les modèles « qui réfléchissent » comptent leur réflexion dans cette limite.
            "max_tokens": max(int(max_tokens), 8192),
        }
        if oa_tools:
            body["tools"] = oa_tools
        data = await self.client.post("chat/completions", body)
        return from_openai_response(data, json_fields)


class _Models:
    def __init__(self, client: "OpenAICompatClient") -> None:
        self.client = client

    async def list(self, limit: int = 100) -> ModelPage:
        data = await self.client.get("models")
        items = data.get("data") or data.get("models") or []
        models = []
        for m in items:
            mid = str(m.get("id") or m.get("name") or "")
            if mid.startswith("models/"):
                mid = mid[len("models/"):]
            if mid:
                models.append(ModelInfo(mid, m.get("display_name") or m.get("name") or mid))
        return ModelPage(models[:limit])


class OpenAICompatClient:
    def __init__(self, base_url: str, api_key: str = "", timeout: float = 90) -> None:
        self.base_url = (base_url or "").strip().rstrip("/") + "/"
        self.api_key = (api_key or "").strip()
        self.timeout = timeout
        self.messages = _Messages(self)
        self.models = _Models(self)

    @property
    def is_gemini(self) -> bool:
        return "generativelanguage.googleapis.com" in self.base_url

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "X-Title": "Nelly"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self.base_url + path
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as http:
                for attempt in range(2):
                    r = await http.request(method, url, headers=self._headers(), json=body)
                    if r.status_code in (500, 502, 503) and attempt == 0:
                        continue
                    break
        except httpx.HTTPError as exc:
            raise CompatError(0, f"connexion impossible ({exc.__class__.__name__})")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if isinstance(data, list):  # Gemini renvoie parfois l'erreur dans une liste
            data = data[0] if data and isinstance(data[0], dict) else {}
        if r.status_code >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            message = (err.get("message") if isinstance(err, dict) else err) or r.text[:300]
            raise CompatError(r.status_code, str(message)[:300])
        return data

    async def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", path, body)

    async def get(self, path: str) -> dict[str, Any]:
        return await self._request("GET", path)
