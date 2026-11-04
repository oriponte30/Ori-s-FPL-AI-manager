"""Loading a manager's real team: squad, bank, true selling prices, chips and free transfers."""
from __future__ import annotations

from . import api
from . import config as C


def selling_price_tenths(buy: int, now: int) -> int:
    """FPL rule: you keep half of any price rise, rounded down to 0.1m. Falls are passed on in full."""
    return now if now <= buy else buy + (now - buy) // 2


def chips_available(chips_used: list, gw: int) -> dict:
    """chips_used: [(name, event)]. Two sets per season; the second set opens at GW20."""
    lo, hi = (1, C.CHIP_SPLIT_GW) if gw <= C.CHIP_SPLIT_GW else (C.CHIP_SPLIT_GW + 1, 38)
    used = {name for name, ev in chips_used if lo <= ev <= hi}
    played_this_gw = any(ev == gw for _, ev in chips_used)
    fh_ok = ("freehit" not in used and gw != 1
             and not (gw == C.CHIP_SPLIT_GW + 1 and ("freehit", C.CHIP_SPLIT_GW) in chips_used))
    avail = {"WC": "wildcard" not in used, "FH": fh_ok, "TC": "3xc" not in used, "BB": "bboost" not in used}
    if played_this_gw:
        avail = {k: False for k in avail}
    return avail


def estimate_free_transfers(history: dict, next_gw: int) -> int:
    """Replay the season's transfers/chips to estimate the free transfers banked for `next_gw`.

    Rules used: 1 FT is added every gameweek, up to 5 banked; unused FTs roll over; taking more transfers than
    you have costs 4 points each and leaves you with 0 (+1 next week); Wildcard / Free Hit weeks don't use or add FTs.
    This is only an estimate (it's shown in the sidebar and can be overridden).
    """
    cur = {int(r["event"]): r for r in history.get("current", [])}
    chip_events = {int(c["event"]) for c in history.get("chips", []) if c["name"] in ("wildcard", "freehit")}
    ft = 1
    for gw in range(2, next_gw):
        if gw not in cur:                         # didn't play that week: transfers were frozen, 1 FT accrues
            ft = min(C.MAX_FREE_TRANSFERS, ft + 1)
            continue
        if gw in chip_events:
            continue
        made = int(cur[gw].get("event_transfers", 0) or 0)
        ft = min(C.MAX_FREE_TRANSFERS, max(ft - made, 0) + 1)
    return int(ft)


def load_user_team(team_id, players, next_gw: int) -> dict:
    """The squad as it will stand at the next deadline, with bank, selling prices, chips and free transfers.

    players: model frame (needs id, now_cost, cost_change_start). Raises api.ApiError with a readable message.
    """
    team_id = int(str(team_id).strip())
    history = api.fetch_entry_history(team_id)
    chips_used = [(c["name"], int(c["event"])) for c in history.get("chips", [])]
    fh_events = {ev for name, ev in chips_used if name == "freehit"}

    # Base = the last gameweek whose deadline has passed (its squad is certain). Everything done since then is read from the
    # transfers list, because the picks FPL returns for the *upcoming* gameweek can be a stale copy of the previous team.
    picks, picks_gw = None, None
    for gw in [g for g in (next_gw - 1, next_gw - 2, next_gw - 3) if 1 <= g <= 38]:
        data = api.fetch_entry_picks(team_id, gw)
        if not data:
            continue
        if data.get("active_chip") == "freehit":          # that squad reverted after the week
            continue
        picks, picks_gw = data, gw
        break
    upcoming = api.fetch_entry_picks(team_id, next_gw) if 1 <= next_gw <= 38 else None
    if picks is None:
        picks, picks_gw = upcoming, next_gw                 # first gameweek of the season: nothing earlier exists
        upcoming = None
    if picks is None:
        raise api.ApiError("No picks found for this team ID (is the ID correct and the team public?).")

    info = {p["element"]: {"order": p["position"], "is_cap": p["is_captain"], "is_vice": p["is_vice_captain"]}
            for p in picks["picks"]}
    base_set = set(info)
    bank10 = int(picks.get("entry_history", {}).get("bank", 0) or 0)

    transfers = sorted(api.fetch_entry_transfers(team_id), key=lambda t: t.get("time", ""))

    # Transfers made after the picks we loaded (Free Hit moves revert, so skip them).
    for t in [t for t in transfers if t["event"] > picks_gw and t["event"] not in fh_events]:
        out_id, in_id = t["element_out"], t["element_in"]
        if out_id in info:
            slot = info.pop(out_id)
            info[in_id] = {"order": slot["order"], "is_cap": False, "is_vice": False}
            bank10 += t["element_out_cost"] - t["element_in_cost"]
    up_status = "no picks published yet"
    if upcoming and upcoming.get("picks"):
        U = {p["element"] for p in upcoming["picks"]}
        take = False
        if U == set(info):
            up_status = "same 15 players as base+transfers"
            take = True                                     # keep lineup, captain and bench order set on the site
        elif U == base_set:
            up_status = "stale copy of last week's team (ignored)"
        elif len(U) == 15:
            up_status = "different from the transfer list: used (FPL's transfer list is behind)"
            take = True
            eh = upcoming.get("entry_history") or {}
            if eh.get("bank") is not None:
                bank10 = int(eh["bank"])
        if take:
            info = {p["element"]: {"order": p["position"], "is_cap": p["is_captain"], "is_vice": p["is_vice_captain"]}
                    for p in upcoming["picks"]}
    already_made = sum(1 for t in transfers if t["event"] == next_gw and next_gw not in fh_events)

    # Purchase price: latest transfer-in (not Free Hit); otherwise the start-of-season price.
    buy10 = {}
    for t in transfers:
        if t["event"] not in fh_events:
            buy10[t["element_in"]] = t["element_in_cost"]
    now10 = {int(i): int(round(c * 10)) for i, c in zip(players["id"], players["now_cost"])}
    start10 = {int(i): now10[int(i)] - int(c) for i, c in zip(players["id"], players["cost_change_start"])}
    selling = {i: selling_price_tenths(buy10.get(i, start10[i]), now10[i]) / 10.0 for i in info if i in now10}

    ids = [i for i in info if i in now10]
    if len(ids) < 15:
        raise api.ApiError("Some players in this squad aren't in the current player list.")
    ft = estimate_free_transfers(history, next_gw)
    return {"ids": ids, "info": {i: info[i] for i in ids}, "selling": selling, "bank": round(bank10 / 10.0, 1),
            "chips_used": chips_used, "picks_gw": picks_gw, "n_transfers": len(transfers), "upcoming": up_status,
            "recent": [(int(t["event"]), t.get("time", "")[:16], t["element_out"], t["element_in"]) for t in transfers[-3:]],
            "last_transfer_event": max((int(t["event"]) for t in transfers), default=None),
            "applied": [(t["element_out"], t["element_in"]) for t in transfers if t["event"] > picks_gw and t["event"] not in fh_events], "ft_estimate": ft, "already_made": already_made}
