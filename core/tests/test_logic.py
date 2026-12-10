import asyncio
import datetime as dt

from nelly.automations.logic import compare, render, time_between
from nelly.modules import Ctx
from nelly.voice.wakeword import WakeMatcher


def test_render_templates():
    data = {"event": {"user_name": "Matteo", "away_seconds": 3600}, "vars": {}}
    assert render("Bienvenue {event.user_name} !", data) == "Bienvenue Matteo !"
    assert render("{event.away_seconds}", data) == 3600
    assert render({"a": ["{event.user_name}"]}, data) == {"a": ["Matteo"]}
    assert render("{event.missing}", data) == ""


def test_compare():
    assert compare(3600, ">", 1800)
    assert compare("3600", ">", "1800")
    assert not compare(None, ">", 3)
    assert compare("Salon", "==", "salon")
    assert compare(5, "==", "5.0")
    assert compare("salon", "in", ["cuisine", "salon"])
    assert compare("bonjour tout le monde", "contains", "TOUT")


def test_time_between_wraps_midnight():
    assert time_between("22:00", "07:00", dt.datetime(2026, 1, 1, 23, 30))
    assert time_between("22:00", "07:00", dt.datetime(2026, 1, 1, 6, 59))
    assert not time_between("22:00", "07:00", dt.datetime(2026, 1, 1, 12, 0))
    assert time_between("07:00", "23:00", dt.datetime(2026, 1, 1, 12, 0))


def test_wake_word():
    m = WakeMatcher(["nelly"], 0.75)
    assert m.match("Nelly, allume la télé") == (True, "allume la télé")
    assert m.match("Hey Neli quelle heure est-il ?") == (True, "quelle heure est-il ?")
    assert m.match("Nellie.")[0]
    assert m.match("Dis Nelly") == (True, "")
    assert not m.match("La nouvelle voiture est belle")[0]
    assert not m.match("Elle est partie")[0]
    assert not m.match("Je pense que Nelly est là")[0]  # trop loin dans la phrase


def test_automation_event_runs(nelly):
    async def scenario():
        auto = nelly.automations.create(
            {
                "name": "Test",
                "trigger": {"event": "test.ping", "filter": {"room": "salon"}},
                "conditions": [{"type": "compare", "left": "{event.n}", "op": ">", "right": 1}],
                "actions": [{"action": "memory.remember", "args": {"text": "ping {event.n}", "about": "home"}}],
            },
            None,
        )
        await nelly.events.emit("test.ping", {"room": "cuisine", "n": 5})  # filtre non respecté
        await nelly.events.emit("test.ping", {"room": "salon", "n": 0})  # condition fausse
        await nelly.events.emit("test.ping", {"room": "Salon", "n": 2})
        await asyncio.sleep(0.3)
        return auto

    auto = asyncio.run(scenario())
    memories = [r["text"] for r in nelly.db.query("SELECT text FROM memories")]
    assert memories == ["ping 2"]
    assert nelly.automations.get(auto["id"])["run_count"] == 1


def test_automation_validation(nelly):
    errors = nelly.automations.validate({"name": "x", "trigger": {"time": "25h"}, "actions": [{"action": "inconnu.truc"}]})
    assert any("HH:MM" in e for e in errors)
    assert any("inconnu" in e for e in errors)


def test_registry_tools(nelly):
    ctx = Ctx(app=nelly, user={"id": "x", "role": "member"})
    names = {t["name"] for t in nelly.registry.tools_for(ctx)}
    assert "talk__speak" in names
    assert "display__show_camera" in names
    assert "automations__create" in names
    assert "device__reload" not in names  # réservé à l'hôte
    admin_ctx = Ctx(app=nelly, user={"id": "y", "role": "admin"})
    assert "device__reload" in {t["name"] for t in nelly.registry.tools_for(admin_ctx)}
