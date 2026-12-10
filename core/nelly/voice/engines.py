"""Moteurs vocaux locaux : transcription (faster-whisper), synthèse (Piper),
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

from .audio import SAMPLE_RATE, pcm_to_float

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


def piper_voice_urls(name: str) -> tuple[str, str]:
    """fr_FR-siwis-medium → URLs du modèle et de sa config."""
    lang_region, speaker, quality = name.split("-", 2)
    lang = lang_region.split("_")[0]
    base = f"{PIPER_BASE}/{lang}/{lang_region}/{speaker}/{quality}/{name}.onnx"
    return base, base + ".json"


class TTS:
    def __init__(self, voice_name: str, models_dir: Path) -> None:
        self.voice_name = voice_name
        self.models_dir = models_dir
        self.voice = None
        self._lock = threading.Lock()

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
        log.info("Voix %s prête", self.voice_name)

    def synthesize(self, text: str, speed: float = 1.0) -> tuple[bytes, float]:
        """Retourne (fichier WAV, durée en secondes)."""
        if self.voice is None:
            raise RuntimeError("Synthèse vocale non chargée")
        buf = io.BytesIO()
        with self._lock:
            with wave.open(buf, "wb") as wf:
                if hasattr(self.voice, "synthesize_wav"):
                    try:
                        from piper_tts import SynthesisConfig
                    except ImportError:
                        from piper import SynthesisConfig  # type: ignore
                    self.voice.synthesize_wav(text, wf, syn_config=SynthesisConfig(length_scale=1.0 / max(0.5, speed)))
                else:  # piper-tts < 1.3
                    self.voice.synthesize(text, wf, length_scale=1.0 / max(0.5, speed))
        data = buf.getvalue()
        with wave.open(io.BytesIO(data), "rb") as wf:
            duration = wf.getnframes() / float(wf.getframerate())
        return data, duration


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
