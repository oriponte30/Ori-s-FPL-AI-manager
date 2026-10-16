"""Squad optimiser: mixed-integer programme solved with HiGHS (scipy.optimize.milp).

Why scipy instead of PuLP/CBC: it ships as a wheel everywhere (no solver binary to go missing on a host) and
is fast. The candidate pool is pruned first (dominated players removed), so each solve takes well under a second.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csr_matrix

from . import config as C
from .lineup import best_lineup, lineup_points


HIT_MARGIN = 1.0              # extra points a paid-for transfer must beat its 4-point hit by (forecast noise)
BENCH_OVER_PENALTY = 1.5      # points charged per GBP m the bench exceeds the strategy's price cap


@dataclass
class Plan:
    ids: list
    info: dict                      # lineup chosen for THIS gameweek
    transfers: int
    hit: int
    objective: float                # plan-horizon score minus hit
    xp_now: float                   # this GW projected points (XI + captain, chip-aware) before hit
    chip: str | None
    budget: float
    scenarios: list = field(default_factory=list)   # [{'t', 'net', 'gain', 'hit'}]
    baseline_xp: float | None = None                # same measure for "hold" (no transfers, no chip)


def _prune(cand: pd.DataFrame, plan: np.ndarray, cost: np.ndarray, keep: set, margin: int = 12) -> np.ndarray:
    """Drop players that at least `margin` same-position players beat on both price and score."""
    n = len(cand)
    pos = cand["position"].to_numpy()
    ids = cand["id"].to_numpy()
    alive = np.ones(n, bool)
    for p in ("GKP", "DEF", "MID", "FWD"):
        idx = np.where(pos == p)[0]
        for a in idx:
            if ids[a] in keep:
                continue
            better = (cost[idx] <= cost[a] + 1e-9) & ((plan[idx] > plan[a] + 1e-9) |
                                                       ((np.abs(plan[idx] - plan[a]) <= 1e-9) & (ids[idx] < ids[a])))
            if better.sum() >= margin:
                alive[a] = False
    return alive


def _solve_once(cand, plan, cost, market, budget, strategy, chip, locked, current, target_t, min_value):
    """One MILP. Returns (objective, squad_ids) or (None, None)."""
    m = len(cand)
    pos = cand["position"].to_numpy()
    team = cand["team"].to_numpy()
    ids = cand["id"].to_numpy()
    bw, bench_cap = C.STRATEGY_PARAMS.get(strategy, (0.05, 20.5))
    cap_mult = 2.0 if chip == "TC" else 1.0
    if chip == "BB":
        bw, bench_cap = 1.0, 999.0

    # variable order: sq[0:m], xi[m:2m], cap[2m:3m], slack (GBP m the bench goes over its price cap)
    # A little value is put on unspent money (MONEY_VALUE xP per GBP m): between two similar players the cheaper one wins,
    # which is how a human picks defenders and bench fodder. It is a tie-breaker and is removed from the reported objective.
    money = C.MONEY_VALUE * cost
    c = np.concatenate([bw * plan - money, (1 - bw) * plan, cap_mult * plan, [-BENCH_OVER_PENALTY]])
    rows, lo, hi = [], [], []

    def add(coefs, lb, ub):
        rows.append(np.concatenate([coefs, [0.0]]) if len(coefs) == 3 * m else coefs)
        lo.append(lb)
        hi.append(ub)

    z = np.zeros(m)
    one = np.ones(m)
    add(np.concatenate([one, z, z]), C.SQUAD_SIZE, C.SQUAD_SIZE)
    add(np.concatenate([z, one, z]), 11, 11)
    add(np.concatenate([z, z, one]), 1, 1)
    add(np.concatenate([cost, z, z]), -np.inf, budget)
    if target_t != 0:                                    # "keep my squad exactly" is always allowed
        add(np.concatenate([market, z, z]), min_value, np.inf)
    rows.append(np.concatenate([market, -market, z, [-1.0]]))    # soft bench price cap: bench cost - slack <= cap
    lo.append(-np.inf)
    hi.append(bench_cap)
    eye = np.eye(m)
    for i in range(m):                                   # xi <= sq,  cap <= xi
        add(np.concatenate([-eye[i], eye[i], z]), -np.inf, 0)
        add(np.concatenate([z, -eye[i], eye[i]]), -np.inf, 0)
    for p, need in C.POS_REQUIRED.items():
        mk = (pos == p).astype(float)
        add(np.concatenate([mk, z, z]), need, need)
        lo_xi, hi_xi = C.POS_XI_LIMITS[p]
        add(np.concatenate([z, mk, z]), lo_xi, hi_xi)
    for t in np.unique(team):
        mk = (team == t).astype(float)
        add(np.concatenate([mk, z, z]), -np.inf, C.CLUB_LIMIT)
    if current is not None and target_t is not None:
        cur = np.isin(ids, list(current)).astype(float)
        add(np.concatenate([cur, z, z]), C.SQUAD_SIZE - target_t, C.SQUAD_SIZE - target_t)

    lb = np.zeros(3 * m + 1)
    if locked:
        lb[:m] = np.isin(ids, list(locked)).astype(float)
    ub = np.concatenate([np.ones(3 * m), [np.inf]])
    integrality = np.concatenate([np.ones(3 * m), [0]])
    res = milp(c=-c, constraints=LinearConstraint(csr_matrix(np.array(rows)), np.array(lo), np.array(hi)),
               integrality=integrality, bounds=Bounds(lb, ub),
               options={"time_limit": 15, "mip_rel_gap": 1e-5})
    if res.x is None or res.status not in (0, 1):
        return None, None
    sq = res.x[:m] > 0.5
    # report the objective without the soft-cap penalty so scenarios compare fairly with hits
    return float(-res.fun + BENCH_OVER_PENALTY * res.x[3 * m] + float(money[sq].sum())), [int(i) for i in ids[sq]]


def optimize(df: pd.DataFrame, plan: pd.Series, xp1: pd.Series, bank: float, current_ids, selling: dict,
             free_transfers: int, chip: str | None, strategy: str, locked=None, min_value: float = 0.0,
             max_transfers: int = 5) -> Plan | None:
    """Find the best squad. chip in {None,'WC','FH','TC','BB'}. plan = multi-GW score, xp1 = this gameweek only.

    FH / TC / BB weeks are scored on this gameweek only (xp1); a Wildcard and normal weeks use the planning score.
    """
    market_ids = set(df["id"])
    squad = [i for i in (current_ids or []) if i in market_ids]
    cost_s = df["now_cost"].copy()
    for i in squad:
        cost_s.loc[i] = selling.get(i, cost_s.loc[i])
    budget = round(bank + sum(cost_s.loc[i] for i in squad), 1)
    cur_market = float(df.loc[squad, "now_cost"].sum()) if squad else budget
    min_value = min(min_value, budget, cur_market if squad and chip not in ("WC", "FH") else budget)
    locked = set(locked or [])

    score = xp1 if chip in ("FH", "TC", "BB") else plan
    strategy_eff = "Free Hit Mode" if chip == "FH" else strategy
    unconstrained = chip in ("FH", "WC") or not squad
    keep = set(squad) | locked
    plan_arr = score.reindex(df.index).to_numpy(float)
    cost_arr = cost_s.reindex(df.index).to_numpy(float)
    alive = _prune(df, plan_arr, cost_arr, keep)
    cand = df[alive]
    p_c, c_c = plan_arr[alive], cost_arr[alive]
    mk_c = df["now_cost"].to_numpy(float)[alive]
    pos_of = df["position"].to_dict()
    xp_d = xp1.to_dict()

    def run(t):
        obj, ids = _solve_once(cand, p_c, c_c, mk_c, budget, strategy_eff, chip, locked,
                               None if unconstrained else squad, None if unconstrained else t, min_value)
        return t, obj, ids

    ts = [None] if unconstrained else list(range(0, max_transfers + 1))
    with ThreadPoolExecutor(max_workers=min(6, len(ts))) as ex:
        results = list(ex.map(run, ts))
    results = [(t, o, ids) for t, o, ids in results if ids is not None]
    if not results:
        return None

    scen, best = [], None
    for t, obj, ids in results:
        n_new = len(set(ids) - set(squad)) if squad else 0
        t_eff = n_new if unconstrained else t
        paid = 0 if chip in ("WC", "FH") else max(0, t_eff - free_transfers)
        hit = paid * C.HIT_COST
        net = obj - hit - paid * HIT_MARGIN          # small buffer: a hit must clearly pay for itself
        scen.append({"t": t_eff, "net": net, "hit": hit, "ids": ids})
        if best is None or net > best["net"]:
            best = {"t": t_eff, "net": net, "hit": hit, "ids": ids}
    hold = next((s for s in scen if s["t"] == 0 and not unconstrained), None)
    for s in scen:
        s["gain"] = s["net"] - hold["net"] if hold else 0.0

    info = best_lineup(best["ids"], pos_of, xp_d)
    xp_now = lineup_points(info, xp_d, chip)
    base_xp = None
    if squad and len(squad) == C.SQUAD_SIZE:
        base_xp = lineup_points(best_lineup(squad, pos_of, xp_d), xp_d, None)
    return Plan(ids=best["ids"], info=info, transfers=best["t"], hit=best["hit"], objective=best["net"],
                xp_now=xp_now, chip=chip, budget=budget,
                scenarios=[{k: v for k, v in s.items() if k != "ids"} for s in sorted(scen, key=lambda s: s["t"])],
                baseline_xp=base_xp)


def best_possible_points(df: pd.DataFrame, plan: pd.Series, budget: float, chip=None) -> float:
    """Value of the best XI buildable with `budget` (Wildcard-style, no transfer limits). Used for the team rating."""
    p = plan.reindex(df.index).to_numpy(float)
    cost = df["now_cost"].to_numpy(float)
    alive = _prune(df, p, cost, set())
    cand = df[alive]
    obj, ids = _solve_once(cand, p[alive], cost[alive], cost[alive], budget, "Greedy", chip, set(), None, None, 0.0)
    return obj or 0.0
