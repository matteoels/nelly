"""IA compatible OpenAI (Gemini, Groq, Ollama…) et voix ElevenLabs."""
import asyncio
import json

import numpy as np

from nelly.brain import Request
from nelly.brain import openai_compat as oc
from nelly.voice import engines
from nelly.voice.effects import Audio


# ------------------------------------------------------------ conversions
def test_messages_are_translated_to_openai_format():
    system = [{"type": "text", "text": "Tu es Nelly.", "cache_control": {"type": "ephemeral"}}]
    messages = [
        {"role": "user", "content": "Montre-moi l'entrée"},
        {"role": "assistant", "content": [
            {"type": "text", "text": "Je regarde…"},
            {"type": "tool_use", "id": "t1", "name": "cameras__look", "input": {"camera": "entree"},
             "_extra": {"extra_content": {"google": {"thought_signature": "sig"}}}},
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}},
                {"type": "text", "text": '{"camera": "entree"}'},
            ], "is_error": False},
        ]},
    ]
    out = oc.to_openai_messages(system, messages)
    assert out[0] == {"role": "system", "content": "Tu es Nelly."}
    assert out[1] == {"role": "user", "content": "Montre-moi l'entrée"}
    call = out[2]["tool_calls"][0]
    assert out[2]["content"] == "Je regarde…"
    assert call["function"] == {"name": "cameras__look", "arguments": '{"camera": "entree"}'}
    assert call["extra_content"]["google"]["thought_signature"] == "sig"  # renvoyée telle quelle
    assert out[3] == {"role": "tool", "tool_call_id": "t1", "content": '{"camera": "entree"}'}
    assert out[4]["role"] == "user"
    assert out[4]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"


def test_gemini_schemas_are_simplified_and_free_objects_become_json():
    schema = {
        "type": "object",
        "properties": {
            "domain": {"type": "string", "description": "light"},
            "data": {"type": "object", "description": "Paramètres"},
            "steps": {"type": "array", "items": {"type": "object"}},
            "level": {"type": "integer", "minimum": 0, "maximum": 100},
            "mode": {"type": ["string", "null"], "enum": ["a", "b"]},
        },
        "required": ["domain", "missing"],
    }
    out, paths = oc.sanitize_schema(schema, strict=True)
    assert out["properties"]["data"]["type"] == "string"
    assert out["properties"]["steps"]["type"] == "string"
    assert "minimum" not in out["properties"]["level"]
    assert out["properties"]["mode"]["type"] == "string"
    assert out["required"] == ["domain"]
    assert set(paths) == {("data",), ("steps",)}
    args = oc.decode_json_fields({"data": '{"brightness": 30}', "steps": "[{\"action\": \"x\"}]"}, paths)
    assert args == {"data": {"brightness": 30}, "steps": [{"action": "x"}]}
    assert oc.sanitize_schema({"type": "object", "properties": {}}, strict=True)[0] is None
    tools, fields = oc.to_openai_tools([
        {"name": "clock__now", "description": "Heure", "input_schema": {"type": "object", "properties": {}}},
        {"type": "web_search_20250305", "name": "web_search"},
    ], strict=True)
    assert tools == [{"type": "function", "function": {"name": "clock__now", "description": "Heure"}}]


def test_openai_response_becomes_claude_blocks():
    data = {"choices": [{"finish_reason": "stop", "message": {
        "content": "J'allume.",
        "tool_calls": [{"id": "c1", "type": "function", "extra_content": {"google": {"thought_signature": "s"}},
                        "function": {"name": "homeassistant__call_service", "arguments": '{"domain": "light", "data": "{\\"brightness\\": 30}"}'}}],
    }}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    msg = oc.from_openai_response(data, {"homeassistant__call_service": [("data",)]})
    assert msg.stop_reason == "tool_use"
    text, call = msg.content
    assert text.text == "J'allume."
    assert call.input == {"domain": "light", "data": {"brightness": 30}}
    assert call.model_dump()["_extra"] == {"extra_content": {"google": {"thought_signature": "s"}}}
    end = oc.from_openai_response({"choices": [{"finish_reason": "length", "message": {"content": "Coupé"}}]}, {})
    assert end.stop_reason == "max_tokens"


# ---------------------------------------------------- cerveau de bout en bout
def test_brain_runs_a_tool_loop_with_an_openai_compatible_ai(nelly, monkeypatch):
    nelly.settings.update({
        "llm_provider": "openai", "llm_api_key": "cle-gemini",
        "llm_base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "llm_model_main": "gemini-test",
    })
    bodies = []
    replies = [
        {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "clock__now", "arguments": "{}"}}]}}]},
        {"choices": [{"finish_reason": "stop", "message": {"content": "Il est l'heure du goûter."}}]},
    ]

    async def post(self, path, body):
        bodies.append((path, json.loads(json.dumps(body))))
        return replies[len(bodies) - 1]

    monkeypatch.setattr(oc.OpenAICompatClient, "post", post)
    user = {"id": "matteo", "name": "Matteo", "role": "admin"}
    reply = asyncio.run(nelly.brain.handle(Request(text="Quelle heure est-il ?", user=user, source="text")))
    assert reply.text == "Il est l'heure du goûter."
    assert [c["tool"] for c in reply.tool_calls] == ["clock__now"]
    path, first = bodies[0]
    assert path == "chat/completions" and first["model"] == "gemini-test"
    assert first["messages"][0]["role"] == "system"
    assert not any(t["function"]["name"] == "web_search" for t in first["tools"])
    second = bodies[1][1]["messages"]
    assert second[-1]["role"] == "tool" and second[-1]["tool_call_id"] == "c1"
    assert nelly.brain.ready()


def test_compat_errors_are_spoken_nicely(nelly, monkeypatch):
    nelly.settings.update({"llm_provider": "openai", "llm_api_key": "x", "llm_model_main": "m"})

    async def post(self, path, body):
        raise oc.CompatError(429, "quota")

    monkeypatch.setattr(oc.OpenAICompatClient, "post", post)
    from nelly.brain import BrainError

    try:
        asyncio.run(nelly.brain.handle(Request(text="Salut", user={"id": "m", "name": "M", "role": "admin"})))
    except BrainError as exc:
        assert "limite gratuite" in str(exc)
    else:
        raise AssertionError("BrainError attendue")


def test_admin_status_and_presets(admin, nelly):
    nelly.settings.update({"llm_provider": "openai", "llm_api_key": "", "llm_base_url": "http://host.docker.internal:11434/v1"})
    st = admin.get("/api/admin/status").json()
    assert st["ai_provider"] == "openai" and st["api_key_set"] is True  # Ollama : pas de clé
    presets = admin.get("/api/admin/ai/presets").json()["presets"]
    assert {p["id"] for p in presets} >= {"gemini", "groq", "openrouter", "ollama"}
    assert admin.get("/api/admin/settings").json()["llm_api_key"] == ""


# ---------------------------------------------------------------- ElevenLabs
class FakeResponse:
    def __init__(self, status=200, content=b"", data=None):
        self.status_code, self.content, self._data = status, content, data or {}
        self.text, self.reason_phrase = json.dumps(self._data), "x"

    def json(self):
        return self._data


def _pcm(seconds=0.5, rate=24000):
    t = np.arange(int(rate * seconds)) / rate
    return (np.sin(2 * np.pi * 220 * t) * 8000).astype("<i2").tobytes()


def test_elevenlabs_engine_caches_short_sentences(monkeypatch, tmp_path):
    import httpx

    calls = []

    def request(method, url, **kw):
        calls.append((method, url, kw.get("json"), kw.get("params")))
        if "/v1/voices/" in url:
            return FakeResponse(data={"name": "Nova"})
        return FakeResponse(content=_pcm())

    monkeypatch.setattr(httpx, "request", request)
    tts = engines.TTS("fr_FR-siwis-medium", tmp_path, engine="elevenlabs",
                      elevenlabs={"api_key": "k", "voice_id": "v1", "model": "eleven_multilingual_v2"}, cache_dir=tmp_path / "cache")
    monkeypatch.setattr(engines.PocketEngine, "load", lambda self: None)
    tts.load()
    assert tts.engine.name == "elevenlabs" and tts.fallback.name == "pocket"
    assert tts.label.startswith("ElevenLabs · Nova")
    wav, duration = tts.synthesize("Il est 18h30.", speed=0.94, effect="vaisseau", amount=0.4)
    assert wav[:4] == b"RIFF" and duration > 0.4
    post = [c for c in calls if c[0] == "POST"]
    assert post[0][2]["text"] == "Il est dix-huit heures trente."
    assert post[0][2]["voice_settings"] == {"speed": 0.94}
    assert post[0][3] == {"output_format": "pcm_24000"}
    tts.synthesize("Il est 18h30.", speed=0.94)
    assert len([c for c in calls if c[0] == "POST"]) == 1  # la deuxième fois vient du cache


def test_elevenlabs_falls_back_when_credits_run_out(monkeypatch, tmp_path):
    import httpx

    def request(method, url, **kw):
        if "/v1/voices/" in url:
            return FakeResponse(data={"name": "Nova"})
        return FakeResponse(401, data={"detail": {"status": "quota_exceeded", "message": "This request exceeds your quota."}})

    monkeypatch.setattr(httpx, "request", request)
    local = []
    monkeypatch.setattr(engines.PocketEngine, "load", lambda self: None)
    monkeypatch.setattr(engines.PocketEngine, "synthesize", lambda self, text, speed=1.0: local.append(text) or Audio(np.zeros(4800, np.float32) + 0.1, 24000))
    tts = engines.TTS("x", tmp_path, engine="elevenlabs", elevenlabs={"api_key": "k", "voice_id": "v"}, cache_dir=tmp_path)
    tts.load()
    tts.synthesize("Bonjour Matteo, comment vas-tu aujourd'hui ? " * 5)
    assert len(local) == 1 and "crédits épuisés" in tts.last_error
    tts.synthesize("Encore une phrase assez longue pour ne pas être en cache, voilà voilà. " * 3)
    assert len(local) == 2  # pendant la pause, on ne réessaie pas ElevenLabs


def test_bad_elevenlabs_key_uses_local_voice(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setattr(httpx, "request", lambda method, url, **kw: FakeResponse(401, data={"detail": {"status": "invalid_api_key", "message": "Invalid API key"}}))
    monkeypatch.setattr(engines.PocketEngine, "load", lambda self: None)
    tts = engines.TTS("x", tmp_path, engine="elevenlabs", elevenlabs={"api_key": "mauvaise", "voice_id": "v"})
    tts.load()
    assert tts.engine.name == "pocket"
    assert "ElevenLabs indisponible" in tts.warnings[0]


def test_admin_lists_elevenlabs_voices_and_credits(admin, nelly, monkeypatch):
    import httpx

    r = admin.get("/api/admin/voice/elevenlabs")
    assert r.status_code == 400
    nelly.settings.update({"elevenlabs_api_key": "k"})

    def request(method, url, **kw):
        if url.endswith("/v2/voices"):
            return FakeResponse(data={"voices": [{"voice_id": "abc", "name": "Nova", "category": "generated"}]})
        return FakeResponse(data={"character_count": 1200, "character_limit": 10000, "tier": "free"})

    monkeypatch.setattr(httpx, "request", request)
    data = admin.get("/api/admin/voice/elevenlabs").json()
    assert data["voices"] == [{"id": "abc", "name": "Nova", "category": "generated", "labels": {}}]
    assert data["subscription"]["used"] == 1200 and data["subscription"]["limit"] == 10000
