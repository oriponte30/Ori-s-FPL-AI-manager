"""Phase 4 retention: alert dedupe/timing/reveal, share gating, landing demo,
analytics. All sends are mocks; no real alert is ever sent from tests."""
import io
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PIL import Image

from core import alerts, auth, retention, user_store

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)


def _user(email=None, team_id=None):
    # Unique email per call: the test DB is shared across the suite.
    email = email or f"u{uuid.uuid4().hex}@x.co"
    user = auth.create_user(email, "password123", team_id=team_id)
    user_store.set_alert_to(user.id, email)
    return {"id": user.id, "to": email, "team_id": team_id}


def test_alert_timing_windows():
    assert alerts.due_kind(30) == "24h" and alerts.due_kind(4.1) == "24h"
    assert alerts.due_kind(4) == "3h" and alerts.due_kind(0.1) == "3h"
    assert alerts.due_kind(31) is None and alerts.due_kind(0) is None
    assert alerts.due_reveal(0) and alerts.due_reveal(-47.9)
    assert not alerts.due_reveal(0.1) and not alerts.due_reveal(-48)
    assert alerts.due_kinds(-1) == ["reveal"] and alerts.due_kinds(100) == []


def test_claim_dedupe_failure_retry_and_stale():
    u = _user()
    assert user_store.claim_alert(u["id"], 20, "24h", now=NOW)
    assert not user_store.claim_alert(u["id"], 20, "24h", now=NOW)  # fresh claim
    user_store.finish_alert(u["id"], 20, "24h", "failed", detail="smtp down", now=NOW)
    assert user_store.alert_status(u["id"], 20, "24h")["detail"] == "smtp down"
    assert not user_store.alert_sent(u["id"], 20, "24h")
    assert user_store.claim_alert(u["id"], 20, "24h", now=NOW)  # failed retries
    assert user_store.alert_status(u["id"], 20, "24h")["attempts"] == 2
    user_store.finish_alert(u["id"], 20, "24h", "sent", now=NOW)
    assert user_store.alert_sent(u["id"], 20, "24h")
    assert not user_store.claim_alert(u["id"], 20, "24h", now=NOW + timedelta(days=1))
    assert user_store.claim_alert(u["id"], 20, "3h", now=NOW)
    assert user_store.claim_alert(u["id"], 20, "3h", now=NOW + timedelta(minutes=31))  # stale


def test_reveal_alert_deduped_with_mock_send():
    u = _user()
    sent = []
    deadline = NOW - timedelta(hours=1)
    log = alerts.run_reveal(20, deadline, [u], lambda to, t: sent.append((to, t)),
                            now=NOW, url="https://app.example")
    assert log == [f"sent reveal alert to user {u['id']}"]
    assert "GW20" in sent[0][1] and "?proof=1" in sent[0][1]
    assert alerts.run_reveal(20, deadline, [u], lambda to, t: sent.append((to, t)),
                             now=NOW, url="https://app.example") == []
    assert len(sent) == 1
    assert user_store.alert_status(u["id"], 20, "reveal")["status"] == "sent"
    assert alerts.run_reveal(21, NOW + timedelta(hours=1), [u],
                             lambda to, t: sent.append((to, t)), now=NOW) == ["no reveal alert due"]


def test_catchup_3h_supersedes_missed_24h():
    u = _user()  # no team: generic alert, no loader needed
    out = SimpleNamespace(next_gw=20, deadline=NOW + timedelta(hours=2))
    sent = []
    log = alerts.run(out, [u], lambda to, t: sent.append((to, t)), now=NOW,
                     url="https://app.example")
    assert log == [f"sent 3h alert to user {u['id']}"] and len(sent) == 1
    assert "deadline in 2h" in sent[0][1]
    assert user_store.alert_status(u["id"], 20, "24h")["status"] == "skipped"
    assert user_store.alert_status(u["id"], 20, "3h")["status"] == "sent"
    assert alerts.run(out, [u], lambda to, t: sent.append((to, t)), now=NOW) == []


def test_send_failure_is_logged_and_retried():
    u = _user()
    out = SimpleNamespace(next_gw=20, deadline=NOW + timedelta(hours=20))

    def boom(to, text):
        raise RuntimeError("smtp down")

    log = alerts.run(out, [u], boom, now=NOW)
    assert any("failed 24h alert" in line for line in log)
    status = user_store.alert_status(u["id"], 20, "24h")
    assert status["status"] == "failed" and "smtp down" in status["detail"]
    sent = []
    assert alerts.run(out, [u], lambda to, t: sent.append(to), now=NOW) == [
        f"sent 24h alert to user {u['id']}"]


def test_alert_users_without_team_are_included():
    noteam = _user(team_id=None)
    team = _user(team_id=123)
    emails = {u["to"] for u in user_store.alert_users()}
    assert {noteam["to"], team["to"]} <= emails  # shared DB: subset, not equality


def _public(revealed=True):
    record = {"xi": list(range(1, 12)), "bench": [12, 13, 14, 15], "captain": 9,
              "vice": 10, "transfers": [[3, 16]], "chip": None} if revealed else None
    return {
        "focus": {"gw": 21, "state": "sealed", "deadline": "2027-01-02T11:00:00+00:00"},
        "season": {"net_points": 640, "first_gw": 8, "last_gw": 20,
                   "gameweeks_scored": 13},
        "chain": {"ok": True, "errors": [], "links": [{}, {}],
                  "revealed_verified": 1 if revealed else 0, "revealed_total": 1},
        "weeks": [{"gw": 20, "commitments": [
            {"binding": True, "record": record,
             "verification": {"ok": True} if revealed else None}]}],
        "history": [{"gw": 20, "net": 72}],
    }


NAMES = {i: f"Player{i}" for i in range(1, 17)}


def test_share_card_gated_pre_reveal():
    sealed = _public(revealed=False)
    assert retention.demo_recommendations(sealed, NAMES.get) is None
    assert retention.share_card_data(sealed, NAMES.get) is None
    assert retention.share_card_png(None) is None
    assert retention.share_text(None) == ""


def test_share_card_after_reveal():
    data = retention.share_card_data(_public(), NAMES.get, rank_label="≈12,345 (est.)")
    assert data["gw"] == 20 and data["captain"] == "Player9" and data["points"] == 72
    assert data["season_points"] == 640 and data["chain_ok"]
    text = retention.share_text(data, url="https://app.example?proof=1")
    assert "Player9 (C)" in text and "GW points: 72" in text and "#FPL" in text
    png = retention.share_card_png(data)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert Image.open(io.BytesIO(png)).size == (1080, 1920)  # story dimensions


def test_landing_stats_and_demo_data():
    stats = retention.landing_stats(_public(), fair_rank_label="≈12,345")
    assert stats["points"] == 640 and stats["weeks"] == 13
    assert stats["chain_label"] == "Proof chain verified" and stats["revealed"] == 1
    assert stats["next_gw"] == 21 and stats["latest_revealed_gw"] == 20
    demo = retention.demo_recommendations(_public(), NAMES.get)
    assert demo["transfers"] == [{"out": "Player3", "in": "Player16"}]
    assert demo["bench"] == ["Player12", "Player13", "Player14", "Player15"]
    empty = retention.landing_stats({})
    assert empty["points"] is None and empty["fair_rank_label"] == "Estimate pending"


def test_analytics_events_dedupe_and_summary():
    # Shared DB (app tests record events too): assert deltas, not absolutes.
    def totals():
        return {r["event"]: r for r in retention.analytics_summary(now=NOW)}

    before = totals()
    uid = uuid.uuid4().int % 10**9
    assert retention.record_event("landing_view", now=NOW)
    assert retention.record_event("proof_view", now=NOW)
    assert retention.record_event("signup", now=NOW)
    state = {}
    assert retention.record_weekly_return(state, uid, now=NOW)
    assert not retention.record_weekly_return(state, uid, now=NOW)  # same session
    assert not retention.record_event(
        "weekly_return", dedupe_key=retention.weekly_dedupe_key(uid, NOW), now=NOW)
    assert retention.record_once(state, "landing_view", now=NOW)
    assert not retention.record_once(state, "landing_view", now=NOW)  # rerun guard
    after = totals()
    assert after["landing_view"]["total"] - before["landing_view"]["total"] == 2
    assert after["proof_view"]["last_7d"] - before["proof_view"]["last_7d"] == 1
    assert after["signup"]["total"] - before["signup"]["total"] == 1
    assert after["weekly_return"]["total"] - before["weekly_return"]["total"] == 1
    with pytest.raises(ValueError):
        retention.record_event("email_opened")
    assert not retention.record_event_safe(
        "landing_view", connect=lambda: (_ for _ in ()).throw(RuntimeError("db down")))


def test_admin_allowlist():
    assert retention.is_admin("Ori@Example.com", "ori@example.com, other@x.co")
    assert not retention.is_admin("nope@x.co", "ori@example.com")
    assert not retention.is_admin("ori@example.com", "")
    assert not retention.is_admin(None, "ori@example.com")
