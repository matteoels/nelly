"""Moteurs vocaux locaux : transcription (faster-whisper), synthèse (Pocket TTS ou Piper),
reconnaissance du locuteur (SpeechBrain). Tout tourne sur le PC, rien ne part
sur Internet à part le texte envoyé à Claude.
"""
from __future__ import annotations

import io
import logging
import threading
import wave
from pathlib import Path

import numpy as np

from . import effects
from .audio import SAMPLE_RATE, pcm_to_float
from .effects import Audio
from .text import prepare as prepare_text

log = logging.getLogger("nelly.voice")

# Phrases que Whisper « invente » sur du bruit (connu en français).
HALLUCINATIONS = {
    "sous-titres réalisés para la communauté d'amara.org",
    "sous-titres réalisés par la communauté d'amara.org",
    "merci d'avoir regardé",
    "merci d'avoir regardé cette vidéo",
    "sous-titrage st' 501",
    "sous-titrage société radio-canada",
    "abonnez-vous",
    "...",
}


class STT:
    def __init__(self, model_name: str, download_root: Path, threads: int = 4) -> None:
        self.model_name = model_name
        self.download_root = download_root
        self.threads = threads
        self.model = None
        self._lock = threading.Lock()

    def load(self) -> None:
        from faster_whisper import WhisperModel

        log.info("Chargement du modèle de transcription %s…", self.model_name)
        self.model = WhisperModel(
            self.model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=self.threads,
            download_root=str(self.download_root),
        )
        log.info("Modèle %s prêt", self.model_name)

    def transcribe(self, pcm: bytes, language: str = "fr", max_seconds: float | None = None, fast: bool = False) -> str:
        if self.model is None:
            return ""
        audio = pcm_to_float(pcm)
        if max_seconds:
            audio = audio[: int(max_seconds * SAMPLE_RATE)]
        with self._lock:
            segments, _info = self.model.transcribe(
                audio,
                language=language,
                beam_size=1 if fast else 5,
                best_of=1 if fast else 5,
                temperature=0.0 if fast else [0.0, 0.2, 0.4],
                condition_on_previous_text=False,
                without_timestamps=True,
                hotwords="Nelly",
                vad_filter=False,
            )
            parts = []
            for seg in segments:
                if seg.no_speech_prob > 0.7 and seg.avg_logprob < -0.8:
                    continue
                parts.append(seg.text.strip())
        text = " ".join(p for p in parts if p).strip()
        if text.lower().strip(" .!") in HALLUCINATIONS or text.lower() in HALLUCINATIONS:
            return ""
        return text


PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

# Moteurs de synthèse disponibles (réglage « tts_engine »).
TTS_ENGINES = {
    "pocket": "Pocket TTS de Kyutai (voix naturelle, recommandée)",
    "piper": "Piper (léger, voix plus mécanique)",
}
# Qualité Pocket TTS → modèle (« haute » = 24 couches : plus naturel, environ 3 fois plus lent).
POCKET_MODELS = {"normale": "french", "haute": "french_24l"}
POCKET_DEFAULT_VOICE = "estelle"


def piper_voice_urls(name: str) -> tuple[str, str]:
    """fr_FR-siwis-medium → URLs du modèle et de sa config."""
    lang_region, speaker, quality = name.split("-", 2)
    lang = lang_region.split("_")[0]
    base = f"{PIPER_BASE}/{lang}/{lang_region}/{speaker}/{quality}/{name}.onnx"
    return base, base + ".json"


class PiperEngine:
    """Piper : très léger, tourne partout, mais la voix reste assez mécanique."""

    name = "piper"

    def __init__(self, voice_name: str, models_dir: Path) -> None:
        self.voice_name = voice_name
        self.models_dir = models_dir
        self.voice = None

    @property
    def label(self) -> str:
        return f"Piper · {self.voice_name}"

    def ensure_downloaded(self) -> Path:
        import httpx

        self.models_dir.mkdir(parents=True, exist_ok=True)
        model = self.models_dir / f"{self.voice_name}.onnx"
        config = self.models_dir / f"{self.voice_name}.onnx.json"
        model_url, config_url = piper_voice_urls(self.voice_name)
        for path, url in ((config, config_url), (model, model_url)):
            if path.exists() and path.stat().st_size > 0:
                continue
            log.info("Téléchargement de la voix %s…", path.name)
            tmp = path.with_suffix(path.suffix + ".part")
            with httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_bytes():
                        f.write(chunk)
            tmp.rename(path)
        return model

    def load(self) -> None:
        model = self.ensure_downloaded()
        try:
            from piper_tts import PiperVoice
        except ImportError:  # anciennes versions
            from piper import PiperVoice  # type: ignore
        self.voice = PiperVoice.load(str(model))

    def synthesize(self, text: str, speed: float = 1.0) -> Audio:
        if self.voice is None:
            raise RuntimeError("Piper n'est pas chargé")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            if hasattr(self.voice, "synthesize_wav"):
                try:
                    from piper_tts import SynthesisConfig
                except ImportError:
                    from piper import SynthesisConfig  # type: ignore
                self.voice.synthesize_wav(text, wf, syn_config=SynthesisConfig(length_scale=1.0 / max(0.5, speed)))
            else:  # piper-tts < 1.3
                self.voice.synthesize(text, wf, length_scale=1.0 / max(0.5, speed))
        return effects.wav_to_audio(buf.getvalue())


class PocketEngine:
    """Pocket TTS (Kyutai, labo français) : voix naturelle avec intonation, tourne sur le processeur.

    Les poids sont téléchargés une fois depuis Hugging Face (dans HF_HOME, sous /data/models).
    """

    name = "pocket"

    def __init__(self, voice: str, quality: str = "normale") -> None:
        self.voice = (voice or POCKET_DEFAULT_VOICE).strip()
        self.quality = quality if quality in POCKET_MODELS else "normale"
        self.model = None
        self.state = None
        self.warning = ""

    @property
    def label(self) -> str:
        return f"Pocket TTS · {self.voice} ({self.quality})"

    def load(self) -> None:
        from pocket_tts import TTSModel  # import lourd (torch) : seulement si ce moteur est choisi

        self.model = TTSModel.load_model(language=POCKET_MODELS[self.quality])
        try:
            self.state = self.model.get_state_for_audio_prompt(self.voice)
        except Exception as exc:
            if self.voice == POCKET_DEFAULT_VOICE:
                raise
            self.warning = f"Voix « {self.voice} » indisponible ({exc}), voix « {POCKET_DEFAULT_VOICE} » utilisée."
            log.warning(self.warning)
            self.voice = POCKET_DEFAULT_VOICE
            self.state = self.model.get_state_for_audio_prompt(self.voice)

    def synthesize(self, text: str, speed: float = 1.0) -> Audio:
        if self.model is None:
            raise RuntimeError("Pocket TTS n'est pas chargé")
        audio = self.model.generate_audio(self.state, text)
        samples = audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
        return effects.time_stretch(Audio(samples, int(self.model.sample_rate)), speed)


def trim_silence(audio: Audio, threshold_db: float = -45.0, keep_start: float = 0.05, keep_end: float = 0.18) -> Audio:
    """Enlève les blancs au début et à la fin (les moteurs en ajoutent souvent)."""
    x = audio.samples
    if len(x) == 0:
        return audio
    frame = max(1, int(audio.rate * 0.01))
    n = len(x) // frame
    if n < 3:
        return audio
    energy = np.sqrt(np.mean(np.square(x[: n * frame].reshape(n, frame)), axis=1))
    peak = float(np.max(energy)) or 1.0
    loud = np.where(energy > peak * 10 ** (threshold_db / 20))[0]
    if len(loud) == 0:
        return audio
    start = max(0, loud[0] * frame - int(keep_start * audio.rate))
    end = min(len(x), (loud[-1] + 1) * frame + int(keep_end * audio.rate))
    return Audio(x[start:end], audio.rate)


class TTS:
    """Synthèse vocale de Nelly : moteur choisi (avec repli sur Piper), nettoyage du texte, effet."""

    def __init__(
        self,
        voice_name: str,
        models_dir: Path,
        engine: str = "piper",
        pocket_voice: str = POCKET_DEFAULT_VOICE,
        quality: str = "normale",
    ) -> None:
        self.voice_name = voice_name  # voix Piper (moteur principal ou de secours)
        self.models_dir = models_dir
        self.preferred = engine if engine in TTS_ENGINES else "pocket"
        self.pocket_voice = pocket_voice
        self.quality = quality
        self.engine: PiperEngine | PocketEngine | None = None
        self.warnings: list[str] = []
        self._lock = threading.Lock()

    @property
    def voice(self):  # compatibilité : « chargé ou non »
        return self.engine

    @property
    def label(self) -> str:
        return self.engine.label if self.engine else "aucune"

    def load(self) -> None:
        self.warnings = []
        if self.preferred == "pocket":
            engine = PocketEngine(self.pocket_voice, self.quality)
            try:
                engine.load()
                self.engine = engine
                if engine.warning:
                    self.warnings.append(engine.warning)
                log.info("Voix prête : %s", engine.label)
                return
            except Exception as exc:
                msg = f"Pocket TTS indisponible ({exc}) : voix Piper utilisée à la place."
                log.warning(msg)
                self.warnings.append(msg)
        engine = PiperEngine(self.voice_name, self.models_dir)
        engine.load()
        self.engine = engine
        log.info("Voix prête : %s", engine.label)

    def synthesize_audio(self, text: str, speed: float = 1.0, effect: str = "aucun", amount: float = 0.5) -> Audio:
        if self.engine is None:
            raise RuntimeError("Synthèse vocale non chargée")
        spoken = prepare_text(text) or text
        with self._lock:  # les moteurs ne sont pas prévus pour plusieurs synthèses en même temps
            audio = self.engine.synthesize(spoken, speed)
        return effects.apply(trim_silence(audio), effect, amount)

    def synthesize(self, text: str, speed: float = 1.0, effect: str = "aucun", amount: float = 0.5) -> tuple[bytes, float]:
        """Retourne (fichier WAV, durée en secondes)."""
        audio = self.synthesize_audio(text, speed, effect, amount)
        return effects.audio_to_wav(audio), audio.duration


class SpeakerID:
    """Empreintes vocales (ECAPA-TDNN de SpeechBrain)."""

    def __init__(self, models_dir: Path, voices_dir: Path) -> None:
        self.models_dir = models_dir
        self.voices_dir = voices_dir
        self.model = None
        self._lock = threading.Lock()
        self._prints: dict[str, np.ndarray] = {}

    def load(self) -> None:
        from speechbrain.inference.speaker import EncoderClassifier

        log.info("Chargement de la reconnaissance vocale…")
        self.model = EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir=str(self.models_dir / "spkrec-ecapa-voxceleb"),
            run_opts={"device": "cpu"},
        )
        self.reload_prints()
        log.info("Reconnaissance vocale prête (%d voix enregistrées)", len(self._prints))

    def reload_prints(self) -> None:
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self._prints = {p.stem: np.load(p) for p in self.voices_dir.glob("*.npy")}

    def enrolled(self) -> list[str]:
        return sorted(self._prints)

    def embed(self, pcm: bytes) -> np.ndarray:
        import torch

        audio = torch.from_numpy(pcm_to_float(pcm)).unsqueeze(0)
        with self._lock, torch.no_grad():
            emb = self.model.encode_batch(audio).squeeze().cpu().numpy()  # type: ignore[union-attr]
        return emb / (np.linalg.norm(emb) + 1e-9)

    def enroll(self, user_id: str, samples: list[bytes]) -> None:
        embs = np.stack([self.embed(s) for s in samples])
        mean = embs.mean(axis=0)
        mean = mean / (np.linalg.norm(mean) + 1e-9)
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        np.save(self.voices_dir / f"{user_id}.npy", mean)
        self._prints[user_id] = mean

    def forget(self, user_id: str) -> None:
        path = self.voices_dir / f"{user_id}.npy"
        if path.exists():
            path.unlink()
        self._prints.pop(user_id, None)

    def identify(self, pcm: bytes) -> tuple[str | None, float]:
        if not self._prints or self.model is None:
            return None, 0.0
        emb = self.embed(pcm)
        scores = {uid: float(np.dot(emb, ref)) for uid, ref in self._prints.items()}
        best = max(scores, key=scores.get)  # type: ignore[arg-type]
        return best, scores[best]
