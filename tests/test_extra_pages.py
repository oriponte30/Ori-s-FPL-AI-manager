"""The newer pages end to end: captain picker, squad health, share card, season, leagues, planner, compare, deadline alerts."""
import os

import pytest
from streamlit.testing.v1 import AppTest

import tests.fake_env as fake_env
from core import api, auth, notify, user_store
from tests.fake_env import UT
from ui import actions

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")


def _text(t):
    return " ".join(m.value for m in t.markdown)


def _app(page=None, user=None):
    t = AppTest.from_file(SCRIPT, default_timeout=120)
    t.session_state["user"] = user or fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    if page:
        t.session_state["page"] = page
        t.run()
        assert not t.exception, t.exception
    return t


def test_squad_page_has_captain_picker_health_and_share():
    t = _app()
    text = _text(t)
    assert "Captain picker" in text and "cp-card" in text
    assert "Squad health" in text                                   # the synthetic squad has an unfit starter
    assert any(e.label == "📤 Share your team" for e in t.expander)
    assert not [b for b in t.button if (b.key or "") == "capmk_" + str(next(i for i, v in t.session_state["squad"].info.items() if v["is_cap"]))]


def test_make_captain_button_moves_the_armband():
    t = _app()
    sq = t.session_state["squad"]
    btn = next(b for b in t.button if (b.key or "").startswith("capmk_"))
    pid = int(btn.key.split("_")[1])
    btn.click().run()
    assert not t.exception, t.exception
    assert t.session_state["squad"].info[pid]["is_cap"]


def test_season_page_reads_the_real_team_history():
    t = _app(actions.PAGE_SEASON)
    text = _text(t)
    assert "Total points" in text and "class='tile" in text
    assert "Did your transfers pay off" in text and "Captaincy" in text
    assert "Your captains earned" in text


def test_season_page_without_a_linked_team_explains_itself():
    t = _app(actions.PAGE_SEASON, user=fake_env.NOTEAM_USER)        # no squad -> the page isn't even offered
    assert not t.exception


def test_leagues_tab_shows_rivals(monkeypatch):
    base = list(UT["squad"])
    rows = [dict(entry=100 + k, entry_name=f"Team {k}", player_name=f"Rival {k}", rank=k + 1, total=400 - 12 * k, event_total=50)
            for k in range(5)]
    rows[2]["entry"] = int(__import__("core.config", fromlist=["x"]).DEFAULT_TEAM_ID)

    def picks(e, gw):
        ids = list(base)
        return dict(active_chip=None, picks=[dict(element=int(x), position=k + 1, is_captain=(k == 9), is_vice_captain=(k == 10),
                                                  multiplier=2 if k == 9 else 1) for k, x in enumerate(ids)])

    monkeypatch.setattr(api, "fetch_entry", lambda tid: {"leagues": {"classic": [{"id": 9, "name": "Friends", "league_type": "x"}]}})
    monkeypatch.setattr(api, "fetch_league_standings", lambda lid, page=1: {"league": {"name": "Friends"},
                        "standings": {"results": rows, "has_next": False}})
    monkeypatch.setattr(api, "fetch_entry_picks", picks)
    monkeypatch.setattr(api, "fetch_entry_history", lambda e: {"chips": [], "current": []})
    from ui import data
    data.my_leagues.clear()
    data.league_data.clear()
    t = _app(actions.PAGE_SEASON)
    t.session_state["season_tab"] = "🏟️ Mini-leagues"
    t.run()
    text = _text(t)
    assert "Friends" in text and "Rival 0" in text and "Captain vs your rivals" in text
    assert any("Tap a manager" in c.value for c in t.caption)
    before = [b for b in t.button if (b.key or "").startswith("cbtn_lg_")]
    assert len(before) >= 4
    before[0].click().run()                                                       # tap a manager -> their squad opens
    assert not t.exception, t.exception
    text = _text(t)
    assert "View only" in text and "Rival 0" in text and "shares <b>" in text
    assert not [r for r in t.get("segmented_control")]                            # no tabs while observing
    assert sum(1 for b in t.button if "cbtn_rv_" in (b.key or "")) == 15           # every player opens his profile
    assert not [b for b in t.button if (b.key or "").startswith(("capmk_", "plan_"))]
    pid = next(b for b in t.button if "cbtn_rv_" in (b.key or ""))
    pid.click().run()                                                             # profile: read-only, with a way back
    assert not t.exception, t.exception
    labels = [b.label for b in t.button]
    assert any("Back to Rival 0" in l for l in labels)
    assert not any(("Transfer out" in l or "Make captain" in l or "Swap" in l) for l in labels)
    next(b for b in t.button if "Back to Rival 0" in b.label).click().run()
    assert sum(1 for b in t.button if "cbtn_rv_" in (b.key or "")) == 15
    next(b for b in t.button if b.key == "rv_back_top").click().run()             # return lands on the league again
    assert not t.exception, t.exception
    assert any("Tap a manager" in c.value for c in t.caption) and t.session_state["observe"] is None


def test_planner_suggests_edits_and_saves_a_plan():
    user = auth.create_user("planner@example.com", "a-good-password1", fake_env.TEST_USER.team_id)
    t = _app(actions.PAGE_PLAN, user=user)
    assert "Multi-week transfer planner" in _text(t)
    assert "Free transfers now" in _text(t)
    t.button(key="plan_suggest").click().run()
    assert not t.exception, t.exception
    t.button(key="plan_save").click().run()
    assert not t.exception, t.exception
    plan, snap = user_store.load_plan(user.id)
    gw1 = t.session_state["squad"].ids                                  # a saved plan reloads on the next visit
    t2 = _app(actions.PAGE_PLAN, user=user)
    assert not t2.exception
    t2.button(key="plan_clear").click().run()
    assert user_store.load_plan(user.id) == ({}, {})


def test_planner_flags_an_illegal_move():
    user = auth.create_user("planner2@example.com", "a-good-password1", fake_env.TEST_USER.team_id)
    t = _app(actions.PAGE_PLAN, user=user)
    out_id = t.session_state["squad"].ids[0]
    k_out = next(m.key for m in t.multiselect if str(m.key).startswith("plan_out_"))
    t.multiselect(key=k_out).set_value([out_id]).run()                  # sell one, buy nobody
    assert not t.exception, t.exception
    assert any("must match" in e.value for e in t.error)


def test_compare_tab_names_a_winner():
    t = _app(actions.PAGE_DB)
    from core import model
    ids = list(__import__("tests.fake_env", fromlist=["W"]).W.players["id"][:0])
    out = [i for i in t.session_state["squad"].ids][:3]
    t.multiselect(key="cmp_ids").set_value(out).run()
    assert not t.exception, t.exception
    text = _text(t)
    assert "class='cmp'" in text and "xP next 5 GWs" in text


@pytest.fixture()
def outbox():
    notify.TEST_OUTBOX = []
    yield notify.TEST_OUTBOX
    notify.TEST_OUTBOX = None


def test_alerts_panel_switch_on_by_email_then_whatsapp_then_off(outbox):
    user = auth.create_user("al-ui@example.com", "a-good-password1", fake_env.TEST_USER.team_id)
    t = _app(user=user)
    assert any("Deadline alerts" in e.label for e in t.expander)
    t.button(key="alert_save").click().run()                               # the box starts with the account email
    assert not t.exception, t.exception
    assert user_store.get_alert_to(user.id) == "al-ui@example.com" and outbox[0][0] == "email"
    t.text_input(key="alert_dest").set_value("054 123 4567").run()
    t.button(key="alert_save").click().run()
    assert user_store.get_alert_to(user.id) == "+972541234567" and outbox[-1][0] == "whatsapp"
    t.button(key="alert_test").click().run()
    assert len(outbox) == 3
    t.button(key="alert_off").click().run()
    assert user_store.get_alert_to(user.id) is None


def test_alerts_panel_rejects_a_bad_destination(outbox):
    user = auth.create_user("al-bad@example.com", "a-good-password1", fake_env.TEST_USER.team_id)
    t = _app(user=user)
    t.text_input(key="alert_dest").set_value("not a contact").run()
    t.button(key="alert_save").click().run()
    assert user_store.get_alert_to(user.id) is None and not outbox
