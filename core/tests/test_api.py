def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_admin_requires_login(client):
    assert client.get("/api/admin/status").status_code == 401


def test_login_and_status(admin):
    r = admin.get("/api/admin/status")
    assert r.status_code == 200
    data = r.json()
    assert data["api_key_set"] is False
    assert data["hubs"] == []


def test_wrong_password(client):
    assert client.post("/api/auth/login", json={"password": "faux"}).status_code == 401


def test_settings_roundtrip_hides_secrets(admin, nelly):
    r = admin.put("/api/admin/settings", json={"anthropic_api_key": "sk-test-123", "home_name": "chez Matteo", "inconnu": 1})
    assert r.status_code == 200
    s = admin.get("/api/admin/settings").json()
    assert s["anthropic_api_key"] == "********"
    assert s["home_name"] == "chez Matteo"
    assert "inconnu" not in s
    assert nelly.settings.get("anthropic_api_key") == "sk-test-123"
    # La valeur masquée renvoyée par le panneau ne doit pas écraser la clé.
    admin.put("/api/admin/settings", json={"anthropic_api_key": "********"})
    assert nelly.settings.get("anthropic_api_key") == "sk-test-123"


def test_pages_have_version(client):
    hub = client.get("/hub/")
    assert hub.status_code == 200
    assert "__NELLY_VERSION__" not in hub.text
    assert client.get("/admin/").status_code == 200
    assert client.get("/hub/static/hub.js").status_code == 200
    assert client.get("/hub/manifest.webmanifest").status_code == 200


def test_users_crud(admin):
    r = admin.post("/api/admin/users", json={"name": "Matteo", "role": "admin"})
    assert r.status_code == 200
    user = r.json()
    assert user["id"] == "matteo"
    assert user["ntfy_topic"].startswith("nelly-matteo-")
    r = admin.put("/api/admin/users/matteo", json={"aliases": ["Mat"], "presence_source": "ping:192.168.1.20"})
    assert r.json()["aliases"] == ["Mat"]
    assert len(admin.get("/api/admin/users").json()) == 1
    assert admin.delete("/api/admin/users/matteo").status_code == 200
    assert admin.get("/api/admin/users").json() == []


def test_cameras_password_encrypted(admin, nelly):
    r = admin.post("/api/admin/cameras", json={"name": "Entrée", "room": "entrée", "host": "192.168.1.50", "password": "secret", "is_entrance": True})
    assert r.status_code == 200
    cam = r.json()
    assert cam["password"] == "********"
    raw = nelly.db.one("SELECT password FROM cameras WHERE id = ?", (cam["id"],))
    assert raw["password"].startswith("enc:")
    assert nelly.cameras.get(cam["id"], include_password=True)["password"] == "secret"


def test_internal_requires_token(client, nelly):
    assert client.get("/api/internal/vision/config").status_code == 403
    r = client.get("/api/internal/vision/config", headers={"x-nelly-internal": nelly.config.internal_token})
    assert r.status_code == 200


def test_updates_request_file(admin, nelly):
    r = admin.post("/api/admin/updates", json={"action": "check"})
    assert r.status_code == 200
    assert (nelly.config.data_dir / "updater" / "request.json").exists()
    assert (nelly.config.data_dir / "updater" / "settings.json").exists()
