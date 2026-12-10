import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "libs"))

from fastapi.testclient import TestClient  # noqa: E402

from nelly.config import load_config  # noqa: E402
from nelly.main import create_app  # noqa: E402

os.environ.setdefault("NELLY_VERSION", "0.0.0-test")


@pytest.fixture()
def config(tmp_path):
    return load_config(data_dir=tmp_path, enable_voice=False, enable_background=False, admin_password="motdepasse-test")


@pytest.fixture()
def client(config):
    app = create_app(config)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def admin(client):
    r = client.post("/api/auth/login", json={"password": "motdepasse-test"})
    assert r.status_code == 200, r.text
    return client


@pytest.fixture()
def nelly(client):
    return client.app.state.nelly
