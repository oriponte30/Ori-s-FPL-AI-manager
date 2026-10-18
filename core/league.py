"""Mini-league spy (framework-free): who your rivals are, what they own, and what that means for your captain."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import api, insights, team

MAX_RIVALS = 15


def my_leagues(entry: dict) -> list:
    """[{'id', 'name'}] for the private classic leagues you are in (the huge public ones like 'Overall' are left out)."""
    classic = ((entry or {}).get("leagues") or {}).get("classic") or []
    return [{"id": int(l["id"]), "name": str(l["name"])} for l in classic if l.get("league_type", "x") == "x"]


def fetch_league(league_id: int, my_entry: int, gw: int, max_rivals: int = MAX_RIVALS) -> dict:
    """Standings (top rows + you) with each manager's squad for gameweek `gw` and their chip history."""
    page = api.fetch_league_standings(league_id) or {}
    rows = ((page.get("standings") or {}).get("results")) or []
    name = (page.get("league") or {}).get("name", f"League {league_id}")
    chosen = rows[:max_rivals]
    if not any(int(r["entry"]) == int(my_entry) for r in chosen):
        mine = next((r for r in rows if int(r["entry"]) == int(my_entry)), None)
        if mine is None and (page.get("standings") or {}).get("has_next"):
            more = (api.fetch_league_standings(league_id, 2) or {}).get("standings", {}).get("results") or []
            mine = next((r for r in more if int(r["entry"]) == int(my_entry)), None)
        if mine is not None:
            chosen = chosen[:max_rivals - 1] + [mine]

    def one(r):
        e = int(r["entry"])
        try:
            picks = api.fetch_entry_picks(e, gw)
        except Exception:                                    # noqa: BLE001 - one private/broken team shouldn't sink the page
            picks = None
        try:
            hist = api.fetch_entry_history(e)
        except Exception:                                    # noqa: BLE001
            hist = None
        return e, picks, hist

    with ThreadPoolExecutor(max_workers=8) as ex:
        got = list(ex.map(one, chosen))
    return {"name": name, "rows": chosen, "picks": {e: p for e, p, _ in got if p},
            "history": {e: h for e, _, h in got if h}, "gw": gw, "truncated": bool((page.get("standings") or {}).get("has_next"))}


def _chips_left(hist: dict | None, next_gw: int) -> list:
    used = [(c["name"], int(c["event"])) for c in (hist or {}).get("chips", [])]
    avail = team.chips_available(used, next_gw)
    return [k for k in ("WC", "FH", "TC", "BB") if avail.get(k)]


def league_report(data: dict, my_entry: int, out, players) -> dict:
    """What the league data means for you."""
    rows, picks, hist = data["rows"], data["picks"], data["history"]
    my_entry = int(my_entry)
    me_row = next((r for r in rows if int(r["entry"]) == my_entry), None)
    rivals = [r for r in rows if int(r["entry"]) != my_entry and int(r["entry"]) in picks]
    mine = picks.get(my_entry)
    my_ids = [int(p["element"]) for p in (mine or {}).get("picks", [])]
    n = len(rivals)
    owners = Counter()
    caps = Counter()
    for r in rivals:
        pk = picks[int(r["entry"])].get("picks", [])
        for p in pk:
            owners[int(p["element"])] += 1
            if p.get("is_captain"):
                caps[int(p["element"])] += 1
    share = {i: c / n for i, c in owners.items()} if n else {}
    nm = lambda i: players.at[i, "web_name"] if i in players.index else f"#{i}"          # noqa: E731
    my_total = int(me_row["total"]) if me_row else None

    table = []
    for r in rows:
        e = int(r["entry"])
        pk = picks.get(e, {}).get("picks", [])
        ids = {int(p["element"]) for p in pk}
        cap = next((int(p["element"]) for p in pk if p.get("is_captain")), None)
        table.append({"entry": e, "manager": r.get("player_name", ""), "team": r.get("entry_name", ""),
                      "rank": int(r["rank"]), "total": int(r["total"]), "last": int(r.get("event_total", 0) or 0),
                      "gap": None if my_total is None else int(r["total"]) - my_total, "me": e == my_entry,
                      "captain": nm(cap) if cap is not None else "—",
                      "overlap": len(ids & set(my_ids)) if my_ids and e != my_entry else None,
                      "chips": _chips_left(hist.get(e), out.next_gw), "active_chip": picks.get(e, {}).get("active_chip")})

    differentials = sorted(({"id": i, "name": nm(i), "share": share.get(i, 0.0),
                             "xp": float(players.at[i, "xp"]) if i in players.index else 0.0} for i in my_ids
                            if share.get(i, 0.0) <= 0.2), key=lambda d: (-d["xp"]))
    missing = sorted(({"id": i, "name": nm(i), "share": s, "xp": float(players.at[i, "xp"]) if i in players.index else 0.0}
                      for i, s in share.items() if s >= 0.5 and i not in my_ids), key=lambda d: -d["share"])
    captains = [{"id": i, "name": nm(i), "share": c / n} for i, c in caps.most_common(5)] if n else []

    leader = min(rows, key=lambda r: int(r["rank"])) if rows else None
    my_rank = int(me_row["rank"]) if me_row else None
    mode = "chasing" if my_rank and my_rank > 1 else "leading"
    gap_to_leader = (int(leader["total"]) - my_total) if leader and my_total is not None and my_rank and my_rank > 1 else 0

    cap_advice = None
    if my_ids and n:
        cp = insights.captain_picks(out, my_ids, n=4)
        opts = []
        for c in cp["picks"]:
            opts.append({**c, "rival_share": share.get(c["id"], 0.0), "rival_captain_share": caps.get(c["id"], 0) / n})
        top = opts[0]
        if mode == "chasing":
            alt = next((o for o in opts[1:] if o["safe"] >= 0.85 * top["safe"] and o["rival_share"] + 0.2 <= top["rival_share"]), None)
            if alt:
                cap_advice = (f"You're {gap_to_leader} points behind, so consider **{alt['name']}**: only "
                              f"{alt['rival_share'] * 100:.0f}% of your rivals own him (vs {top['rival_share'] * 100:.0f}% for "
                              f"{top['name']}) and he's within {top['safe'] - alt['safe']:.1f} xP of the top pick. If he hauls, "
                              "you gain on almost everyone.")
        else:
            safe_alt = next((o for o in opts if o["rival_share"] >= 0.6 and o["safe"] >= 0.9 * top["safe"]), None)
            if safe_alt:
                cap_advice = (f"You're leading, so matching the field is fine: **{safe_alt['name']}** is owned by "
                              f"{safe_alt['rival_share'] * 100:.0f}% of your rivals, so a haul changes little.")
        if cap_advice is None:
            cap_advice = (f"**{top['name']}** is both your best option ({top['safe']:.1f} xP) and a sensible league pick "
                          f"({top['rival_share'] * 100:.0f}% of rivals own him).")
        cap_advice_opts = opts
    else:
        cap_advice_opts = []
    return {"name": data["name"], "table": sorted(table, key=lambda r: r["rank"]), "differentials": differentials,
            "missing": missing, "captains": captains, "mode": mode, "my_rank": my_rank, "gap_to_leader": gap_to_leader,
            "n_rivals": n, "cap_advice": cap_advice, "cap_options": cap_advice_opts, "gw": data["gw"],
            "truncated": data.get("truncated", False), "has_my_picks": bool(my_ids)}
