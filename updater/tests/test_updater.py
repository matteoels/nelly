import datetime as dt
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def load(tmp_path, monkeypatch):
    monkeypatch.setenv("NELLY_DIR", str(tmp_path))
    import updater.main as m

    return importlib.reload(m)


def test_versions(tmp_path, monkeypatch):
    m = load(tmp_path, monkeypatch)
    assert m.newer("0.2.0", "0.1.9")
    assert m.newer("1.0.0", "1.0.0-beta.2")
    assert not m.newer("1.0.0-beta.2", "1.0.0")
    assert m.newer("v0.10.0", "0.9.0")


def test_env_roundtrip(tmp_path, monkeypatch):
    m = load(tmp_path, monkeypatch)
    (tmp_path / ".env").write_text("# commentaire\nNELLY_VERSION=0.1.0\nAUTRE=x\n")
    m.set_env({"NELLY_VERSION": "0.2.0", "NELLY_PREVIOUS_VERSION": "0.1.0"})
    env = m.read_env()
    assert env["NELLY_VERSION"] == "0.2.0" and env["NELLY_PREVIOUS_VERSION"] == "0.1.0" and env["AUTRE"] == "x"
    assert (tmp_path / ".env").read_text().startswith("# commentaire")


def test_window(tmp_path, monkeypatch):
    m = load(tmp_path, monkeypatch)
    assert m.in_window("03:00-05:00", dt.datetime(2026, 1, 1, 4, 0))
    assert not m.in_window("03:00-05:00", dt.datetime(2026, 1, 1, 12, 0))
    assert m.in_window("23:00-02:00", dt.datetime(2026, 1, 1, 1, 0))


def test_backup_and_restore(tmp_path, monkeypatch):
    m = load(tmp_path, monkeypatch)
    data = tmp_path / "data"
    (data / "models").mkdir(parents=True)
    (data / "models" / "gros.bin").write_text("x" * 100)
    (data / "nelly.db").write_text("version 1")
    up = m.Updater()
    backup = up.backup("0.1.0")
    (data / "nelly.db").write_text("version 2 cassée")
    up.restore(backup)
    assert (data / "nelly.db").read_text() == "version 1"
    import tarfile

    names = tarfile.open(backup).getnames()
    assert "data/nelly.db" in names and not any("models/" in n for n in names)
