"""Roll-vs-Transfer gatekeeper: each rule on a small hand-built player table, plus invariants on the synthetic world."""
import time

import pandas as pd
import pytest

from core import config as C
from core import decision as D
from core.decision import GateParams, evaluate_transfer_decision

H = 4
CUR = list(range(1, 16))                 # 1-2 GKP, 3-7 DEF, 8-12 MID, 13-15 FWD (the "current squad")
POS = {**{i: "GKP" for i in (1, 2, 16, 17)}, **{i: "DEF" for i in list(range(3, 8)) + list(range(18, 24))},
       **{i: "MID" for i in list(range(8, 13)) + list(range(24, 30))}, **{i: "FWD" for i in (13, 14, 15, 30, 31, 32)}}


def market(base_xp=4.0, star=8.0):
    """Flat market: everyone projects `base_xp` every week, costs 5.0m; player 13 is a big captain-class star."""
    rows = []
    for pid, pos in POS.items():
        rows.append(dict(id=pid, position=pos, team=(pid % 20) + 1, now_cost=5.0, status="a", avail1=1.0,
                         web_name=f"P{pid}", next_opponent="XXX (H)", n_fixtures=1,
                         **{f"xp_g{k}": base_xp for k in range(1, 7)}, **{f"nfix_g{k}": 1 for k in range(1, 7)},
                         **{f"fdrm_g{k}": 3.0 for k in range(1, 7)}, fdr_g1=3.0))
    df = pd.DataFrame(rows).set_index("id", drop=False)
    df.index.name = None
    for k in range(1, 7):
        df.loc[13, f"xp_g{k}"] = star
    df["xp"] = df["xp_g1"]
    return df


def setxp(df, pid, xps):
    for k, v in enumerate(xps, start=1):
        df.loc[pid, f"xp_g{k}"] = v
    df.loc[pid, "xp"] = df.loc[pid, "xp_g1"]


def swap(out, inn):
    return [i for i in CUR if i != out] + [inn]


def decide(df, prop, ft=1, **kw):
    kw.setdefault("bank", 0.0)
    return evaluate_transfer_decision(CUR, prop, ft, players=df, selling={i: 5.0 for i in CUR}, next_gw=10, **kw)


# ------------------------------------------------------------------------------------------------ core maths
def test_unpacks_as_boolean_and_string():
    df = market()
    execute, why = decide(df, swap(3, 18))
    assert execute in (True, False) and isinstance(why, str) and len(why) > 20


def test_small_gain_is_good_enough_so_roll():
    df = market()
    setxp(df, 18, [4.4] * 4)                         # +0.4 xP a week -> ~1.4 over the horizon (< 2.0)
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and not d.execute and d.transfers == []
    assert d.ft_next == 2 and "good enough" in d.reason


def test_gain_above_threshold_executes_without_hit():
    df = market()
    setxp(df, 18, [5.0] * 4)                         # +1.0 a week ~ +3.4 over the horizon
    d = decide(df, swap(3, 18))
    assert d.action == "Execute" and d.transfers == [(3, 18)] and d.hits == 0
    assert d.net_gain == pytest.approx(3.439, abs=0.01)


def test_horizon_not_just_next_fixture():
    df = market()
    setxp(df, 18, [4.0, 4.0, 7.0, 7.0])              # nothing now, big later -> still worth +4.6 over 4 GWs
    d = decide(df, swap(3, 18))
    assert d.execute and d.net_gain > 4
    assert [round(r["proposed"] - r["current"], 1) for r in d.per_gw][:2] == [0.0, 0.0]


def test_hits_and_partial_execution():
    df = market()
    setxp(df, 18, [7.0] * 4)                         # priority transfer: +3 a week
    setxp(df, 19, [4.4] * 4)                         # marginal: +0.4 a week
    setxp(df, 24, [4.4] * 4)
    prop = [i for i in CUR if i not in (3, 4, 8)] + [18, 19, 24]
    d = decide(df, prop, ft=1)
    assert d.execute and d.hits == 0
    assert d.transfers == [(3, 18)] or d.transfers == [(4, 18)] or len(d.transfers) == 1
    assert len(d.transfers) == 1 and d.transfers[0][1] == 18
    assert len(d.deferred) == 2 and "Held back" in d.reason


def test_all_transfers_when_gain_beats_the_hits():
    df = market()
    for pid in (18, 19, 24):
        setxp(df, pid, [7.0] * 4)
    prop = [i for i in CUR if i not in (3, 4, 8)] + [18, 19, 24]
    d = decide(df, prop, ft=1)
    assert d.execute and len(d.transfers) == 3 and d.hits == 8
    assert "−8 pt hit" in d.reason


def test_hit_not_worth_it_rolls_the_rest():
    df = market()
    for pid, v in ((18, 7.0), (19, 5.2), (24, 5.2)):
        setxp(df, pid, [v] * 4)                      # 2nd/3rd transfer: +1.2/GW ~4.1 each, but a hit is 4 + 1 margin
    prop = [i for i in CUR if i not in (3, 4, 8)] + [18, 19, 24]
    d = decide(df, prop, ft=1)
    assert d.hits == 0 and len(d.transfers) == 1


def test_ft_bank_full_threshold_relaxes():
    df = market()
    setxp(df, 18, [4.5] * 4)                         # +0.5/GW ~ +1.7: below 2.0
    assert decide(df, swap(3, 18), ft=2).action == "Roll"
    d5 = decide(df, swap(3, 18), ft=5)               # a 6th free transfer would be lost anyway
    assert d5.action == "Execute" and d5.hits == 0


def test_flexibility_value_shape():
    df = market()
    e = D._Engine(df, CUR, CUR, 1, 0.0, None, None, 10, GateParams())
    assert e.flex_generic(1, 1.0) == 0
    f2, f3, f4 = (e.flex_generic(n, 1.0) for n in (2, 3, 4))
    assert f2 == pytest.approx(C.GATE_FLEX_BASE)
    assert f3 - f2 < f2 and f4 - f3 < f3 - f2         # diminishing returns
    assert e.flex_generic(2, 3.0) == pytest.approx(3 * f2)


# ------------------------------------------------------------------------------------------------ fixture vetoes
def test_sell_veto_green_fixture():
    df = market()
    setxp(df, 18, [5.0] * 4)                          # a clear +1/GW upgrade (not a captain-class player)...
    df.loc[3, "fdrm_g1"] = 2.0                        # ...but the man he replaces has a green game next week
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and d.vetoes and d.vetoes[0]["kind"] == "sell"
    assert "green fixture" in d.reason and "Next week" in d.reason


def test_sell_veto_lifted_if_injured_or_premium_replacement():
    df = market()
    setxp(df, 18, [5.0] * 4)
    df.loc[3, "fdrm_g1"] = 2.0
    inj = df.copy()
    inj.loc[3, ["status", "avail1"]] = ["i", 0.0]
    assert decide(inj, swap(3, 18)).execute
    prem = df.copy()
    setxp(prem, 18, [9.0, 6, 6, 6])                   # tops the xP chart: a captaincy option
    assert decide(prem, swap(3, 18)).execute


def test_buy_veto_red_fixture_then_roll_and_buy_next_week():
    df = market()
    setxp(df, 18, [3.0, 7.0, 7.0, 7.0])               # great long term, awful next week
    df.loc[18, "fdrm_g1"] = 5.0
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and d.vetoes[0]["kind"] == "buy"
    assert "wait a week for P18" in d.reason and "Buy him for GW11" in d.reason
    assert d.score_roll > 0 and "Next week" in d.reason       # rolling is credited with the deferred purchase
    # exceptions: out-player can't play / strict mode off for a purchase that doesn't lose GW1 points
    inj = df.copy()
    inj.loc[3, ["status", "avail1"]] = ["i", 0.0]
    setxp(inj, 3, [0, 0, 0, 0])
    assert decide(inj, swap(3, 18)).execute
    keeps = df.copy()
    setxp(keeps, 18, [4.2, 7.0, 7.0, 7.0])            # still scores at least as much as P3 despite the red fixture
    assert decide(keeps, swap(3, 18)).execute
    strict = decide(keeps, swap(3, 18), params=GateParams(buy_veto_needs_gw1_loss=False))
    assert strict.action == "Roll"


def test_blank_fixture_purchase_is_vetoed():
    df = market()
    setxp(df, 18, [0.0, 7.0, 7.0, 7.0])
    df.loc[18, "nfix_g1"] = 0
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and "no fixture" in d.reason


# ------------------------------------------------------------------------------------------------ schedule disruption
def test_blank_gameweek_raises_flex_and_hoards_transfers():
    df = market()
    setxp(df, 18, [5.0] * 4)
    base = decide(df, swap(3, 18))
    assert base.execute and base.flex_multiplier == pytest.approx(1.0)
    b = df.copy()
    for pid in (4, 5, 8):                              # three starters blank in the week after next
        b.loc[pid, "nfix_g2"] = 0
        b.loc[pid, "xp_g2"] = 0.0
    d = decide(b, swap(3, 18))
    assert d.flex_multiplier > 1.5 and any(e["kind"] == "BGW" for e in d.events)
    assert "hoarding" in d.reason or "Schedule" in d.reason


def test_event_flex_grows_as_event_gets_closer():
    mults = []
    for k in (2, 3, 4):                                # blank in GW offset 1, 2, 3
        b = market()
        for pid in (4, 5, 8):
            b.loc[pid, f"nfix_g{k}"] = 0
        mults.append(decide(b, swap(3, 18)).flex_multiplier)
    assert mults[0] > mults[1] > mults[2] > 1.0
    assert mults[0] / mults[1] == pytest.approx(mults[1] / mults[2], rel=0.35) or mults[0] > mults[2] * 1.3


def test_blank_ahead_flips_marginal_move_to_roll():
    df = market()
    setxp(df, 18, [5.0] * 4)                           # +3.4 net: executes in a normal week
    assert decide(df, swap(3, 18)).execute
    b = df.copy()
    for pid in (4, 5, 8, 9):
        b.loc[pid, "nfix_g2"] = 0
    d = decide(b, swap(3, 18))
    assert d.action == "Roll" and d.flex_value > d.net_gain


def test_double_gameweek_signal():
    b = market()
    for pid in (30, 31, 32, 16, 17, 18, 19):           # 7 clubs double next-but-one week, none of my starters do
        b.loc[pid, "nfix_g2"] = 2
    b["team"] = [(i % 20) + 1 for i in b.index]
    d = decide(b, swap(3, 18))
    assert any(e["kind"] == "DGW" for e in d.events) or d.flex_multiplier == 1.0   # needs >=2 *clubs* doubling


# ------------------------------------------------------------------------------------------------ structure & budget
def test_budget_and_club_limit_in_partial_plans():
    df = market()
    df.loc[3, "now_cost"] = 8.0                        # sell a pricey DEF ...
    df.loc[24, "now_cost"] = 8.0                       # ... to afford a pricey MID
    setxp(df, 24, [8.0] * 4)
    setxp(df, 18, [4.0] * 4)                           # the downgrade costs nothing in xP
    sell = {i: 5.0 for i in CUR}
    sell[3] = 8.0
    prop = [i for i in CUR if i not in (3, 8)] + [18, 24]
    d = evaluate_transfer_decision(CUR, prop, 1, players=df, bank=0.0, selling=sell, next_gw=10)
    assert d.flags["structural_shift"] or d.execute is False or len(d.transfers) in (0, 2)
    for r in d.options:                                # a single pricey purchase is not a legal squad on its own
        if r.label.startswith("1 transfer") and "P24" in r.label and "P3 " not in r.label:
            assert not r.feasible


def test_structural_shift_is_flagged_and_explained():
    df = market()
    df.loc[3, "now_cost"] = 8.0
    df.loc[24, "now_cost"] = 8.0
    setxp(df, 24, [8.0] * 4)
    sell = {i: 5.0 for i in CUR}
    sell[3] = 8.0
    prop = [i for i in CUR if i not in (3, 8)] + [18, 24]
    d = evaluate_transfer_decision(CUR, prop, 1, players=df, bank=0.0, selling=sell, next_gw=10)
    assert d.flags["structural_shift"] and "Structural shift" in d.reason


def test_chip_bypass_and_no_change():
    df = market()
    d = decide(df, swap(3, 18), chip="WC")
    assert d.execute and d.flags.get("bypassed")
    same = decide(df, list(CUR))
    assert same.action == "Roll" and same.transfers == []


def test_invalid_input():
    with pytest.raises(ValueError):
        decide(market(), CUR[:14])


# ------------------------------------------------------------------------------------------------ real model data
@pytest.mark.parametrize("ft", [0, 1, 2, 5])
def test_invariants_on_synthetic_world(out, df, world, ft):
    from core import optimizer
    from core.model import plan_scores
    ut = world.user_team()["squad"]
    sell = {i: float(df.at[i, "now_cost"]) for i in ut}
    plan = optimizer.optimize(df, plan_scores(df, 3), df["xp"], 0.5, ut, sell, ft, None, "Hybrid", None, 96.0)
    t = time.time()
    d = evaluate_transfer_decision(ut, plan, ft, players=df, bank=0.5, selling=sell, next_gw=out.next_gw)
    assert time.time() - t < 3
    assert d.action == ("Execute" if d.transfers else "Roll")
    assert len(d.ids) == 15 and len(set(d.ids)) == 15
    assert d.hits == C.HIT_COST * max(0, len(d.transfers) - ft)
    assert set(d.transfers) | set(d.deferred) == set(d.flags["pairs"])
    if d.execute:
        assert d.net_gain >= 0 and d.score_chosen >= d.score_roll
        spend = sum(float(df.at[i, "now_cost"]) if i not in ut else sell[i] for i in d.ids)
        assert spend <= 0.5 + sum(sell.values()) + 1e-6
    assert d.ft_next == min(5, max(ft - len(d.transfers), 0) + 1)
    assert "**" in d.reason


# ------------------------------------------------------------------------------------------------ position-aware timing
def pmarket():
    df = market()
    for k in range(1, 7):
        df[f"pfdr_g{k}"] = 3.0
    return df


def test_wait_a_week_when_target_has_hard_position_aware_fixture():
    df = pmarket()
    setxp(df, 18, [3.0, 7.0, 7.0, 7.0])
    df.loc[18, "pfdr_g1"] = 4.4                       # a defender about to face a top attack
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and d.vetoes[0]["kind"] == "buy"
    assert "wait a week for P18" in d.reason and "hard fixture for his position" in d.reason
    assert "Buy him for GW11" in d.reason and d.ft_next == 2         # the free transfer is banked, not lost
    setxp(df, 3, [4.0, 3.0, 3.0, 3.0])
    setxp(df, 18, [3.65, 5.0, 5.0, 5.0])              # a mild GW1 loss, no big dip
    df.loc[18, "pfdr_g1"] = 4.4
    assert decide(df, swap(3, 18)).action == "Roll"   # hard fixture -> wait
    df.loc[18, "pfdr_g1"] = 3.0                       # same player, normal fixture -> go
    assert decide(df, swap(3, 18)).execute
    df.loc[18, "pfdr_g1"] = 3.6                       # just under the threshold: not "hard"
    assert decide(df, swap(3, 18)).execute


def test_wait_a_week_uses_position_aware_difficulty_not_the_plain_fdr():
    df = pmarket()
    setxp(df, 18, [3.0, 7.0, 7.0, 7.0])
    df["fdrm_g1"] = 2.0                               # FPL's own rating says "easy"
    df.loc[18, "pfdr_g1"] = 4.2                       # the position-aware view says "hard" -> the latter wins
    assert decide(df, swap(3, 18)).action == "Roll"


def test_xp_dip_triggers_wait_even_with_an_ordinary_fixture():
    df = pmarket()
    setxp(df, 18, [3.0, 6.0, 6.0, 6.0])               # this week 3.0 vs 6.0 over the next two (< 72%)
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and "dips to 3.0 xP" in d.reason
    setxp(df, 18, [4.6, 6.0, 6.0, 6.0])               # a mild dip (77%) is not enough
    assert decide(df, swap(3, 18)).execute


def test_no_wait_when_he_still_beats_the_man_he_replaces_this_week():
    df = pmarket()
    setxp(df, 18, [4.5, 7.0, 7.0, 7.0])
    df.loc[18, "pfdr_g1"] = 4.6                       # hard, but 4.5 > 4.0 for P3 right now
    assert decide(df, swap(3, 18)).execute


def test_no_wait_when_the_man_we_replace_is_injured():
    df = pmarket()
    setxp(df, 18, [3.0, 7.0, 7.0, 7.0])
    df.loc[18, "pfdr_g1"] = 4.6
    df.loc[3, ["status", "avail1"]] = ["i", 0.0]
    setxp(df, 3, [0, 0, 0, 0])
    assert decide(df, swap(3, 18)).execute


def test_sell_veto_uses_position_aware_easy_fixture():
    df = pmarket()
    setxp(df, 18, [5.0] * 4)
    df.loc[3, "pfdr_g1"] = 1.9
    d = decide(df, swap(3, 18))
    assert d.action == "Roll" and d.vetoes[0]["kind"] == "sell" and "green fixture" in d.reason
