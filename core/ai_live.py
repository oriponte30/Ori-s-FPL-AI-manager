"""Live scoring of the AI's squad while a gameweek is being played (framework-free).

`core.scoring` scores a *finished* week from final minutes. While matches are still going, two things differ: a player whose
club hasn't played yet must not be treated as "didn't play" (he would be auto-subbed out and the captain swapped for the vice),
and the page wants to say, for each player, whether he has scored, is playing now, or is yet to play.
"""
from __future__ import annotations

import pandas as pd

from . import scoring


def team_status(fixtures, gw: int) -> dict:
    """{team id: 'done' | 'live' | 'upcoming'} for a gameweek. Teams without a fixture are absent (a blank gameweek).
    'live' also covers a double gameweek with one match played and one to come."""
    if fixtures is None or len(fixtures) == 0:
        return {}
    f = fixtures[fixtures["event"] == int(gw)]
    per: dict = {}
    for r in f.itertuples():
        started = bool(r.finished) or (pd.notna(r.team_h_score) and pd.notna(r.team_a_score))
        state = "done" if bool(r.finished) else "live" if started else "upcoming"
        for t in (int(r.team_h), int(r.team_a)):
            per.setdefault(t, []).append(state)
    out = {}
    for t, s in per.items():
        if all(x == "done" for x in s):
            out[t] = "done"
        elif all(x == "upcoming" for x in s):
            out[t] = "upcoming"
        else:
            out[t] = "live"
    return out


def score_live(rec: dict, pos_of: dict, team_of: dict, live_df, status: dict) -> dict:
    """Score a stored gameweek record against live data. Returns scoring.score_lineup's dict plus `states`: for every player
    one of 'played' (has minutes), 'playing' (minutes and his club's match is still on), 'upcoming' (yet to play),
    'dnp' (his club has finished and he didn't play) or 'blank' (no match this gameweek)."""
    pts = dict(zip(live_df["id"].astype(int), live_df["total_points"].astype(float)))
    mins = dict(zip(live_df["id"].astype(int), live_df["minutes"].astype(float)))
    info = {int(k): v for k, v in rec["info"].items()}
    states, eff = {}, dict(mins)
    for pid in info:
        m = mins.get(pid, 0)
        st = status.get(int(team_of.get(pid, -1)))
        if m > 0:
            states[pid] = "playing" if st == "live" else "played"
        elif st in ("upcoming", "live"):
            states[pid] = "upcoming"
            eff[pid] = 1 if info[pid]["order"] <= 11 else 0     # not subbed out (or replaced as captain) before he has played
        elif st == "done":
            states[pid] = "dnp"
        else:
            states[pid] = "blank"
    res = scoring.score_lineup(info, pos_of, pts, eff, rec.get("chip"), rec.get("hit", 0))
    res["gw"] = int(rec["gw"])
    res["states"] = {int(k): v for k, v in states.items()}
    return res


def player_text(pid: int, res: dict) -> tuple:
    """(text for the card's stat line, css class) for one player of a scored week."""
    row = next((r for r in res["players"] if r["id"] == pid), None)
    state = res["states"].get(pid, "upcoming")
    subbed_out = any(a == pid for a, _ in res["autosubs"])
    subbed_in = any(b == pid for _, b in res["autosubs"])
    if row is None:
        return "–", "pts-wait"
    pts = row["pts"]
    if state == "upcoming":
        return ("Yet to play", "pts-wait")
    if state == "blank":
        return ("No match", "pts-wait")
    if state == "dnp":
        return ("Didn't play", "pts-wait")
    mult = row["mult"]
    shown = pts * mult if mult > 1 else pts
    label = f"{pts} pts" if mult <= 1 else f"{pts}×{mult} = {shown}"
    if subbed_in:
        label = "↔ " + label
    cls = "pts-neg" if shown < 0 else "pts-hi" if shown >= 8 else "pts-ok"
    if state == "playing":
        cls += " pts-live"
    if subbed_out:
        cls += " out"
    if row["role"] == "bench" and not subbed_in:
        cls += " pts-bench"
    return label, cls
