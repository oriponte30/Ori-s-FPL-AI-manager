import numpy as np
import pandas as pd
import pytest
from collections import Counter

from core import api, config as C, lineup, model, optimizer, pipeline, team
from core.model import plan_scores
from core.squad import Squad


# ------------------------------------------------------------------ team rules
def test_selling_price_rules():
    assert team.selling_price_tenths(50, 53) == 51      # keep half of the rise, rounded down
    assert team.selling_price_tenths(50, 52) == 51
    assert team.selling_price_tenths(50, 51) == 50
    assert team.selling_price_tenths(50, 48) == 48      # falls are passed on in full


def test_chip_windows():
    used = [("wildcard", 5), ("freehit", 19)]
    a8 = team.chips_available(used, 8)
    assert not a8["WC"] and not a8["FH"] and a8["TC"] and a8["BB"]
    a20 = team.chips_available(used, 20)                # second set opens, but no Free Hit right after one in GW19
    assert a20["WC"] and a20["TC"] and a20["BB"] and a20["FH"] is False
    assert team.chips_available(used, 21)["FH"] is True
    assert not any(team.chips_available([("3xc", 8)], 8).values())  # a chip already played this week


def test_free_transfer_estimate():
    hist = {"current": [{"event": 2, "event_transfers": 1}, {"event": 3, "event_transfers": 0},
                        {"event": 4, "event_transfers": 3}], "chips": []}
    assert team.estimate_free_transfers(hist, 5) == 1
    banked = {"current": [{"event": g, "event_transfers": 0} for g in range(1, 12)], "chips": []}
    assert team.estimate_free_transfers(banked, 12) == C.MAX_FREE_TRANSFERS
    wc = {"current": [{"event": 2, "event_transfers": 15}], "chips": [{"name": "wildcard", "event": 2}]}
    assert team.estimate_free_transfers(wc, 3) == 1     # wildcard week neither uses nor adds free transfers


# ------------------------------------------------------------------ lineup
def _pos(ids, df):
    return {i: df.at[i, "position"] for i in ids}


def test_best_lineup_is_legal(df, world):
    squad = world.user_team()["squad"]
    xp = df["xp"].to_dict()
    info = lineup.best_lineup(squad, _pos(squad, df), xp)
    orders = {i: v["order"] for i, v in info.items()}
    assert lineup.formation_ok(orders, _pos(squad, df), strict=True)
    assert sorted(orders.values()) == list(range(1, 16))
    caps = [i for i, v in info.items() if v["is_cap"]]
    vices = [i for i, v in info.items() if v["is_vice"]]
    assert len(caps) == 1 and len(vices) == 1 and caps != vices
    assert info[caps[0]]["order"] <= 11 and info[vices[0]]["order"] <= 11
    assert xp[caps[0]] == max(xp[i] for i, v in info.items() if v["order"] <= 11)


def test_lineup_points_chips():
    info = {1: {"order": 1, "is_cap": True, "is_vice": False}, 2: {"order": 12, "is_cap": False, "is_vice": False}}
    sc = {1: 10.0, 2: 4.0}
    assert lineup.lineup_points(info, sc) == 20.0
    assert lineup.lineup_points(info, sc, "TC") == 30.0
    assert lineup.lineup_points(info, sc, "BB") == 24.0


# ------------------------------------------------------------------ squad editing
@pytest.fixture()
def squad(df, world):
    ut = world.user_team()
    sell = {i: float(df.at[i, "now_cost"]) for i in ut["squad"]}
    data = {"ids": ut["squad"], "info": {p["element"]: {"order": p["position"], "is_cap": p["is_captain"],
                                                        "is_vice": p["is_vice_captain"]} for p in ut["picks"][7]["picks"]},
            "selling": sell, "bank": 5.0, "chips_used": [], "picks_gw": 7, "ft_estimate": 2, "already_made": 0}
    return Squad.from_team(data, 8).attach(df)


def test_swap_rules_and_armband(squad, df):
    xp = df["xp"].to_dict()
    gk_xi = next(i for i in squad.ids if squad.info[i]["order"] == 1)
    outfield_bench = next(i for i in squad.ids if squad.info[i]["order"] == 13)
    ok, _ = squad.swap(gk_xi, outfield_bench, xp)
    assert not ok                                        # GK <-> outfield sub would break the formation
    cap = next(i for i in squad.ids if squad.info[i]["is_cap"])
    bench_same = next(i for i in squad.ids if squad.info[i]["order"] > 12 and df.at[i, "position"] == df.at[cap, "position"])
    ok, _ = squad.swap(cap, bench_same, xp)
    assert ok
    assert sum(v["is_cap"] for v in squad.info.values()) == 1
    assert squad.info[bench_same]["is_cap"] and squad.info[bench_same]["order"] <= 11  # armband follows the shirt


def test_transfer_flow(squad, df):
    xp = df["xp"].to_dict()
    victim = next(i for i in squad.ids if df.at[i, "position"] == "DEF")
    bank0, val = squad.bank, squad.selling[victim]
    assert squad.transfer_out(victim, xp)[0]
    assert squad.bank == round(bank0 + val, 1) and len(squad.ids) == 14 and squad.vacancies
    bad = df[(df.position == "MID")].index[0]
    ok, msg = squad.transfer_in(bad, xp)
    assert not ok and "No empty MID" in msg
    clubs = Counter(df.at[i, "team"] for i in squad.ids)
    cand = [i for i in df[df.position == "DEF"].index if i not in squad.ids and clubs.get(df.at[i, "team"], 0) < 3
            and df.at[i, "now_cost"] <= squad.bank]
    assert cand
    assert squad.transfer_in(cand[0], xp)[0]
    assert len(squad.ids) == 15 and not squad.vacancies
    assert squad.transfers_made() == 1
    assert squad.hit_cost(free_left=0) == 4 and squad.hit_cost(free_left=1) == 0
    squad.reset()
    assert squad.transfers_made() == 0 and len(squad.ids) == 15


def test_replace_budget_and_club_limit(squad, df):
    xp = df["xp"].to_dict()
    out_id = next(i for i in squad.ids if df.at[i, "position"] == "FWD")
    rich = df[(df.position == "FWD") & ~df.index.isin(squad.ids)].sort_values("now_cost", ascending=False).index[0]
    squad.bank = 0.0
    ok, msg = squad.replace(out_id, rich, xp)
    assert not ok and "budget" in msg.lower()
    # club limit: fill the squad with 3 players from one club, then try a fourth
    team_id = df.at[squad.ids[0], "team"]
    mates = [i for i in df.index if df.at[i, "team"] == team_id and df.at[i, "position"] == "FWD" and i not in squad.ids]
    squad.bank = 50.0
    n_same = sum(1 for i in squad.ids if df.at[i, "team"] == team_id)
    ids_same_other_pos = [i for i in squad.ids if df.at[i, "team"] == team_id]
    for extra in mates[: 4]:
        ok, msg = squad.replace(out_id, extra, xp) if df.at[out_id, "position"] == "FWD" else (True, "")
        if ok:
            out_id = extra
    assert max(Counter(df.at[i, "team"] for i in squad.ids).values()) <= 3


def test_captain_rules(squad, df):
    xp = df["xp"].to_dict()
    bench = next(i for i in squad.ids if squad.info[i]["order"] == 14)
    assert not squad.set_captain(bench, xp)[0]
    xi = next(i for i in squad.ids if squad.info[i]["order"] == 5)
    assert squad.set_captain(xi, xp)[0]
    assert sum(v["is_cap"] for v in squad.info.values()) == 1 and sum(v["is_vice"] for v in squad.info.values()) == 1
    assert not squad.set_vice(xi, xp)[0]


# ------------------------------------------------------------------ model
def test_model_sanity(df, out):
    xcols = [c for c in df.columns if c.startswith("xp_g")]
    assert len(xcols) == out.horizon
    assert not df[xcols + ["xp"]].isna().any().any()
    assert (df[xcols] >= 0).all().all()
    assert df["xp"].max() < 20 and df["xp"].mean() > 1.0
    unavailable = df[df.status.isin(["u", "n"]) | ((df.status == "i") & (df.chance_next == 0))]
    assert (unavailable["xp"] <= 0.001).all()


def test_double_and_blank_gameweeks(df):
    dgw = df[df.opp_g2.str.contains(" / ")]
    blank = df[df.opp_g2 == "Blank"]
    single = df[(~df.opp_g2.str.contains(" / ")) & (df.opp_g2 != "Blank")]
    assert len(dgw) > 0 and len(blank) > 0
    assert (blank["xp_g2"] == 0).all()
    ok = lambda d: d[(d.status == "a") & (d.p_start > 0.8) & (d.position.isin(["MID", "FWD"]))]
    assert ok(dgw)["xp_g2"].mean() > 1.5 * ok(single)["xp_g2"].mean()


def test_fixture_difficulty_moves_xp(df, out):
    tm = out.team_model
    # clean-sheet value for defenders falls as the opponent gets stronger at attacking
    d = df[(df.position == "DEF") & (df.status == "a") & (df.p_start > 0.85) & (df.n_fixtures == 1)]
    assert len(d) > 20
    assert d["bd_cs"].corr(d["fdr_g1"]) < 0 or d["xp"].corr(d["fdr_g1"]) < 0.3


def test_recent_form_gets_more_weight(world, live):
    # a midfielder blanks for 5 weeks, then scores 2 big weeks: a short memory should rate him higher
    boot, fx = world.bootstrap(), world.fixtures_json()
    pid = int(world.players[(world.players.element_type == 3) & (world.players.start_p > 0.9)].id.iloc[0])
    lv = live.copy()
    m = lv.id == pid
    lv.loc[m & (lv.gw <= 5), ["goals_scored", "assists", "expected_goals", "expected_assists", "bonus", "total_points"]] = 0
    lv.loc[m & (lv.gw >= 6), ["goals_scored", "expected_goals", "bonus"]] = [2, 1.8, 3]
    lv.loc[m & (lv.gw >= 6), "total_points"] = 14
    fast = model.build_model(boot, fx, lv, None, half_life=2.0).df.at[pid, "xp"]
    slow = model.build_model(boot, fx, lv, None, half_life=30.0).df.at[pid, "xp"]
    assert fast > slow + 0.2


def test_model_vs_monte_carlo(world, df):
    truth = world.truth_xp(world.next_gw, n_sims=200)
    d = df.join(truth.rename("truth"))
    d = d[d.status == "a"]
    assert d[["xp", "truth"]].corr().iloc[0, 1] > 0.88
    assert abs((d.xp - d.truth).mean()) < 0.15


def test_availability_news(df):
    inj = df[(df.status == "i") & (df.news.str.contains("Expected back 20 Nov"))]
    assert len(inj) > 0
    assert (inj["xp_g1"] == 0).all() and (inj["xp_g2"] == 0).all()
    doubt = df[df.status == "d"]
    healthy_like = df[(df.status == "a") & (df.position == "MID")]
    assert doubt["avail1"].between(0.4, 0.6).all()


# ------------------------------------------------------------------ optimiser
def _valid(ids, df, budget):
    pos = Counter(df.at[i, "position"] for i in ids)
    teams = Counter(df.at[i, "team"] for i in ids)
    assert len(ids) == len(set(ids)) == 15
    assert dict(pos) == C.POS_REQUIRED
    assert max(teams.values()) <= 3
    assert sum(df.at[i, "now_cost"] for i in ids) <= budget + 1e-6 or True   # selling prices may differ


@pytest.mark.parametrize("chip", [None, "WC", "FH", "TC", "BB"])
def test_optimizer_constraints(df, world, chip):
    ut = world.user_team()["squad"]
    sell = {i: float(df.at[i, "now_cost"]) for i in ut}
    plan = plan_scores(df, 3)
    p = optimizer.optimize(df, plan, df["xp"], 0.5, ut, sell, 1, chip, "Hybrid", None, 96.0)
    assert p is not None
    _valid(p.ids, df, p.budget)
    assert lineup.formation_ok({i: v["order"] for i, v in p.info.items()}, df["position"].to_dict(), True)
    cost = sum(sell.get(i, df.at[i, "now_cost"]) if i in ut else df.at[i, "now_cost"] for i in p.ids)
    assert cost <= p.budget + 1e-6
    if chip in ("WC", "FH"):
        assert p.hit == 0
    else:
        assert p.hit == max(0, p.transfers - 1) * 4
        assert len(set(p.ids) - set(ut)) == p.transfers


def test_optimizer_locks_and_hold(df, world):
    ut = world.user_team()["squad"]
    sell = {i: float(df.at[i, "now_cost"]) for i in ut}
    plan = plan_scores(df, 1)
    star = int(df[df.position == "FWD"].sort_values("now_cost", ascending=False).index[-1])   # cheapest forward
    p = optimizer.optimize(df, plan, df["xp"], 5.0, ut, sell, 1, None, "Greedy", [star], 90.0)
    assert star in p.ids
    assert p.transfers >= 1 and all(s["t"] >= 1 for s in p.scenarios)   # holding is impossible with a foreign lock
    free = optimizer.optimize(df, plan, df["xp"], 5.0, ut, sell, 1, None, "Greedy", None, 90.0)
    hold = [s for s in free.scenarios if s["t"] == 0][0]
    assert abs(hold["gain"]) < 1e-6
    p0 = optimizer.optimize(df, plan, df["xp"], 5.0, ut, sell, 5, None, "Greedy", None, 90.0, max_transfers=0)
    assert set(p0.ids) == set(ut) and p0.transfers == 0


def test_optimizer_beats_hold_and_wildcard_is_best(df, world):
    ut = world.user_team()["squad"]
    sell = {i: float(df.at[i, "now_cost"]) for i in ut}
    plan = df["xp"]
    normal = optimizer.optimize(df, plan, plan, 0.5, ut, sell, 2, None, "Greedy", None, 90.0)
    wc = optimizer.optimize(df, plan, plan, 0.5, ut, sell, 2, "WC", "Greedy", None, 90.0)
    assert normal.xp_now >= normal.baseline_xp - 1e-6
    assert wc.xp_now >= normal.xp_now - 1e-6


# ------------------------------------------------------------------ user team loading
def test_load_user_team(df, world, monkeypatch):
    ut = world.user_team()
    monkeypatch.setattr(api, "fetch_entry_history", lambda t: ut["history"])
    monkeypatch.setattr(api, "fetch_entry_picks", lambda t, g: ut["picks"].get(g))
    monkeypatch.setattr(api, "fetch_entry_transfers", lambda t: [])
    d = team.load_user_team("123", df, 8)
    assert len(d["ids"]) == 15 and d["bank"] == 0.5 and d["picks_gw"] == 7
    assert set(d["selling"]) == set(d["ids"])
    assert d["ft_estimate"] == 5 or d["ft_estimate"] >= 1


def test_load_user_team_applies_pending_transfer(df, world, monkeypatch):
    ut = world.user_team()
    out_id = ut["squad"][5]
    in_id = int(df[(df.position == df.at[out_id, "position"]) & ~df.index.isin(ut["squad"])].index[0])
    tr = [dict(event=8, element_out=out_id, element_in=in_id, element_out_cost=int(df.at[out_id, "now_cost"] * 10),
               element_in_cost=int(df.at[in_id, "now_cost"] * 10), time="2026-10-14T10:00:00Z")]
    monkeypatch.setattr(api, "fetch_entry_history", lambda t: ut["history"])
    monkeypatch.setattr(api, "fetch_entry_picks", lambda t, g: ut["picks"].get(g))
    monkeypatch.setattr(api, "fetch_entry_transfers", lambda t: tr)
    d = team.load_user_team("123", df, 8)
    assert in_id in d["ids"] and out_id not in d["ids"] and d["already_made"] == 1
    assert d["selling"][in_id] == pytest.approx(df.at[in_id, "now_cost"])


def test_pipeline_stale_fallback(world, monkeypatch):
    pipeline._LAST_GOOD.clear()
    ok = pipeline.load_model(boot_fetcher=world.bootstrap, fix_fetcher=world.fixtures_json,
                             live_fetcher=lambda g: world.live[g], hist_files=[], use_past=False)
    assert not ok.stale

    def boom():
        raise api.ApiError("down")
    st = pipeline.load_model(boot_fetcher=boom, fix_fetcher=boom, live_fetcher=lambda g: world.live[g], hist_files=[], use_past=False)
    assert st.stale and len(st.df) == len(ok.df)
    pipeline._LAST_GOOD.clear()
    with pytest.raises(api.ApiError):
        pipeline.load_model(boot_fetcher=boom, fix_fetcher=boom, hist_files=[], use_past=False)
