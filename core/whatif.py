"""Time machine: replay finished gameweeks with changes you didn't make and see how many points they would have added.

Changes (any mix): transfers (a player you didn't own instead of one you did), lineup calls (start a bench player instead
of a starter) and a different captain. Everything is scored with the real FPL rules — automatic substitutions, the
vice-captain stepping in, Triple Captain, Bench Boost — on the points players actually scored that week, and the answer
is the difference to the same calculation on your real team, so small rounding differences can't leak into it."""
from __future__ import annotations

from collections import Counter

import pandas as pd

MIN_COUNT = {"DEF": 3, "MID": 2, "FWD": 1}


def _look(live: pd.DataFrame):
    if live is None or live.empty:
        return {}, {}
    pts, mins = {}, {}
    m = live["minutes"] if "minutes" in live.columns else [1] * len(live)
    for g, i, p, mi in zip(live["gw"], live["id"], live["total_points"], m):
        pts[(int(g), int(i))] = float(p)
        mins[(int(g), int(i))] = float(mi)
    return pts, mins


def _formation_ok(ids, pos_of) -> bool:
    c = Counter(pos_of.get(i) for i in ids)
    return c["GKP"] == 1 and all(c[p] >= n for p, n in MIN_COUNT.items())


def slots_from_picks(data: dict) -> list:
    """The 15 slots of a gameweek in squad order: [{'id', 'cap', 'vice'}]."""
    pk = sorted((data or {}).get("picks") or [], key=lambda p: int(p.get("position", 99)))
    return [{"id": int(p["element"]), "cap": bool(p.get("is_captain")), "vice": bool(p.get("is_vice_captain"))} for p in pk]


def score(slots: list, gw: int, pts: dict, mins: dict, pos_of: dict, chip: str | None) -> float:
    """Points of one gameweek for 15 ordered slots: auto-subs, armband and chips included."""
    if len(slots) < 15:
        return 0.0
    xi, bench = list(slots[:11]), list(slots[11:15])
    played = lambda i: mins.get((gw, i), 0) > 0                                    # noqa: E731
    if chip != "bboost":
        used = set()
        for k, s in enumerate(xi):
            if played(s["id"]):
                continue
            for b in bench:
                if b["id"] in used or not played(b["id"]):
                    continue
                if (pos_of.get(b["id"]) == "GKP") != (pos_of.get(s["id"]) == "GKP"):
                    continue
                trial = [x["id"] for x in xi]
                trial[k] = b["id"]
                if _formation_ok(trial, pos_of):
                    xi[k] = b
                    used.add(b["id"])
                    break
        counted = xi
    else:
        counted = xi + bench
    total = sum(pts.get((gw, s["id"]), 0.0) for s in counted)
    cap = next((s for s in slots if s["cap"]), None)
    vice = next((s for s in slots if s["vice"]), None)
    holder = cap if cap is not None and played(cap["id"]) else vice if vice is not None and played(vice["id"]) else None
    if holder is not None and any(c["id"] == holder["id"] for c in counted):
        total += pts.get((gw, holder["id"]), 0.0) * (2 if chip == "3xc" else 1)
    return total


def pair_by_position(players, outs, ins):
    """Match each player to swap out with one to swap in of the same position. -> (pairs, error or None)."""
    pos = lambda i: players.at[i, "position"] if i in players.index else None          # noqa: E731
    pool = list(ins)
    pairs = []
    for o in outs:
        m = next((i for i in pool if pos(i) == pos(o)), None)
        if m is None:
            return [], f"No player of the same position to swap with {players.at[o, 'web_name'] if o in players.index else o}."
        pool.remove(m)
        pairs.append((o, m))
    if pool:
        return [], "You picked more players to bring in than to swap out."
    return pairs, None


def _apply(slots, pos_of, transfers, lineup, captain):
    """Returns (new slots, notes, changed?)."""
    s = [dict(x) for x in slots]
    ids = [x["id"] for x in s]
    notes, changed = [], False
    for out_id, in_id in transfers:
        if out_id in ids and in_id not in ids:
            s[ids.index(out_id)]["id"] = in_id
            ids = [x["id"] for x in s]
            notes.append(("transfer", out_id, in_id))
            changed = True
    for start_id, sit_id in lineup:
        if start_id in ids and sit_id in ids:
            a, b = ids.index(start_id), ids.index(sit_id)
            if a >= 11 > b:                                           # a bench player takes a starter's place
                t = s[:]
                t[a], t[b] = t[b], t[a]
                if _formation_ok([x["id"] for x in t[:11]], pos_of):
                    # the armband stays with the player, not the slot
                    s = t
                    ids = [x["id"] for x in s]
                    notes.append(("lineup", start_id, sit_id))
                    changed = True
    if captain is not None and captain in ids:
        for x in s:
            x["cap"] = x["id"] == captain
            if x["id"] == captain:
                x["vice"] = False
        if not any(x["vice"] for x in s):
            nxt = next((x for x in s[:11] if not x["cap"]), None)
            if nxt:
                nxt["vice"] = True
        notes.append(("captain", captain, None))
        changed = True
    return s, notes, changed


def replay(picks_by_gw: dict, live: pd.DataFrame, players, gws, transfers=(), lineup=(), captain=None) -> dict:
    """gws: gameweeks to replay. transfers: [(sold_id, bought_id)]; lineup: [(bench_player_to_start, starter_to_sit)];
    captain: player id or None. -> {'rows': [{'gw','base','alt','delta','notes','applied'}], 'delta', 'applied_weeks'}"""
    pts, mins = _look(live)
    pos_of = {int(i): players.at[i, "position"] for i in players.index}
    rows = []
    for gw in gws:
        data = picks_by_gw.get(gw)
        slots = slots_from_picks(data)
        if len(slots) < 15:
            continue
        chip = (data or {}).get("active_chip")
        base = score(slots, gw, pts, mins, pos_of, chip)
        alt_slots, notes, changed = _apply(slots, pos_of, transfers, lineup, captain)
        alt = score(alt_slots, gw, pts, mins, pos_of, chip) if changed else base
        rows.append({"gw": gw, "base": base, "alt": alt, "delta": alt - base, "notes": notes, "applied": changed, "chip": chip})
    return {"rows": rows, "delta": sum(r["delta"] for r in rows), "applied_weeks": sum(1 for r in rows if r["applied"])}


# =============================================================================================================
# Scenario: a chain of changes you make while walking through the season
# =============================================================================================================
# edits = {"transfers": [{"gw", "out", "in"}...]   a transfer made in `gw` stays in the squad for every later gameweek
#          "captain":   {gw: player_id}            armband for that gameweek only
#          "lineup":    {gw: [(start_id, sit_id)]}  bench player starts for that gameweek only }
# Every gameweek starts from the squad you REALLY had that week and the earlier transfers are laid on top, so moving
# back shows the real squad (and none of the later what-ifs), moving forward carries your transfers along.
def empty_edits() -> dict:
    return {"transfers": [], "captain": {}, "lineup": {}}


def has_edits(edits: dict) -> bool:
    return bool(edits.get("transfers") or edits.get("captain") or edits.get("lineup"))


def first_edit_gw(edits: dict):
    gws = [t["gw"] for t in edits.get("transfers", [])] + list(edits.get("captain", {})) + [g for g, v in edits.get("lineup", {}).items() if v]
    return min(gws) if gws else None


def _follow(player: int, from_gw: int, to_gw: int, real_transfers) -> int:
    """Where did the slot of `player` (sold/replaced after from_gw) end up by to_gw in the real timeline?"""
    cur = player
    for t in sorted(real_transfers, key=lambda t: int(t["event"])):
        ev = int(t["event"])
        if from_gw < ev <= to_gw and int(t["element_out"]) == cur:
            cur = int(t["element_in"])
    return cur


def squad_at(picks_by_gw: dict, real_transfers, players, edits: dict, gw: int) -> dict:
    """The scenario squad of one gameweek. -> {'slots', 'real_ids', 'new_ids', 'notes', 'chip', 'ok'}"""
    data = picks_by_gw.get(gw)
    slots = slots_from_picks(data)
    if len(slots) < 15:
        return {"slots": slots, "real_ids": [s["id"] for s in slots], "new_ids": set(), "notes": [], "chip": None, "ok": False}
    pos_of = {int(i): players.at[i, "position"] for i in players.index}
    real_ids = [s["id"] for s in slots]
    s = [dict(x) for x in slots]
    notes, new_ids = [], set()
    for h in sorted(edits.get("transfers", []), key=lambda h: h["gw"]):
        if h["gw"] > gw:
            continue
        ids = [x["id"] for x in s]
        target = h["out"] if h["out"] in ids else _follow(h["out"], h["gw"], gw, real_transfers)
        if target in ids and h["in"] not in ids:
            s[ids.index(target)]["id"] = h["in"]
            new_ids.add(h["in"])
            new_ids.discard(target)
            notes.append(("transfer", target, h["in"]))
    s, n2, _ = _apply(s, pos_of, [], edits.get("lineup", {}).get(gw, []), edits.get("captain", {}).get(gw))
    return {"slots": s, "real_ids": real_ids, "new_ids": new_ids, "notes": notes + n2, "chip": (data or {}).get("active_chip"), "ok": True}


HIT, FT_CAP = 4, 5


def _hit_sim(n_by_gw: dict, chips: dict, last: int) -> dict:
    """Free transfers and hits per gameweek: one free transfer a week, up to 5 banked, 4 points for each extra transfer.
    Wildcard and Free Hit weeks cost nothing and leave the bank alone. -> {gw: {'ft', 'n', 'hit'}}"""
    ft, out = 1, {}
    for g in range(2, last + 1):
        n = n_by_gw.get(g, 0)
        if chips.get(g) in ("wildcard", "freehit"):
            out[g] = {"ft": ft, "n": n, "hit": 0}
            ft = min(FT_CAP, ft + 1)
        else:
            out[g] = {"ft": ft, "n": n, "hit": HIT * max(0, n - ft)}
            ft = min(FT_CAP, max(ft - n, 0) + 1)
    return out


def hits_by_gw(picks_by_gw: dict, real_transfers, edits: dict, last: int) -> dict:
    """The transfer penalty of your real season against the season with your what-if transfers added (they use up free
    transfers first, and every extra one costs 4). Both sides use the same model, so only the difference is trusted.
    -> {gw: {'ft': free transfers that week, 'n_real', 'n_alt', 'real_hit', 'alt_hit', 'cost'}}"""
    n_real = Counter(int(t["event"]) for t in real_transfers or [])
    extra = Counter(h["gw"] for h in edits.get("transfers", []))
    chips = {g: (d or {}).get("active_chip") for g, d in picks_by_gw.items()}
    a = _hit_sim(dict(n_real), chips, last)
    b = _hit_sim({g: n_real.get(g, 0) + extra.get(g, 0) for g in range(2, last + 1)}, chips, last)
    return {g: {"ft": a[g]["ft"], "n_real": a[g]["n"], "n_alt": b[g]["n"], "real_hit": a[g]["hit"], "alt_hit": b[g]["hit"],
                "alt_ft": b[g]["ft"], "cost": b[g]["hit"] - a[g]["hit"]} for g in a}


def run(picks_by_gw: dict, real_transfers, live: pd.DataFrame, players, edits: dict, last: int) -> dict:
    """Score every gameweek from the first change to `last` with and without your changes, transfer penalties included.
    -> {'rows': [{'gw','base','alt','delta','notes','hit'}], 'delta', 'from_gw', 'hits'}  (hit = extra penalty points, <= 0)"""
    g0 = first_edit_gw(edits)
    if g0 is None:
        return {"rows": [], "delta": 0.0, "from_gw": None, "hits": 0}
    hb = hits_by_gw(picks_by_gw, real_transfers, edits, last)
    pts, mins = _look(live)
    pos_of = {int(i): players.at[i, "position"] for i in players.index}
    rows = []
    for gw in range(g0, last + 1):
        sq = squad_at(picks_by_gw, real_transfers, players, edits, gw)
        if not sq["ok"]:
            continue
        base_slots = slots_from_picks(picks_by_gw.get(gw))
        base = score(base_slots, gw, pts, mins, pos_of, sq["chip"])
        hit = -hb.get(gw, {}).get("cost", 0)
        alt = score(sq["slots"], gw, pts, mins, pos_of, sq["chip"]) + hit
        rows.append({"gw": gw, "base": base, "alt": alt, "delta": alt - base, "notes": sq["notes"], "hit": hit})
    return {"rows": rows, "delta": sum(r["delta"] for r in rows), "from_gw": g0, "hits": sum(r["hit"] for r in rows)}


def gw_points(live: pd.DataFrame, gw: int) -> dict:
    """{player_id: points that gameweek}"""
    if live is None or live.empty:
        return {}
    sub = live[live["gw"] == gw]
    return {int(i): float(p) for i, p in zip(sub["id"], sub["total_points"])}
