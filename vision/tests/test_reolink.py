"""Client Reolink testé contre une fausse caméra (aucun matériel nécessaire)."""
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "libs"))

from nelly_common.reolink import ReolinkCamera  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0fakejpeg"


def fake_camera(ai_support=1, person=1):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        cmd = request.url.params.get("cmd")
        calls.append(cmd)
        if cmd == "Login":
            body = json.loads(request.content)
            ok = body[0]["param"]["User"]["password"] == "secret"
            if not ok:
                return httpx.Response(200, json=[{"cmd": "Login", "code": 1, "error": {"rspCode": -7, "detail": "login failed"}}])
            return httpx.Response(200, json=[{"cmd": "Login", "code": 0, "value": {"Token": {"leaseTime": 3600, "name": "tok123"}}}])
        assert request.url.params.get("token") == "tok123"
        if cmd == "Snap":
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        if cmd == "GetAiState":
            return httpx.Response(200, json=[{"cmd": "GetAiState", "code": 0, "value": {
                "channel": 0, "people": {"alarm_state": person, "support": ai_support}, "vehicle": {"alarm_state": 0, "support": 1}}}])
        if cmd == "GetMdState":
            return httpx.Response(200, json=[{"cmd": "GetMdState", "code": 0, "value": {"state": 1}}])
        if cmd == "GetDevInfo":
            return httpx.Response(200, json=[{"cmd": "GetDevInfo", "code": 0, "value": {"DevInfo": {"model": "RLC-810A", "name": "Entrée"}}}])
        return httpx.Response(404)

    return handler, calls


def make(handler, password="secret"):
    cam = ReolinkCamera("192.168.1.50", "admin", password)
    cam._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return cam


def test_snapshot_and_ai():
    handler, calls = fake_camera()
    cam = make(handler)

    async def go():
        assert await cam.snapshot() == JPEG
        state = await cam.detection_state()
        assert state.person and state.ai_supported
        info = await cam.device_info()
        assert info["model"] == "RLC-810A"

    asyncio.run(go())
    assert calls.count("Login") == 1  # le jeton est réutilisé


def test_motion_fallback_without_ai():
    handler, _ = fake_camera(ai_support=0, person=0)
    cam = make(handler)
    state = asyncio.run(cam.detection_state())
    assert not state.ai_supported and state.motion and not state.person


def test_bad_password():
    handler, _ = fake_camera()
    cam = make(handler, password="faux")
    try:
        asyncio.run(cam.snapshot())
    except Exception as exc:
        assert "refusée" in str(exc)
    else:
        raise AssertionError("erreur attendue")
