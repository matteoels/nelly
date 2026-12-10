def test_pairing_flow(admin, nelly):
    with admin.websocket_connect("/ws/hub") as ws:
        ws.send_json({"type": "hello", "hub_id": "hub-salon", "version": "0.0.0-test"})
        msg = ws.receive_json()
        assert msg["type"] == "pairing"
        code = msg["code"]
        hubs = admin.get("/api/admin/hubs").json()
        assert hubs[0]["pairing_code"] == code and hubs[0]["status"] == "pending"

        r = admin.post("/api/admin/hubs/hub-salon/approve", json={"name": "Salon", "room": "salon"})
        assert r.status_code == 200
        paired = ws.receive_json()
        assert paired["type"] == "paired"
        token = paired["token"]
        welcome = ws.receive_json()
        assert welcome["type"] == "welcome"
        assert welcome["hub"]["room"] == "salon"

    # Reconnexion avec le jeton : accueil direct.
    with admin.websocket_connect("/ws/hub") as ws:
        ws.send_json({"type": "hello", "hub_id": "hub-salon", "token": token, "version": "0.0.0-test"})
        assert ws.receive_json()["type"] == "welcome"
        assert nelly.hubs.online("hub-salon")
        assert nelly.hubs.resolve("salon") == ["hub-salon"]
        assert nelly.hubs.resolve("all") == ["hub-salon"]

    # Mauvais jeton : retour à l'appairage.
    with admin.websocket_connect("/ws/hub") as ws:
        ws.send_json({"type": "hello", "hub_id": "hub-salon", "token": "faux"})
        assert ws.receive_json()["type"] == "pairing"


def test_invalid_hello_closes(client):
    with client.websocket_connect("/ws/hub") as ws:
        ws.send_json({"type": "hello", "hub_id": "x"})
        msg = ws.receive()
        assert msg["type"] == "websocket.close"
