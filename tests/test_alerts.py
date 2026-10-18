"""Telegram link, the deadline alert, and the saved plan store."""
import dataclasses
from datetime import datetime, timedelta, timezone

import pytest

from core import alerts, auth, team, telegram, user_store
from tests import fake_env
from tests.fake_env import UT


@pytest.fixture()
def tg():
    telegram.TEST_OUTBOX, telegram.TEST_UPDATES = [], []
    yield telegram
    telegram.TEST_OUTBOX = telegram.TEST_UPDATES = None


def _data(out):
    return team.load_user_team(2783195, out.df, out.next_gw)


def test_link_code_is_stable_per_account_and_differs_between_accounts():
    assert telegram.link_code(1) == telegram.link_code(1) and telegram.link_code(1) != telegram.link_code(2)
    assert telegram.link_code(1).startswith("FPL-")


def test_linking_finds_the_chat_that_sent_the_code(tg):
    code = telegram.link_code(7)
    tg.TEST_UPDATES = [{"message": {"text": "hello", "chat": {"id": 1}}},
                       {"message": {"text": f"/start {code.lower()}", "chat": {"id": 4242}}}]
    assert telegram.find_chat_for_code(code) == "4242"
    assert telegram.find_chat_for_code("FPL-NOPE0000") is None


def test_store_roundtrips_chat_plan_and_alert_log():
    u = auth.create_user("tg-store@example.com", "a-good-password1", "123")
    assert user_store.get_telegram(u.id) is None
    user_store.set_telegram(u.id, "999")
    assert user_store.get_telegram(u.id) == "999"
    assert any(x["id"] == u.id and x["chat"] == "999" for x in user_store.telegram_users())
    user_store.set_telegram(u.id, None)
    assert user_store.get_telegram(u.id) is None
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
    users = [{"id": u.id, "team_id": "2783195", "chat": "555", "email": u.email}]
    log = alerts.run(o, users, telegram.send, loader=lambda tid: _data(out))
    assert log == [f"sent 3h alert to user {u.id}"] and len(telegram.TEST_OUTBOX) == 1
    assert telegram.TEST_OUTBOX[0][0] == "555"
    assert alerts.run(o, users, telegram.send, loader=lambda tid: _data(out)) == []        # not twice
    far = dataclasses.replace(out, deadline=datetime.now(timezone.utc) + timedelta(hours=100))
    assert alerts.run(far, users, telegram.send) == ["no alert due"]


def test_a_failing_user_does_not_stop_the_others(out, tg):
    a = auth.create_user("alert-a@example.com", "a-good-password1", "1")
    b = auth.create_user("alert-b@example.com", "a-good-password1", "2")
    o = dataclasses.replace(out, deadline=datetime.now(timezone.utc) + timedelta(hours=2))
    users = [{"id": a.id, "team_id": "1", "chat": "1"}, {"id": b.id, "team_id": "2", "chat": "2"}]

    def loader(tid):
        if tid == "1":
            raise RuntimeError("team is private")
        return _data(out)

    log = alerts.run(o, users, telegram.send, loader=loader)
    assert any("failed for user" in l for l in log) and any("sent 3h" in l for l in log)
    assert [c for c, _ in telegram.TEST_OUTBOX] == ["2"]
