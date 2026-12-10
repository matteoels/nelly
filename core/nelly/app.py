"""Conteneur de tous les services de Nelly."""
from __future__ import annotations

import logging
import time

from .assistant import Assistant
from .automations import AutomationEngine
from .brain import Brain
from .config import Config
from .db import Database
from .events import EventBus
from .forms import FormManager
from .hubs import HubManager
from .identity import Identifier
from .integrations.cameras import CameraService
from .integrations.homeassistant import HomeAssistant
from .integrations.notify import Notifier
from .modules import ModuleRegistry
from .presence import PresenceTracker
from .security import SecretBox, Sessions, hash_password
from .settings import Settings
from .speech import Speech
from .users import Users

log = logging.getLogger("nelly")


class App:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.started_at = time.time()
        self.db = Database(config.db_path)
        self.box = SecretBox(config.secret)
        self.sessions = Sessions(config.secret)
        self.settings = Settings(self.db, self.box)
        self.events = EventBus(self.db)
        self.users = Users(self.db)
        self.hubs = HubManager(self)
        self.registry = ModuleRegistry(self)
        self.brain = Brain(self)
        self.speech = Speech(self)
        self.forms = FormManager(self)
        self.identity = Identifier(self)
        self.presence = PresenceTracker(self)
        self.automations = AutomationEngine(self)
        self.assistant = Assistant(self)
        self.notify = Notifier(self)
        self.ha = HomeAssistant(self)
        self.cameras = CameraService(self)
        self.voice = None
        if config.enable_voice:
            from .voice import VoiceManager

            self.voice = VoiceManager(self)
        self.vision_status: dict = {}
        self._init_admin_password()

    def _init_admin_password(self) -> None:
        if not self.settings.get("admin_password_hash") and self.config.admin_password:
            self.settings.set("admin_password_hash", hash_password(self.config.admin_password))
            log.info("Mot de passe admin initialisé depuis le fichier .env")

    async def start(self) -> None:
        self.registry.load()
        await self.registry.start()
        if self.config.enable_background:
            self.presence.start()
            self.automations.start()
            self.ha.start()
        if self.voice:
            self.voice.start()
        await self.events.emit("system.started", {"version": self.config.version})
        log.info("Nelly %s démarrée", self.config.version)

    async def stop(self) -> None:
        await self.presence.stop()
        await self.automations.stop()
        await self.ha.stop()
        await self.cameras.close()
        self.db.close()
