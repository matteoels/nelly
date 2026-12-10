"""Chaîne vocale complète, pour chaque hub :

  micro du hub → découpage en phrases (VAD) → « Nelly » ? → arbitrage entre
  hubs (celui qui a le mieux entendu) → transcription → assistant → voix.

Les modèles sont chargés en arrière-plan au démarrage (le premier lancement
télécharge environ 1 Go de modèles, une seule fois).
"""
from __future__ import annotations

import asyncio
import base64
import difflib
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..users import normalize
from .audio import Segmenter, duration_seconds, speech_level_dbfs
from .engines import STT, TTS, SpeakerID
from .wakeword import WakeMatcher

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App

log = logging.getLogger("nelly.voice")

ARBITRATION_WINDOW = 0.5  # secondes pour recevoir le même « Nelly » d'autres hubs
SAME_UTTERANCE = 2.0  # deux détections à moins de 2 s d'écart = la même phrase
WAKE_HEAD_SECONDS = 2.5
ENROLL_PHRASES = [
    "Bonjour Nelly, je m'appelle {name} et j'habite ici.",
    "Le soleil se lève sur la mer, et les oiseaux chantent dans le jardin.",
    "Pourrais-tu allumer la lumière du salon et mettre un peu de musique ?",
    "Un, deux, trois, quatre, cinq, six, sept, huit, neuf, dix.",
]


@dataclass
class HubSession:
    hub_id: str
    segmenter: Segmenter
    awaiting_until: float = 0.0
    muted_until: float = 0.0
    follow_up_pending: bool = False
    enroll: dict[str, Any] | None = None


@dataclass
class WakeCandidate:
    hub_id: str
    level: float
    remainder: str
    pcm: bytes
    ended_at: float


@dataclass
class Status:
    stt: str = "arrêté"
    tts: str = "arrêté"
    speaker_id: str = "arrêté"
    tts_label: str = ""
    tts_warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "stt": self.stt, "tts": self.tts, "tts_voice": self.tts_label, "tts_warnings": self.tts_warnings[-3:],
            "speaker_id": self.speaker_id, "errors": self.errors[-5:],
        }


class VoiceManager:
    def __init__(self, app: "App") -> None:
        self.app = app
        self.sessions: dict[str, HubSession] = {}
        self._status = Status()
        self.stt: STT | None = None
        self.wake_stt: STT | None = None
        self.tts: TTS | None = None
        self.speaker: SpeakerID | None = None
        self._pending: list[WakeCandidate] = []
        self._decider: asyncio.Task | None = None
        self._recent_winners: list[WakeCandidate] = []
        self._timeouts: dict[str, asyncio.Task] = {}

    # --------------------------------------------------------------- status
    @property
    def status(self) -> dict[str, Any]:
        return self._status.as_dict()

    @property
    def ready(self) -> bool:
        return self._status.stt == "prêt"

    @property
    def tts_ready(self) -> bool:
        return self._status.tts == "prêt"

    @property
    def speaker_id_ready(self) -> bool:
        return self._status.speaker_id == "prêt"

    def _matcher(self) -> WakeMatcher:
        s = self.app.settings
        return WakeMatcher(s.get("wake_words"), float(s.get("wake_sensitivity")))

    # -------------------------------------------------------------- loading
    def start(self) -> None:
        asyncio.create_task(self.load_models())

    async def load_models(self) -> None:
        s = self.app.settings
        models = self.app.config.path("models")
        threads = int(s.get("stt_threads"))
        self._status.stt = "chargement"
        try:
            self.stt = STT(s.get("stt_model"), models / "whisper", threads)
            await asyncio.to_thread(self.stt.load)
            if s.get("wake_stt_model") and s.get("wake_stt_model") != s.get("stt_model"):
                self.wake_stt = STT(s.get("wake_stt_model"), models / "whisper", threads)
                await asyncio.to_thread(self.wake_stt.load)
            else:
                self.wake_stt = self.stt
            self._status.stt = "prêt"
        except Exception as exc:
            log.exception("Transcription indisponible")
            self._status.stt = "erreur"
            self._status.errors.append(f"Transcription : {exc}")

        await self.load_tts(announce=False)

        if s.get("voice_id_enabled"):
            self._status.speaker_id = "chargement"
            try:
                self.speaker = SpeakerID(models / "speechbrain", self.app.config.path("voices"))
                await asyncio.to_thread(self.speaker.load)
                self._status.speaker_id = "prêt"
            except Exception as exc:
                log.warning("Reconnaissance vocale indisponible : %s", exc)
                self._status.speaker_id = "indisponible"
                self._status.errors.append(f"Reconnaissance vocale : {exc}")
        else:
            self._status.speaker_id = "désactivé"
        await self.app.events.emit("voice.status", self.status)
        await self.app.hubs.broadcast({"type": "voice_ready", "ready": self.ready})

    async def load_tts(self, announce: bool = True) -> None:
        """(Re)charge seulement la synthèse vocale (changement de moteur, de voix ou de qualité)."""
        s = self.app.settings
        models = self.app.config.path("models")
        self._status.tts = "chargement"
        try:
            tts = TTS(
                s.get("tts_voice"),
                models / "piper",
                engine=s.get("tts_engine"),
                pocket_voice=s.get("tts_pocket_voice"),
                quality=s.get("tts_quality"),
                elevenlabs={
                    "api_key": s.get("elevenlabs_api_key"),
                    "voice_id": s.get("elevenlabs_voice_id"),
                    "model": s.get("elevenlabs_model"),
                },
                cache_dir=self.app.config.path("tts-cache"),
            )
            await asyncio.to_thread(tts.load)
            self.tts = tts
            self._status.tts = "prêt"
            self._status.tts_label = tts.label
            self._status.tts_warnings = list(tts.warnings)
            self._status.errors.extend(f"Synthèse vocale : {w}" for w in tts.warnings)
        except Exception as exc:
            log.exception("Synthèse vocale indisponible (les hubs utiliseront leur voix intégrée)")
            self._status.tts = "erreur"
            self._status.errors.append(f"Synthèse vocale : {exc}")
        if announce:
            await self.app.events.emit("voice.status", self.status)

    def voice_params(self) -> dict[str, Any]:
        s = self.app.settings
        return {
            "speed": float(s.get("tts_speed") or 1.0),
            "effect": str(s.get("tts_effect") or "aucun"),
            "amount": float(s.get("tts_effect_amount") or 0.0),
        }

    # ------------------------------------------------------------ sessions
    def _session(self, hub_id: str) -> HubSession:
        sess = self.sessions.get(hub_id)
        if sess is None:
            aggr = int(self.app.settings.get("vad_aggressiveness"))
            sess = HubSession(hub_id, Segmenter(aggressiveness=aggr))
            self.sessions[hub_id] = sess
        return sess

    def drop(self, hub_id: str) -> None:
        self.sessions.pop(hub_id, None)

    def feed(self, hub_id: str, data: bytes) -> None:
        sess = self._session(hub_id)
        if time.time() < sess.muted_until:
            sess.segmenter.reset()  # Nelly parle : on ne s'écoute pas soi-même
            return
        for pcm in sess.segmenter.feed(data):
            asyncio.create_task(self._on_segment(sess, pcm, time.time()))

    def mark_speaking(self, hub_id: str, seconds: float, follow_up: bool = False) -> None:
        sess = self._session(hub_id)
        # Les phrases sont mises en file sur le hub : la durée s'ajoute à ce qui est déjà en cours.
        sess.muted_until = max(sess.muted_until, time.time()) + seconds + 0.6
        sess.segmenter.reset()
        sess.follow_up_pending = follow_up
        if follow_up:
            # Si le hub ne signale pas la fin de lecture, on ouvre l'écoute quand même.
            self._schedule(hub_id, sess.muted_until - time.time() + 0.2, self._open_follow_up)

    def playback_done(self, hub_id: str) -> None:
        sess = self._session(hub_id)
        sess.muted_until = time.time() + 0.3
        sess.segmenter.reset()
        if sess.follow_up_pending:
            asyncio.create_task(self._open_follow_up(hub_id))
        else:
            asyncio.create_task(self.app.hubs.set_state(hub_id, "idle"))

    async def _open_follow_up(self, hub_id: str) -> None:
        sess = self._session(hub_id)
        if not sess.follow_up_pending:
            return
        sess.follow_up_pending = False
        await self._listen(hub_id, sound=False)

    def _schedule(self, hub_id: str, delay: float, fn) -> None:
        old = self._timeouts.pop(hub_id, None)
        if old:
            old.cancel()

        async def runner() -> None:
            await asyncio.sleep(delay)
            await fn(hub_id)

        self._timeouts[hub_id] = asyncio.create_task(runner())

    async def _listen(self, hub_id: str, sound: bool = True) -> None:
        """Ouvre l'écoute d'une requête sans mot d'activation."""
        sess = self._session(hub_id)
        timeout = float(self.app.settings.get("listen_timeout_seconds"))
        sess.awaiting_until = time.time() + timeout
        sess.segmenter.reset()
        if sound:
            await self.app.hubs.send(hub_id, {"type": "sound", "name": "listen", "volume": 0.5})
        await self.app.hubs.set_state(hub_id, "listening")
        self._schedule(hub_id, timeout + 0.5, self._listen_timeout)

    async def _listen_timeout(self, hub_id: str) -> None:
        sess = self._session(hub_id)
        if sess.awaiting_until and time.time() >= sess.awaiting_until and not sess.segmenter.triggered:
            sess.awaiting_until = 0
            await self.app.hubs.set_state(hub_id, "idle")
        elif sess.awaiting_until and sess.segmenter.triggered:
            # La personne est en train de parler : on attend la fin de la phrase.
            self._schedule(hub_id, 1.0, self._listen_timeout)

    async def start_listening(self, hub_id: str) -> None:
        """Bouton « parler » touché sur la tablette."""
        await self._listen(hub_id)

    def cancel_listening(self, hub_id: str) -> None:
        sess = self._session(hub_id)
        sess.awaiting_until = 0
        sess.follow_up_pending = False

    # ----------------------------------------------------------- pipeline
    async def _transcribe(self, pcm: bytes, wake: bool = False, max_seconds: float | None = None) -> str:
        engine = self.wake_stt if wake else self.stt
        if engine is None or engine.model is None:
            return ""
        language = str(self.app.settings.get("language") or "fr")
        return await asyncio.to_thread(engine.transcribe, pcm, language, max_seconds, wake)

    async def _on_segment(self, sess: HubSession, pcm: bytes, ended_at: float) -> None:
        try:
            if not self.ready:
                return
            level = speech_level_dbfs(pcm)
            if sess.enroll:
                await self._enroll_segment(sess, pcm)
                return
            # 1) On attendait une requête (après « Nelly » seul, bouton, ou question de Nelly).
            if sess.awaiting_until and ended_at - duration_seconds(pcm) <= sess.awaiting_until:
                sess.awaiting_until = 0
                await self.app.hubs.set_state(sess.hub_id, "thinking")
                text = await self._transcribe(pcm)
                if not text:
                    await self.app.hubs.set_state(sess.hub_id, "idle")
                    return
                matched, remainder = self._matcher().match(text)
                await self.app.assistant.handle(
                    sess.hub_id, remainder if matched and remainder else text, pcm=pcm, level_db=level
                )
                return
            # 2) Sinon on cherche « Nelly » au début de la phrase (transcription rapide).
            head = await self._transcribe(pcm, wake=True, max_seconds=WAKE_HEAD_SECONDS)
            matched, head_rest = self._matcher().match(head)
            if not matched:
                return
            if duration_seconds(pcm) > WAKE_HEAD_SECONDS or self.wake_stt is not self.stt:
                full = await self._transcribe(pcm)
                ok, remainder = self._matcher().match(full)
                if not ok:
                    remainder = full.split(" ", 1)[1] if " " in full else ""
            else:
                remainder = head_rest
            await self._submit(WakeCandidate(sess.hub_id, level, remainder, pcm, ended_at))
        except Exception:
            log.exception("Erreur dans la chaîne vocale du hub %s", sess.hub_id)

    @staticmethod
    def _same_utterance(a: WakeCandidate, b: WakeCandidate) -> bool:
        """Deux hubs ont-ils entendu LA MÊME phrase (une personne) ou deux phrases différentes
        (deux personnes dans deux pièces) ? On compare le moment et ce qui a été compris."""
        if a.hub_id == b.hub_id or abs(a.ended_at - b.ended_at) >= SAME_UTTERANCE:
            return False
        ta, tb = normalize(a.remainder), normalize(b.remainder)
        if not ta and not tb:
            return True  # « Nelly » seul des deux côtés : on ne peut pas distinguer
        if not ta or not tb:
            return False
        return difflib.SequenceMatcher(None, ta, tb).ratio() >= 0.6

    async def _submit(self, cand: WakeCandidate) -> None:
        now = time.time()
        self._recent_winners = [w for w in self._recent_winners if now - w.ended_at < 10]
        if any(self._same_utterance(w, cand) for w in self._recent_winners):
            return  # un autre hub a déjà pris cette phrase
        self._pending.append(cand)
        if self._decider is None:
            self._decider = asyncio.create_task(self._decide())

    async def _decide(self) -> None:
        await asyncio.sleep(ARBITRATION_WINDOW)
        candidates, self._pending, self._decider = self._pending, [], None
        # On regroupe les détections par phrase : une phrase entendue par plusieurs hubs forme
        # un groupe (le hub qui l'a entendue le plus fort répond) ; deux personnes qui parlent
        # en même temps dans deux pièces forment deux groupes, traités en parallèle.
        groups: list[list[WakeCandidate]] = []
        for cand in sorted(candidates, key=lambda c: c.level, reverse=True):
            for group in groups:
                if self._same_utterance(group[0], cand):
                    group.append(cand)
                    break
            else:
                groups.append([cand])
        await asyncio.gather(*(self._answer(group) for group in groups))

    async def _answer(self, group: list[WakeCandidate]) -> None:
        winner = group[0]
        self._recent_winners.append(winner)
        if len(group) > 1:
            log.info("« Nelly » entendu par %d hubs, %s répond (%.1f dB)", len(group), winner.hub_id, winner.level)
        await self.app.events.emit("voice.wake", {"hub": winner.hub_id, "level": round(winner.level, 1), "heard_by": len(group)})
        letters = sum(c.isalpha() for c in winner.remainder)
        if letters >= 3:
            await self.app.hubs.send(winner.hub_id, {"type": "sound", "name": "listen", "volume": 0.4})
            await self.app.assistant.handle(winner.hub_id, winner.remainder, pcm=winner.pcm, level_db=winner.level)
        else:
            await self._listen(winner.hub_id)

    # ------------------------------------------------------------ speaking
    async def synthesize_b64(self, text: str, **overrides: Any) -> tuple[str, float]:
        assert self.tts is not None
        params = {**self.voice_params(), **{k: v for k, v in overrides.items() if v is not None}}
        wav, duration = await asyncio.to_thread(
            self.tts.synthesize, text, params["speed"], params["effect"], params["amount"]
        )
        return base64.b64encode(wav).decode(), duration

    async def identify_speaker(self, pcm: bytes) -> tuple[str | None, float]:
        if not self.speaker:
            return None, 0.0
        return await asyncio.to_thread(self.speaker.identify, pcm)

    # ----------------------------------------------------------- enrollment
    async def start_enrollment(self, user_id: str, hub_id: str) -> None:
        user = self.app.users.get(user_id) or {"name": user_id}
        sess = self._session(hub_id)
        phrases = [p.format(name=user["name"]) for p in ENROLL_PHRASES]
        sess.enroll = {"user_id": user_id, "phrases": phrases, "samples": [], "started": time.time()}
        await self.app.speech.say(
            f"D'accord {user['name']}. Lis à voix normale les phrases qui s'affichent à l'écran, une par une.", [hub_id]
        )
        await self._show_enroll_phrase(sess)

    async def _show_enroll_phrase(self, sess: HubSession) -> None:
        enroll = sess.enroll or {}
        index = len(enroll.get("samples", []))
        await self.app.hubs.send(
            sess.hub_id,
            {
                "type": "display",
                "view": "enroll",
                "data": {"phrase": enroll["phrases"][index], "step": index + 1, "total": len(enroll["phrases"])},
                "duration": 0,
            },
        )

    async def _enroll_segment(self, sess: HubSession, pcm: bytes) -> None:
        enroll = sess.enroll
        assert enroll is not None
        if time.time() - enroll["started"] > 300:
            sess.enroll = None
            await self.app.hubs.send(sess.hub_id, {"type": "display", "view": "clear"})
            return
        if duration_seconds(pcm) < 1.5:
            return
        enroll["samples"].append(pcm)
        if len(enroll["samples"]) < len(enroll["phrases"]):
            await self.app.hubs.send(sess.hub_id, {"type": "sound", "name": "success", "volume": 0.4})
            await self._show_enroll_phrase(sess)
            return
        sess.enroll = None
        await self.app.hubs.send(sess.hub_id, {"type": "display", "view": "clear"})
        try:
            assert self.speaker is not None
            await asyncio.to_thread(self.speaker.enroll, enroll["user_id"], enroll["samples"])
            user = self.app.users.get(enroll["user_id"]) or {"name": ""}
            await self.app.speech.say(f"C'est noté, je reconnaîtrai ta voix, {user['name']}.", [sess.hub_id])
            await self.app.events.emit("voice.enrolled", {"user": enroll["user_id"]})
        except Exception as exc:
            log.exception("Enregistrement de la voix impossible")
            await self.app.speech.say(f"Désolée, je n'ai pas réussi à enregistrer ta voix. {exc}", [sess.hub_id])

    async def enroll_from_samples(self, user_id: str, samples: list[bytes]) -> bool:
        """Crée l'empreinte vocale à partir de phrases déjà dites (ex : un invité qui vient de se présenter)."""
        usable = [s for s in samples if duration_seconds(s) >= 1.2]
        if not self.speaker or not self.speaker_id_ready or len(usable) < 2:
            return False
        await asyncio.to_thread(self.speaker.enroll, user_id, usable)
        await self.app.events.emit("voice.enrolled", {"user": user_id, "samples": len(usable)})
        return True

    def forget_voice(self, user_id: str) -> None:
        if self.speaker:
            self.speaker.forget(user_id)
        else:
            path = self.app.config.path("voices") / f"{user_id}.npy"
            if path.exists():
                path.unlink()

    def enrolled_voices(self) -> list[str]:
        if self.speaker:
            return self.speaker.enrolled()
        return [p.stem for p in self.app.config.path("voices").glob("*.npy")]
