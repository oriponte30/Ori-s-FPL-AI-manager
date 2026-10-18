"""Captain picker, squad health, compare, report card and season review (core, no Streamlit)."""
import dataclasses

import pandas as pd

from core import insights
from tests.fake_env import UT


def _ids():
    return list(UT["squad"])


def test_captain_picks_are_ranked_and_tagged(out):
    r = insights.captain_picks(out, _ids(), current_captain=_ids()[-1], n=5)
    safe = [p["safe"] for p in r["picks"]]
    assert safe == sorted(safe, reverse=True) and len(r["picks"]) == 5
    assert r["best"]["tags"][0] == "top" and r["best"]["id"] == r["picks"][0]["id"]
    assert all(p["reason"] for p in r["picks"])
    assert r["gain"] >= 0
    assert r["current"]["id"] == _ids()[-1]


def test_captain_picks_skips_players_who_will_not_play(out):
    df = out.df.copy()
    top = insights.captain_picks(out, _ids())["best"]["id"]
    df.loc[top, "chance_next"] = 0.0
    r = insights.captain_picks(dataclasses.replace(out, df=df), _ids())
    assert top not in [p["id"] for p in r["picks"]]


def test_squad_health_lists_the_injured_with_an_affordable_replacement(out):
    ids = _ids()
    df = out.df.copy()
    hurt = ids[3]
    df.loc[hurt, ["chance_next"]] = 0.0
    df.loc[hurt, "status"] = "i"
    df.loc[hurt, "news"] = "Hamstring injury"
    o = dataclasses.replace(out, df=df)
    info = {i: {"order": k + 1} for k, i in enumerate(ids)}
    rows = insights.squad_health(o, ids, info, bank=1.0, selling={i: float(df.at[i, "now_cost"]) for i in ids})
    r = next(x for x in rows if x["id"] == hurt)
    assert rows[0]["severity"] == "out"                            # the worst cases are listed first
    assert r["severity"] == "out" and r["status"] == "Injured" and r["news"] == "Hamstring injury"
    rep = r["replacement"]
    assert rep and rep["id"] not in ids and df.at[rep["id"], "position"] == df.at[hurt, "position"]
    assert rep["price"] <= df.at[hurt, "now_cost"] + 1.0 + 1e-9


def test_squad_health_is_empty_for_a_fit_squad(out):
    df = out.df.copy()
    df["chance_next"], df["status"] = 100.0, "a"
    assert insights.squad_health(dataclasses.replace(out, df=df), _ids(), {}, 0.0) == []


def test_compare_players_picks_a_winner_per_row(out):
    ids = list(out.df.sort_values("xp", ascending=False).index[:3])
    c = insights.compare_players(out, ids)
    assert len(c["players"]) == 3 and c["verdict"].startswith("**")
    assert c["winners"].get("xp") == ids[0]
    assert insights.compare_players(out, [ids[0]])["verdict"] == ""


def test_report_card_measures_the_miss():
    weeks = {1: {"xp": 60.0}, 2: {"xp": 55.0}, 3: {"xp": 50.0}, 4: {}}
    results = {1: {"gross": 50}, 2: {"gross": 65}, 3: {"gross": 52}, 4: {"gross": 40}}
    rc = insights.report_card(weeks, results)
    assert rc["n"] == 3 and abs(rc["mae"] - (10 + 10 + 2) / 3) < 1e-9
    assert abs(rc["bias"] - ((-10 + 10 + 2) / 3)) < 1e-9
    assert rc["within10"] == 1.0 and "predicted 165" in insights.report_card_text(rc)
    assert insights.report_card({}, {})["n"] == 0


def test_season_summary(world):
    s = insights.season_summary(UT["history"])
    assert s["n"] == len(UT["history"]["current"]) and s["best"][1] >= s["worst"][1]
    assert insights.season_summary({})["n"] == 0


def test_transfer_audit_compares_in_against_out(out, live):
    ids = _ids()
    a, b = ids[0], ids[1]
    t = [{"event": 2, "element_in": a, "element_out": b}]
    r = insights.transfer_audit(t, live, out.df, last_finished=out.next_gw - 1, window=3)
    row = r["rows"][0]
    look = live.set_index(["gw", "id"])["total_points"]
    assert row["in_pts"] == sum(float(look.get((g, a), 0)) for g in (2, 3, 4))
    assert row["out_pts"] == sum(float(look.get((g, b), 0)) for g in (2, 3, 4))
    assert r["total"] == row["diff"] and row["weeks"] == 3
    assert insights.transfer_audit([{"event": out.next_gw, "element_in": a, "element_out": b}], live, out.df,
                                   out.next_gw - 1)["rows"] == []        # nothing played yet


def _pk(started=(), benched=()):
    return {"picks": [{"element": e, "position": 3} for e in started] + [{"element": e, "position": 13} for e in benched]}


def test_transfer_audit_only_counts_weeks_the_new_player_started(out, live):
    a, b = _ids()[0], _ids()[1]
    t = [{"event": 2, "element_in": a, "element_out": b}]
    look = live.set_index(["gw", "id"])["total_points"]
    picks = {2: _pk(started=[a]), 3: _pk(benched=[a]), 4: _pk(started=[a])}          # benched in GW3: that week is ignored
    r = insights.transfer_audit(t, live, out.df, out.next_gw - 1, window=3, picks_by_gw=picks)
    row = r["rows"][0]
    assert row["started"] == 2 and row["benched"] == 1 and not row["idle"]
    assert row["in_pts"] == sum(float(look.get((g, a), 0)) for g in (2, 4))
    assert row["out_pts"] == sum(float(look.get((g, b), 0)) for g in (2, 4))


def test_transfer_audit_bench_only_signing_has_no_effect(out, live):
    a, b = _ids()[0], _ids()[1]
    t = [{"event": 2, "element_in": a, "element_out": b}]
    picks = {g: _pk(benched=[a]) for g in (2, 3, 4)}
    r = insights.transfer_audit(t, live, out.df, out.next_gw - 1, window=3, picks_by_gw=picks)
    row = r["rows"][0]
    assert row["idle"] and row["started"] == 0 and row["diff"] == 0 and row["in_pts"] == 0
    assert r["total"] == 0 and r["good"] == 0 and r["bad"] == 0 and r["idle"] == 1


def test_captain_audit_counts_regret(out, live):
    gw = out.next_gw - 1
    r = insights.captain_audit({gw: UT["picks"][gw]}, live, out.df)
    assert r["n"] == 1
    row = r["rows"][0]
    assert row["regret"] >= 0 and row["best_pts"] >= row["cap_pts"] - 1e-9
    assert insights.captain_audit({}, live, out.df)["n"] == 0
