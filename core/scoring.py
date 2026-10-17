"""Real FPL points for a fixed lineup: captain / vice, Triple Captain, Bench Boost, automatic substitutions, hits."""
from __future__ import annotations

from collections import Counter

from . import config as C


def _formation_valid(xi: list, pos_of: dict) -> bool:
    c = Counter(pos_of[i] for i in xi)
    return all(lo <= c[p] <= hi for p, (lo, hi) in C.POS_XI_LIMITS.items())


def resolve_lineup(info: dict, pos_of: dict, minutes: dict, chip: str | None):
    """Apply FPL's automatic substitutions. Returns (final_xi, autosubs [(out, in)], remaining_bench)."""
    order = sorted(info, key=lambda i: info[i]["order"])
    xi, bench = order[:11], order[11:]
    if chip == "BB":                                     # all fifteen count; no substitutions needed
        return list(order), [], []
    played = lambda i: minutes.get(i, 0) > 0             # noqa: E731
    cur, subs, bench = list(xi), [], list(bench)
    gk = next((i for i in cur if pos_of[i] == "GKP"), None)
    bgk = next((i for i in bench if pos_of[i] == "GKP"), None)
    if gk is not None and bgk is not None and not played(gk) and played(bgk):
        cur[cur.index(gk)] = bgk
        bench.remove(bgk)
        subs.append((gk, bgk))
    for b in [i for i in list(bench) if pos_of[i] != "GKP"]:      # bench order
        if not played(b):
            continue
        for s in [i for i in cur if pos_of[i] != "GKP"]:          # lineup order
            if played(s):
                continue
            test = [b if x == s else x for x in cur]
            if _formation_valid(test, pos_of):
                cur = test
                bench.remove(b)
                subs.append((s, b))
                break
    return cur, subs, bench


def score_lineup(info: dict, pos_of: dict, points: dict, minutes: dict, chip: str | None = None,
                 hit: int = 0) -> dict:
    """info: {pid: {order, is_cap, is_vice}}.  points / minutes: {pid: value} for the gameweek."""
    xi, subs, bench = resolve_lineup(info, pos_of, minutes, chip)
    cap = next((i for i, v in info.items() if v["is_cap"]), None)
    vice = next((i for i, v in info.items() if v["is_vice"]), None)
    captain = cap if cap is not None and minutes.get(cap, 0) > 0 else (
        vice if vice is not None and minutes.get(vice, 0) > 0 else None)
    mult_cap = 3 if chip == "TC" else 2
    rows, gross = [], 0
    for i in xi:
        m = mult_cap if i == captain else 1
        pts = int(points.get(i, 0))
        gross += pts * m
        rows.append({"id": int(i), "pts": pts, "mult": m, "minutes": int(minutes.get(i, 0)), "role": "xi"})
    for i in bench:
        rows.append({"id": int(i), "pts": int(points.get(i, 0)), "mult": 0,
                     "minutes": int(minutes.get(i, 0)), "role": "bench"})
    return {"gross": int(gross), "hit": int(hit), "net": int(gross - hit), "chip": chip,
            "captain": None if captain is None else int(captain),
            "captain_was_vice": bool(captain is not None and captain != cap),
            "autosubs": [[int(a), int(b)] for a, b in subs], "players": rows}


def score_week(rec: dict, pos_of: dict, live_df) -> dict:
    """Score a stored gameweek record against that gameweek's live data (columns: id, minutes, total_points)."""
    pts = dict(zip(live_df["id"].astype(int), live_df["total_points"].astype(float)))
    mins = dict(zip(live_df["id"].astype(int), live_df["minutes"].astype(float)))
    info = {int(k): v for k, v in rec["info"].items()}
    res = score_lineup(info, pos_of, pts, mins, rec.get("chip"), rec.get("hit", 0))
    res["gw"] = int(rec["gw"])
    return res
