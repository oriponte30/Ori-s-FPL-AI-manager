"""The Beat-the-AI virtual manager: rules, chips, scoring, persistence and the page."""
import os
import tempfile
from datetime import timedelta

import pandas as pd
import pytest

from streamlit.testing.v1 import AppTest

import tests.fake_env as fake_env          # importing it installs the synthetic API and the shared test accounts DB
from core import ai_manager, ai_runner, ai_store, auth, model, scoring, team
from core import config as C
from tests.fake_data import World

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")
SHARED_DB = os.environ["FPL_AUTH_DB"]      # the accounts database the other test modules rely on


def _fresh_db(name):
    auth.reset_db_for_tests(os.path.join(tempfile.mkdtemp(prefix="fpl_ai_test_"), name))
    ai_store.init_tables()


def _out(n):
    W = World(seed=7, next_gw=n)
    live = pd.concat(W.live.values(), ignore_index=True)
    return W, model.build_model(W.bootstrap(), W.fixtures_json(), live, None)


def _cycle(n, hours_before=10):
    W, out = _out(n)
    dl = out.events.loc[out.events["id"] == n, "deadline"].iloc[0].to_pydatetime()
    log = ai_runner.run_cycle(out, now=dl - timedelta(hours=hours_before), live_fetcher=lambda g: W.live[g])
    return W, out, log


@pytest.fixture(scope="module")
def season():
    """Play GW8..GW23 with the AI (covers a whole chip window and the GW20 reset)."""
    _fresh_db("ai.db")
    last = None
    for n in range(8, 24):
        last = _cycle(n)
    yield ai_store.all_weeks(), ai_store.all_results(), last[1]
    os.environ["FPL_AUTH_DB"] = SHARED_DB


def _records(season):
    return {g: ai_manager.load_record(r) for g, r in season[0].items()}


def test_every_squad_and_lineup_is_legal(season):
    recs, out = _records(season), season[2]
    for g, r in recs.items():
        assert not ai_manager.audit_squad(r["ids"], out.df, r["bank"]), g
        assert not ai_manager.audit_squad(r["played_ids"], out.df, 0.0), g
        assert not ai_manager.audit_lineup(r["info"], r["played_ids"], out.df), g


def test_starting_squad_respects_the_budget(season):
    recs, out = _records(season), season[2]
    first = recs[min(recs)]
    spent = sum(first["buy"].values())
    assert spent + first["bank"] == pytest.approx(C.AI_START_BUDGET, abs=0.05)
    assert first["start"] and first["hit"] == 0 and first["chip"] is None


def test_free_transfers_and_hits_follow_the_rules(season):
    recs = _records(season)
    gws = sorted(recs)
    for a, b in zip(gws, gws[1:]):
        p, r = recs[a], recs[b]
        assert r["ft_before"] == p["ft_after"]
        n_new = len(set(r["ids"]) - set(p["ids"]))
        assert n_new == len(r["transfers"])
        if r["chip"] in ("WC", "FH"):
            assert r["hit"] == 0 and r["ft_after"] == r["ft_before"]
        else:
            assert r["hit"] == max(0, n_new - r["ft_before"]) * C.HIT_COST
            assert r["ft_after"] == min(5, max(r["ft_before"] - n_new, 0) + 1)
        assert 0 <= r["ft_after"] <= C.MAX_FREE_TRANSFERS


def test_money_adds_up_with_selling_prices(season):
    recs, out = _records(season), season[2]
    gws = sorted(recs)
    for a, b in zip(gws, gws[1:]):
        p, r = recs[a], recs[b]
        if r["chip"] == "FH":
            assert r["bank"] == p["bank"] and r["ids"] == p["ids"]
            continue
        # the world's prices do not move in the synthetic data, so selling price == buy price here
        out_px = sum(p["buy"][o] for o, _ in [(x, y) for x, y in r["transfers"]])
        in_px = sum(r["buy"][i] for _, i in r["transfers"])
        assert r["bank"] == pytest.approx(p["bank"] + out_px - in_px, abs=0.11)


def test_chips_each_used_at_most_once_per_half(season):
    recs = _records(season)
    for lo, hi in ((1, 19), (20, 38)):
        used = [r["chip"] for g, r in recs.items() if lo <= g <= hi and r["chip"]]
        assert len(used) == len(set(used))
    for g, r in recs.items():
        if r["chip"]:
            used_before = ai_manager.chips_used_before(recs, g)
            assert team.chips_available(used_before, g)[r["chip"]]
    assert any(r["chip"] for r in recs.values())


def test_all_chips_are_used_before_the_half_season_ends(season):
    recs = _records(season)
    first_half = {r["chip"] for g, r in recs.items() if g <= C.CHIP_SPLIT_GW and r["chip"]}
    assert first_half == {"WC", "FH", "TC", "BB"}


def test_free_hit_squad_reverts(season):
    recs = _records(season)
    for g, r in recs.items():
        if r["chip"] == "FH":
            assert r["ids"] == recs[g - 1]["ids"]
            assert r["played_ids"] != r["ids"]


def test_each_finished_gameweek_is_scored(season):
    weeks, results, out = season
    for g in out.finished:
        if g in weeks:
            assert g in results
            assert results[g]["net"] == results[g]["gross"] - results[g]["hit"]


def test_rerunning_is_idempotent(season):
    before = ai_store.all_weeks()
    _cycle(23)
    assert ai_store.all_weeks() == before


def test_does_not_change_after_the_deadline(season):
    before = ai_store.all_weeks()
    W, out = _out(23)
    dl = out.events.loc[out.events["id"] == 23, "deadline"].iloc[0].to_pydatetime()
    log = ai_runner.run_cycle(out, now=dl + timedelta(hours=1), live_fetcher=lambda g: W.live[g])
    assert any("deadline has passed" in l for l in log)
    assert ai_store.all_weeks() == before


def test_waits_outside_the_lead_window(season):
    before = ai_store.all_weeks()
    _cycle(23, hours_before=100)
    assert ai_store.all_weeks() == before


def test_missed_gameweeks_roll_forward():
    _fresh_db("gap.db")
    try:
        _cycle(8)
        _cycle(11)                               # GW9 and GW10 were never run
        w = ai_store.all_weeks()
        assert sorted(w) == [8, 9, 10, 11]
        assert w[9]["auto"] and w[10]["auto"] and not w[11]["auto"]
        assert w[9]["transfers"] == [] and w[10]["transfers"] == []
        assert [w[9]["ft_before"], w[10]["ft_before"], w[11]["ft_before"]] == [1, 2, 3]
    finally:
        os.environ["FPL_AUTH_DB"] = SHARED_DB


def _season(first, last, **world_kw):
    for n in range(first, last + 1):
        W = World(seed=7, next_gw=n, **world_kw)
        out = model.build_model(W.bootstrap(), W.fixtures_json(), pd.concat(W.live.values(), ignore_index=True), None)
        dl = out.events.loc[out.events["id"] == n, "deadline"].iloc[0].to_pydatetime()
        ai_runner.run_cycle(out, now=dl - timedelta(hours=10), live_fetcher=lambda g, W=W: W.live[g])
    return {g: ai_manager.load_record(r) for g, r in ai_store.all_weeks().items()}


def test_triple_captain_waits_for_the_double_gameweek():
    _fresh_db("dgw.db")
    try:
        recs = _season(8, 13, dgw_gw=13)
        assert [g for g, r in recs.items() if r["chip"] == "TC"] == [13]
        assert all(r["chip"] != "BB" for g, r in recs.items() if g < 13)
    finally:
        os.environ["FPL_AUTH_DB"] = SHARED_DB


def test_chips_are_saved_for_a_known_later_double_gameweek(monkeypatch):
    monkeypatch.setattr(C, "AI_BIG_DGW_TEAMS", 2)         # the synthetic world's double gameweek involves only 2 clubs
    _fresh_db("later.db")
    try:
        recs = _season(8, 11, dgw_gw=18)            # beyond the 6-week projection, inside the GW1-19 window
        assert all(r["chip"] not in ("TC", "BB") for r in recs.values())
        assert "saving it for GW18" in recs[11]["reason"]
    finally:
        os.environ["FPL_AUTH_DB"] = SHARED_DB


def test_no_wildcard_or_free_hit_straight_after_building_the_squad():
    _fresh_db("fresh.db")
    try:
        recs = _season(8, 9)
        assert recs[9]["chip"] not in ("WC", "FH")
    finally:
        os.environ["FPL_AUTH_DB"] = SHARED_DB


def test_a_failing_decision_engine_still_leaves_a_legal_squad(monkeypatch):
    _fresh_db("fail.db")
    try:
        _season(8, 8)
        monkeypatch.setattr(ai_manager, "decide_week", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
        recs = _season(9, 9)
        assert recs[9]["ids"] == recs[8]["ids"] and recs[9]["chip"] is None and not recs[9]["auto"]
        assert "problem" in recs[9]["reason"]
    finally:
        os.environ["FPL_AUTH_DB"] = SHARED_DB


def test_a_failing_chip_check_never_costs_the_week(monkeypatch):
    _fresh_db("chipfail.db")
    try:
        _season(8, 8)
        monkeypatch.setattr(ai_manager, "_choose_chip", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
        recs = _season(9, 9)
        assert recs[9]["chip"] is None and "chip check failed" in recs[9]["reason"]
    finally:
        os.environ["FPL_AUTH_DB"] = SHARED_DB


def test_chips_reset_at_gw20(season):
    recs = _records(season)
    second = [r["chip"] for g, r in recs.items() if g >= 20 and r["chip"]]
    assert all(c in ("WC", "FH", "TC", "BB") for c in second)
    assert len(second) == len(set(second))


# ---- scoring ---------------------------------------------------------------------------------------------------------
POS = {**{i: "GKP" for i in (1, 12)}, **{i: "DEF" for i in (2, 3, 4, 5, 13)}, **{i: "MID" for i in (6, 7, 8, 9, 14)},
       **{i: "FWD" for i in (10, 11, 15)}}


def _info(cap=10, vice=9):
    order = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
    return {pid: {"order": o, "is_cap": pid == cap, "is_vice": pid == vice} for o, pid in enumerate(order, 1)}


def test_scoring_captain_doubles():
    pts = {i: 2 for i in POS}
    pts[10] = 10
    mins = {i: 90 for i in POS}
    r = scoring.score_lineup(_info(), POS, pts, mins)
    assert r["gross"] == 10 * 2 + 10 * 2                 # ten players on 2, the captain on 10 counted twice


def test_scoring_triple_captain_and_hit():
    pts = {i: 1 for i in POS}
    pts[10] = 8
    mins = {i: 90 for i in POS}
    r = scoring.score_lineup(_info(), POS, pts, mins, chip="TC", hit=4)
    assert r["gross"] == 10 * 1 + 8 * 3
    assert r["net"] == r["gross"] - 4


def test_scoring_bench_boost_counts_everyone():
    pts = {i: 3 for i in POS}
    mins = {i: 90 for i in POS}
    r = scoring.score_lineup(_info(), POS, pts, mins, chip="BB")
    assert r["gross"] == 3 * 15 + 3          # + captain's extra


def test_vice_captain_takes_over_when_captain_did_not_play():
    pts = {i: 2 for i in POS}
    pts[9] = 7
    mins = {i: 90 for i in POS}
    mins[10] = 0
    pts[10] = 0
    r = scoring.score_lineup(_info(cap=10, vice=9), POS, pts, mins)
    assert r["captain"] == 9 and r["captain_was_vice"]


def test_autosub_replaces_non_playing_outfielder_in_bench_order():
    pts = {i: 2 for i in POS}
    mins = {i: 90 for i in POS}
    mins[6], pts[6] = 0, 0
    mins[13], pts[13] = 0, 0                   # first outfield sub also didn't play
    pts[14] = 9
    r = scoring.score_lineup(_info(), POS, pts, mins)
    assert [6, 14] in r["autosubs"]


def test_autosub_must_keep_a_legal_formation():
    # 3-5-2: only 3 defenders start; if one of them is out, only a DEF may replace him
    info = _info()
    pos = dict(POS)
    for pid in (5,):                            # make player 5 a midfielder -> 3 DEF, 5 MID, 2 FWD
        pos[pid] = "MID"
    pts = {i: 2 for i in pos}
    mins = {i: 90 for i in pos}
    mins[2], pts[2] = 0, 0                      # a defender is out
    pts[14] = 20                                # bench order: 13 DEF, 14 MID, 15 FWD
    r = scoring.score_lineup(info, pos, pts, mins)
    assert [2, 13] in r["autosubs"]


def test_goalkeeper_autosub():
    pts = {i: 2 for i in POS}
    mins = {i: 90 for i in POS}
    mins[1], pts[1] = 0, 0
    r = scoring.score_lineup(_info(), POS, pts, mins)
    assert [1, 12] in r["autosubs"]


# ---- the page --------------------------------------------------------------------------------------------------------
def _seed_two_weeks():
    os.environ["FPL_AUTH_DB"] = SHARED_DB
    ai_store.init_tables()
    ai_store.clear_all()
    for n in (7, 8):
        Wn = World(seed=7, next_gw=n)
        out = model.build_model(Wn.bootstrap(), Wn.fixtures_json(), pd.concat(Wn.live.values(), ignore_index=True), None)
        dl = out.events.loc[out.events["id"] == n, "deadline"].iloc[0].to_pydatetime()
        ai_runner.run_cycle(out, now=dl - timedelta(hours=5), live_fetcher=lambda g, Wn=Wn: Wn.live[g])


def test_page_shows_live_points_per_player(monkeypatch):
    _seed_two_weeks()
    from ui import actions, data
    ids = list(fake_env.W.players["id"])
    frame = pd.DataFrame({"id": ids, "gw": 8, "minutes": 90.0, "total_points": 5.0})
    monkeypatch.setattr(data, "ai_live_frame", lambda gw, minute: frame)
    t = AppTest.from_file(SCRIPT, default_timeout=120)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    t.session_state["page"] = actions.PAGE_AI
    t.run()
    assert not t.exception, t.exception
    html = " ".join(m.value for m in t.markdown)
    assert "<span class='live-pill'" in html or "live-pill final" in html
    assert "5 pts" in html or "5×2 = 10" in html                          # each player shows what he scored
    assert "GW8 points" in html and "Season total" in html
    ai_store.clear_all()


def test_page_shows_standings_and_squad():
    os.environ["FPL_AUTH_DB"] = SHARED_DB
    ai_store.init_tables()
    ai_store.clear_all()
    W = fake_env.W
    for n in (7, 8):                                       # an earlier gameweek is scored, then the next is decided
        Wn = World(seed=7, next_gw=n)
        out = model.build_model(Wn.bootstrap(), Wn.fixtures_json(), pd.concat(Wn.live.values(), ignore_index=True), None)
        dl = out.events.loc[out.events["id"] == n, "deadline"].iloc[0].to_pydatetime()
        ai_runner.run_cycle(out, now=dl - timedelta(hours=5), live_fetcher=lambda g, Wn=Wn: Wn.live[g])
    from ui import actions
    t = AppTest.from_file(SCRIPT, default_timeout=120)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()                                                # loads the linked team (which opens My Squad)
    t.session_state["page"] = actions.PAGE_AI
    t.run()
    assert not t.exception, t.exception
    text = " ".join(m.value for m in t.markdown)
    assert "Beat the AI" in text and "team · GW8" in text and "You vs the AI" in text
    assert any("class='pcard" in m.value or 'class="pcard' in m.value for m in t.markdown)   # drawn on a pitch
    assert sum(1 for b in t.button if "cbtn_ailive_" in (b.key or "")) == 15          # every AI player opens his profile
    assert any("report card" in e.label for e in t.expander)                       # how accurate was the model?
    ai_store.clear_all()


# ---- live points ---------------------------------------------------------------------------------------------------
def _frame(rows):
    return pd.DataFrame([{"id": i, "gw": 8, "minutes": m, "total_points": p} for i, (m, p) in rows.items()])


def test_live_pending_players_are_not_subbed_out_or_replaced_as_captain():
    from core import ai_live
    info = _info()
    pos = dict(POS)
    team_of = {i: (1 if info[i]["order"] <= 8 else 2) for i in info}          # clubs 1 and 2
    cap = next(i for i, v in info.items() if v["is_cap"])
    rec = {"gw": 8, "info": info, "chip": None, "hit": 0}
    pts = {i: 2 for i in info}
    mins = {i: 90 for i in info}
    for i in info:                                           # club 2 hasn't kicked off: nobody there has minutes yet
        if team_of[i] == 2:
            mins[i], pts[i] = 0, 0
    live = pd.DataFrame([{"id": i, "gw": 8, "minutes": mins[i], "total_points": pts[i]} for i in info])
    res = ai_live.score_live(rec, pos, team_of, live, {1: "done", 2: "upcoming"})
    assert res["autosubs"] == []                             # nothing is replaced before his club has played
    assert res["states"][next(i for i in info if team_of[i] == 2)] == "upcoming"
    # once club 2's matches are over and they didn't play, the usual automatic substitutions apply
    res2 = ai_live.score_live(rec, pos, team_of, live, {1: "done", 2: "done"})
    assert all(v in ("dnp", "played") for v in res2["states"].values())
    assert cap in res["states"]


def test_player_text_labels():
    from core import ai_live
    res = {"players": [{"id": 1, "pts": 6, "mult": 2, "minutes": 90, "role": "xi"},
                       {"id": 2, "pts": 0, "mult": 1, "minutes": 0, "role": "xi"},
                       {"id": 3, "pts": -1, "mult": 1, "minutes": 40, "role": "xi"}],
           "states": {1: "playing", 2: "upcoming", 3: "played"}, "autosubs": []}
    assert ai_live.player_text(1, res)[0] == "6×2 = 12" and "pts-live" in ai_live.player_text(1, res)[1]
    assert ai_live.player_text(2, res)[0] == "Yet to play"
    assert "pts-neg" in ai_live.player_text(3, res)[1]


def test_team_status_handles_double_gameweeks():
    from core import ai_live
    fx = pd.DataFrame([
        {"event": 8, "team_h": 1, "team_a": 2, "finished": True, "team_h_score": 1.0, "team_a_score": 0.0},
        {"event": 8, "team_h": 1, "team_a": 3, "finished": False, "team_h_score": float("nan"), "team_a_score": float("nan")},
        {"event": 8, "team_h": 4, "team_a": 5, "finished": False, "team_h_score": 0.0, "team_a_score": 0.0}])
    st_ = ai_live.team_status(fx, 8)
    assert st_[1] == "live" and st_[2] == "done" and st_[3] == "upcoming" and st_[4] == "live"
    assert ai_live.team_status(fx, 9) == {}


def test_still_to_play_counts_only_starters_who_have_not_kicked_off():
    import pandas as pd
    from core import ai_live
    f = pd.DataFrame([
        dict(event=9, team_h=1, team_a=2, finished=False, team_h_score=1.0, team_a_score=0.0, kickoff_time="2026-11-01T10:00:00Z"),  # long over
        dict(event=9, team_h=3, team_a=4, finished=False, team_h_score=float("nan"), team_a_score=float("nan"), kickoff_time="2099-01-01T10:00:00Z"),
        dict(event=9, team_h=5, team_a=6, finished=False, team_h_score=0.0, team_a_score=0.0, kickoff_time="2026-11-02T10:00:00Z")])
    st = ai_live.team_status(f, 9, now="2026-11-02T10:30:00Z")
    assert st[1] == st[2] == "done" and st[3] == st[4] == "upcoming" and st[5] == st[6] == "live"
    res = {"players": [{"id": i, "role": "xi"} for i in range(1, 6)],
           "states": {1: "played", 2: "dnp", 3: "upcoming", 4: "upcoming", 5: "playing"}}
    assert ai_live.still_to_play(res) == (2, 1)


def test_chart_helpers():
    from ui import charts
    assert charts._nice_max(127)[0] >= 127
    assert charts.color_for("The AI", 0) != charts.color_for("x (you)", 1)


def test_ai_moves_lists_only_gameweeks_with_a_change():
    from core import ai_moves
    import pandas as pd
    pl = pd.DataFrame({"position": ["GKP", "DEF", "DEF", "MID", "MID"], "web_name": list("ABCDE"), "now_cost": [5.0] * 5}, index=range(1, 6))

    def rec(gw, ids, xi, cap, **kw):
        info = {i: {"order": (n + 1 if i in xi else 12), "is_cap": i == cap, "is_vice": False} for n, i in enumerate(ids)}
        return {"gw": gw, "ids": ids, "played_ids": ids, "info": info, "chip": None, "hit": 0, "transfers": [], **kw}
    w1 = rec(1, [1, 2, 3, 4], [1, 2, 3, 4], 4)
    w2 = rec(2, [1, 2, 3, 4], [1, 2, 3, 4], 4)                      # nothing changed
    w3 = rec(3, [1, 2, 3, 5], [1, 2, 3, 5], 5, transfers=[[4, 5]], hit=0)
    w4 = rec(4, [1, 2, 3, 5], [1, 2, 3, 5], 3, chip="BB")           # new captain + chip
    weeks = {1: w1, 2: w2, 3: w3, 4: w4}
    mv = ai_moves.all_moves(weeks, {3: {"autosubs": [(2, 3)]}}, pl)
    assert [m["gw"] for m in mv] == [4, 3]                           # GW2 had no move
    assert mv[1]["transfers"] == [(4, 5)] and mv[1]["autosubs"] == [(2, 3)]
    assert mv[0]["chip"] == "BB" and mv[0]["captain"] == (5, 3)


def test_everyone_section_compares_with_the_average_and_top_score():
    from streamlit.testing.v1 import AppTest

    def app():
        import pandas as pd
        from types import SimpleNamespace
        from ui import ai_page
        ev = pd.DataFrame({"id": [7, 8], "average_entry_score": [41, 50], "highest_score": [118, 120]})
        out = SimpleNamespace(events=ev, finished=[7, 8])
        weeks = {7: {}, 8: {}}
        results = {7: {"net": 52}, 8: {"net": 44}}
        ai_page._everyone_section(out, weeks, results, None)

    t = AppTest.from_function(app, default_timeout=60)
    t.run()
    assert not t.exception, t.exception
    html = " ".join(m.value for m in t.markdown)
    assert "The AI vs every FPL manager" in html and "+5" in html and "1 / 2" in html and "Top score" in html
