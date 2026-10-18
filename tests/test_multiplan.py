"""Multi-week planner (core)."""
from core import multiplan
from tests.fake_env import UT


def _state(out):
    ids = list(UT["squad"])
    sell = {i: float(out.df.at[i, "now_cost"]) for i in ids}
    return ids, sell


def _swap_candidate(out, ids, k=0, exclude=()):
    """A same-position, affordable, legal replacement for ids[k]."""
    df = out.df
    o = ids[k]
    pool = df[(df["position"] == df.at[o, "position"]) & ~df.index.isin(list(ids) + list(exclude)) & (df["now_cost"] <= df.at[o, "now_cost"] + 0.5)]
    pool = [i for i in pool.index if sum(1 for j in ids if df.at[j, "team"] == df.at[i, "team"]) < 2 and df.at[i, "team"] not in {df.at[e, "team"] for e in exclude}]
    return o, int(pool[0])


def test_no_moves_means_no_change(out):
    ids, sell = _state(out)
    r = multiplan.simulate(out, ids, 1.0, sell, 1, {})
    assert r["ok"] and r["total_delta"] == 0 and r["total_hits"] == 0 and len(r["weeks"]) == multiplan.PLAN_WEEKS
    assert [w["ft"] for w in r["weeks"]] == [1, 2, 3, 4]               # a free transfer banks each week


def test_a_legal_move_changes_the_squad_and_costs_nothing_with_a_free_transfer(out):
    ids, sell = _state(out)
    o, i = _swap_candidate(out, ids)
    r = multiplan.simulate(out, ids, 5.0, sell, 1, {out.next_gw: {"out": [o], "in": [i]}})
    w = r["weeks"][0]
    assert r["ok"] and w["used"] == 1 and w["hit"] == 0 and i in w["ids"] and o not in w["ids"]
    assert w["pairs"] == [(o, i)] and r["weeks"][1]["ft"] == 1          # used the free one, so one again next week
    assert i in r["final_ids"]


def test_second_transfer_costs_a_hit_and_banking_pays_for_it(out):
    ids, sell = _state(out)
    a = _swap_candidate(out, ids, 0)
    b = _swap_candidate(out, ids, 1, exclude=[a[1]])
    two = {"out": [a[0], b[0]], "in": [a[1], b[1]]}
    now = multiplan.simulate(out, ids, 5.0, sell, 1, {out.next_gw: two})
    later = multiplan.simulate(out, ids, 5.0, sell, 1, {out.next_gw + 1: two})
    assert now["ok"] and later["ok"], (now["weeks"][0]["errors"], later["weeks"][1]["errors"])
    assert now["weeks"][0]["hit"] == 4 and later["weeks"][1]["hit"] == 0        # two free transfers banked by GW+1


def test_illegal_moves_are_reported_and_skipped(out):
    ids, sell = _state(out)
    o, i = _swap_candidate(out, ids)
    other_pos = next(j for j in out.df.index if out.df.at[j, "position"] != out.df.at[o, "position"] and j not in ids)
    r = multiplan.simulate(out, ids, 5.0, sell, 1, {out.next_gw: {"out": [o], "in": [other_pos]}})
    assert not r["ok"] and r["weeks"][0]["errors"] and r["weeks"][0]["ids"] == ids
    r = multiplan.simulate(out, ids, 5.0, sell, 1, {out.next_gw: {"out": [o], "in": []}})
    assert "must match" in r["weeks"][0]["errors"][0]
    r = multiplan.simulate(out, ids, 0.0, sell, 1, {out.next_gw: {"out": [o], "in": [int(out.df.sort_values('now_cost').index[-1])]}})
    assert r["weeks"][0]["errors"]                                      # too expensive / wrong position


def test_suggest_returns_a_plan_that_simulates_cleanly(out):
    ids, sell = _state(out)
    plan = multiplan.suggest(out, ids, 1.0, sell, 2, weeks=3)
    sim = multiplan.simulate(out, ids, 1.0, sell, 2, plan)
    assert sim["ok"], sim["weeks"]
    assert sim["total_delta"] >= -4.0                                   # a suggestion should not be worse than holding


def test_news_alerts_when_availability_changes(out):
    import dataclasses
    ids, sell = _state(out)
    o, i = _swap_candidate(out, ids)
    plan = {out.next_gw: {"out": [o], "in": [i]}}
    snap = multiplan.snapshot(out, plan)
    assert set(snap) == {str(o), str(i)}
    assert multiplan.plan_alerts(out, plan, snap) == []
    df = out.df.copy()
    df.loc[i, "chance_next"] = 0.0
    df.loc[i, "news"] = "Knee injury"
    alerts = multiplan.plan_alerts(dataclasses.replace(out, df=df), plan, {**snap, str(i): 100.0})
    assert len(alerts) == 1 and "Knee injury" in alerts[0]
