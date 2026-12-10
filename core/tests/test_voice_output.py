"""Voix de Nelly : texte à dire, effets, moteurs avec repli, découpage en phrases, aperçu admin."""
import asyncio
import base64

import numpy as np

from nelly.voice import effects as fx
from nelly.voice import engines
from nelly.voice.engines import TTS, trim_silence
from nelly.voice.text import prepare, split_sentences


# ------------------------------------------------------------------ texte
def test_prepare_reads_times_numbers_and_units():
    assert prepare("Il est 18h30.") == "Il est dix-huit heures trente."
    assert prepare("À 7h puis 21h.") == "À sept heures puis vingt et une heures."
    assert prepare("Il fait 21,5 °C 🌤️") == "Il fait vingt et un virgule cinq degrés"
    assert prepare("Batterie à 87%") == "Batterie à quatre-vingt-sept pour cent"
    assert prepare("Il fait -3°.") == "Il fait moins trois degrés."
    assert prepare("Le 1er, le 2e.") == "Le premier, le deuxième."
    assert prepare("1 200 000 habitants") == "un million deux cent mille habitants"
    assert prepare("Appelle le 0470") == "Appelle le zéro quatre sept zéro"


def test_prepare_removes_markdown_links_and_emojis():
    assert prepare("Le **minuteur** est lancé ✅") == "Le minuteur est lancé"
    assert prepare("Voici le lien : https://x.be. Bonne lecture !") == "Voici le lien. Bonne lecture!"
    assert prepare("- Lait\n- Œufs") == "Lait. Œufs"
    assert prepare("[la météo](https://meteo.be) (demain)") == "la météo demain"


def test_split_sentences_keeps_whole_sentences():
    text = "Bonjour Matteo. " * 20
    chunks = split_sentences(text, max_len=80)
    assert len(chunks) > 1
    assert all(len(c) <= 80 for c in chunks)
    assert " ".join(chunks) == text.strip()
    assert split_sentences("Une seule phrase.") == ["Une seule phrase."]


# ------------------------------------------------------------------ effets
def _voice_like(seconds=3.0, rate=24000):
    t = np.arange(int(rate * seconds)) / rate
    ph = 2 * np.pi * np.cumsum(190 + 30 * np.sin(2 * np.pi * 0.7 * t)) / rate
    x = sum((0.5 / k) * np.sin(k * ph) for k in range(1, 10)) * 0.3
    return fx.Audio(x.astype(np.float32), rate)


def test_effects_keep_loudness_and_add_space():
    a = _voice_like()
    rms = float(np.sqrt(np.mean(a.samples ** 2)))
    for preset in ("piece", "vaisseau", "hologramme"):
        out = fx.apply(a, preset, 0.6)
        assert out.duration > a.duration  # queue de réverbération
        assert out.duration < a.duration + 1.0
        assert not np.isnan(out.samples).any()
        assert np.max(np.abs(out.samples)) <= 0.9
        out_rms = float(np.sqrt(np.mean(out.samples[: len(a.samples)] ** 2)))
        assert abs(out_rms - rms) / rms < 0.25
    same = fx.apply(a, "aucun", 1.0)
    assert np.array_equal(same.samples, a.samples)
    assert fx.apply(a, "vaisseau", 0).duration == a.duration


def test_wav_roundtrip_and_time_stretch():
    a = _voice_like(2.0)
    b = fx.wav_to_audio(fx.audio_to_wav(a))
    assert b.rate == a.rate and abs(b.duration - a.duration) < 0.01
    slow = fx.time_stretch(a, 0.9)
    assert abs(slow.duration - a.duration / 0.9) < 0.1
    assert fx.time_stretch(a, 1.0).duration == a.duration


def test_trim_silence():
    rate = 24000
    voice = _voice_like(1.0, rate).samples
    x = np.concatenate([np.zeros(rate), voice, np.zeros(rate * 2)]).astype(np.float32)
    out = trim_silence(fx.Audio(x, rate))
    assert 1.0 < out.duration < 1.4


# ---------------------------------------------------------------- moteurs
def test_tts_falls_back_to_piper(monkeypatch, tmp_path):
    def broken(self):
        raise RuntimeError("pas de torch")

    monkeypatch.setattr(engines.PocketEngine, "load", broken)
    monkeypatch.setattr(engines.PiperEngine, "load", lambda self: None)
    monkeypatch.setattr(engines.PiperEngine, "synthesize", lambda self, text, speed=1.0: _voice_like(1.0))
    tts = TTS("fr_FR-siwis-medium", tmp_path, engine="pocket")
    tts.load()
    assert tts.engine.name == "piper"
    assert "Pocket TTS indisponible" in tts.warnings[0]
    wav, duration = tts.synthesize("Il est 18h30.", effect="vaisseau", amount=0.5)
    assert wav[:4] == b"RIFF" and duration > 1.0


def test_pocket_engine_used_when_available(monkeypatch, tmp_path):
    said = []

    def load(self):
        self.model = object()

    def synth(self, text, speed=1.0):
        said.append(text)
        return _voice_like(0.5)

    monkeypatch.setattr(engines.PocketEngine, "load", load)
    monkeypatch.setattr(engines.PocketEngine, "synthesize", synth)
    tts = TTS("fr_FR-siwis-medium", tmp_path, engine="pocket", pocket_voice="estelle", quality="haute")
    tts.load()
    assert tts.label == "Pocket TTS · estelle (haute)"
    tts.synthesize("Rendez-vous à 7h.")
    assert said == ["Rendez-vous à sept heures."]  # le moteur reçoit le texte « à dire »


# ------------------------------------------------------------ découpage
class SpeakingVoice:
    tts_ready = True
    speaker_id_ready = False

    def __init__(self, on_chunk=None):
        self.chunks, self.marks, self.on_chunk = [], [], on_chunk
        self.status = {"tts": "prêt", "tts_voice": "Pocket TTS · estelle (normale)"}
        self.reloads = []

    async def synthesize_b64(self, text, **kw):
        self.chunks.append((text, kw))
        if self.on_chunk:
            self.on_chunk(len(self.chunks))
        return base64.b64encode(b"RIFF....").decode(), 1.5

    def mark_speaking(self, hub_id, seconds, follow_up=False):
        self.marks.append((hub_id, seconds, follow_up))

    async def load_tts(self):
        self.reloads.append("tts")

    async def load_models(self):
        self.reloads.append("all")


def _capture(nelly):
    sent = []

    async def send(hub_id, msg):
        sent.append((hub_id, msg))
        return True

    nelly.hubs.send = send
    nelly.hubs.get = lambda h: {"id": h, "volume": 0.7}
    return sent


LONG = ("Voici le programme de ce soir. " * 6) + "Tu veux que je lance le film ?"


def test_long_answers_are_spoken_sentence_by_sentence(nelly):
    sent = _capture(nelly)
    nelly.voice = SpeakingVoice()
    n = asyncio.run(nelly.speech.say(LONG, ["hub-salon"], follow_up=True))
    speaks = [m for _, m in sent if m["type"] == "speak"]
    assert n == 1 and len(speaks) > 1
    assert [m["follow_up"] for m in speaks] == [False] * (len(speaks) - 1) + [True]
    assert all(m["audio"] for m in speaks)
    assert " ".join(m["text"] for m in speaks) == LONG
    assert [mark[2] for mark in nelly.voice.marks][-1] is True


def test_stop_cancels_the_rest_of_the_answer(nelly):
    sent = _capture(nelly)
    nelly.voice = SpeakingVoice(on_chunk=lambda i: nelly.speech.cancel("hub-salon") if i == 1 else None)
    asyncio.run(nelly.speech.say(LONG, ["hub-salon"]))
    speaks = [m for _, m in sent if m["type"] == "speak"]
    assert len(speaks) == 0  # annulé pendant la préparation de la première phrase : rien n'est envoyé
    sent.clear()
    nelly.voice = SpeakingVoice(on_chunk=lambda i: nelly.speech.cancel("hub-salon") if i == 2 else None)
    asyncio.run(nelly.speech.say(LONG, ["hub-salon"]))
    assert len([m for _, m in sent if m["type"] == "speak"]) == 1


def test_without_tts_the_hub_gets_the_whole_text(nelly):
    sent = _capture(nelly)
    nelly.voice = None
    asyncio.run(nelly.speech.say(LONG, ["hub-salon"]))
    speaks = [m for _, m in sent if m["type"] == "speak"]
    assert len(speaks) == 1 and speaks[0]["audio"] is None and speaks[0]["text"] == LONG


# ------------------------------------------------------------ admin
def test_admin_voice_preview(admin, nelly):
    nelly.voice = None
    r = admin.post("/api/admin/voice/preview", json={})
    assert r.status_code == 400
    nelly.voice = SpeakingVoice()
    r = admin.post("/api/admin/voice/preview", json={"text": "Test", "effect": "hologramme", "amount": 0.8})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["audio"] and data["voice"].startswith("Pocket TTS")
    assert nelly.voice.chunks == [("Test", {"effect": "hologramme", "amount": 0.8, "speed": None})]
    r = admin.post("/api/admin/voice/preview", json={})
    assert "Nelly" in nelly.voice.chunks[-1][0]
    opts = admin.get("/api/admin/voice/options").json()
    assert {e["id"] for e in opts["effects"]} == {"aucun", "piece", "vaisseau", "hologramme"}


def test_settings_reload_only_what_changed(admin, nelly):
    nelly.voice = SpeakingVoice()
    current = admin.get("/api/admin/settings").json()
    admin.put("/api/admin/settings", json={**current, "tts_effect": "hologramme", "tts_effect_amount": 0.8})
    assert nelly.voice.reloads == []  # l'effet s'applique sans recharger le modèle
    r = admin.put("/api/admin/settings", json={**current, "tts_pocket_voice": "fantine"})
    assert r.json()["reloaded_voice"] == ["tts_pocket_voice"]
    asyncio.run(asyncio.sleep(0))
    assert nelly.settings.get("tts_pocket_voice") == "fantine"
