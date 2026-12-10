"""Outils audio. Format partout : PCM 16 bits signé, mono, 16 000 Hz."""
from __future__ import annotations

import io
import math
import wave
from collections import deque

import numpy as np

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 480
FRAME_BYTES = FRAME_SAMPLES * 2  # 960


def pcm_to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def level_dbfs(pcm: bytes) -> float:
    """Niveau sonore moyen en dBFS (0 = maximum, -40 = chuchotement, -90 = silence)."""
    samples = pcm_to_float(pcm)
    if samples.size == 0:
        return -90.0
    rms = float(np.sqrt(np.mean(samples * samples)))
    return 20 * math.log10(max(rms, 1e-5))


def speech_level_dbfs(pcm: bytes) -> float:
    """Niveau des passages les plus forts (on ignore les silences avant/après la phrase)."""
    samples = pcm_to_float(pcm)
    if samples.size < FRAME_SAMPLES:
        return level_dbfs(pcm)
    frames = samples[: samples.size - samples.size % FRAME_SAMPLES].reshape(-1, FRAME_SAMPLES)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    top = np.sort(rms)[-max(1, len(rms) // 3):]
    return 20 * math.log10(max(float(np.mean(top)), 1e-5))


def wav_bytes(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def duration_seconds(pcm: bytes) -> float:
    return len(pcm) / 2 / SAMPLE_RATE


class Segmenter:
    """Découpe le flux du micro en phrases grâce à une détection de voix (VAD).

    Une phrase commence quand la majorité des 300 dernières ms contiennent de la
    voix, et se termine après `end_silence_ms` de silence.
    """

    def __init__(
        self,
        aggressiveness: int = 2,
        pre_ms: int = 300,
        start_ratio: float = 0.6,
        end_silence_ms: int = 700,
        max_ms: int = 15000,
        min_speech_ms: int = 250,
    ) -> None:
        try:
            import webrtcvad

            self._vad = webrtcvad.Vad(int(aggressiveness))
        except Exception:  # pragma: no cover - repli si webrtcvad absent
            self._vad = None
        self._buf = bytearray()
        self._ring: deque[tuple[bytes, bool]] = deque(maxlen=pre_ms // FRAME_MS)
        self._start_ratio = start_ratio
        self._end_frames = end_silence_ms // FRAME_MS
        self._max_frames = max_ms // FRAME_MS
        self._min_frames = min_speech_ms // FRAME_MS
        self._frames: list[bytes] = []
        self._voiced = 0
        self._silence = 0
        self.triggered = False

    def reset(self) -> None:
        self._buf.clear()
        self._ring.clear()
        self._frames = []
        self._voiced = 0
        self._silence = 0
        self.triggered = False

    def _is_speech(self, frame: bytes) -> bool:
        if self._vad is not None:
            try:
                return self._vad.is_speech(frame, SAMPLE_RATE)
            except Exception:
                pass
        return level_dbfs(frame) > -45

    def feed(self, data: bytes) -> list[bytes]:
        self._buf.extend(data)
        segments: list[bytes] = []
        while len(self._buf) >= FRAME_BYTES:
            frame = bytes(self._buf[:FRAME_BYTES])
            del self._buf[:FRAME_BYTES]
            seg = self._process(frame)
            if seg:
                segments.append(seg)
        return segments

    def _process(self, frame: bytes) -> bytes | None:
        voiced = self._is_speech(frame)
        if not self.triggered:
            self._ring.append((frame, voiced))
            if len(self._ring) == self._ring.maxlen:
                if sum(1 for _, v in self._ring if v) > self._start_ratio * self._ring.maxlen:
                    self.triggered = True
                    self._frames = [f for f, _ in self._ring]
                    self._voiced = sum(1 for _, v in self._ring if v)
                    self._silence = 0
                    self._ring.clear()
            return None
        self._frames.append(frame)
        if voiced:
            self._voiced += 1
            self._silence = 0
        else:
            self._silence += 1
        if self._silence >= self._end_frames or len(self._frames) >= self._max_frames:
            frames, voiced_count = self._frames, self._voiced
            self.triggered = False
            self._frames = []
            self._voiced = 0
            self._silence = 0
            if voiced_count >= self._min_frames:
                return b"".join(frames)
        return None
