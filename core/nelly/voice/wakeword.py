"""Détection du mot d'activation « Nelly » à partir de la transcription.

Plutôt qu'un modèle de mot-clé à entraîner, on transcrit (en local) le début
de chaque phrase et on cherche « Nelly » parmi les premiers mots, en tolérant
les approximations de la reconnaissance vocale (Neli, Nelli, Nellie…).
Avantage : on peut dire « Nelly, allume la télé » d'une traite.
"""
from __future__ import annotations

import difflib
import re
import unicodedata

FILLERS = {"hey", "he", "eh", "ok", "okay", "dis", "salut", "bonjour", "coucou", "allo", "hello", "oh", "euh", "et", "ah"}
WORD_RE = re.compile(r"[\w'’-]+", re.UNICODE)


def normalize_word(word: str) -> str:
    word = unicodedata.normalize("NFKD", word.lower())
    word = "".join(c for c in word if not unicodedata.combining(c))
    return re.sub(r"[^a-z]", "", word)


def phonetic(word: str) -> str:
    """Forme simplifiée : Nelly, Nellie, Neli, Nely → « neli »."""
    word = re.sub(r"(ie|y|ee|ey)$", "i", word)
    word = word.replace("y", "i").replace("h", "")
    return re.sub(r"(.)\1+", r"\1", word)


class WakeMatcher:
    def __init__(self, words: list[str] | None = None, sensitivity: float = 0.75, max_position: int = 3) -> None:
        self.words = [normalize_word(w) for w in (words or ["nelly"]) if normalize_word(w)]
        self.sensitivity = float(sensitivity)
        self.max_position = max_position

    def _score(self, token: str) -> float:
        if len(token) < 3:
            return 0.0
        best = 0.0
        for w in self.words:
            best = max(
                best,
                difflib.SequenceMatcher(None, token, w).ratio(),
                difflib.SequenceMatcher(None, phonetic(token), phonetic(w)).ratio(),
            )
        return best

    def match(self, text: str) -> tuple[bool, str]:
        """Retourne (trouvé, reste de la phrase après le mot d'activation)."""
        words = [(m.group(0), m.start(), m.end()) for m in WORD_RE.finditer(text or "")]
        position = 0
        for index, (raw, _start, end) in enumerate(words):
            token = normalize_word(raw)
            if not token:
                continue
            if token in FILLERS:
                continue
            if self._score(token) >= self.sensitivity:
                return True, _clean(text[end:])
            # « Nel ly » coupé en deux mots
            if index + 1 < len(words):
                joined = token + normalize_word(words[index + 1][0])
                if self._score(joined) >= max(self.sensitivity, 0.85):
                    return True, _clean(text[words[index + 1][2]:])
            position += 1
            if position >= self.max_position:
                break
        return False, ""


def _clean(text: str) -> str:
    return text.strip().lstrip(",.;:!?-–— ").strip()
