"""Extra read-outs on top of the model (framework-free, unit-tested): captain picker, squad health, player compare,
AI report card, and the season review (transfer audit, captain audit, season summary)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from .model import plan_scores, safe_xp

STATUS_LABEL = {"a": "Fit", "d": "Doubtful", "i": "Injured", "s": "Suspended", "u": "Unavailable", "n": "Not in squad"}


def _own_pct(players, i) -> float:
    return float(players.at[i, "selected_by_percent"]) if "selected_by_percent" in players else 0.0


# =============================================================================================================
# Captain picker
# =============================================================================================================
def captain_picks(out, ids, current_captain=None, n: int = 5, k: int = 0) -> dict:
    """Ranked captain candidates from your squad for the (k+1)-th upcoming gameweek.

    Tags: 'top' = highest reliability-adjusted xP; 'safe' = the most reliable of the strong options;
    'differential' = a strong option that few managers own (a lower-owned captain gains ground if he hauls)."""
    players = out.df
    sx = pd.Series(safe_xp(players, k), index=players.index)
    raw_col = f"xp_g{k + 1}"
    risk = players[f"risk_g{k + 1}"] if f"risk_g{k + 1}" in players else pd.Series(0.0, index=players.index)
    cand = [int(i) for i in ids if int(i) in players.index and float(players.at[int(i), "chance_next"]) > 0]
    cand.sort(key=lambda i: -float(sx[i]))
    cand = cand[:max(1, n)]
    if not cand:
        return {"picks": [], "best": None, "current": None, "gain": 0.0}
    top = float(sx[cand[0]])
    strong = [i for i in cand if float(sx[i]) >= 0.85 * top]
    rows = []
    for rank, i in enumerate(cand):
        p = players.loc[i]
        own = _own_pct(players, i)
        nxt = float(sx[cand[rank + 1]]) if rank + 1 < len(cand) else None
        rows.append({"id": i, "name": p["web_name"], "team_short": p["team_short"], "position": p["position"],
                     "opponent": str(p.get("next_opponent", "")), "xp": float(p[raw_col]), "safe": float(sx[i]),
                     "own": own, "chance": float(p["chance_next"]), "tags": [], "is_current": i == current_captain,
                     "gap_next": None if nxt is None else float(sx[i]) - nxt})
    rows[0]["tags"].append("top")
    safest = min(strong, key=lambda i: (float(risk.get(i, 0.0)), -float(sx[i])))
    if safest != cand[0] and float(players.at[safest, "chance_next"]) >= 100:
        next(r for r in rows if r["id"] == safest)["tags"].append("safe")
    diffs = [i for i in strong if i != cand[0] and _own_pct(players, i) <= 15.0]
    if diffs:
        next(r for r in rows if r["id"] == min(diffs, key=lambda i: _own_pct(players, i)))["tags"].append("differential")
    for r in rows:
        r["reason"] = _captain_reason(r, rows[0])
    cur = next((r for r in rows if r["is_current"]), None)
    if cur is None and current_captain is not None and int(current_captain) in players.index:
        c = int(current_captain)
        cur = {"id": c, "name": players.at[c, "web_name"], "safe": float(sx[c]), "xp": float(players.at[c, raw_col])}
    gain = float(rows[0]["safe"] - cur["safe"]) if cur is not None else 0.0
    return {"picks": rows, "best": rows[0], "current": cur, "gain": gain}


def _captain_reason(r: dict, top: dict) -> str:
    bits = []
    if r["opponent"]:
        bits.append(f"plays {r['opponent']}")
    bits.append(f"{r['xp']:.1f} xP")
    if r["chance"] < 100:
        bits.append(f"only {r['chance']:.0f}% to play")
    if r["id"] != top["id"]:
        bits.append(f"{top['safe'] - r['safe']:.1f} behind the top pick")
    elif r["gap_next"] is not None:
        bits.append(f"{r['gap_next']:.1f} clear of the next best")
    if r["own"] >= 30:
        bits.append(f"{r['own']:.0f}% own him (everyone else has him too)")
    elif r["own"] <= 10:
        bits.append(f"only {r['own']:.1f}% own him")
    return " · ".join(bits)


# =============================================================================================================
# Squad health
# =============================================================================================================
def squad_health(out, ids, info, bank: float = 0.0, selling: dict | None = None) -> list:
    """Players in your squad who are injured, suspended or doubtful, worst first, each with the best fit replacement
    you could afford in the same position."""
    players = out.df
    selling = selling or {}
    ids = [int(i) for i in ids]
    plan3 = plan_scores(players, 3)
    clubs = players.loc[ids, "team"].value_counts().to_dict() if ids else {}
    rows = []
    for i in ids:
        if i not in players.index:
            continue
        p = players.loc[i]
        chance = float(p["chance_next"])
        if chance >= 100 and str(p.get("status", "a")) == "a":
            continue
        pos = p["position"]
        budget = float(selling.get(i, p["now_cost"])) + float(bank)
        pool = players[(players["position"] == pos) & ~players.index.isin(ids) & (players["chance_next"] >= 100)
                       & (players["status"] == "a") & (players["now_cost"] <= budget + 1e-9)]
        if len(pool):
            room = clubs.copy()
            room[p["team"]] = room.get(p["team"], 1) - 1
            pool = pool[[room.get(t, 0) < 3 for t in pool["team"]]]
        rep = None
        if len(pool):
            j = int(plan3.loc[pool.index].idxmax())
            rep = {"id": j, "name": players.at[j, "web_name"], "team_short": players.at[j, "team_short"],
                   "price": float(players.at[j, "now_cost"]), "xp3": float(plan3[j])}
        starter = int(info.get(i, {}).get("order", 99)) <= 11
        rows.append({"id": i, "name": p["web_name"], "team_short": p["team_short"], "position": pos,
                     "status": STATUS_LABEL.get(str(p.get("status", "a")), "Doubtful"), "chance": chance,
                     "news": str(p.get("news", "") or ""), "starter": starter,
                     "severity": "out" if chance <= 0 else "doubt" if chance < 75 else "minor",
                     "replacement": rep, "xp3": float(plan3[i])})
    order = {"out": 0, "doubt": 1, "minor": 2}
    rows.sort(key=lambda r: (order[r["severity"]], not r["starter"], r["chance"]))
    return rows


# =============================================================================================================
# Player compare
# =============================================================================================================
_HIGHER_BETTER = ("xp", "xp3", "xp5", "form", "total_points")


def compare_players(out, ids) -> dict:
    """Side-by-side numbers for 2-3 players, with the winner of each row and a one-line verdict."""
    players = out.df
    ids = [int(i) for i in ids if int(i) in players.index][:3]
    p3, p5 = plan_scores(players, 3), plan_scores(players, 5)
    rows = []
    for i in ids:
        p = players.loc[i]
        rows.append({"id": i, "name": p["web_name"], "team_short": p["team_short"], "position": p["position"],
                     "price": float(p["now_cost"]), "own": _own_pct(players, i), "chance": float(p["chance_next"]),
                     "opponent": str(p.get("next_opponent", "")), "xp": float(p["xp"]), "xp3": float(p3[i]),
                     "xp5": float(p5[i]), "form": float(p.get("pts_recent", 0.0)),
                     "total_points": float(p.get("total_points", 0.0))})
    winners = {}
    if len(rows) >= 2:
        for key in _HIGHER_BETTER:
            best = max(r[key] for r in rows)
            if sum(1 for r in rows if abs(r[key] - best) < 1e-9) == 1:
                winners[key] = next(r["id"] for r in rows if abs(r[key] - best) < 1e-9)
        cheapest = min(r["price"] for r in rows)
        if sum(1 for r in rows if abs(r["price"] - cheapest) < 1e-9) == 1:
            winners["price"] = next(r["id"] for r in rows if abs(r["price"] - cheapest) < 1e-9)
    verdict = ""
    if len(rows) >= 2:
        best = max(rows, key=lambda r: r["xp5"])
        others = [r for r in rows if r["id"] != best["id"]]
        second = max(others, key=lambda r: r["xp5"])
        gap = best["xp5"] - second["xp5"]
        verdict = (f"**{best['name']}** looks best over the next 5 gameweeks ({best['xp5']:.1f} xP, "
                   f"{gap:+.1f} vs {second['name']})")
        if best["price"] > second["price"] + 0.05:
            verdict += f", though he costs £{best['price'] - second['price']:.1f}m more"
        if best["chance"] < 100:
            verdict += f". Careful: he's only {best['chance']:.0f}% to play next"
        verdict += "."
    return {"players": rows, "winners": winners, "verdict": verdict}


# =============================================================================================================
# AI report card: what the AI predicted vs what it scored
# =============================================================================================================
def report_card(weeks: dict, results: dict) -> dict:
    """weeks: {gw: record with 'xp'}, results: {gw: {'gross','net',...}}. Prediction vs actual, gameweek by gameweek."""
    rows = []
    for gw in sorted(results):
        rec = weeks.get(gw) or {}
        if rec.get("xp") is None:
            continue
        pred, act = float(rec["xp"]), float(results[gw]["gross"])
        rows.append({"gw": int(gw), "predicted": pred, "actual": act, "error": act - pred})
    if not rows:
        return {"rows": [], "n": 0}
    err = np.array([r["error"] for r in rows])
    pred = np.array([r["predicted"] for r in rows])
    act = np.array([r["actual"] for r in rows])
    corr = float(np.corrcoef(pred, act)[0, 1]) if len(rows) >= 3 and pred.std() > 0 and act.std() > 0 else None
    return {"rows": rows, "n": len(rows), "bias": float(err.mean()), "mae": float(np.abs(err).mean()),
            "within10": float((np.abs(err) <= 10).mean()), "predicted_total": float(pred.sum()),
            "actual_total": float(act.sum()), "corr": corr}


def report_card_text(rc: dict) -> str:
    if not rc.get("n"):
        return "No finished gameweeks with a saved prediction yet."
    side = "too optimistic" if rc["bias"] < -1 else "too cautious" if rc["bias"] > 1 else "well calibrated"
    return (f"Over {rc['n']} gameweeks the model predicted {rc['predicted_total']:.0f} points and the AI scored "
            f"{rc['actual_total']:.0f}. Average miss {rc['mae']:.1f} points a week; {rc['within10'] * 100:.0f}% of weeks "
            f"landed within 10 points — on average the model was {side}.")


# =============================================================================================================
# Season review
# =============================================================================================================
def season_summary(history: dict) -> dict:
    """From /entry/<id>/history/: totals, best/worst week, hits, bench points, rank trend."""
    cur = history.get("current", []) or []
    if not cur:
        return {"n": 0}
    pts = [int(g.get("points", 0)) for g in cur]
    hits = sum(int(g.get("event_transfers_cost", 0) or 0) for g in cur)
    bench = sum(int(g.get("points_on_bench", 0) or 0) for g in cur)
    best = max(cur, key=lambda g: int(g.get("points", 0)))
    worst = min(cur, key=lambda g: int(g.get("points", 0)))
    ranks = [(int(g["event"]), int(g["overall_rank"])) for g in cur if g.get("overall_rank")]
    return {"n": len(cur), "total": int(cur[-1].get("total_points", sum(pts))), "average": sum(pts) / len(pts),
            "hits": hits, "bench": bench, "best": (int(best["event"]), int(best["points"])),
            "worst": (int(worst["event"]), int(worst["points"])), "ranks": ranks,
            "transfers": sum(int(g.get("event_transfers", 0) or 0) for g in cur)}


def _pts_lookup(live: pd.DataFrame) -> dict:
    if live is None or live.empty:
        return {}
    return {(int(g), int(i)): float(p) for g, i, p in zip(live["gw"], live["id"], live["total_points"])}


def transfer_audit(transfers: list, live: pd.DataFrame, players, last_finished: int, window: int = 5,
                   picks_by_gw: dict | None = None) -> dict:
    """Did each transfer pay off? A starter-for-starter comparison.

    For each of the `window` gameweeks from the transfer, the player bought only counts in the weeks he was really in
    your starting XI; his points are set against the points the player sold would have scored in those same weeks
    (the slot he would have kept). Weeks the new player sat on your bench change nothing, so they are left out and just
    reported (a goal from your bench is no help). `picks_by_gw` is {gw: /entry/<id>/event/<gw>/picks/ JSON}; without it
    every week counts as started (the old, simpler behaviour)."""
    look = _pts_lookup(live)
    name = lambda x: players.at[x, "web_name"] if x in players.index else f"#{x}"          # noqa: E731
    rows = []
    for t in sorted(transfers, key=lambda t: (int(t["event"]), int(t.get("element_in", 0)))):
        ev, i, o = int(t["event"]), int(t["element_in"]), int(t["element_out"])
        gws = [g for g in range(ev, min(ev + window - 1, last_finished) + 1)]
        if not gws:
            continue
        started, benched, gone = [], [], []
        for g in gws:
            if picks_by_gw is None:
                started.append(g)
                continue
            pk = (picks_by_gw.get(g) or {}).get("picks") or []
            mine = next((p for p in pk if int(p["element"]) == i), None)
            if mine is None:
                gone.append(g)                                  # sold again, or the week's picks are missing
            elif int(mine.get("position", 99)) <= 11:
                started.append(g)
            else:
                benched.append(g)
        pi = sum(look.get((g, i), 0.0) for g in started)
        po = sum(look.get((g, o), 0.0) for g in started)
        rows.append({"gw": ev, "out": name(o), "in": name(i), "out_id": o, "in_id": i, "out_pts": po, "in_pts": pi,
                     "diff": pi - po, "weeks": len(gws), "started": len(started), "benched": len(benched),
                     "gone": len(gone), "idle": not started})
    played = [r for r in rows if not r["idle"]]
    return {"rows": rows, "total": sum(r["diff"] for r in played), "good": sum(1 for r in played if r["diff"] > 0),
            "bad": sum(1 for r in played if r["diff"] < 0), "idle": sum(1 for r in rows if r["idle"])}


def captain_audit(picks_by_gw: dict, live: pd.DataFrame, players) -> dict:
    """picks_by_gw: {gw: /entry/<id>/event/<gw>/picks/ JSON}. For each week, the captain's points against the best
    starter in your XI: how much a perfect captain choice would have added."""
    look = _pts_lookup(live)
    rows = []
    for gw in sorted(picks_by_gw):
        data = picks_by_gw[gw] or {}
        picks = data.get("picks") or []
        starters = [p for p in picks if int(p.get("position", 99)) <= 11]
        cap = next((p for p in picks if p.get("is_captain")), None)
        if not starters or cap is None:
            continue
        mult = int(cap.get("multiplier", 2) or 2)
        pts = {int(p["element"]): look.get((gw, int(p["element"])), 0.0) for p in starters}
        best_id = max(pts, key=pts.get)
        cid = int(cap["element"])
        cpts = look.get((gw, cid), 0.0)
        name = lambda x: players.at[x, "web_name"] if x in players.index else f"#{x}"      # noqa: E731
        rows.append({"gw": gw, "captain": name(cid), "cap_pts": cpts, "gained": cpts * mult, "best": name(best_id),
                     "best_pts": pts[best_id], "regret": (pts[best_id] - cpts) * (mult - 1),
                     "best_pick": best_id == cid, "chip": data.get("active_chip")})
    if not rows:
        return {"rows": [], "n": 0}
    return {"rows": rows, "n": len(rows), "total_from_captain": sum(r["gained"] for r in rows),
            "regret": sum(r["regret"] for r in rows), "hit_rate": sum(1 for r in rows if r["best_pick"]) / len(rows)}
