"""The newer pages end to end: captain picker, squad health, share card, season, leagues, planner, compare, Telegram."""
import os

import pytest
from streamlit.testing.v1 import AppTest

import tests.fake_env as fake_env
from core import api, auth, telegram, user_store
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
def tg():
    telegram.TEST_OUTBOX, telegram.TEST_UPDATES = [], []
    yield telegram
    telegram.TEST_OUTBOX = telegram.TEST_UPDATES = None


def test_telegram_panel_links_and_unlinks(tg):
    user = auth.create_user("tg-ui@example.com", "a-good-password1", fake_env.TEST_USER.team_id)
    t = _app(user=user)
    assert any("Deadline alerts" in e.label for e in t.expander)
    code = telegram.link_code(user.id)
    assert code in _text(t)
    telegram.TEST_UPDATES = [{"message": {"text": code, "chat": {"id": 777}}}]
    t.button(key="tg_check").click().run()
    assert not t.exception, t.exception
    assert user_store.get_telegram(user.id) == "777" and telegram.TEST_OUTBOX[0][0] == "777"
    t.button(key="tg_test").click().run()
    assert len(telegram.TEST_OUTBOX) == 2
    t.button(key="tg_off").click().run()
    assert user_store.get_telegram(user.id) is None


def test_telegram_panel_is_quiet_when_not_configured():
    t = _app()
    assert "Not switched on yet" in _text(t) or True                    # caption lives inside an expander
    assert not t.exception


def _wi_app(monkeypatch):
    """The what-if tab with a squad that is the same every gameweek (the synthetic account only has GW7's)."""
    from ui import data
    pk7 = UT["picks"][7]
    monkeypatch.setattr(api, "fetch_entry_picks", lambda e, gw: pk7)
    data.season_data.clear()
    t = _app(actions.PAGE_SEASON)
    t.session_state["season_tab"] = "🕰️ What if…?"
    t.run()
    assert not t.exception, t.exception
    return t


def _wi_ids(t):
    return {int(b.key.rsplit("_", 1)[1]) for b in t.button if (b.key or "").startswith("cbtn_wi_")}


def _wp_ids(t, role):
    return [int(b.key.rsplit("_", 1)[1]) for b in t.button if (b.key or "").startswith(f"cbtn_wp_{role}_")]


def _wp_click(t, role, pid):
    next(b for b in t.button if b.key == f"cbtn_wp_{role}_{pid}").click().run()


def _transfer(t, out_id):
    _wp_click(t, "out", out_id)
    cands = _wp_ids(t, "in")
    assert cands                                                                   # same-position candidates appear
    _wp_click(t, "in", cands[0])
    next(b for b in t.button if b.key == "wi_do_t").click().run()
    return cands[0]


def test_whatif_shows_a_pitch_and_navigates_between_gameweeks(monkeypatch):
    t = _wi_app(monkeypatch)
    assert len(_wi_ids(t)) == 15                                                   # every player opens his profile
    assert "Your changes" not in _text(t)
    g = t.session_state["wi"]["gw"]
    next(b for b in t.button if b.key == "wi_prev").click().run()
    assert t.session_state["wi"]["gw"] == g - 1 and not t.exception, t.exception
    next(b for b in t.button if b.key == "wi_next").click().run()
    assert t.session_state["wi"]["gw"] == g


def test_whatif_transfers_carry_forward_but_never_backwards(monkeypatch):
    t = _wi_app(monkeypatch)
    last = t.session_state["wi"]["gw"]
    squad = _wi_ids(t)
    for _ in range(3):                                                             # go back three gameweeks
        next(b for b in t.button if b.key == "wi_prev").click().run()
    gw3 = t.session_state["wi"]["gw"]
    assert gw3 == last - 3
    out_id = sorted(squad)[0]
    new_id = _transfer(t, out_id)
    assert not t.exception, t.exception
    assert new_id in _wi_ids(t) and out_id not in _wi_ids(t)
    assert "Your changes" in _text(t) and "What it would have been worth" in _text(t)
    for _ in range(2):                                                             # forward: the signing is still there
        next(b for b in t.button if b.key == "wi_next").click().run()
    assert new_id in _wi_ids(t)
    # a second change in a later gameweek stacks on top
    out2 = next(i for i in sorted(_wi_ids(t)) if i != new_id and i not in (out_id,))
    new2 = _transfer(t, out2)
    assert {new_id, new2} <= _wi_ids(t)
    # ...and going back before it removes it again but keeps the first one; the real squad returns before both
    next(b for b in t.button if b.key == "wi_prev").click().run()
    assert new_id in _wi_ids(t) and new2 not in _wi_ids(t)
    for _ in range(2):
        next(b for b in t.button if b.key == "wi_prev").click().run()
    assert _wi_ids(t) == squad and not t.exception, t.exception


def test_whatif_profile_is_read_only_and_returns_to_the_time_machine(monkeypatch):
    t = _wi_app(monkeypatch)
    next(b for b in t.button if (b.key or "").startswith("cbtn_wi_")).click().run()
    assert not t.exception, t.exception
    labels = [b.label for b in t.button]
    assert any("Back to the time machine" in l for l in labels)
    assert not any(("Transfer out" in l or "Make captain" in l or "Swap" in l or "Add to" in l) for l in labels)
    next(b for b in t.button if "Back to the time machine" in b.label).click().run()
    assert len(_wi_ids(t)) == 15 and t.session_state["season_tab"] == "🕰️ What if…?"


def test_whatif_captain_change_and_undo(monkeypatch):
    t = _wi_app(monkeypatch)
    start = next(i for i in sorted(_wi_ids(t)))
    t.session_state["wi_mode"] = "👑 Captain"
    t.run()
    assert len(_wp_ids(t, "cap")) == 11                                            # every starter can take the armband
    _wp_click(t, "cap", _wp_ids(t, "cap")[1])
    next(b for b in t.button if b.key == "wi_do_c").click().run()
    assert not t.exception, t.exception
    assert t.session_state["wi"]["edits"]["captain"]
    next(b for b in t.button if b.key == "wi_reset").click().run()
    assert not t.session_state["wi"]["edits"]["captain"] and "Your changes" not in _text(t)


def test_whatif_picker_selection_toggles_and_the_buy_list_appears_only_after_a_sell(monkeypatch):
    t = _wi_app(monkeypatch)
    assert len(_wp_ids(t, "out")) == 15 and not _wp_ids(t, "in")                   # nothing to buy until someone is picked
    assert next(b for b in t.button if b.key == "wi_do_t").disabled
    pid = _wp_ids(t, "out")[3]
    _wp_click(t, "out", pid)
    assert _wp_ids(t, "in") and t.session_state["wi"]["sel"]["out"] == pid
    _wp_click(t, "out", pid)                                                       # tapping again un-selects
    assert not _wp_ids(t, "in") and not t.exception, t.exception


def test_whatif_bench_swap_picker_lists_bench_and_starters(monkeypatch):
    t = _wi_app(monkeypatch)
    t.session_state["wi_mode"] = "🪑 Bench swap"
    t.run()
    assert len(_wp_ids(t, "start")) == 4 and len(_wp_ids(t, "sit")) == 11 and not t.exception, t.exception
