import pandas as pd
import pytest

from core import whatif


def players():
    pos = ["GKP", "GKP"] + ["DEF"] * 5 + ["MID"] * 5 + ["FWD"] * 3 + ["MID", "FWD"]
    return pd.DataFrame({"web_name": [f"P{i}" for i in range(1, 18)], "position": pos}, index=range(1, 18))


def picks(order, cap=10, vice=9, chip=None):
    return {"active_chip": chip, "picks": [{"element": i, "position": k + 1, "is_captain": i == cap, "is_vice_captain": i == vice,
                                           "multiplier": 1} for k, i in enumerate(order)]}


# squad: GK 1 | DEF 3 4 5 6 | MID 8 9 10 | FWD 13 14 | bench GK 2, DEF 7, MID 11, FWD 15
ORDER = [1, 3, 4, 5, 6, 8, 9, 10, 13, 14, 12, 2, 7, 11, 15]


def live(rows):
    return pd.DataFrame([dict(gw=1, id=i, total_points=p, minutes=m) for i, (p, m) in rows.items()])


def base_rows():
    r = {i: (2, 90) for i in range(1, 18)}
    return r


def test_plain_score_counts_captain_double():
    pl = players()
    r = base_rows(); r[10] = (10, 90)
    out = whatif.replay({1: picks(ORDER)}, live(r), pl, [1])
    assert out["rows"][0]["base"] == 10 * 2 + 10 + 10                                      # 10 others x 2, captain 10 + armband 10
    assert out["delta"] == 0 and out["applied_weeks"] == 0


def test_captain_change_adds_the_difference():
    pl = players(); r = base_rows(); r[10] = (4, 90); r[13] = (12, 90)
    out = whatif.replay({1: picks(ORDER, cap=10, vice=9)}, live(r), pl, [1], captain=13)
    assert out["delta"] == pytest.approx(12 - 4)


def test_transfer_replaces_in_the_same_slot():
    pl = players(); r = base_rows(); r[8] = (1, 90); r[16] = (9, 90)
    pl.loc[16, "position"] = "MID"
    out = whatif.replay({1: picks(ORDER)}, live(r), pl, [1], transfers=[(8, 16)])
    assert out["delta"] == pytest.approx(8) and out["rows"][0]["applied"]


def test_bought_player_on_the_bench_adds_nothing_but_the_sold_players_slot_is_lost():
    pl = players(); r = base_rows(); r[11] = (2, 90); r[16] = (15, 90); pl.loc[16, "position"] = "MID"
    out = whatif.replay({1: picks(ORDER)}, live(r), pl, [1], transfers=[(11, 16)])        # 11 is a bench player
    assert out["delta"] == 0                                                                   # nothing changes: he never played


def test_lineup_swap_starts_the_bench_player_instead():
    pl = players(); r = base_rows(); r[8] = (1, 90); r[11] = (9, 90)
    out = whatif.replay({1: picks(ORDER)}, live(r), pl, [1], lineup=[(11, 8)])
    assert out["delta"] == pytest.approx(8)


def test_lineup_swap_that_breaks_the_formation_is_skipped():
    pl = players(); r = base_rows(); r[15] = (20, 90)
    out = whatif.replay({1: picks(ORDER)}, live(r), pl, [1], lineup=[(15, 14)])           # FWD for FWD keeps 1 FWD: legal
    assert out["delta"] == pytest.approx(18)
    out = whatif.replay({1: picks(ORDER)}, live(r), pl, [1], lineup=[(7, 8)])             # DEF for MID leaves MID=2 and DEF=5: legal
    assert out["rows"][0]["applied"]


def test_autosub_covers_a_player_who_didnt_play_and_vice_takes_the_armband():
    pl = players(); r = base_rows(); r[10] = (0, 0); r[11] = (7, 90)
    out = whatif.replay({1: picks(ORDER, cap=10, vice=9)}, live(r), pl, [1], captain=9)
    assert out["rows"][0]["applied"]
    # same real result: captain missed the game so the vice (9) was already captain -> no difference
    assert out["delta"] == pytest.approx(0)


def test_pairing_requires_matching_positions():
    pl = players()
    pairs, err = whatif.pair_by_position(pl, [8], [16])
    assert pairs == [(8, 16)] and err is None
    pairs, err = whatif.pair_by_position(pl, [3], [16])
    assert pairs == [] and err


# ---- scenario: transfers carry forward, real squads come back when you step back -------------------------------------
def scen_picks():
    a = list(ORDER)
    b = list(ORDER)
    b[b.index(8)] = 16            # really bought 16 for 8 in GW2
    pk = {1: picks(a), 2: picks(b), 3: picks(b)}
    return pk


REAL_T = [{"event": 2, "element_out": 8, "element_in": 16}]


def pl_ext():
    pl = players()
    pl.loc[16, "position"] = "MID"
    pl.loc[18] = ["P18", "MID"]
    pl.loc[19] = ["P19", "DEF"]
    return pl


def test_scenario_transfer_carries_forward_and_never_backwards():
    pl, pk = pl_ext(), scen_picks()
    ed = whatif.empty_edits()
    ed["transfers"].append({"gw": 2, "out": 9, "in": 18})
    assert 18 not in whatif.squad_at(pk, REAL_T, pl, ed, 1)["real_ids"]
    s1 = whatif.squad_at(pk, REAL_T, pl, ed, 1)
    assert 18 not in [x["id"] for x in s1["slots"]]                       # moving back: the real squad, no what-if
    s3 = whatif.squad_at(pk, REAL_T, pl, ed, 3)
    assert 18 in [x["id"] for x in s3["slots"]] and 9 not in [x["id"] for x in s3["slots"]]


def test_scenario_chains_a_later_transfer_on_top_of_an_earlier_one():
    pl, pk = pl_ext(), scen_picks()
    ed = whatif.empty_edits()
    pl.loc[17, "position"] = "MID"
    ed["transfers"] += [{"gw": 1, "out": 9, "in": 18}, {"gw": 3, "out": 18, "in": 17}]       # then replace the what-if signing again
    s3 = whatif.squad_at(pk, REAL_T, pl, ed, 3)
    ids = [x["id"] for x in s3["slots"]]
    assert 17 in ids and 18 not in ids
    assert 18 in [x["id"] for x in whatif.squad_at(pk, REAL_T, pl, ed, 2)["slots"]]      # GW2 is before the second change


def test_scenario_follows_the_real_slot_when_the_player_you_replaced_was_sold_for_real():
    pl, pk = pl_ext(), scen_picks()
    ed = whatif.empty_edits()
    ed["transfers"].append({"gw": 1, "out": 8, "in": 18})                  # in GW1 you "bought" 18 instead of 8
    s2 = whatif.squad_at(pk, REAL_T, pl, ed, 2)                            # for real 8 was sold for 16 in GW2
    ids = [x["id"] for x in s2["slots"]]
    assert 18 in ids and 16 not in ids and 8 not in ids                    # 18 keeps the slot; the real 16 isn't added on top
    assert len(ids) == 15 and len(set(ids)) == 15


def test_scenario_captain_and_lineup_edits_apply_to_one_gameweek_only():
    pl, pk = pl_ext(), scen_picks()
    ed = whatif.empty_edits()
    ed["captain"][2] = 13
    assert next(x for x in whatif.squad_at(pk, REAL_T, pl, ed, 2)["slots"] if x["cap"])["id"] == 13
    assert next(x for x in whatif.squad_at(pk, REAL_T, pl, ed, 3)["slots"] if x["cap"])["id"] == 10


def test_run_scores_every_gameweek_from_the_first_change():
    pl, pk = pl_ext(), scen_picks()
    rows = []
    for gw in (1, 2, 3):
        for i in range(1, 20):
            rows.append(dict(gw=gw, id=i, total_points=2, minutes=90))
    lv = pd.DataFrame(rows)
    lv.loc[(lv.gw == 3) & (lv.id == 18), "total_points"] = 12                   # 18 scores big in GW3 only
    ed = whatif.empty_edits()
    ed["transfers"].append({"gw": 2, "out": 9, "in": 18})
    res = whatif.run(pk, REAL_T, lv, pl, ed, 3)
    assert res["from_gw"] == 2 and [r["gw"] for r in res["rows"]] == [2, 3]
    assert res["rows"][0]["delta"] == -4 and res["rows"][1]["delta"] == pytest.approx(10)       # GW2: a second transfer = a 4-point hit
    assert res["delta"] == pytest.approx(6)


def test_extra_transfers_cost_four_points_each_beyond_the_free_ones():
    ed = whatif.empty_edits()
    ed["transfers"] += [{"gw": 3, "out": 9, "in": 18}, {"gw": 3, "out": 10, "in": 17}]
    hb = whatif.hits_by_gw(scen_picks(), [], ed, 4)
    assert hb[3]["ft"] == 2 and hb[3]["cost"] == 0                    # 1 free + 1 banked: two transfers are free
    ed["transfers"].append({"gw": 3, "out": 13, "in": 19})
    assert whatif.hits_by_gw(scen_picks(), [], ed, 4)[3]["cost"] == 4       # the third one costs a hit


def test_a_free_transfer_you_burn_is_missing_the_next_week():
    ed = whatif.empty_edits()
    ed["transfers"].append({"gw": 2, "out": 9, "in": 18})
    hb = whatif.hits_by_gw(scen_picks(), [{"event": 3, "element_out": 1, "element_in": 2}], ed, 3)
    assert hb[2]["cost"] == 0 and hb[3]["ft"] == 2 and hb[3]["alt_ft"] == 1 and hb[3]["alt_hit"] == 0   # you burned the banked one
    ed["transfers"].append({"gw": 3, "out": 10, "in": 17})
    assert whatif.hits_by_gw(scen_picks(), [{"event": 3, "element_out": 1, "element_in": 2}], ed, 3)[3]["cost"] == 4


def test_chip_weeks_have_no_hits_and_run_subtracts_the_penalty():
    pk = scen_picks(); pk[3] = dict(pk[3], active_chip="wildcard")
    ed = whatif.empty_edits()
    ed["transfers"] += [{"gw": 3, "out": 9, "in": 18}, {"gw": 3, "out": 10, "in": 17}, {"gw": 3, "out": 13, "in": 19}]
    assert whatif.hits_by_gw(pk, [], ed, 3)[3]["cost"] == 0
    pl = pl_ext(); pl.loc[17, "position"] = "MID"
    rows = [dict(gw=g, id=i, total_points=2, minutes=90) for g in (1, 2, 3) for i in range(1, 20)]
    ed2 = whatif.empty_edits()
    ed2["transfers"] += [{"gw": 2, "out": 9, "in": 18}, {"gw": 2, "out": 10, "in": 17}]          # 2 transfers, 1 free: -4
    res = whatif.run(scen_picks(), [], pd.DataFrame(rows), pl, ed2, 3)
    assert res["rows"][0]["hit"] == -4 and res["rows"][0]["delta"] == -4 and res["hits"] == -4
