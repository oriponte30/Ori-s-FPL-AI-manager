"""Framework-free helpers for the Fixtures, Chip planner and Price watch pages."""
from __future__ import annotations

from collections import Counter

import pandas as pd

from . import config as C
from .lineup import best_lineup


def fixture_grid(out, n_gws: int = 6) -> dict:
    """Upcoming fixtures per club.

    Returns {'gws': [..], 'rows': [{'team','short','name','cells': {gw: [{'opp','home','diff'}]}, 'avg': float}]}
    sorted easiest-first. A club with no fixture in a gameweek has an empty list (blank), 2+ entries = double.
    """
    fx = out.fixtures
    gws = [g for g in range(out.next_gw, min(38, out.next_gw + n_gws - 1) + 1)]
    if fx is None or len(fx) == 0:
        return {"gws": gws, "rows": []}
    sub = fx[fx["event"].isin(gws)]
    cells = {t: {g: [] for g in gws} for t in out.team_short}
    for r in sub.itertuples():
        if r.team_h in cells:
            cells[r.team_h][r.event].append({"opp": out.team_short.get(r.team_a, "?"), "home": True,
                                             "diff": int(r.team_h_difficulty)})
        if r.team_a in cells:
            cells[r.team_a][r.event].append({"opp": out.team_short.get(r.team_h, "?"), "home": False,
                                             "diff": int(r.team_a_difficulty)})
    rows = []
    for t, per in cells.items():
        diffs = [f["diff"] for g in gws for f in per[g]]
        rows.append({"team": t, "short": out.team_short[t], "name": out.team_name.get(t, out.team_short[t]),
                     "cells": per, "avg": sum(diffs) / len(diffs) if diffs else 5.0})
    rows.sort(key=lambda r: (r["avg"], r["short"]))
    return {"gws": gws, "rows": rows}


def special_gameweeks(grid: dict) -> list:
    """[(gw, n_doubling_clubs, n_blanking_clubs)] for gameweeks that have at least one double or blank."""
    res = []
    for g in grid["gws"]:
        dbl = sum(1 for r in grid["rows"] if len(r["cells"][g]) >= 2)
        blk = sum(1 for r in grid["rows"] if len(r["cells"][g]) == 0)
        if dbl or blk:
            res.append((g, dbl, blk))
    return res


def chip_signals(out, ids, horizon: int = 6) -> pd.DataFrame:
    """Per upcoming gameweek, how good each chip would be for THIS squad (expected points, no transfers).

    TC = the squad's best captain option (the extra the chip adds); BB = the points the bench is expected to add;
    FH = how many of the best XI have no game that week (a Free Hit repairs those); doubles / blanks = clubs affected.
    """
    players = out.df
    pos_of = players["position"].to_dict()
    ids = [int(i) for i in ids]
    h = max(1, min(horizon, out.horizon))
    grid = fixture_grid(out, h)
    rows = []
    for k in range(1, h + 1):
        col = players[f"xp_g{k}"]
        xd = col.to_dict()
        info = best_lineup(ids, pos_of, xd)
        starters = [i for i, v in info.items() if v["order"] <= 11]
        gw = out.next_gw + k - 1
        games = {r["team"]: len(r["cells"][gw]) for r in grid["rows"]}
        blanking = sum(1 for i in starters if games.get(int(players.at[i, "team"]), 1) == 0)
        dbl = sum(1 for r in grid["rows"] if len(r["cells"][g]) >= 2)
        blk = sum(1 for r in grid["rows"] if len(r["cells"][g]) == 0)
        if dbl or blk:
            res.append((g, dbl, blk))
    return res


def chip_signals(out, ids, horizon: int = 6) -> pd.DataFrame:
    """Per upcoming gameweek, how good each chip would be for THIS squad (expected points, no transfers).

    TC = the squad's best captain option (the extra the chip adds); BB = the points the bench is expected to add;
    FH = how many of the best XI have no game that week (a Free Hit repairs those); doubles / blanks = clubs affected.
    """
    players = out.df
    pos_of = players["position"].to_dict()
    ids = [int(i) for i in ids]
    h = max(1, min(horizon, out.horizon))
    grid = fixture_grid(out, h)
    rows = []
    for k in range(1, h + 1):
        col = players[f"xp_g{k}"]
        xd = col.to_dict()
        info = best_lineup(ids, pos_of, xd)
        starters = [i for i, v in info.items() if v["order"] <= 11]
        gw = out.next_gw + k - 1
        n_fix = players["n_fixtures"] if f"n_fixtures_g{k}" not in players else players[f"n_fixtures_g{k}"]
        blanking = sum(1 for i in ids if float(players.at[i, f"xp_g{k}"]) == 0.0
                       and (int(players.at[i, "n_fixtures_g" + str(k)]) == 0
                            if f"n_fixtures_g{k}" in players else True) and info[i]["order"] <= 11)
        dbl = sum(1 for r in grid["rows"] if gw in r["cells"] and len(r["cells"][gw]) >= 2)
        blk = sum(1 for r in grid["rows"] if gw in r["cells"] and len(r["cells"][gw]) == 0)
        rows.append({"GW": gw, "Clubs with 2 games": dbl, "Clubs blanking": blk,
                     "Triple Captain (+xP)": round(float(max(xd[i] for i in starters)), 1),
                     "Bench Boost (+xP)": round(float(sum(xd[i] for i, v in info.items() if v["order"] > 11)), 1),
                     "Starters without a game": blanking,
                     "Squad XI xP": round(float(sum(xd[i] for i in starters) + max(xd[i] for i in starters)), 1)})
    return pd.DataFrame(rows)


def price_watch(players: pd.DataFrame, total_managers: float = 11_000_000.0) -> pd.DataFrame:
    """Rough price-change pressure from this gameweek's transfers (FPL's real algorithm is secret and not published).

    pressure = net transfers (in - out) as a share of the player's owners, scaled so ±1.0 is a strong move.
    """
    d = players[["id", "code", "web_name", "team_short", "position", "now_cost", "selected_by_percent",
                 "transfers_in_event", "transfers_out_event"]].copy()
    d["net"] = d["transfers_in_event"] - d["transfers_out_event"]
    owners = (d["selected_by_percent"].clip(lower=0.1) / 100.0) * total_managers
    d["pressure"] = (d["net"] / owners / 0.02).clip(-3, 3)           # +2% of owners net-buying ~ 1.0
    d["signal"] = pd.cut(d["pressure"], [-10, -0.8, -0.3, 0.3, 0.8, 10],
                         labels=["Likely fall", "May fall", "Stable", "May rise", "Likely rise"]).astype(str)
    if "cost_change_event" in players:
        d["changed"] = players["cost_change_event"] / 10.0
    return d
