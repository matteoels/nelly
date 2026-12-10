"""Formulaires sur la tablette, inconnus, invités et identités déclarées."""
import asyncio
import io
from types import SimpleNamespace

import pytest

from nelly.brain import Reply, Request
from nelly.modules import Ctx
from nelly.modules.registry import ActionError


# ------------------------------------------------------------------ outils
def fake_hubs(nelly, online=("hub-salon",), room="salon"):
    sent = []

    async def send(hub_id, msg):
        sent.append((hub_id, msg))
        return True

    async def set_state(hub_id, state):
        sent.append((hub_id, {"type": "state", "state": state}))

    nelly.hubs.online = lambda h: h in online
    nelly.hubs.online_ids = lambda: list(online)
    nelly.hubs.get = lambda h: {"id": h, "name": h, "room": room, "status": "active", "volume": 0.8} if h in online else None
    nelly.hubs.in_room = lambda r: list(online) if r == room else []
    nelly.hubs.send = send
    nelly.hubs.set_state = set_state

    async def notify(*a, **k):
        return True

    nelly.notify.send = notify  # pas d'appel réseau pendant les tests
    return sent


class FakeVoice:
    def __init__(self, match=None, score=0.0):
        self.match, self.score = match, score
        self.speaker_id_ready = True
        self.tts_ready = False
        self.enrolled = []

    def enrolled_voices(self):
        return ["matteo"]

    async def identify_speaker(self, pcm):
        return self.match, self.score

    async def enroll_from_samples(self, user_id, samples):
        self.enrolled.append((user_id, len(samples)))
        return len(samples) >= 2

    def mark_speaking(self, *a, **k):
        pass


def capture_brain(nelly, reply="D'accord."):
    seen = []

    async def handle(req: Request, on_interim=None):
        seen.append(req)
        return Reply(text=reply, conversation_id="c")

    nelly.brain.handle = handle
    return seen


PCM = b"\x01\x00" * 16000 * 2  # 2 secondes


# --------------------------------------------------------------- formulaires
def test_form_roundtrip(nelly):
    sent = fake_hubs(nelly)

    async def scenario():
        task = asyncio.create_task(
            nelly.registry.call(
                "input.ask",
                {
                    "title": "Lien pour Lisa",
                    "fields": [
                        {"name": "lien", "type": "url", "label": "Lien"},
                        {"name": "couleur", "type": "color", "label": "Couleur", "required": False},
                        {"name": "qui", "type": "user", "label": "Pour qui"},
                    ],
                },
                Ctx(app=nelly, user={"id": "matteo", "role": "admin"}, hub_id="hub-salon"),
            )
        )
        await asyncio.sleep(0.05)
        form = next(m for _, m in sent if m["type"] == "form")
        assert form["fields"][2]["type"] == "select"  # « user » devient une liste des habitants
        assert nelly.forms.resolve("hub-salon", form["id"], {"lien": "https://exemple.be", "couleur": ""})
        return await task

    result = asyncio.run(scenario())
    assert result == {"status": "submitted", "values": {"lien": "https://exemple.be", "couleur": None, "qui": None}}


def test_form_cancel_and_wrong_hub(nelly):
    sent = fake_hubs(nelly, online=("hub-salon", "hub-cuisine"))

    async def scenario():
        task = asyncio.create_task(nelly.forms.ask("hub-salon", "Test", [{"name": "x", "type": "text"}]))
        await asyncio.sleep(0.05)
        form_id = next(m for _, m in sent if m["type"] == "form")["id"]
        assert not nelly.forms.resolve("hub-cuisine", form_id, {"x": "pirate"})  # un autre hub ne peut pas répondre
        nelly.forms.resolve("hub-salon", form_id, None)
        return await task

    assert asyncio.run(scenario())["status"] == "cancelled"


def test_form_timeout(nelly):
    sent = fake_hubs(nelly)
    result = asyncio.run(nelly.forms.ask("hub-salon", "Test", [{"name": "x", "type": "text"}], timeout=0.1))
    assert result["status"] == "timeout"
    assert any(m["type"] == "form_close" for _, m in sent)


def test_form_rejects_bad_fields(nelly):
    fake_hubs(nelly)
    from nelly.forms import FormError

    with pytest.raises(FormError):
        nelly.forms.normalize_fields([{"name": "x", "type": "fichier_inconnu"}])
    with pytest.raises(FormError):
        nelly.forms.normalize_fields([{"name": "choix", "type": "select"}])


def test_photo_upload_endpoint(admin, nelly):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(buf, format="PNG")
    # L'admin (cookie de session) peut aussi envoyer ; une tablette utilise son jeton.
    r = admin.post("/api/hub/upload", content=buf.getvalue())
    assert r.status_code == 200, r.text
    ref = r.json()["ref"]
    assert ref.startswith("upload:")
    assert nelly.forms.upload_path(ref).exists()
    assert admin.get(f"/api/hub/upload/{ref.split(':')[1]}.jpg").status_code == 200
    assert admin.post("/api/hub/upload", content=b"pas une image").status_code == 400


def test_upload_requires_token(client):
    assert client.post("/api/hub/upload?hub_id=hub-x&token=faux", content=b"x").status_code == 403


# ------------------------------------------------------- inconnus et invités
def test_stranger_voice_starts_visitor_conversation(nelly):
    fake_hubs(nelly)
    nelly.users.create("Matteo", role="admin")
    nelly.voice = FakeVoice(match="matteo", score=0.05)  # voix très différente de Matteo
    seen = capture_brain(nelly, "Bonjour ! Je ne crois pas qu'on se connaît. Comment t'appelles-tu ?")

    asyncio.run(nelly.assistant.handle("hub-salon", "Bonjour, il est quelle heure ?", pcm=PCM))
    req = seen[-1]
    assert req.user.get("visitor") is True
    assert req.env["identity"]["stranger"] is True
    # Sans la voix reconnue, Nelly ne suppose pas que c'est le seul habitant.
    assert req.user["id"] != "matteo"
    assert nelly.assistant.visitor_session("hub-salon") is not None


def test_register_guest_binds_conversation(nelly):
    fake_hubs(nelly)
    nelly.users.create("Matteo", role="admin")
    voice = FakeVoice(match="matteo", score=0.05)
    nelly.voice = voice
    seen = capture_brain(nelly)

    async def scenario():
        await nelly.assistant.handle("hub-salon", "Bonjour", pcm=PCM)
        await nelly.assistant.handle("hub-salon", "Je m'appelle Lisa, je suis une amie de Matteo", pcm=PCM)
        visitor = seen[-1].user
        ctx = Ctx(app=nelly, user=visitor, hub_id="hub-salon", room="salon")
        result = await nelly.registry.call("users.register_guest", {"name": "Lisa", "relation": "amie de Matteo"}, ctx)
        await nelly.assistant.handle("hub-salon", "Tu peux mettre de la musique ?", pcm=PCM)
        return result

    result = asyncio.run(scenario())
    assert result["registered"] == "Lisa" and result["role"] == "guest"
    assert result["voice_remembered"] is True and voice.enrolled == [("lisa", 2)]
    lisa = nelly.users.find("Lisa")
    assert lisa["role"] == "guest" and "amie de Matteo" in lisa["notes"]
    assert seen[-1].user["id"] == "lisa"  # la suite de la conversation est avec Lisa


def test_visitor_cannot_use_sensitive_actions(nelly):
    visitor = {"id": "visitor-x", "name": "Visiteur", "role": "guest", "visitor": True}
    ctx = Ctx(app=nelly, user=visitor, hub_id="hub-salon")
    names = {t["name"] for t in nelly.registry.tools_for(ctx)}
    assert "cameras__look" not in names and "automations__create" not in names
    assert "users__register_guest" in names and "input__ask" in names
    with pytest.raises(ActionError):
        asyncio.run(nelly.registry.call("cameras.who_is_home", {}, ctx))


def test_claimed_identity_has_no_admin_rights(nelly):
    fake_hubs(nelly)
    nelly.users.create("Matteo", role="admin")
    visitor = {"id": "visitor-x", "name": "Visiteur", "role": "guest", "visitor": True}
    ctx = Ctx(app=nelly, user=visitor, hub_id="hub-salon")
    nelly.assistant.start_visitor("hub-salon")
    asyncio.run(nelly.registry.call("users.i_am", {"name": "matteo"}, ctx))
    claimed = nelly.assistant.visitor_user("hub-salon")
    assert claimed["id"] == "matteo" and claimed["claimed"] is True
    claimed_ctx = Ctx(app=nelly, user=claimed, hub_id="hub-salon")
    assert not claimed_ctx.is_admin and claimed_ctx.restricted
    # Impossible d'enregistrer sa voix à la place du vrai Matteo.
    nelly.voice = FakeVoice()
    with pytest.raises(ActionError):
        asyncio.run(nelly.registry.call("users.enroll_voice", {}, claimed_ctx))


def test_unknown_face_greeting(nelly):
    sent = fake_hubs(nelly)
    nelly.settings.set("night_start", "00:00")
    nelly.settings.set("night_end", "00:01")
    seen = capture_brain(nelly, "Bonjour ! Je ne crois pas qu'on se connaît. Je me trompe ?")
    said = []

    async def say(text, hubs, volume=None, env=None, follow_up=False):
        said.append((text, list(hubs), follow_up))
        return 1

    nelly.speech.say = say

    async def scenario():
        await nelly.events.emit("person.unknown", {"camera": "cam-1", "room": "salon", "snapshot": None})
        await asyncio.sleep(0.1)
        await nelly.events.emit("person.unknown", {"camera": "cam-1", "room": "salon", "snapshot": None})  # délai : pas de 2e accueil
        await nelly.events.emit("person.unknown", {"camera": "cam-2", "room": "jardin", "snapshot": None})  # pas de hub dehors
        await asyncio.sleep(0.1)

    asyncio.run(scenario())
    assert len(said) == 1
    assert said[0][1] == ["hub-salon"] and said[0][2] is True  # Nelly réécoute après sa question
    assert seen[0].source == "event" and seen[0].user.get("visitor")


def test_brain_speaks_interim_text(nelly):
    from tests.test_brain import Block, FakeMessages

    fake_hubs(nelly)
    responses = [
        SimpleNamespace(stop_reason="tool_use", content=[
            Block(type="text", text="Bien sûr, tu peux coller le lien sur l'écran."),
            Block(type="tool_use", id="t1", name="clock__now", input={}),
        ]),
        SimpleNamespace(stop_reason="end_turn", content=[Block(type="text", text="C'est envoyé.")]),
    ]
    nelly.settings.set("anthropic_api_key", "sk-test")
    nelly.brain._client = SimpleNamespace(messages=FakeMessages(responses))
    nelly.brain._client_key = ("anthropic", "sk-test")
    interim = []

    async def on_interim(text):
        interim.append(text)

    user = nelly.users.create("Matteo", role="admin")
    reply = asyncio.run(nelly.brain.handle(Request(text="envoie un lien à Lisa", user=user, source="text"), on_interim=on_interim))
    assert interim == ["Bien sûr, tu peux coller le lien sur l'écran."]
    assert reply.text == "C'est envoyé."


def test_hub_photo_is_sent_to_claude(nelly):
    from PIL import Image

    sent = fake_hubs(nelly)
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (10, 120, 200)).save(buf, format="JPEG")
    ref = nelly.forms.save_upload(buf.getvalue())

    async def scenario():
        task = asyncio.create_task(
            nelly.registry.call("cameras.hub_photo", {"countdown": 0}, Ctx(app=nelly, user={"id": "matteo", "role": "admin"}, hub_id="hub-salon"))
        )
        await asyncio.sleep(0.05)
        capture = next(m for _, m in sent if m["type"] == "capture")
        assert capture["facing"] == "user"
        assert nelly.forms.resolve_capture("hub-salon", capture["id"], ref)
        return await task

    result = asyncio.run(scenario())
    assert result["photo"] == ref and result["_image"]
    # Le cerveau transforme _image en vraie image pour Claude.
    content = nelly.brain._tool_result_content(result)
    assert content[0]["type"] == "image"
