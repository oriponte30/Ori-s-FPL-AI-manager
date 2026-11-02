"""What the AI changed, gameweek by gameweek (framework-free): transfers, chips, hits, lineup swaps between the XI and the bench, a new captain,
and the automatic substitutions that happened during a finished week. A gameweek where it did none of those is left out."""
from __future__ import annotations

from .planner import _pair_changes


def _captain(rec):
    return next((int(i) for i, v in rec["info"].items() if v.get("is_cap")), None)


def _xi(rec) -> set:
    return {int(i) for i, v in rec["info"].items() if v["order"] <= 11}


def moves_for(prev: dict | None, rec: dict, result: dict | None, players) -> dict | None:
    """The moves of `rec` compared with the previous gameweek's record (None for the AI's first squad or when nothing changed)."""
    if prev is None:
        return None
    chip = rec.get("chip")
    played, base = [int(i) for i in rec.get("played_ids", rec["ids"])], [int(i) for i in rec["ids"]]
    m = {"gw": int(rec["gw"]), "chip": chip, "hit": int(rec.get("hit", 0) or 0), "transfers": [], "one_week": [], "to_bench": [], "to_xi": [],
         "captain": None, "autosubs": [(int(a), int(b)) for a, b in (result or {}).get("autosubs", [])]}
    if chip == "FH":                                        # a one-week team: the old squad returns afterwards
        m["one_week"] = _pair_changes(players, [i for i in base if i not in played], [i for i in played if i not in base])
    else:
        m["transfers"] = [(int(a), int(b)) for a, b in rec.get("transfers", [])]
    if chip != "FH":                                        # lineup moves are only meaningful for players who stayed
        stay = set(int(i) for i in prev["ids"]) & set(base)
        px, cx = _xi(prev), _xi(rec)
        m["to_bench"] = sorted(i for i in stay if i in px and i not in cx)
        m["to_xi"] = sorted(i for i in stay if i not in px and i in cx)
        old, new = _captain(prev), _captain(rec)
        if old is not None and new is not None and old != new:
            m["captain"] = (old, new)
    if not (chip or m["hit"] or m["transfers"] or m["one_week"] or m["to_bench"] or m["to_xi"] or m["captain"] or m["autosubs"]):
        return None
    return m


def all_moves(weeks: dict, results: dict, players) -> list:
    """Newest first."""
    out, gws = [], sorted(weeks)
    for a, b in zip(gws, gws[1:]):
        m = moves_for(weeks[a], weeks[b], results.get(b), players)
        if m:
            out.append(m)
    # a finished week's auto-subs belong to that week even when it was the first one
    if gws and results.get(gws[0]) and results[gws[0]].get("autosubs"):
        out.append({"gw": gws[0], "chip": weeks[gws[0]].get("chip"), "hit": 0, "transfers": [], "one_week": [], "to_bench": [], "to_xi": [],
                    "captain": None, "autosubs": [(int(x), int(y)) for x, y in results[gws[0]]["autosubs"]]})
    return sorted(out, key=lambda m: -m["gw"])
