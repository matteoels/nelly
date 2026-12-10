"""Préparer un texte pour qu'il soit bien prononcé : heures, nombres, unités, symboles, markdown.

Claude écrit pour l'écran (« 18h30 », « 21,5 °C », « **attention** ») ; la voix, elle, doit lire
« dix-huit heures trente », « vingt et un virgule cinq degrés », « attention ».
"""
from __future__ import annotations

import re
import unicodedata

try:  # num2words est léger, mais on reste robuste s'il manque.
    from num2words import num2words as _n2w
except Exception:  # pragma: no cover
    _n2w = None

MAX_CHUNK = 220


def number_words(n: int | float, ordinal: bool = False, feminine: bool = False) -> str:
    if _n2w is None:
        return str(n)
    try:
        if ordinal:
            if int(n) == 1:
                return "première" if feminine else "premier"
            return _n2w(int(n), lang="fr", to="ordinal")
        return _n2w(n, lang="fr")
    except Exception:
        return str(n)


def _digits(s: str) -> str:
    """« 0470 » → « zéro quatre sept zéro » (numéros, codes)."""
    return " ".join(number_words(int(c)) for c in s)


def _decimal(int_part: str, dec_part: str) -> str:
    if dec_part.startswith("0"):
        right = _digits(dec_part)
    else:
        right = number_words(int(dec_part))
    return f"{_integer(int_part)} virgule {right}"


def _integer(s: str) -> str:
    if len(s) > 1 and s.startswith("0"):
        return _digits(s)
    if len(s) > 15:
        return _digits(s)
    return number_words(int(s))


_EMOJI_CATS = {"So", "Sk", "Cs", "Co"}

UNITS = [
    (r"°\s?C\b", " degrés"),
    (r"°", " degrés"),
    (r"km/h\b", " kilomètres heure"),
    (r"\bkm\b", " kilomètres"),
    (r"\bkWh\b", " kilowattheures"),
    (r"\bkW\b", " kilowatts"),
    (r"\bmm\b", " millimètres"),
    (r"\bcm\b", " centimètres"),
    (r"(?<=\d)\s?m\b", " mètres"),
    (r"(?<=\d)\s?kg\b", " kilos"),
    (r"(?<=\d)\s?g\b", " grammes"),
    (r"(?<=\d)\s?min\b", " minutes"),
    (r"(?<=\d)\s?s\b", " secondes"),
    (r"%", " pour cent"),
    (r"€", " euros"),
    (r"\$", " dollars"),
    (r"&", " et "),
    (r"\+", " plus "),
    (r"(?<=\s)=(?=\s)", " égale "),
]


def _time(m: re.Match) -> str:
    h, mnt = int(m.group(1)), m.group(2)
    if h > 23 or (mnt and int(mnt) > 59):
        return m.group(0)
    hours = "minuit" if h == 0 else ("midi" if h == 12 and not mnt else f"{number_words(h)} {'heure' if h == 1 else 'heures'}")
    if h == 1:
        hours = "une heure"
    if h == 21:
        hours = "vingt et une heures"
    if not mnt or int(mnt) == 0:
        return hours
    return f"{hours} {number_words(int(mnt))}"


def prepare(text: str) -> str:
    """Texte « affichage » → texte « à dire »."""
    t = text or ""
    # Markdown et liens.
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"(?:https?://|www\.)\S*[^\s.,!?;:)»]", "", t)
    t = re.sub(r"(\*\*|__|\*|_|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", t)
    t = re.sub(r"^\s*#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", t, flags=re.M)
    # Emojis et symboles décoratifs.
    t = "".join(c for c in t if (unicodedata.category(c) not in _EMOJI_CATS or c in "°€$%&+") and c not in "\ufe0f\u200d\u20e3")
    # Heures : 18h30, 18 h 30, 18:30, 7h.
    t = re.sub(r"\b(\d{1,2})\s?[hH](?:\s?(\d{2}))?\b", _time, t)
    t = re.sub(r"\b(\d{1,2}):(\d{2})\b(?!:)", _time, t)
    # Séparateurs de milliers : 1 000 000 → 1000000.
    t = re.sub(r"\b(\d{1,3})((?:[   .]\d{3})+)\b(?![,.]\d)", lambda m: m.group(1) + re.sub(r"\D", "", m.group(2)), t)
    # Ordinaux : 1er, 1re, 2e, 3ème.
    t = re.sub(r"\b1(er|re)\b", lambda m: "premier" if m.group(1) == "er" else "première", t)
    t = re.sub(r"\b(\d+)(?:e|ème|eme)\b", lambda m: number_words(int(m.group(1)), ordinal=True), t)
    # Unités et symboles (avant les nombres, pour garder « 21,5 °C » lisible).
    for pattern, repl in UNITS:
        t = re.sub(pattern, repl, t)
    # Nombres décimaux puis entiers.
    t = re.sub(r"(?<![\d,.])(\d+)[,.](\d+)(?![\d,.]*\d)", lambda m: _decimal(m.group(1), m.group(2)), t)
    t = re.sub(r"-(?=\d)", "moins ", t)
    t = re.sub(r"\d+", lambda m: _integer(m.group(0)), t)
    # Ponctuation : « ; » et « : » deviennent des pauses, les guillemets disparaissent.
    t = t.replace("…", "...").replace(";", ",")
    t = re.sub(r"[«»\"“”„()\[\]{}<>|*#_~^]", "", t)
    t = re.sub(r"\s*\n+\s*", ". ", t)
    t = re.sub(r"\.\s*\.(?!\.)", ".", t)
    t = re.sub(r"\s*:\s*(?=[.!?]|$)", "", t)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


def split_sentences(text: str, max_len: int = MAX_CHUNK, first_alone: bool = True) -> list[str]:
    """Découpe en morceaux de phrases complètes, pour commencer à parler plus vite.

    La première phrase part seule (elle est prête en une fraction de seconde), la suite est
    regroupée en morceaux d'environ `max_len` caractères.
    """
    parts = [p for p in re.split(r"(?<=[.!?…])\s+", text.strip()) if p]
    chunks: list[str] = []
    cur = ""
    if first_alone and len(parts) > 1 and len(parts[0]) <= max_len:
        chunks.append(parts.pop(0))
    for p in parts:
        if not p:
            continue
        if len(p) > max_len:  # phrase très longue : on coupe aux virgules
            for sub in re.split(r"(?<=,)\s+", p):
                if cur and len(cur) + len(sub) + 1 > max_len:
                    chunks.append(cur)
                    cur = sub
                else:
                    cur = f"{cur} {sub}".strip()
            continue
        if cur and len(cur) + len(p) + 1 > max_len:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        chunks.append(cur)
    return chunks
