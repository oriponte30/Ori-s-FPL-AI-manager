"""Alert destinations (email / WhatsApp), the deadline alert, and the saved plan store."""
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

from core import alerts, auth, notify, team, user_store
from tests import fake_env
from tests.fake_env import UT


@pytest.fixture()
def tg():
    notify.TEST_OUTBOX = []
    yield notify
    notify.TEST_OUTBOX = None


def _data(out):
    return team.load_user_team(2783195, out.df, out.next_gw)


def test_destination_is_email_or_whatsapp():
    assert notify.parse_destination("  Me@Example.com ") == ("email", "me@example.com")
    assert notify.parse_destination("054-123 4567") == ("whatsapp", "+972541234567")
    assert notify.parse_destination("+44 7700 900123")[0] == "whatsapp"
    for bad in ("", "nonsense@", "12"):
        with pytest.raises(notify.NotifyError):
            notify.parse_destination(bad)


def test_deliver_routes_by_destination(tg):
    notify.deliver("a@b.co", "hi", subject="s")
    notify.deliver("+972541234567", "yo")
    assert [(c, to) for c, to, _ in notify.TEST_OUTBOX] == [("email", "a@b.co"), ("whatsapp", "+972541234567")]


def test_store_roundtrips_destination_plan_and_alert_log():
    u = auth.create_user("tg-store@example.com", "a-good-password1", "123")
    assert user_store.get_alert_to(u.id) is None
    user_store.set_alert_to(u.id, "+972541234567")
    assert user_store.get_alert_to(u.id) == "+972541234567"
    assert any(x["id"] == u.id and x["to"] == "+972541234567" for x in user_store.alert_users())
    user_store.set_alert_to(u.id, None)
    assert user_store.get_alert_to(u.id) is None
    plan = {9: {"out": [1], "in": [2]}}
    user_store.save_plan(u.id, plan, {"1": 100.0})
    assert user_store.load_plan(u.id) == (plan, {"1": 100.0})
    user_store.save_plan(u.id, {}, {})
    assert user_store.load_plan(u.id) == ({}, {})
    user_store.clear_plan(u.id)
    assert not user_store.alert_sent(u.id, 5, "3h")
    user_store.mark_alert(u.id, 5, "3h")
    user_store.mark_alert(u.id, 5, "3h")                              # idempotent
    assert user_store.alert_sent(u.id, 5, "3h") and not user_store.alert_sent(u.id, 5, "24h")


def test_due_kind_windows():
    assert alerts.due_kind(26) == "24h" and alerts.due_kind(4.5) == "24h"
    assert alerts.due_kind(3.9) == "3h" and alerts.due_kind(0.2) == "3h"
    assert alerts.due_kind(40) is None and alerts.due_kind(-1) is None and alerts.due_kind(0) is None


def test_analyze_and_format(out):
    an = alerts.analyze(out, _data(out))
    assert an["verdict"]["kind"] in ("go", "roll") and an["captain"]["best"]
    msg = alerts.format_message(out, an, 3.0, "https://example.app")
    assert f"GW{out.next_gw} deadline in 3h" in msg and "👑 Captain:" in msg and "https://example.app" in msg
    assert ("Roll your free transfer" in msg) or ("Make " in msg)


def test_run_sends_once_per_kind_and_gameweek(out, tg):
    u = auth.create_user("alert-me@example.com", "a-good-password1", "2783195")
    soon = datetime.now(timezone.utc) + timedelta(hours=3)
    o = dataclasses.replace(out, deadline=soon)
    users = [{"id": u.id, "team_id": "2783195", "to": "555@x.co", "email": u.email}]
    log = alerts.run(o, users, notify.deliver_alert, loader=lambda tid: _data(out))
    assert log == [f"sent 3h alert to user {u.id}"] and len(notify.TEST_OUTBOX) == 1
    assert notify.TEST_OUTBOX[0][:2] == ("email", "555@x.co")
    assert alerts.run(o, users, notify.deliver_alert, loader=lambda tid: _data(out)) == []        # not twice
    far = dataclasses.replace(out, deadline=datetime.now(timezone.utc) + timedelta(hours=100))
    assert alerts.run(far, users, notify.deliver_alert) == ["no alert due"]


def test_a_failing_user_does_not_stop_the_others(out, tg):
    a = auth.create_user("alert-a@example.com", "a-good-password1", "1")
    b = auth.create_user("alert-b@example.com", "a-good-password1", "2")
    o = dataclasses.replace(out, deadline=datetime.now(timezone.utc) + timedelta(hours=2))
    users = [{"id": a.id, "team_id": "1", "to": "1@x.co"}, {"id": b.id, "team_id": "2", "to": "2@x.co"}]

    def loader(tid):
        if tid == "1":
            raise RuntimeError("team is private")
        return _data(out)

    log = alerts.run(o, users, notify.deliver_alert, loader=loader)
    assert any("warning personalized analysis failed for user" in l for l in log) and any("sent 3h" in l for l in log)
    assert [to for _, to, _ in notify.TEST_OUTBOX] == ["1@x.co", "2@x.co"]  # generic fallback still lands
