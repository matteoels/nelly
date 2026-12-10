"""Réglages modifiables depuis le panneau admin (stockés en base)."""
from __future__ import annotations

import json
import os
from typing import Any

from .db import Database
from .security import SecretBox

DEFAULTS: dict[str, Any] = {
    # Identité
    "home_name": "la maison",
    "assistant_name": "Nelly",
    "personality": (
        "Tu es chaleureuse, efficace et tu as un peu d'humour. "
        "Tes réponses sont dites à voix haute : fais court et naturel."
    ),
    "language": "fr",
    # IA
    "llm_provider": "anthropic",
    "anthropic_api_key": "",
    "model_main": "claude-sonnet-5-5",
    "model_fast": "claude-haiku-5-5",
    # IA « compatible OpenAI » (Gemini gratuit, Groq, OpenRouter, Ollama…) si llm_provider = "openai"
    "llm_base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "llm_api_key": "",
    "llm_model_main": "gemini-3.8-flash",
    "llm_model_fast": "",
    "max_tokens": 1024,
    "web_search": True,
    "conversation_timeout_minutes": 30,
    "history_messages": 20,
    # Voix
    "wake_words": ["nelly"],
    "wake_sensitivity": 0.75,
    "stt_model": "small",
    "wake_stt_model": "base",
    "stt_threads": 4,
    "tts_engine": "pocket",
    "elevenlabs_api_key": "",
    "elevenlabs_voice_id": "",
    "elevenlabs_model": "eleven_multilingual_v2",
    "tts_pocket_voice": "estelle",
    "tts_quality": "normale",
    "tts_effect": "vaisseau",
    "tts_effect_amount": 0.45,
    "tts_voice": "fr_FR-siwis-medium",
    "tts_speed": 1.0,
    "voice_id_enabled": True,
    "voice_id_threshold": 0.30,
    "listen_timeout_seconds": 8,
    "vad_aggressiveness": 2,
    # Volume et contexte
    "night_start": "22:00",
    "night_end": "07:00",
    "volume_day": 0.8,
    "volume_night": 0.35,
    "volume_whisper": 0.2,
    "whisper_db_threshold": -40.0,
    # Intégrations
    "ntfy_server": "https://ntfy.sh",
    "ha_url": "",
    "ha_token": "",
    # Présence
    "presence_away_minutes": 15,
    "greet_strangers": True,
    "stranger_cooldown_minutes": 30,
    "unknown_person_min_frames": 2,
    # Mises à jour
    "update_channel": "stable",
    "auto_update": True,
    "update_window": "03:00-05:00",
}

SECRET_KEYS = {"anthropic_api_key", "ha_token", "llm_api_key", "elevenlabs_api_key"}

# Valeurs pouvant être fournies par le fichier .env au premier démarrage.
ENV_SEEDS = {
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "home_name": "NELLY_HOME_NAME",
    "ha_url": "NELLY_HA_URL",
    "ha_token": "NELLY_HA_TOKEN",
}


class Settings:
    def __init__(self, db: Database, box: SecretBox) -> None:
        self.db = db
        self.box = box
        self._cache: dict[str, Any] = {}
        self._load()
        self._seed_from_env()

    def _load(self) -> None:
        for row in self.db.query("SELECT key, value FROM settings"):
            try:
                self._cache[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                self._cache[row["key"]] = row["value"]

    def _seed_from_env(self) -> None:
        for key, env in ENV_SEEDS.items():
            value = os.environ.get(env)
            if value and not self.get(key):
                self.set(key, value)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._cache:
            value = self._cache[key]
            if key in SECRET_KEYS and isinstance(value, str):
                return self.box.decrypt(value)
            return value
        if key in DEFAULTS:
            return DEFAULTS[key]
        return default

    def set(self, key: str, value: Any) -> None:
        stored = value
        if key in SECRET_KEYS and isinstance(value, str):
            stored = self.box.encrypt(value)
        self._cache[key] = stored
        self.db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(stored, ensure_ascii=False)),
        )

    def update(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            if key in SECRET_KEYS and (value is None or value == "********"):
                continue  # valeur masquée renvoyée par le panneau : on ne touche pas
            self.set(key, value)

    def public(self) -> dict[str, Any]:
        """Tous les réglages, secrets masqués (pour le panneau admin)."""
        out = {}
        for key in sorted(set(DEFAULTS) | set(self._cache)):
            value = self.get(key)
            if key in SECRET_KEYS:
                out[key] = "********" if value else ""
            else:
                out[key] = value
        return out
