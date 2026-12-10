"""Effets appliqués à la voix de Nelly après la synthèse (numpy uniquement).

Le but n'est pas de rendre la voix robotique, mais de lui donner une couleur « IA de vaisseau » :
une voix douce, légèrement doublée, avec un espace autour d'elle. Tout est calculé sur le clip
entier (quelques secondes), donc on peut travailler dans le domaine fréquentiel sans souci.
"""
from __future__ import annotations

import io
import wave
from dataclasses import dataclass

import numpy as np

# Préréglages : chaque valeur est l'intensité maximale, multipliée par le réglage « dosage » (0 à 1).
PRESETS: dict[str, dict[str, float]] = {
    "aucun": {},
    # Une pièce calme : juste un peu d'espace.
    "piece": {"reverb": 0.16, "rt60": 0.55, "predelay": 0.010, "highpass": 70},
    # L'IA du vaisseau : voix posée, aérienne, légèrement doublée, grand espace feutré.
    "vaisseau": {
        "highpass": 120, "presence": 2.5, "air": 3.5, "warmth": -1.5,
        "chorus": 0.30, "chorus_delay": 0.016, "chorus_depth": 0.0022, "chorus_rate": 0.23,
        "reverb": 0.24, "rt60": 1.7, "predelay": 0.032, "damping": 0.55,
    },
    # Hologramme : plus synthétique, avec un léger reflet métallique.
    "hologramme": {
        "highpass": 170, "presence": 3.5, "air": 5.0, "warmth": -3.0,
        "chorus": 0.42, "chorus_delay": 0.011, "chorus_depth": 0.0030, "chorus_rate": 0.6,
        "comb": 0.28, "comb_delay": 0.0045,
        "reverb": 0.20, "rt60": 1.1, "predelay": 0.018, "damping": 0.35,
    },
}

EFFECT_NAMES = {
    "aucun": "Aucun (voix brute)",
    "piece": "Pièce (un peu d'espace)",
    "vaisseau": "IA de vaisseau",
    "hologramme": "Hologramme",
}


@dataclass
class Audio:
    samples: np.ndarray  # float32, mono, entre -1 et 1
    rate: int

    @property
    def duration(self) -> float:
        return len(self.samples) / float(self.rate) if self.rate else 0.0


# ------------------------------------------------------------------ WAV
def wav_to_audio(data: bytes) -> Audio:
    with wave.open(io.BytesIO(data), "rb") as wf:
        rate, channels, width = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if width != 2:
        raise ValueError("Seuls les WAV 16 bits sont gérés")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return Audio(x, rate)


def audio_to_wav(audio: Audio) -> bytes:
    x = np.clip(np.nan_to_num(audio.samples), -1.0, 1.0)
    pcm = (x * 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(audio.rate))
        wf.writeframes(pcm)
    return buf.getvalue()


# ------------------------------------------------------------- briques
def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def _eq(x: np.ndarray, rate: int, highpass: float, presence_db: float, air_db: float, warmth_db: float) -> np.ndarray:
    """Égaliseur à phase nulle dans le domaine fréquentiel (pas de boucle Python)."""
    if not (highpass or presence_db or air_db or warmth_db) or len(x) < 64:
        return x
    pad = int(0.05 * rate)
    padded = np.pad(x, (pad, pad))
    n = 1 << int(np.ceil(np.log2(len(padded))))
    spec = np.fft.rfft(padded, n)
    f = np.fft.rfftfreq(n, 1.0 / rate)
    gain = np.ones_like(f)
    if highpass:
        gain *= 1.0 / np.sqrt(1.0 + (highpass / np.maximum(f, 1.0)) ** 4)  # pente douce de 12 dB/octave
    if presence_db:  # cloche autour de 3 kHz : clarté
        gain *= 10 ** (presence_db * np.exp(-0.5 * (np.log2(np.maximum(f, 1.0) / 3000.0) / 0.6) ** 2) / 20)
    if air_db:  # plateau au-dessus de 7 kHz : souffle, côté « aérien »
        gain *= 10 ** (air_db / (1.0 + (7000.0 / np.maximum(f, 1.0)) ** 2) / 20)
    if warmth_db:  # cloche autour de 300 Hz : enlève l'effet « boîte »
        gain *= 10 ** (warmth_db * np.exp(-0.5 * (np.log2(np.maximum(f, 1.0) / 300.0) / 0.7) ** 2) / 20)
    y = np.fft.irfft(spec * gain, n)[: len(padded)]
    return y[pad: pad + len(x)].astype(np.float32)


def _chorus(x: np.ndarray, rate: int, mix: float, delay: float, depth: float, speed: float) -> np.ndarray:
    """Deux copies légèrement décalées et modulées : la voix paraît « doublée », plus synthétique."""
    if mix <= 0 or len(x) < 2:
        return x
    t = np.arange(len(x), dtype=np.float64) / rate
    idx = np.arange(len(x), dtype=np.float64)
    out = np.zeros_like(x)
    for phase, rate_mult, d_mult in ((0.0, 1.0, 1.0), (2.1, 1.37, 0.72)):
        d = (delay * d_mult + depth * np.sin(2 * np.pi * speed * rate_mult * t + phase)) * rate
        out += np.interp(idx - d, idx, x, left=0.0, right=0.0).astype(np.float32)
    return x + mix * 0.5 * out


def _comb(x: np.ndarray, rate: int, mix: float, delay: float) -> np.ndarray:
    """Petit filtre en peigne : un reflet métallique discret."""
    if mix <= 0:
        return x
    d = max(1, int(delay * rate))
    y = x.copy()
    g = mix
    for k in range(1, 5):
        shifted = np.zeros_like(x)
        shifted[d * k:] = x[: len(x) - d * k] if d * k < len(x) else 0
        y += (g ** k) * shifted
    return y


def _impulse(rate: int, rt60: float, predelay: float, damping: float, seed: int = 7) -> np.ndarray:
    """Réponse impulsionnelle synthétique d'une grande pièce feutrée (toujours la même : seed fixe)."""
    length = int(rate * max(0.2, rt60) * 1.1)
    rng = np.random.default_rng(seed)
    t = np.arange(length) / rate
    noise = rng.standard_normal(length)
    # Les aigus s'éteignent plus vite que les graves : on lisse de plus en plus le bruit.
    smooth = np.convolve(noise, np.ones(4) / 4, mode="same")
    mix = np.clip(t / max(rt60, 1e-3), 0, 1) * damping
    noise = (1 - mix) * noise + mix * smooth
    ir = noise * np.exp(-6.9 * t / max(rt60, 1e-3))
    # Montée douce (pas de « clic » au départ de la queue).
    attack = int(0.004 * rate)
    if attack:
        ir[:attack] *= np.linspace(0, 1, attack)
    # Premières réflexions.
    for delay, gain in ((0.011, 0.55), (0.019, -0.4), (0.027, 0.32), (0.041, 0.25)):
        i = int(delay * rate)
        if i < length:
            ir[i] += gain
    ir = np.concatenate([np.zeros(int(predelay * rate)), ir])
    return (ir / (np.sqrt(np.sum(ir ** 2)) + 1e-9)).astype(np.float32)


def _reverb(x: np.ndarray, rate: int, mix: float, rt60: float, predelay: float, damping: float) -> np.ndarray:
    if mix <= 0 or len(x) == 0:
        return x
    ir = _impulse(rate, rt60, predelay, damping)
    n = 1 << int(np.ceil(np.log2(len(x) + len(ir))))
    wet = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)[: len(x) + len(ir)].astype(np.float32)
    # La queue est coupée en fondu à -60 dB pour ne pas allonger inutilement le clip.
    dry = np.pad(x, (0, len(ir)))
    wet *= _rms(x) / (_rms(wet[: len(x)]) + 1e-9)
    y = dry + mix * wet
    tail = int(rate * min(rt60 * 0.5, 0.8))
    end = len(x) + tail
    y = y[:end]
    fade = min(tail, int(0.3 * rate))
    if fade > 0:
        y[-fade:] *= np.linspace(1, 0, fade)
    return y


def _soft_limit(x: np.ndarray, peak: float = 0.89) -> np.ndarray:
    m = float(np.max(np.abs(x))) if len(x) else 0.0
    if m <= peak:
        return x
    # Compression douce des crêtes au-delà de 70 % du maximum.
    k = 0.7 * peak
    over = np.abs(x) > k
    y = x.copy()
    y[over] = np.sign(x[over]) * (k + (peak - k) * np.tanh((np.abs(x[over]) - k) / (peak - k)))
    return y


# ------------------------------------------------------------------ API
def apply(audio: Audio, preset: str, amount: float = 0.5) -> Audio:
    """Applique un préréglage avec un dosage entre 0 (rien) et 1 (maximum)."""
    p = PRESETS.get((preset or "aucun").lower(), {})
    amount = float(max(0.0, min(1.0, amount)))
    x = np.asarray(audio.samples, dtype=np.float32)
    if not p or amount <= 0 or len(x) == 0:
        return Audio(x, audio.rate)
    level = _rms(x)
    rate = audio.rate
    # Le dosage règle surtout les « mélanges » ; l'égaliseur suit plus doucement (racine carrée).
    eq_amount = amount ** 0.5
    x = _eq(x, rate, p.get("highpass", 0) * eq_amount, p.get("presence", 0) * eq_amount,
            p.get("air", 0) * eq_amount, p.get("warmth", 0) * eq_amount)
    x = _chorus(x, rate, p.get("chorus", 0) * amount * 2, p.get("chorus_delay", 0.015),
                p.get("chorus_depth", 0.002), p.get("chorus_rate", 0.3))
    x = _comb(x, rate, p.get("comb", 0) * amount * 2, p.get("comb_delay", 0.004))
    x = _reverb(x, rate, p.get("reverb", 0) * amount * 2, p.get("rt60", 1.0), p.get("predelay", 0.02),
                p.get("damping", 0.5))
    # Même volume ressenti qu'avant l'effet, sans saturer.
    x *= level / (_rms(x[: len(audio.samples)]) + 1e-9)
    return Audio(_soft_limit(x.astype(np.float32)), rate)


def time_stretch(audio: Audio, speed: float) -> Audio:
    """Change la vitesse sans changer la hauteur (WSOLA simple). speed > 1 = plus rapide."""
    speed = float(speed or 1.0)
    x = np.asarray(audio.samples, dtype=np.float32)
    if abs(speed - 1.0) < 0.02 or len(x) < audio.rate // 10:
        return Audio(x, audio.rate)
    speed = max(0.6, min(1.6, speed))
    rate = audio.rate
    win = int(0.030 * rate)
    hop_out = win // 2
    hop_in = hop_out * speed
    tol = int(0.010 * rate)
    window = np.hanning(win).astype(np.float32)
    n_frames = int((len(x) - win - tol) / hop_in)
    if n_frames < 2:
        return Audio(x, rate)
    out = np.zeros(n_frames * hop_out + win, dtype=np.float32)
    norm = np.zeros_like(out)
    prev_tail = None
    for i in range(n_frames):
        center = int(i * hop_in)
        start = center
        if prev_tail is not None:
            lo, hi = max(0, center - tol), min(len(x) - win, center + tol)
            if hi > lo:
                seg = x[lo: hi + hop_out]
                corr = np.correlate(seg, prev_tail, mode="valid")
                start = lo + int(np.argmax(corr[: hi - lo + 1]))
        frame = x[start: start + win]
        if len(frame) < win:
            break
        pos = i * hop_out
        out[pos: pos + win] += frame * window
        norm[pos: pos + win] += window
        prev_tail = x[start + hop_out: start + hop_out + hop_out]
        if len(prev_tail) < hop_out:
            prev_tail = None
    norm[norm < 1e-3] = 1.0
    return Audio((out / norm).astype(np.float32), rate)
