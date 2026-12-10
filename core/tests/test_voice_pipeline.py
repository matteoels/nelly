"""Chaîne vocale avec de faux moteurs : arbitrage entre hubs, écoute après « Nelly »."""
import asyncio

import numpy as np

from nelly.voice.audio import SAMPLE_RATE
from nelly.voice.manager import VoiceManager


class FakeSTT:
    """Faux Whisper : texte choisi selon le son reçu (dict) ou dans l'ordre (liste)."""

    def __init__(self, texts):
        self.texts = texts
        self.model = object()

    def transcribe(self, pcm, language="fr", max_seconds=None, fast=False):
        if isinstance(self.texts, dict):
            return self.texts.get(pcm[:4000], "")
        return self.texts.pop(0) if self.texts else ""


def tone(seconds, amp):
    t = np.arange(int(SAMPLE_RATE * seconds)) / SAMPLE_RATE
    return (np.sin(2 * np.pi * 220 * t) * amp * 32767).astype(np.int16).tobytes()


def setup_voice(nelly, texts):
    voice = VoiceManager(nelly)
    voice.stt = voice.wake_stt = FakeSTT(texts)
    voice._status.stt = "prêt"
    nelly.voice = voice
    handled = []

    async def fake_handle(hub_id, text, **kw):
        handled.append((hub_id, text, round(kw.get("level_db") or 0)))
        return "ok"

    nelly.assistant.handle = fake_handle
    sent = []

    async def fake_send(hub_id, msg):
        sent.append((hub_id, msg))
        return True

    nelly.hubs.send = fake_send

    async def fake_state(hub_id, state):
        sent.append((hub_id, {"type": "state", "state": state}))

    nelly.hubs.set_state = fake_state
    return voice, handled, sent


def test_louder_hub_wins(nelly):
    texts = ["Nelly allume la lumière", "Nelly allume la lumière"] * 2
    voice, handled, _ = setup_voice(nelly, texts)

    async def scenario():
        import time

        now = time.time()
        sess_a = voice._session("hub-a")
        sess_b = voice._session("hub-b")
        await asyncio.gather(
            voice._on_segment(sess_a, tone(1.5, 0.05), now),
            voice._on_segment(sess_b, tone(1.5, 0.4), now + 0.1),
        )
        await asyncio.sleep(0.7)

    asyncio.run(scenario())
    assert len(handled) == 1
    assert handled[0][0] == "hub-b"
    assert handled[0][1] == "allume la lumière"


def test_two_people_two_rooms_at_the_same_time(nelly):
    # Salon : « Nelly allume la télé » ; cuisine, au même moment : « Nelly lance un minuteur ».
    salon, cuisine = tone(1.5, 0.3), tone(1.5, 0.31)
    texts = {salon[:4000]: "Nelly allume la télé", cuisine[:4000]: "Nelly lance un minuteur de dix minutes"}
    voice, handled, _ = setup_voice(nelly, texts)

    async def scenario():
        import time

        now = time.time()
        await asyncio.gather(
            voice._on_segment(voice._session("hub-salon"), salon, now),
            voice._on_segment(voice._session("hub-cuisine"), cuisine, now + 0.2),
        )
        await asyncio.sleep(0.7)

    asyncio.run(scenario())
    assert sorted((h, t) for h, t, _ in handled) == [
        ("hub-cuisine", "lance un minuteur de dix minutes"),
        ("hub-salon", "allume la télé"),
    ]


def test_same_sentence_late_second_hub_is_ignored(nelly):
    # Le deuxième hub finit sa transcription après la décision : même phrase → ignorée.
    texts = ["Nelly allume la télé"] * 4
    voice, handled, _ = setup_voice(nelly, texts)

    async def scenario():
        import time

        now = time.time()
        await voice._on_segment(voice._session("hub-salon"), tone(1.5, 0.4), now)
        await asyncio.sleep(0.7)
        await voice._on_segment(voice._session("hub-cuisine"), tone(1.5, 0.05), now + 0.3)
        await asyncio.sleep(0.7)

    asyncio.run(scenario())
    assert [(h, t) for h, t, _ in handled] == [("hub-salon", "allume la télé")]


def test_wake_word_alone_then_request(nelly):
    voice, handled, sent = setup_voice(nelly, ["Nelly.", "Quelle heure est-il ?"])

    async def scenario():
        import time

        sess = voice._session("hub-a")
        await voice._on_segment(sess, tone(0.8, 0.3), time.time())
        await asyncio.sleep(0.7)
        assert sess.awaiting_until > 0
        await voice._on_segment(sess, tone(1.2, 0.3), time.time())

    asyncio.run(scenario())
    assert handled == [("hub-a", "Quelle heure est-il ?", handled[0][2])]
    assert any(m.get("state") == "listening" for _, m in sent)


def test_no_wake_word_is_ignored(nelly):
    voice, handled, _ = setup_voice(nelly, ["On mange quoi ce soir ?"])

    async def scenario():
        await voice._on_segment(voice._session("hub-a"), tone(1.0, 0.3), 1000.0)
        await asyncio.sleep(0.6)

    asyncio.run(scenario())
    assert handled == []
