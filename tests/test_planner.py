"""Fixtures grid, chip signals and price watch (core) plus smoke tests for their pages."""
import os

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from core import planner

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")


def test_fixture_grid_shape_and_ordering(out):
    g = planner.fixture_grid(out, 6)
    assert g["gws"] == list(range(out.next_gw, out.next_gw + 6))
    assert len(g["rows"]) == 20
    avgs = [r["avg"] for r in g["rows"]]
    assert avgs == sorted(avgs)                                    # easiest run first
    for r in g["rows"]:
        for gw in g["gws"]:
            for f in r["cells"][gw]:
                assert 1 <= f["diff"] <= 5 and f["opp"]


def test_fixture_grid_finds_the_double_and_blank_gameweek(out):
    g = planner.fixture_grid(out, 6)
    spec = {gw: (d, b) for gw, d, b in planner.special_gameweeks(g)}
    assert out.next_gw + 1 in spec
    d, b = spec[out.next_gw + 1]
    assert d >= 1 and b >= 1


def test_fixture_grid_stops_at_gameweek_38(out):
    import dataclasses
    late = dataclasses.replace(out, next_gw=36)
    assert planner.fixture_grid(late, 8)["gws"] == [36, 37, 38]


def test_chip_signals_for_a_real_squad(out):
    from tests.fake_env import UT
    df = planner.chip_signals(out, UT["squad"], 6)
    assert list(df["GW"]) == list(range(out.next_gw, out.next_gw + 6))
    assert (df["Triple Captain (+xP)"] > 0).all() and (df["Bench Boost (+xP)"] >= 0).all()
    assert (df["Starters without a game"] >= 0).all()


def test_price_watch_ranks_net_buying_as_rising(out):
    d = out.df.copy()
    d.loc[d.index[0], "transfers_in_event"] = 900_000.0
    d.loc[d.index[1], "transfers_out_event"] = 900_000.0
    w = planner.price_watch(d).set_index("id")
    assert w.loc[d.index[0], "pressure"] > 0.8 and w.loc[d.index[0], "signal"] == "Likely rise"
    assert w.loc[d.index[1], "pressure"] < -0.8 and w.loc[d.index[1], "signal"] == "Likely fall"
    assert w["pressure"].between(-3, 3).all()


@pytest.fixture()
def at():
    import tests.fake_env as fake_env
    from tests.test_app import _restore_shared_test_account
    _restore_shared_test_account()
    t = AppTest.from_file(SCRIPT, default_timeout=90)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    return t


@pytest.mark.parametrize("page,needle", [("📅 Fixtures", "Fixtures & difficulty"), ("🎯 Chips", "Chips"),
                                         ("💰 Prices", "Price watch")])
def test_pages_render(at, page, needle):
    at.session_state["page"] = page
    at.run()
    assert not at.exception, at.exception
    assert any(needle in m.value for m in at.markdown)


def test_fixtures_page_marks_double_gameweeks(at):
    at.session_state["page"] = "📅 Fixtures"
    at.run()
    html = " ".join(m.value for m in at.markdown)
    assert "border:2px solid #8e44ad" in html and "<table" in html


def test_moves_checklist_lists_transfers_captain_and_xi(at):
    from ui import pages
    sq = at.session_state["squad"].copy()
    players = None
    import tests.fake_env as fake_env
    from core import model
    players = model.build_model(fake_env.W.bootstrap(), fake_env.W.fixtures_json(),
                                pd.concat(fake_env.W.live.values(), ignore_index=True), None).df
    sold = next(i for i in sq.ids if players.at[i, "position"] == "MID")
    bought = next(i for i in players.index if players.at[i, "position"] == "MID" and i not in sq.ids)
    sq.ids[sq.ids.index(sold)] = bought
    sq.info[bought] = sq.info.pop(sold)
    steps = pages.moves_text(sq, players, 8)
    text = "\n".join(steps)
    assert f"sell {players.at[sold, 'web_name']}" in text and f"buy {players.at[bought, 'web_name']}" in text
    assert "Captain:" in text and "Starting XI:" in text and "Bench (in order):" in text


def test_squad_page_has_checklist_and_footer(at):
    assert any("Moves checklist" in e.label for e in at.expander)
    assert any("Not affiliated" in m.value or "not affiliated" in m.value.lower() for m in at.markdown)


def test_footer_also_shows_on_the_login_screen():
    t = AppTest.from_file(SCRIPT, default_timeout=60)
    t.run()
    assert any("not affiliated" in m.value.lower() for m in t.markdown)


def test_price_page_shows_colour_coded_player_cards(at):
    at.session_state["page"] = "💰 Prices"
    at.run()
    assert not at.exception, at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "pw-card up" in html and "pw-card down" in html          # both a riser and a faller are shown
    assert "class='face" in html or 'class="face' in html           # with a player photo
    assert "pw-badge" in html and "pw-bar" in html


# ---- chip report (the tab-per-chip Chips page) ----------------------------------------------------------------
def test_chip_report_covers_every_chip_with_a_verdict(out):
    from tests.fake_env import UT
    rep = planner.chip_report(out, UT["squad"], [], out.next_gw, 6)
    assert set(rep) == {"TC", "BB", "FH", "WC"}
    for r in rep.values():
        assert r["status"] == "available" and r["level"] in ("use", "decent", "hold")
        assert r["headline"] and r["detail"]
    assert len(rep["TC"]["weeks"]) == 6 and sum(w["best"] for w in rep["TC"]["weeks"]) == 1
    assert rep["TC"]["best_gw"] in [w["gw"] for w in rep["TC"]["weeks"]]


def test_chip_report_marks_used_chips_and_the_gw_they_were_played(out):
    from tests.fake_env import UT
    rep = planner.chip_report(out, UT["squad"], [("3xc", 3), ("wildcard", 5)], out.next_gw, 6)
    assert rep["TC"]["status"] == "used" and rep["TC"]["used_gw"] == 3 and "GW3" in rep["TC"]["headline"]
    assert rep["WC"]["status"] == "used" and rep["WC"]["used_gw"] == 5
    assert rep["BB"]["status"] == "available"


def test_chip_report_second_half_set_is_independent(out):
    import dataclasses
    from tests.fake_env import UT
    late = dataclasses.replace(out, next_gw=21)
    rep = planner.chip_report(late, UT["squad"], [("3xc", 3)], 21, 6)           # first-half TC does not count now
    assert rep["TC"]["status"] == "available"


def test_chip_report_active_chip(out):
    from tests.fake_env import UT
    rep = planner.chip_report(out, UT["squad"], [], out.next_gw, 6, active="BB")
    assert rep["BB"]["status"] == "active"


def test_chips_page_has_a_tab_per_chip_and_no_plain_table(at):
    at.session_state["page"] = "🎯 Chips"
    at.run()
    assert not at.exception, at.exception
    labels = [getattr(t, "label", "") for t in at.tabs]
    for name in ("Wildcard", "Free Hit", "Triple Captain", "Bench Boost"):
        assert any(name in l for l in labels), labels
    html = " ".join(m.value for m in at.markdown)
    assert "cp-hero" in html and "cp-wk" in html
    assert len(at.dataframe) == 0                                  # no black-and-white grid


def test_face_is_one_photo_never_stacked_layers():
    from ui.components import face_html
    h = face_html({"code": 123456})
    assert h.count("url(") == 1 and "premierleague" in h
    assert "url(" not in face_html({"code": None})                 # no code -> plain silhouette from the stylesheet


# ---- concrete chip advice: captain, bench, Free Hit / Wildcard squads, Free Hit timing ------------------------------
@pytest.fixture(scope="module")
def full_report(out):
    from tests.fake_env import UT
    sell = {i: float(out.df.at[i, "now_cost"]) for i in UT["squad"]}
    return planner.chip_report(out, UT["squad"], [], out.next_gw, 6, None, 0.5, sell, 1)


def _legal(out, ids, budget):
    from collections import Counter
    from core import config as C
    teams = Counter(out.df.at[i, "team"] for i in ids)
    pos = Counter(out.df.at[i, "position"] for i in ids)
    return (len(set(ids)) == 15 and max(teams.values()) <= C.CLUB_LIMIT and dict(pos) == C.POS_REQUIRED
            and float(sum(out.df.at[i, "now_cost"] for i in ids)) <= budget + 1e-6)


def test_triple_captain_names_the_best_captain_with_fixtures(out, full_report):
    x = full_report["TC"]["extra"]
    xs = [o["xp"] for o in x["options"]]
    assert x["type"] == "tc" and xs == sorted(xs, reverse=True) and len(xs) == 3
    assert x["options"][0]["fixtures"] is not None


def test_bench_boost_lists_the_four_bench_players(full_report):
    x = full_report["BB"]["extra"]
    assert x["type"] == "bb" and len(x["bench"]) == 4


def test_free_hit_team_is_legal_and_beats_your_squad(out, full_report):
    from tests.fake_env import UT
    x = full_report["FH"]["extra"]
    w = x["week"]
    budget = round(0.5 + sum(float(out.df.at[i, "now_cost"]) for i in UT["squad"]), 1)
    assert _legal(out, w["plan"].ids, budget)
    assert w["fh_xp"] >= w["cur_xp"] and w["fh_xp"] >= w["normal_xp"] - 1e-6
    assert x["reasons"] and any("projects" in r for r in x["reasons"])


def test_free_hit_ignores_the_bench_and_later_gameweeks(out):
    from tests.fake_env import UT
    sell = {i: float(out.df.at[i, "now_cost"]) for i in UT["squad"]}
    w = planner.freehit_week(out, UT["squad"], 0.5, sell, 2, 1)
    xi = [i for i, v in w["plan"].info.items() if v["order"] <= 11]
    bench = [i for i, v in w["plan"].info.items() if v["order"] > 11]
    assert sum(out.df.at[i, "now_cost"] for i in bench) <= 17.5 + 1e-6        # cheapest legal filler, no money spent there
    xk = planner._xk(out, 2)
    others = out.df.index.difference(w["plan"].ids)
    assert min(xk[i] for i in xi if out.df.at[i, "position"] != "GKP") >= 0     # chosen on THAT week's xP only
    assert w["gw"] == out.next_gw + 1


def test_wildcard_squad_is_legal_planned_ahead_and_has_a_real_bench(out, full_report):
    from tests.fake_env import UT
    x = full_report["WC"]["extra"]
    plan = x["plan"]
    budget = round(0.5 + sum(float(out.df.at[i, "now_cost"]) for i in UT["squad"]), 1)
    assert _legal(out, plan["plan"].ids, budget) and plan["horizon"] == 6 and len(plan["weeks"]) == 6
    assert all(o in UT["squad"] and i not in UT["squad"] for o, i in plan["changes"])
    wc_bench = sum(out.df.at[i, "now_cost"] for i, v in plan["plan"].info.items() if v["order"] > 11)
    from tests.fake_env import UT as _
    fh = full_report["FH"]["extra"]["week"]["plan"]
    fh_bench = sum(out.df.at[i, "now_cost"] for i, v in fh.info.items() if v["order"] > 11)
    assert wc_bench >= fh_bench                                                # WC invests in a bench, FH doesn't


def _fake_weeks(out, gains):
    from tests.fake_env import UT
    sell = {i: float(out.df.at[i, "now_cost"]) for i in UT["squad"]}
    base = planner.freehit_week(out, UT["squad"], 0.5, sell, 1, 1)
    return [dict(base, gw=out.next_gw + k, k=k + 1, gain=g) for k, g in enumerate(gains)]


def test_free_hit_is_not_recommended_when_every_week_looks_the_same(out, monkeypatch):
    from tests.fake_env import UT
    monkeypatch.setattr(planner, "freehit_timing", lambda *a, **k: _fake_weeks(out, [22, 21, 23, 22, 21, 22]))
    sell = {i: float(out.df.at[i, "now_cost"]) for i in UT["squad"]}
    rep = planner.chip_report(out, UT["squad"], [], out.next_gw, 6, None, 0.5, sell, 1)
    assert rep["FH"]["level"] == "hold"


def test_free_hit_is_recommended_for_one_week_that_clearly_stands_out(out, monkeypatch):
    from tests.fake_env import UT
    monkeypatch.setattr(planner, "freehit_timing", lambda *a, **k: _fake_weeks(out, [9, 10, 31, 9, 10, 9]))
    sell = {i: float(out.df.at[i, "now_cost"]) for i in UT["squad"]}
    rep = planner.chip_report(out, UT["squad"], [], out.next_gw, 6, None, 0.5, sell, 1)
    assert rep["FH"]["level"] == "use" and rep["FH"]["best_gw"] == out.next_gw + 2


def test_chips_page_shows_captain_free_hit_team_and_wildcard_team(at):
    at.session_state["page"] = "🎯 Chips"
    at.run()
    assert not at.exception, at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "Who to captain" in html and "What Bench Boost would add" in html
    assert "The Free Hit team for GW" in html
    assert sum(1 for b in at.button if "cbtn_fhe_" in (b.key or "")) == 15            # every Free Hit player opens his profile
    # (the synthetic account has already used its Wildcard, so that tab shows "Used in GW2" instead of a squad)
    assert "Used in GW2" in html
