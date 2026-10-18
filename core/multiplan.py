"""Multi-gameweek transfer planner (framework-free): simulate a sequence of planned moves, suggest one, and warn when
news has changed since the plan was made."""
from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd

from . import config as C
from .lineup import best_lineup, lineup_points
from .model import safe_xp

PLAN_WEEKS = 4


def _safe_cols(players, n: int):
    n = max(1, min(n, sum(c.startswith("xp_g") for c in players.columns)))
    return [pd.Series(safe_xp(players, k), index=players.index) for k in range(n)]


def simulate(out, base_ids, bank: float, selling: dict, ft: int, plan: dict, weeks: int = PLAN_WEEKS) -> dict:
    """Play the plan forward week by week. plan: {gw: {'out': [ids], 'in': [ids]}}.

    A week whose moves are illegal (wrong positions, club limit, over budget, unequal counts) is reported with errors
    and its moves are skipped, so the weeks after it still show something sensible."""
    players = out.df
    pos_of = players["position"].to_dict()
    cols = _safe_cols(players, weeks)
    ids = [int(i) for i in base_ids]
    base = list(ids)
    sell = {int(k): float(v) for k, v in selling.items()}
    state_bank, ft_k = float(bank), int(ft)
    rows = []
    for k, xs in enumerate(cols):
        gw = out.next_gw + k
        mv = plan.get(gw) or plan.get(str(gw)) or {}
        outs = [int(i) for i in mv.get("out", [])]
        ins = [int(i) for i in mv.get("in", [])]
        errors, pairs = [], []
        new_ids, new_bank = list(ids), state_bank
        if outs or ins:
            if len(outs) != len(ins):
                errors.append(f"Sell {len(outs)} and buy {len(ins)} — they must match.")
            if any(o not in ids for o in outs):
                errors.append("One of the players to sell isn't in your squad at that point.")
            if any(i in ids for i in ins):
                errors.append("One of the players to buy is already in your squad.")
            if any(i not in players.index for i in ins):
                errors.append("Unknown player.")
            if not errors:
                new_ids = [i for i in ids if i not in outs] + ins
                if Counter(pos_of[i] for i in new_ids) != Counter(pos_of[i] for i in ids):
                    errors.append("The squad would no longer have 2 GKP, 5 DEF, 5 MID and 3 FWD.")
                if max(Counter(players.at[i, "team"] for i in new_ids).values()) > C.CLUB_LIMIT:
                    errors.append(f"More than {C.CLUB_LIMIT} players from one club.")
                new_bank = state_bank + sum(sell.get(o, float(players.at[o, "now_cost"])) for o in outs) \
                    - sum(float(players.at[i, "now_cost"]) for i in ins)
                if new_bank < -1e-9:
                    errors.append(f"£{-new_bank:.1f}m over budget.")
            if errors:
                new_ids, new_bank = list(ids), state_bank
            else:
                for o in outs:
                    sell.pop(o, None)
                for i in ins:
                    sell[i] = float(players.at[i, "now_cost"])
                pairs = _pair(players, outs, ins)
        used = 0 if errors else len(outs)
        hit = max(0, used - ft_k) * C.HIT_COST
        xd = xs.to_dict()
        pts = lineup_points(best_lineup(new_ids, pos_of, xd), xd)
        base_pts = lineup_points(best_lineup(base, pos_of, xd), xd)
        rows.append({"gw": gw, "k": k + 1, "ft": ft_k, "used": used, "hit": hit, "bank": round(new_bank, 2),
                     "ids": list(new_ids), "pts": pts, "base_pts": base_pts, "net": pts - hit, "delta": pts - hit - base_pts,
                     "errors": errors, "pairs": pairs})
        ids, state_bank = new_ids, new_bank
        ft_k = min(C.MAX_FREE_TRANSFERS, max(ft_k - used, 0) + 1)
    return {"weeks": rows, "total_delta": float(sum(r["delta"] for r in rows)),
            "total_hits": int(sum(r["hit"] for r in rows)), "final_ids": ids, "ok": not any(r["errors"] for r in rows)}


def _pair(players, outs, ins) -> list:
    pairs, pool = [], list(ins)
    for o in sorted(outs, key=lambda i: -float(players.at[i, "now_cost"])):
        j = next((i for i in pool if players.at[i, "position"] == players.at[o, "position"]), None)
        if j is not None:
            pool.remove(j)
            pairs.append((int(o), int(j)))
    return pairs


def suggest(out, base_ids, bank: float, selling: dict, ft: int, weeks: int = 3, strategy: str = "Balanced") -> dict:
    """Greedy multi-week plan: each week the optimiser looks a few gameweeks ahead from THAT week, then the result
    becomes the starting squad for the next one. Returns a plan dict usable by simulate()."""
    from . import optimizer
    players = out.df
    cols = _safe_cols(players, out.horizon)
    ids = [int(i) for i in base_ids]
    sell = {int(k): float(v) for k, v in selling.items()}
    bk, ft_k = float(bank), int(ft)
    plan = {}
    for k in range(min(weeks, len(cols))):
        ahead = cols[k:k + 5]
        weights = np.array([C.HORIZON_DECAY ** j for j in range(len(ahead))])
        score = sum(w * s for w, s in zip(weights, ahead))
        res = optimizer.optimize(players, score, ahead[0], bank=bk, current_ids=ids, selling=sell, free_transfers=ft_k,
                                 chip=None, strategy=strategy, min_value=0.0, max_transfers=min(3, ft_k + 1))
        outs, ins = [], []
        if res is not None and res.transfers > 0:
            outs = [i for i in ids if i not in set(res.ids)]
            ins = [i for i in res.ids if i not in set(ids)]
        used = len(outs)
        if used:
            plan[out.next_gw + k] = {"out": [int(i) for i in outs], "in": [int(i) for i in ins]}
            bk += sum(sell.get(o, float(players.at[o, "now_cost"])) for o in outs) - sum(float(players.at[i, "now_cost"]) for i in ins)
            for o in outs:
                sell.pop(o, None)
            for i in ins:
                sell[i] = float(players.at[i, "now_cost"])
            ids = [i for i in ids if i not in outs] + ins
        ft_k = min(C.MAX_FREE_TRANSFERS, max(ft_k - used, 0) + 1)
    return plan


def snapshot(out, plan: dict) -> dict:
    """The availability of every player in the plan right now, saved with it so later news can be flagged."""
    players = out.df
    ids = {int(i) for mv in plan.values() for key in ("out", "in") for i in mv.get(key, [])}
    return {str(i): float(players.at[i, "chance_next"]) for i in ids if i in players.index}


def plan_alerts(out, plan: dict, snap: dict | None) -> list:
    """News since the plan was saved: a player you meant to buy got hurt, or one you meant to sell is fit again."""
    players = out.df
    alerts = []
    for gw in sorted(int(g) for g in plan):
        mv = plan.get(gw) or plan.get(str(gw)) or {}
        for key, role in (("in", "buy"), ("out", "sell")):
            for i in mv.get(key, []):
                i = int(i)
                if i not in players.index or snap is None or str(i) not in snap:
                    continue
                was, now = float(snap[str(i)]), float(players.at[i, "chance_next"])
                name = players.at[i, "web_name"]
                if role == "buy" and now <= was - 25:
                    alerts.append(f"⚠️ **{name}** (planned buy, GW{gw}) was {was:.0f}% to play, now {now:.0f}%. "
                                  f"{players.at[i, 'news'] or ''}".strip())
                if role == "sell" and now >= was + 25:
                    alerts.append(f"ℹ️ **{name}** (planned sell, GW{gw}) was {was:.0f}% to play, now {now:.0f}% — "
                                  "you may not need to sell him.")
    return alerts
