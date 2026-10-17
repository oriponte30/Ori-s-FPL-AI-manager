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


# =============================================================================================================
# Chip report: one entry per chip for the Chips page
# =============================================================================================================
_CHIP_KEYS = {"WC": "wildcard", "FH": "freehit", "TC": "3xc", "BB": "bboost"}
CHIP_ICONS = {"WC": "🃏", "FH": "🎩", "TC": "👑", "BB": "🪑"}
CHIP_ORDER = ["TC", "BB", "FH", "WC"]


def _bar_for(chip: str, weeks_left: int) -> float:
    hi, lo = C.AI_CHIP_BARS[chip]
    return lo + (hi - lo) * min(1.0, max(0, weeks_left - 1) / C.AI_CHIP_RAMP_WEEKS)


def chip_report(out, ids, chips_used, gw: int, horizon: int = 6, active: str | None = None, bank: float | None = None,
                selling: dict | None = None, ft: int = 1) -> dict:
    """For each chip: its status (used / available / active), the best moment in the next `horizon` gameweeks and
    a plain-language verdict ('use' = good moment, 'decent', 'hold' = keep it, 'used', 'locked')."""
    from . import team
    window = C.CHIP_SPLIT_GW if gw <= C.CHIP_SPLIT_GW else 38
    lo = 1 if gw <= C.CHIP_SPLIT_GW else C.CHIP_SPLIT_GW + 1
    weeks_left = window - gw + 1
    avail = team.chips_available(chips_used, gw)
    n_avail = sum(avail.values())
    h = max(1, min(horizon, out.horizon, weeks_left))
    sig = chip_signals(out, ids, h) if len(ids) == C.SQUAD_SIZE else pd.DataFrame()
    players = out.df
    bad = 0
    if len(ids) == C.SQUAD_SIZE:
        bad = int(sum(1 for i in ids if float(players.at[i, "chance_next"]) < 75 or not bool(players.at[i, "available_next"])))
    special = {}
    if len(sig):
        for r in sig.to_dict("records"):
            special[int(r["GW"])] = (int(r["Clubs with 2 games"]), int(r["Clubs blanking"]))
    must = weeks_left <= n_avail

    def weeks(col, fmt):
        vals = [float(v) for v in sig[col]] if len(sig) else []
        top = max(vals + [1e-9])
        res = []
        for r, v in zip(sig.to_dict("records") if len(sig) else [], vals):
            g = int(r["GW"])
            d, b = special.get(g, (0, 0))
            res.append({"gw": g, "value": v, "label": fmt(v), "pct": max(4, int(100 * v / top)) if top > 0 else 4,
                        "dbl": d, "blk": b, "best": False})
        if res:
            max(res, key=lambda w: w["value"])["best"] = True
        return res

    later = {}
    try:
        from . import ai_manager
        later = ai_manager.special_weeks(out, gw + h, window)
    except Exception:                                               # noqa: BLE001 - a hint, never a blocker
        later = {}
    later_txt = " · ".join(f"GW{g}" + (f" ({d} clubs double)" if d >= 1 else "") + (f" ({b} clubs blank)" if b else "")
                           for g, (d, b) in later.items() if d or b)

    out_rep = {}
    for chip in CHIP_ORDER:
        used_gw = next((ev for name, ev in chips_used if name == _CHIP_KEYS[chip] and lo <= ev <= window), None)
        rep = {"chip": chip, "name": C.CHIP_NAMES[chip], "icon": CHIP_ICONS[chip], "used_gw": used_gw, "window": window,
               "weeks": [], "best_gw": None, "level": "hold", "headline": "", "detail": "", "status": "available",
               "later": later_txt, "bar": None}
        if active == chip:
            rep.update(status="active", level="use", headline=f"Active in GW{gw}",
                       detail=f"You've already switched {C.CHIP_NAMES[chip]} on for this gameweek.")
            out_rep[chip] = rep
            continue
        if used_gw is not None:
            second = (f" Your second {C.CHIP_NAMES[chip]} unlocks for GW{C.CHIP_SPLIT_GW + 1}." if window == C.CHIP_SPLIT_GW else "")
            rep.update(status="used", level="used", headline=f"Used in GW{used_gw}",
                       detail="You've already played this chip in the current set." + second)
            out_rep[chip] = rep
            continue
        if not avail[chip]:
            rep.update(status="locked", level="locked", headline="Not available this gameweek",
                       detail=("Another chip is in play this gameweek." if any(ev == gw for _, ev in chips_used)
                               else "The rules don't allow this chip right now (for example a Free Hit can't follow a Free Hit, or be played in GW1)."))
            out_rep[chip] = rep
            continue
        deadline = f"before the GW{window} deadline" if window == C.CHIP_SPLIT_GW else "before the end of the season"
        if chip in ("TC", "BB"):
            col = "Triple Captain (+xP)" if chip == "TC" else "Bench Boost (+xP)"
            rep["weeks"] = weeks(col, lambda v: f"+{v:.1f}")
            bar = _bar_for(chip, weeks_left)
            rep["bar"] = round(bar, 1)
            if rep["weeks"]:
                best = max(rep["weeks"], key=lambda w: w["value"])
                rep["best_gw"] = best["gw"]
                big_dgw = best["dbl"] >= C.AI_BIG_DGW_TEAMS
                if must or best["value"] >= bar or big_dgw:
                    rep["level"] = "use"
                    rep["headline"] = f"Best moment: GW{best['gw']}"
                    rep["detail"] = (f"Worth about +{best['value']:.1f} xP with your current squad"
                                     + (" and it's a double gameweek for many clubs." if big_dgw else ".")
                                     + (" You're running out of weeks, so use it soon." if must else ""))
                elif best["value"] >= 0.75 * bar:
                    rep["level"] = "decent"
                    rep["headline"] = f"Decent moment: GW{best['gw']}"
                    rep["detail"] = (f"About +{best['value']:.1f} xP — fine, but not special. A double gameweek usually "
                                     f"gives much more; the AI manager waits for about +{bar:.0f} xP or better.")
                else:
                    rep["level"] = "hold"
                    rep["headline"] = f"No good moment in the next {h} gameweeks"
                    rep["detail"] = (f"The best of them is GW{best['gw']} at only +{best['value']:.1f} xP. Hold on to it: you have "
                                     f"until {deadline.replace('before ', '')}, and a double gameweek is much better "
                                     f"(the AI manager waits for about +{bar:.0f} xP or better).")
        elif chip == "FH":
            rep["weeks"] = weeks("Starters without a game", lambda v: f"{int(v)} blank" if v else "all play")
            if rep["weeks"]:
                best = max(rep["weeks"], key=lambda w: (w["value"], w["blk"]))
                rep["best_gw"] = best["gw"]
                n = int(best["value"])
                if must or n >= 4:
                    rep.update(level="use", headline=f"Best moment: GW{best['gw']}",
                               detail=f"{n} of your starters have no game that week — a Free Hit repairs that in one go."
                                      + (" You're running out of weeks, so use it soon." if must and n < 4 else ""))
                elif n >= 2:
                    rep.update(level="decent", headline=f"Possible moment: GW{best['gw']}",
                               detail=f"{n} of your starters have no game that week. Usually transfers can fix that for free; "
                                      "a Free Hit pays off when 4+ players blank.")
                else:
                    rep.update(level="hold", headline=f"No good moment in the next {h} gameweeks",
                               detail="None of your starters are left without a game. Keep it for a blank gameweek"
                                      + (f" — coming up: {later_txt}." if later_txt else "."))
        else:                                                                    # wildcard
            rep["weeks"] = weeks("Squad XI xP", lambda v: f"XI {v:.0f}")
            rep["bad"] = bad
            if must or bad >= 4:
                rep.update(level="use", headline="Consider it now" if bad >= 4 else "Use it soon",
                           detail=(f"{bad} players in your squad are injured or doubtful — a rebuild is attractive. "
                                   if bad >= 4 else "You're running out of weeks, so plan to use it. ")
                                  + "Run the 🧪 AI Lab with the Wildcard chip to see the exact gain.")
            elif bad >= 2:
                rep.update(level="decent", headline="Not urgent",
                           detail=f"{bad} players are injured or doubtful. Normal transfers can probably cover it; "
                                  "the Wildcard is best before a run of great fixtures or a double gameweek.")
            else:
                rep.update(level="hold", headline=f"No good moment in the next {h} gameweeks",
                           detail="Your squad is healthy, so there's no need for a rebuild. The Wildcard is best used when "
                                  "several players get injured or before a run of great fixtures.")
        out_rep[chip] = rep
    if bank is not None and len(ids) == C.SQUAD_SIZE:
        try:
            _enrich(out, out_rep, [int(i) for i in ids], float(bank), selling or {}, int(ft), h, weeks_left, must, bad)
        except Exception:                                           # noqa: BLE001 - extra detail must never break the page
            pass
    return out_rep


# =============================================================================================================
# Chip plans: the squad to build for a Free Hit / Wildcard, the best Free Hit week, the Triple Captain pick
# =============================================================================================================
def _xk(out, k: int) -> pd.Series:
    """Reliability-adjusted xP for the k-th upcoming gameweek (k=1 is the next one)."""
    from .model import safe_xp
    return pd.Series(safe_xp(out.df, k - 1), index=out.df.index)


def _pts(ids, pos_of, xd, chip=None) -> float:
    from .lineup import lineup_points
    return lineup_points(best_lineup(list(ids), pos_of, xd), xd, chip)


def _pair_changes(players, out_ids, in_ids) -> list:
    """Pair every player sold with a player bought in the same position (for display): [(out_id, in_id)]."""
    pairs, pool = [], list(in_ids)
    for o in sorted(out_ids, key=lambda i: -float(players.at[i, "now_cost"])):
        j = next((i for i in pool if players.at[i, "position"] == players.at[o, "position"]), None)
        if j is not None:
            pool.remove(j)
            pairs.append((o, j))
    return pairs


def freehit_week(out, ids, bank, selling, k: int, ft: int) -> dict | None:
    """Free Hit in the k-th upcoming gameweek: ONLY that week matters, and only the starting XI (+ captain).
    The bench is filled with the cheapest legal players, and nothing about later weeks is considered.
    gain = Free Hit XI - the better of (your squad as it is) and (your best normal transfers that week)."""
    from . import optimizer
    players = out.df
    pos_of = players["position"].to_dict()
    xk = _xk(out, k)
    xd = xk.to_dict()
    plan = optimizer.optimize(players, xk, xk, bank=bank, current_ids=list(ids), selling=selling, free_transfers=ft,
                              chip="FH", strategy="Free Hit Mode", min_value=0.0)
    if plan is None:
        return None
    cur = _pts(ids, pos_of, xd)
    ft_k = min(C.MAX_FREE_TRANSFERS, ft + k - 1)                       # transfers you could have banked by then
    normal = optimizer.optimize(players, xk, xk, bank=bank, current_ids=list(ids), selling=selling, free_transfers=ft_k,
                                chip=None, strategy="Greedy", min_value=0.0, max_transfers=min(5, ft_k + 1))
    normal_xp = max(cur, (normal.xp_now - normal.hit) if normal is not None else cur)
    return {"gw": out.next_gw + k - 1, "k": k, "fh_xp": plan.xp_now, "cur_xp": cur, "normal_xp": normal_xp,
            "gain": plan.xp_now - normal_xp, "plan": plan}


def freehit_timing(out, ids, bank, selling, ft: int, horizon: int = 6) -> list:
    """[freehit_week(...)] for each of the next `horizon` gameweeks, so the best moment can be picked."""
    h = max(1, min(horizon, out.horizon))
    res = [freehit_week(out, ids, bank, selling, k, ft) for k in range(1, h + 1)]
    return [r for r in res if r is not None]


def wildcard_plan(out, ids, bank, selling, ft: int, horizon: int | None = None) -> dict | None:
    """The squad to build with a Wildcard: planned for SEVERAL gameweeks ahead (later weeks count 90% each), with a
    real bench because it will play over those weeks. Compared with your current squad week by week, and with the
    best you could do with normal transfers."""
    from . import optimizer
    players = out.df
    pos_of = players["position"].to_dict()
    h = max(1, min(horizon or C.WC_HORIZON, out.horizon))
    w = [C.WC_DECAY ** k for k in range(h)]
    plan_s = sum(wk * _xk(out, k + 1) for k, wk in enumerate(w))
    x1 = _xk(out, 1)
    wc = optimizer.optimize(players, plan_s, x1, bank=bank, current_ids=list(ids), selling=selling, free_transfers=ft,
                            chip="WC", strategy="Balanced", min_value=0.0)
    if wc is None:
        return None
    normal = optimizer.optimize(players, plan_s, x1, bank=bank, current_ids=list(ids), selling=selling, free_transfers=ft,
                                chip=None, strategy="Hybrid", min_value=0.0, max_transfers=min(5, ft + 2))
    weeks = []
    for k in range(1, h + 1):
        xd = _xk(out, k).to_dict()
        weeks.append({"gw": out.next_gw + k - 1, "wc_xp": _pts(wc.ids, pos_of, xd), "cur_xp": _pts(ids, pos_of, xd)})
    gone = [i for i in ids if i not in wc.ids]
    came = [i for i in wc.ids if i not in ids]
    return {"plan": wc, "weeks": weeks, "horizon": h, "scale": sum(w) / sum(C.HORIZON_DECAY ** k for k in range(3)),
            "extra": wc.objective - (normal.objective if normal is not None else 0.0),
            "total_gain": sum(x["wc_xp"] - x["cur_xp"] for x in weeks), "changes": _pair_changes(players, gone, came)}


def captain_options(out, ids, k: int, n: int = 3) -> list:
    """The best captain choices from your squad in the k-th upcoming gameweek, with their fixtures."""
    players = out.df
    xk = _xk(out, k)
    gw = out.next_gw + k - 1
    grid = fixture_grid(out, max(k, 1))
    games = {r["team"]: r["cells"].get(gw, []) for r in grid["rows"]}
    rows = []
    for i in sorted((int(i) for i in ids), key=lambda i: -float(xk[i]))[:n]:
        p = players.loc[i]
        rows.append({"id": i, "name": p["web_name"], "team_short": p["team_short"], "position": p["position"],
                     "xp": float(xk[i]), "fixtures": games.get(int(p["team"]), []),
                     "doubtful": bool(p.get("chance_next", 100) < 75)})
    return rows


def bench_at(out, ids, k: int) -> list:
    """Your four bench players in the k-th upcoming gameweek: [{'name','team_short','position','xp','fixtures'}]."""
    players = out.df
    xd = _xk(out, k).to_dict()
    gw = out.next_gw + k - 1
    info = best_lineup([int(i) for i in ids], players["position"].to_dict(), xd)
    grid = fixture_grid(out, max(k, 1))
    games = {r["team"]: r["cells"].get(gw, []) for r in grid["rows"]}
    return [{"id": i, "name": players.at[i, "web_name"], "team_short": players.at[i, "team_short"],
             "position": players.at[i, "position"], "xp": float(xd[i]), "fixtures": games.get(int(players.at[i, "team"]), [])}
            for i, v in sorted(info.items(), key=lambda kv: kv[1]["order"]) if v["order"] > 11]


def freehit_reasons(out, ids, week: dict) -> list:
    """Plain-language reasons why a Free Hit team beats your squad in this week."""
    players = out.df
    k, gw = week["k"], week["gw"]
    pos_of = players["position"].to_dict()
    xd = _xk(out, k).to_dict()
    mine = [i for i, v in best_lineup([int(i) for i in ids], pos_of, xd).items() if v["order"] <= 11]
    fh_xi = [i for i, v in week["plan"].info.items() if v["order"] <= 11]
    grid = fixture_grid(out, k)
    games = {r["team"]: r["cells"].get(gw, []) for r in grid["rows"]}
    short = out.team_short
    reasons = []
    blank = [players.at[i, "web_name"] for i in mine if not games.get(int(players.at[i, "team"]))]
    if blank:
        reasons.append(f"{len(blank)} of your starters have no game: {', '.join(blank[:5])}.")
    hard = [(players.at[i, "web_name"], players.at[i, "team_short"], games[int(players.at[i, "team"])]) for i in mine
            if games.get(int(players.at[i, "team"])) and min(f["diff"] for f in games[int(players.at[i, "team"])]) >= 4]
    if len(hard) >= 2:
        reasons.append(f"{len(hard)} of your starters face tough opponents: "
                       + ", ".join(f"{n} ({f[0]['opp']} {'H' if f[0]['home'] else 'A'})" for n, _, f in hard[:4]) + ".")
    owned = {}
    for i in mine:
        owned[int(players.at[i, "team"])] = owned.get(int(players.at[i, "team"]), 0) + 1
    seen = set()
    for t, row in games.items():                                    # two clubs you rely on playing each other
        for f in row:
            opp = next((tt for tt, s in short.items() if s == f["opp"]), None)
            key = frozenset((t, opp))
            if opp is None or key in seen:
                continue
            if owned.get(t, 0) >= 2 and owned.get(opp, 0) >= 2:
                seen.add(key)
                reasons.append(f"You start {owned[t]} {short[t]} and {owned[opp]} {short[opp]} players and they play each "
                               "other — only one side can keep a clean sheet or win.")
    missing = {}
    for i in fh_xi:
        t = int(players.at[i, "team"])
        if owned.get(t, 0) == 0 and games.get(t):
            missing[t] = missing.get(t, 0) + 1
    for t, n in sorted(missing.items(), key=lambda kv: -kv[1])[:2]:
        f = games[t][0]
        reasons.append(f"You start nobody from {short[t]}, who play {f['opp']} ({'home' if f['home'] else 'away'}, "
                       f"difficulty {f['diff']}/5) — the Free Hit team starts {n} of them.")
    reasons.append(f"Your best XI projects {week['cur_xp']:.1f} xP; the Free Hit XI projects {week['fh_xp']:.1f}. "
                   f"Even your best normal transfers reach only {week['normal_xp']:.1f}.")
    return reasons


def _hi_lo(bars, weeks_left: int) -> float:
    hi, lo = bars
    return lo + (hi - lo) * min(1.0, max(0, weeks_left - 1) / C.AI_CHIP_RAMP_WEEKS)


def _tile(w_gw, value, label, pct, best=False, dbl=0, blk=0):
    return {"gw": w_gw, "value": value, "label": label, "pct": pct, "best": best, "dbl": dbl, "blk": blk}


def _enrich(out, reps, ids, bank, selling, ft, h, weeks_left, must, bad):
    """Add the concrete advice to each available chip: the captain, the bench, the Free Hit / Wildcard squad."""
    gw0 = out.next_gw
    special = {}
    grid = fixture_grid(out, h)
    for g, d, b in special_gameweeks(grid):
        special[g] = (d, b)

    tc, bb = reps["TC"], reps["BB"]
    if tc["status"] == "available" and tc["best_gw"]:
        k = tc["best_gw"] - gw0 + 1
        tc["extra"] = {"type": "tc", "gw": tc["best_gw"], "options": captain_options(out, ids, k)}
    if bb["status"] == "available" and bb["best_gw"]:
        k = bb["best_gw"] - gw0 + 1
        bb["extra"] = {"type": "bb", "gw": bb["best_gw"], "bench": bench_at(out, ids, k)}

    fh = reps["FH"]
    if fh["status"] == "available":
        weeks = freehit_timing(out, ids, bank, selling, ft, h)
        if weeks:
            gains = sorted(w["gain"] for w in weeks)
            median = gains[len(gains) // 2]
            top = max(max(w["gain"] for w in weeks), 1e-9)
            best = max(weeks, key=lambda w: w["gain"])
            bar = _hi_lo(C.FH_VS_NORMAL_BARS, weeks_left)
            excess = best["gain"] - median
            fh["weeks"] = [_tile(w["gw"], w["gain"], f"+{w['gain']:.0f}", max(4, int(100 * max(w["gain"], 0) / top)),
                                 w is best, *special.get(w["gw"], (0, 0))) for w in weeks]
            fh["best_gw"], fh["bar"] = best["gw"], round(bar, 1)
            if must or (best["gain"] >= bar and excess >= max(5.0, 0.4 * bar)):
                fh["level"] = "use"
                fh["headline"] = f"Best moment: GW{best['gw']}"
                fh["detail"] = (f"In GW{best['gw']} a Free Hit team would beat even your best normal transfers by "
                                f"+{best['gain']:.0f} xP — clearly more than a typical week (+{median:.0f}). "
                                + ("You're running out of weeks, so use it soon." if must else "Your squad is badly placed that week."))
            elif best["gain"] >= 0.65 * bar and excess >= 3.0:
                fh["level"] = "decent"
                fh["headline"] = f"Possible moment: GW{best['gw']}"
                fh["detail"] = (f"A Free Hit would add about +{best['gain']:.0f} xP in GW{best['gw']} (a typical week: "
                                f"+{median:.0f}). Decent, but not a disaster week for your squad — a better one may come.")
            else:
                fh["level"] = "hold"
                fh["headline"] = f"No good moment in the next {h} gameweeks"
                fh["detail"] = (f"Your squad holds up well. The best week (GW{best['gw']}) gains about +{best['gain']:.0f} xP, "
                                f"only {excess:+.0f} better than a typical week (+{median:.0f}), so a Free Hit would be wasted. "
                                "Keep it for a blank gameweek or a week where your squad clashes badly.")
            fh["extra"] = {"type": "fh", "week": best, "reasons": freehit_reasons(out, ids, best), "median": median}

    wc = reps["WC"]
    if wc["status"] == "available":
        plan = wildcard_plan(out, ids, bank, selling, ft)
        if plan is not None:
            bar = _hi_lo(C.WC_VS_NORMAL_BARS, weeks_left)
            top = max(max(abs(x["wc_xp"] - x["cur_xp"]) for x in plan["weeks"]), 1e-9)
            wc["weeks"] = [_tile(x["gw"], x["wc_xp"] - x["cur_xp"], f"{x['wc_xp'] - x['cur_xp']:+.0f}",
                                 max(4, int(100 * max(x["wc_xp"] - x["cur_xp"], 0) / top)), False,
                                 *special.get(x["gw"], (0, 0))) for x in plan["weeks"]]
            wc["best_gw"] = gw0
            extra = plan["extra"]
            if must or extra >= bar or (bad >= 4 and extra >= 0.5 * bar):
                wc["level"] = "use"
                wc["headline"] = "Worth using now"
                wc["detail"] = (f"Rebuilding the squad for the next {plan['horizon']} gameweeks adds about "
                                f"{plan['total_gain']:+.0f} xP over keeping your current squad"
                                + (f" ({bad} of your players are injured or doubtful)." if bad >= 4 else ".")
                                + (" You're running out of weeks, so use it soon." if must else ""))
            elif extra >= 0.65 * bar:
                wc["level"] = "decent"
                wc["headline"] = "Not urgent"
                wc["detail"] = (f"A Wildcard would add about {plan['total_gain']:+.0f} xP over {plan['horizon']} gameweeks, but "
                                "normal transfers get a good part of that. Better before a run of great fixtures or an injury crisis.")
            else:
                wc["level"] = "hold"
                wc["headline"] = "Keep it for now"
                wc["detail"] = (f"Your squad is in good shape: a full rebuild would add only {plan['total_gain']:+.0f} xP over "
                                f"{plan['horizon']} gameweeks, and most of that is reachable with normal transfers.")
            wc["extra"] = {"type": "wc", "plan": plan}
