"""Le cerveau avec un faux client Claude (aucun appel réseau)."""
import asyncio
from types import SimpleNamespace

from nelly.brain import Request


class Block(SimpleNamespace):
    def model_dump(self, exclude_none=True):
        return {k: v for k, v in self.__dict__.items() if v is not None or not exclude_none}


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        import copy

        self.calls.append(copy.deepcopy(kwargs))
        return self.responses.pop(0)


def test_brain_tool_loop(nelly):
    responses = [
        SimpleNamespace(
            stop_reason="tool_use",
            content=[
                Block(type="text", text="Je note."),
                Block(type="tool_use", id="t1", name="memory__remember", input={"text": "aime le jazz"}),
            ],
        ),
        SimpleNamespace(stop_reason="end_turn", content=[Block(type="text", text="C'est noté, Matteo.")]),
    ]
    fake = SimpleNamespace(messages=FakeMessages(responses))
    nelly.settings.set("anthropic_api_key", "sk-test")
    nelly.brain._client = fake
    nelly.brain._client_key = ("anthropic", "sk-test")
    user = nelly.users.create("Matteo", role="admin")

    reply = asyncio.run(nelly.brain.handle(Request(text="retiens que j'aime le jazz", user=user, source="text")))
    assert reply.text == "C'est noté, Matteo."
    assert reply.tool_calls[0]["tool"] == "memory__remember"
    mem = nelly.db.one("SELECT scope, text FROM memories")
    assert mem == {"scope": "matteo", "text": "aime le jazz"}

    # Le deuxième appel contient le résultat de l'outil.
    second = fake.messages.calls[1]["messages"]
    assert second[-1]["content"][0]["type"] == "tool_result"
    # Le prompt système mentionne la personne et le contexte.
    system_text = " ".join(b["text"] for b in fake.messages.calls[0]["system"])
    assert "Matteo" in system_text

    # La conversation est gardée : le prochain appel inclut l'historique.
    fake.messages.responses.append(SimpleNamespace(stop_reason="end_turn", content=[Block(type="text", text="Oui.")]))
    asyncio.run(nelly.brain.handle(Request(text="tu te souviens ?", user=user, source="text")))
    history = fake.messages.calls[2]["messages"]
    assert history[0] == {"role": "user", "content": "retiens que j'aime le jazz"}
    assert history[1]["role"] == "assistant"


def test_brain_without_key(nelly):
    from nelly.brain import BrainError

    try:
        asyncio.run(nelly.brain.handle(Request(text="salut", user={"id": "guest", "name": "Invité", "role": "guest"})))
    except BrainError as exc:
        assert "clé API" in str(exc)
    else:
        raise AssertionError("BrainError attendue")


def test_custom_module(nelly):
    import json

    folder = nelly.config.path("modules", "bonjour")
    (folder / "module.json").write_text(
        json.dumps(
            {
                "name": "bonjour",
                "description": "Module de test",
                "actions": [{"name": "saluer", "description": "Dit bonjour", "params": {"nom": {"type": "string"}}, "required": ["nom"]}],
                "permissions": ["memory.remember"],
            }
        )
    )
    (folder / "module.py").write_text(
        "def saluer(nelly, nom):\n"
        "    nelly.call('memory.remember', text='a salué ' + nom, about='home')\n"
        "    try:\n"
        "        nelly.call('talk.announce', text='interdit')\n"
        "    except RuntimeError as e:\n"
        "        refus = str(e)\n"
        "    return {'message': 'Bonjour ' + nom, 'refus': refus}\n"
    )
    nelly.registry.load_custom()
    assert "bonjour" in nelly.registry.modules

    from nelly.modules import Ctx

    result = asyncio.run(nelly.registry.call("bonjour.saluer", {"nom": "Matteo"}, Ctx(app=nelly, source="admin")))
    assert result["message"] == "Bonjour Matteo"
    assert "Permission refusée" in result["refus"]
    assert nelly.db.one("SELECT text FROM memories")["text"] == "a salué Matteo"


def test_module_proposal_flow(admin, nelly):
    from nelly.modules import Ctx

    ctx = Ctx(app=nelly, user={"id": "matteo", "name": "Matteo", "role": "admin"})
    # Nom invalide (accent) → refus
    import pytest

    from nelly.modules.registry import ActionError

    with pytest.raises(ActionError):
        asyncio.run(
            nelly.registry.call(
                "modules.propose",
                {"name": "dé", "description": "x", "actions": [{"name": "lancer", "description": "Lance"}], "code": "def lancer():\n    return 4\n"},
                ctx,
            )
        )
    result = asyncio.run(
        nelly.registry.call(
            "modules.propose",
            {"name": "de", "description": "Un dé", "actions": [{"name": "lancer", "description": "Lance un dé"}], "code": "def lancer():\n    return 4\n"},
            ctx,
        )
    )
    pid = result["proposal"]["id"]
    assert "de" not in nelly.registry.modules
    r = admin.post(f"/api/admin/module-proposals/{pid}/approve")
    assert r.status_code == 200, r.text
    assert "de" in nelly.registry.modules
    assert asyncio.run(nelly.registry.call("de.lancer", {}, Ctx(app=nelly, source="admin"))) == 4
