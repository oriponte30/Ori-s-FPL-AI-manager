"""Real-life changes reach My Squad, the Beat-the-AI tab agrees with itself, and the world-rank estimate."""
import os
import tempfile
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import tests.fake_env as fake_env
from core import auth, worldrank

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")


def _signed_in():
    from core import config as C
    fake_env.TEST_USER.team_id = C.DEFAULT_TEAM_ID
    auth.set_team_id(fake_env.TEST_USER.id, C.DEFAULT_TEAM_ID)
    t = AppTest.from_file(SCRIPT, default_timeout=60)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    return t


def _changed_real_team(monkeypatch):
    """The real FPL team now has another captain (as if the manager changed it on the FPL site)."""
    import copy
    from ui import data
    from core import team
    state = {}

    def fake(tid, next_gw):
        out = data.get_model()
        d = copy.deepcopy(team.load_user_team(tid, out.df, next_gw))
        cap = next(i for i, v in d["info"].items() if v["is_cap"])
        other = next(i for i, v in d["info"].items() if i != cap and v["order"] <= 11)
        d["info"][cap]["is_cap"], d["info"][other]["is_cap"] = False, True
        state["new_cap"] = other
        return d
    monkeypatch.setattr(data, "real_team", fake)
    return state


def test_untouched_squad_follows_the_real_team(monkeypatch):
    t = _signed_in()
    before = {i for i, v in t.session_state["squad"].info.items() if v["is_cap"]}
    state = _changed_real_team(monkeypatch)
    t.session_state["synced_at"] = 0                      # the 2-minute check is due
    t.run()
    assert not t.exception, t.exception
    caps = {i for i, v in t.session_state["squad"].info.items() if v["is_cap"]}
    assert caps == {state["new_cap"]} and caps != before
    assert not t.session_state["real_changed"]


def test_a_squad_with_whatif_edits_is_not_overwritten(monkeypatch):
    t = _signed_in()
    sq = t.session_state["squad"]
    sq.vacancies.append({"order": 1, "pos": "GKP"})       # the user is in the middle of a what-if
    _changed_real_team(monkeypatch)
    t.session_state["synced_at"] = 0
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["real_changed"] is True
    assert t.session_state["squad"].vacancies             # untouched
    assert any("real FPL team changed" in i.value for i in t.info)
    next(b for b in t.button if "Use my real team" in (b.label or "")).click().run()
    assert not t.exception, t.exception
    assert not t.session_state["squad"].vacancies and not t.session_state["real_changed"]


def test_unchanged_real_team_does_nothing():
    t = _signed_in()
    sq = t.session_state["squad"]
    t.session_state["synced_at"] = 0
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["squad"] is sq                 # same object: nothing was reloaded


# ---- Beat-the-AI phases ---------------------------------------------------------------------------------------
def _fx(kick_offset_h, finished=False):
    ko = pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=kick_offset_h)
    return pd.DataFrame([{"event": 9, "team_h": 1, "team_a": 2, "finished": finished, "kickoff_time": ko.isoformat(),
                          "team_h_score": None, "team_a_score": None}])


def test_gw_phase_agrees_with_the_fixtures():
    from ui.ai_page import gw_phase
    mk = lambda fx, fin: SimpleNamespace(fixtures=fx, finished=fin)       # noqa: E731
    assert gw_phase(mk(_fx(-30), [8]), 9) == "over"        # every match is over but FPL hasn't closed the week
    assert gw_phase(mk(_fx(-30), [8, 9]), 9) == "final"
    assert gw_phase(mk(_fx(+5), [8]), 9) == "live"
    assert gw_phase(mk(_fx(-30), [8]), None) == "live"


def test_everyone_section_includes_the_live_gameweek_once_fpl_has_an_average():
    def app():
        import pandas as pd
        from types import SimpleNamespace
        from ui import ai_page
        ev = pd.DataFrame({"id": [8, 9], "average_entry_score": [45, 50], "highest_score": [130, 140]})
        out = SimpleNamespace(events=ev, finished=[8])
        ai_page._everyone_section(out, {8: {}, 9: {}}, {8: {"net": 64}}, 9, 72)

    t = AppTest.from_function(app, default_timeout=60)
    t.run()
    assert not t.exception, t.exception
    html = " ".join(m.value for m in t.markdown)
    assert "+41" in html and "2 / 2" in html and "GW9" in html          # 64+72 vs 45+50


def test_everyone_section_waits_when_the_live_week_has_no_average_yet():
    def app():
        import pandas as pd
        from types import SimpleNamespace
        from ui import ai_page
        ev = pd.DataFrame({"id": [9], "average_entry_score": [0], "highest_score": [0]})
        ai_page._everyone_section(SimpleNamespace(events=ev, finished=[]), {9: {}}, {}, 9, 72)

    t = AppTest.from_function(app, default_timeout=60)
    t.run()
    assert not t.exception, t.exception
    assert "joins this comparison" in " ".join(c.value for c in t.caption)


# ---- world rank -----------------------------------------------------------------------------------------------
@pytest.fixture()
def db():
    old = os.environ.get("FPL_AUTH_DB")
    auth.reset_db_for_tests(os.path.join(tempfile.mkdtemp(prefix="fpl_world_"), "w.db"))
    yield
    if old:
        os.environ["FPL_AUTH_DB"] = old


def _history(e):
    if e % 17 == 0:
        return None                                       # a 404 team: counts as 0 points
    pts = e % 40 + 20
    return {"current": [{"event": g, "points": pts, "event_transfers_cost": 0} for g in (8, 9, 10)]}


def test_season_total_counts_hits_and_only_the_ais_gameweeks():
    h = {"current": [{"event": 7, "points": 90, "event_transfers_cost": 0}, {"event": 8, "points": 60, "event_transfers_cost": 4},
                     {"event": 9, "points": 50, "event_transfers_cost": 0}]}
    assert worldrank.season_total(h, 8, 9) == (106, 2)
    assert worldrank.season_total(None, 8, 9) == (0, 0)


def test_estimate_recovers_a_known_rank(db):
    assert worldrank.estimate(120, 8, 10)["ready"] is False
    import random
    r = worldrank.collect(8, 10, total_players=10000, max_new=1500, fetcher=_history, rng=random.Random(1))
    assert r["added"] > 1000
    est = worldrank.estimate(3 * 40 + 0, 8, 10)           # 120 pts: beats roughly half of the managers who played
    assert est["ready"] and est["n"] > 1000
    assert est["rank_lo"] <= est["rank"] <= est["rank_hi"]
    assert 3500 < est["rank"] < 6000
    assert "top_pct_full" in est and est["total_players"] == 10000


def test_temporary_errors_are_skipped_not_counted_as_zero(db):
    import random

    def flaky(e):
        raise RuntimeError("rate limited")
    r = worldrank.collect(8, 10, total_players=5000, max_new=50, fetcher=flaky, rng=random.Random(2))
    assert r == {"added": 0, "refreshed": 0}


def test_old_samples_are_refreshed_when_a_new_gameweek_finishes(db):
    import random
    worldrank.collect(8, 9, total_players=3000, max_new=120, fetcher=_history, rng=random.Random(3))
    r = worldrank.collect(8, 10, total_players=3000, max_new=120, fetcher=_history, rng=random.Random(4))
    assert r["refreshed"] >= 100
    assert worldrank.estimate(100, 8, 10)["n"] >= 200


def test_world_section_shows_the_estimate(db, monkeypatch):
    import random
    from ui import data
    worldrank.collect(8, 9, total_players=10000, max_new=600, fetcher=_history, rng=random.Random(5))
    monkeypatch.setattr(data, "world_kick", lambda s, t: True)

    def app():
        from types import SimpleNamespace
        from ui import ai_page
        out = SimpleNamespace(finished=[8, 9])
        ai_page._world_section(out, {8: {}, 9: {}}, {8: {"net": 60}, 9: {"net": 60}})

    t = AppTest.from_function(app, default_timeout=60)
    t.run()
    assert not t.exception, t.exception
    html = " ".join(m.value for m in t.markdown)
    assert "rank in the world" in html and "Estimated world rank" in html and "Better than" in html
    assert any("estimate, not an exact rank" in c.value for c in t.caption)


def test_world_section_shows_progress_before_the_sample_is_big_enough(db, monkeypatch):
    from ui import data
    monkeypatch.setattr(data, "world_kick", lambda s, t: True)

    def app():
        from types import SimpleNamespace
        from ui import ai_page
        ai_page._world_section(SimpleNamespace(finished=[8]), {8: {}}, {8: {"net": 60}})

    t = AppTest.from_function(app, default_timeout=60)
    t.run()
    assert not t.exception, t.exception
    assert "Collecting the sample" in " ".join(m.value for m in t.markdown)


# ---- loading the real team: transfers made after the last locked gameweek -------------------------------------
def _loader_setup(monkeypatch, next_picks_mode):
    """FPL world at next_gw=8 where the manager already made a transfer for GW8. `next_picks_mode`: what the API returns for
    the GW8 picks before its deadline: '404', 'stale' (a copy of GW7's team) or 'live' (the team including the transfer)."""
    import copy
    import tests.fake_env as fe
    from core import api, model, team
    out = model.build_model(fe.W.bootstrap(), fe.W.fixtures_json(), pd.concat(fe.W.live.values(), ignore_index=True), None)
    df = out.df
    ut = fe.W.user_team()
    out_id = ut["squad"][5]
    in_id = int(df[(df.position == df.at[out_id, "position"]) & ~df.index.isin(ut["squad"])].index[0])
    tr = [dict(event=8, element_out=out_id, element_in=in_id, element_out_cost=int(df.at[out_id, "now_cost"] * 10),
               element_in_cost=int(df.at[in_id, "now_cost"] * 10), time="2026-10-14T10:00:00Z")]
    p7 = ut["picks"][7]
    p8 = copy.deepcopy(p7)
    if next_picks_mode == "live":
        for p in p8["picks"]:
            if p["element"] == out_id:
                p["element"] = in_id
    picks = {7: p7}
    if next_picks_mode != "404":
        picks[8] = p8
    monkeypatch.setattr(api, "fetch_entry_history", lambda t: ut["history"])
    monkeypatch.setattr(api, "fetch_entry_picks", lambda t, g: picks.get(g))
    monkeypatch.setattr(api, "fetch_entry_transfers", lambda t: tr)
    return team.load_user_team("123", df, 8), out_id, in_id


@pytest.mark.parametrize("mode", ["404", "stale", "live"])
def test_new_transfers_show_whatever_the_picks_endpoint_returns_for_the_next_gameweek(monkeypatch, mode):
    d, out_id, in_id = _loader_setup(monkeypatch, mode)
    assert in_id in d["ids"] and out_id not in d["ids"], mode
    assert len(d["ids"]) == 15 and d["already_made"] == 1


def test_end_to_end_a_real_life_transfer_appears_in_my_squad():
    """No mocks of the loader: the (fake) FPL API gains a transfer after the page was opened; My Squad picks it up by itself."""
    import streamlit as st
    t = _signed_in()
    sq = t.session_state["squad"]
    ids_before = set(sq.ids)
    from ui import data
    players = data.get_model().df
    out_id = sorted(sq.ids)[5]
    in_id = int(players[(players.position == players.at[out_id, "position"]) & ~players.index.isin(list(sq.ids))].index[0])
    tr = [dict(event=data.get_model().next_gw, element_out=out_id, element_in=in_id,
               element_out_cost=int(players.at[out_id, "now_cost"] * 10), element_in_cost=int(players.at[in_id, "now_cost"] * 10),
               time="2026-11-03T10:00:00Z")]
    old = fake_env.UT["transfers"]
    fake_env.UT["transfers"] = tr
    try:
        st.cache_data.clear()
        t.session_state["synced_at"] = 0
        t.run()
        assert not t.exception, t.exception
        sq2 = t.session_state["squad"]
        assert in_id in sq2.ids and out_id not in sq2.ids and set(sq2.ids) != ids_before
    finally:
        fake_env.UT["transfers"] = old
        st.cache_data.clear()


def test_upcoming_picks_are_used_when_fpls_transfer_list_is_behind(monkeypatch):
    import copy
    import tests.fake_env as fe
    from core import api, model, team
    out = model.build_model(fe.W.bootstrap(), fe.W.fixtures_json(), pd.concat(fe.W.live.values(), ignore_index=True), None)
    df, ut = out.df, fe.W.user_team()
    out_id = ut["squad"][5]
    in_id = int(df[(df.position == df.at[out_id, "position"]) & ~df.index.isin(ut["squad"])].index[0])
    p8 = copy.deepcopy(ut["picks"][7])
    for p in p8["picks"]:
        if p["element"] == out_id:
            p["element"] = in_id
    monkeypatch.setattr(api, "fetch_entry_history", lambda t: ut["history"])
    monkeypatch.setattr(api, "fetch_entry_picks", lambda t, g: {7: ut["picks"][7], 8: p8}.get(g))
    monkeypatch.setattr(api, "fetch_entry_transfers", lambda t: [])          # the transfer list hasn't caught up
    d = team.load_user_team("123", df, 8)
    assert in_id in d["ids"] and out_id not in d["ids"] and "used" in d["upcoming"]
