"""Starting-XI / bench / captain logic. Order 1-11 = XI, 12 = sub GK, 13-15 = outfield subs."""
from __future__ import annotations

from collections import Counter
from itertools import product

from .config import POS_XI_LIMITS

FORMATIONS = [(d, m, f) for d, m, f in product(range(3, 6), range(2, 6), range(1, 4)) if d + m + f == 10]


def formation_ok(orders: dict, pos_of: dict, strict: bool = True) -> bool:
    """orders: {player_id: order}. strict=False is used while the squad has empty slots."""
    xi = [i for i, o in orders.items() if o <= 11]
    c = Counter(pos_of[i] for i in xi)
    if any(c[p] > hi for p, (_, hi) in POS_XI_LIMITS.items()):
        return False
    if not strict:
        return True
    if len(xi) != 11 or any(c[p] < lo for p, (lo, _) in POS_XI_LIMITS.items()):
        return False
    first_sub = next((i for i, o in orders.items() if o == 12), None)
    return first_sub is None or pos_of[first_sub] == "GKP"


def normalize_lineup(info: dict, score: dict) -> None:
    """Exactly one captain and one vice-captain, both in the XI (best available if missing)."""
    xi = [i for i, v in info.items() if v["order"] <= 11]
    if not xi:
        return
    cap = next((i for i in xi if info[i]["is_cap"]), None)
    vice = next((i for i in xi if info[i]["is_vice"] and i != cap), None)
    ranked = sorted(xi, key=lambda i: -score.get(i, 0.0))
    if cap is None:
        cap = next((i for i in ranked if i != vice), None)
    if vice is None:
        vice = next((i for i in ranked if i != cap), None)
    for i, v in info.items():
        v["is_cap"] = i == cap
        v["is_vice"] = i == vice


def best_xi(ids, pos_of: dict, score: dict):
    """Best legal XI for a complete 15-man squad. Returns (xi_ids ordered GK->FWD, bench_ids ordered 12..15)."""
    by = {p: sorted([i for i in ids if pos_of[i] == p], key=lambda i: -score.get(i, 0.0)) for p in POS_XI_LIMITS}
    best, best_val = None, -1e18
    for d, m, f in FORMATIONS:
        if len(by["DEF"]) < d or len(by["MID"]) < m or len(by["FWD"]) < f or not by["GKP"]:
            continue
        val = (score.get(by["GKP"][0], 0.0) + sum(score.get(i, 0.0) for i in by["DEF"][:d])
               + sum(score.get(i, 0.0) for i in by["MID"][:m]) + sum(score.get(i, 0.0) for i in by["FWD"][:f]))
        if val > best_val:
            best, best_val = (d, m, f), val
    if best is None:
        raise ValueError("Squad cannot form a legal XI")
    d, m, f = best
    xi = [by["GKP"][0]] + by["DEF"][:d] + by["MID"][:m] + by["FWD"][:f]
    bench_gk = by["GKP"][1:2]
    rest = sorted(by["DEF"][d:] + by["MID"][m:] + by["FWD"][f:], key=lambda i: -score.get(i, 0.0))
    return xi, bench_gk + rest


def best_lineup(ids, pos_of: dict, score: dict) -> dict:
    """Full lineup info {pid: {order, is_cap, is_vice}} maximising this week's xP; captain = best XI player."""
    xi, bench = best_xi(ids, pos_of, score)
    info = {}
    for n, i in enumerate(xi + bench, start=1):
        info[i] = {"order": n, "is_cap": False, "is_vice": False}
    normalize_lineup(info, score)
    return info


def lineup_points(info: dict, score: dict, chip: str | None = None) -> float:
    """Projected points for a lineup: XI + captain's extra (x2, or x3 with Triple Captain) (+ bench with Bench Boost)."""
    total = 0.0
    for i, v in info.items():
        s = score.get(i, 0.0)
        if v["order"] <= 11:
            total += s * (3 if (v["is_cap"] and chip == "TC") else 2 if v["is_cap"] else 1)
        elif chip == "BB":
            total += s
    return total
