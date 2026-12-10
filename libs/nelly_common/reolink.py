"""Client asynchrone minimal pour les caméras Reolink (API HTTP).

Fonctionne avec la plupart des caméras et NVR Reolink récents :
- connexion par jeton (cmd=Login)
- capture d'image (cmd=Snap)
- détection IA de personnes (cmd=GetAiState) avec repli sur la détection
  de mouvement (cmd=GetMdState) pour les modèles sans IA.

Les caméras utilisent un certificat auto-signé : la vérification TLS est
désactivée pour elles uniquement (réseau local).
"""
from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger("nelly.reolink")


class ReolinkError(Exception):
    pass


@dataclass
class DetectionState:
    person: bool
    motion: bool
    ai_supported: bool


class ReolinkCamera:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        port: int | None = None,
        use_https: bool = False,
        channel: int = 0,
        timeout: float = 8.0,
    ) -> None:
        scheme = "https" if use_https else "http"
        port_part = f":{port}" if port else ""
        self.host = host
        self.base = f"{scheme}://{host}{port_part}/cgi-bin/api.cgi"
        self.username = username
        self.password = password
        self.channel = int(channel or 0)
        self._client = httpx.AsyncClient(verify=False, timeout=timeout)
        self._token: str | None = None
        self._token_exp = 0.0
        self.ai_supported: bool | None = None

    async def close(self) -> None:
        try:
            if self._token:
                await self._client.post(
                    self.base,
                    params={"cmd": "Logout", "token": self._token},
                    json=[{"cmd": "Logout", "param": {}}],
                )
        except Exception:
            pass
        await self._client.aclose()

    # ------------------------------------------------------------------ auth
    async def _login(self) -> None:
        body = [
            {
                "cmd": "Login",
                "param": {
                    "User": {
                        "Version": "0",
                        "userName": self.username,
                        "password": self.password,
                    }
                },
            }
        ]
        r = await self._client.post(self.base, params={"cmd": "Login"}, json=body)
        r.raise_for_status()
        item = _first(r.json())
        if item.get("code") != 0:
            raise ReolinkError(f"Connexion refusée par la caméra {self.host}: {item.get('error')}")
        tok = item["value"]["Token"]
        self._token = tok["name"]
        self._token_exp = time.time() + int(tok.get("leaseTime", 3600)) - 60

    async def _ensure_token(self) -> None:
        if not self._token or time.time() > self._token_exp:
            await self._login()

    async def cmd(self, cmd: str, param: dict | None = None, action: int = 0, _retry: bool = True) -> dict:
        await self._ensure_token()
        body = [{"cmd": cmd, "action": action, "param": param or {}}]
        r = await self._client.post(self.base, params={"cmd": cmd, "token": self._token}, json=body)
        r.raise_for_status()
        item = _first(r.json())
        if item.get("code") != 0:
            if _retry:
                # Jeton expiré ou invalidé par la caméra : on se reconnecte une fois.
                self._token = None
                return await self.cmd(cmd, param, action, _retry=False)
            raise ReolinkError(f"{cmd} a échoué sur {self.host}: {item.get('error')}")
        return item.get("value", {}) or {}

    # -------------------------------------------------------------- features
    async def snapshot(self) -> bytes:
        """Retourne une image JPEG de la caméra."""
        await self._ensure_token()
        params = {"cmd": "Snap", "channel": self.channel, "rs": secrets.token_hex(6), "token": self._token}
        r = await self._client.get(self.base, params=params)
        if r.status_code == 200 and r.content[:2] == b"\xff\xd8":
            return r.content
        # Certains firmwares n'acceptent que user/password pour Snap.
        params = {
            "cmd": "Snap",
            "channel": self.channel,
            "rs": secrets.token_hex(6),
            "user": self.username,
            "password": self.password,
        }
        r = await self._client.get(self.base, params=params)
        if r.status_code == 200 and r.content[:2] == b"\xff\xd8":
            return r.content
        self._token = None
        raise ReolinkError(f"Impossible d'obtenir une image de {self.host} (HTTP {r.status_code})")

    async def device_info(self) -> dict:
        value = await self.cmd("GetDevInfo")
        return value.get("DevInfo", value)

    async def detection_state(self) -> DetectionState:
        """Personne détectée (IA) et/ou mouvement en ce moment."""
        person = False
        if self.ai_supported is not False:
            try:
                value = await self.cmd("GetAiState", {"channel": self.channel})
                people = value.get("people") or {}
                if people.get("support") in (1, True):
                    self.ai_supported = True
                    person = people.get("alarm_state") in (1, True)
                    return DetectionState(person=person, motion=person, ai_supported=True)
                self.ai_supported = False
            except ReolinkError:
                self.ai_supported = False
        value = await self.cmd("GetMdState", {"channel": self.channel})
        motion = bool(value.get("state"))
        return DetectionState(person=False, motion=motion, ai_supported=False)


def _first(data) -> dict:
    if isinstance(data, list) and data:
        return data[0]
    if isinstance(data, dict):
        return data
    raise ReolinkError("Réponse inattendue de la caméra")
