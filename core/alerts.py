"""The deadline alert: what to do this week, in a few lines (framework-free). `send(destination, text)` delivers to an email address or a phone number (WhatsApp).."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from . import config as C
from . import decision, insights, optimizer, team
from .model import plan_scores, safe_xp

KINDS = (("24h", 4.0, 30.0), ("3h", 0.0, 4.0))          # (kind, hours-left lower bound exclusive, upper bound inclusive)


def due_kind(hours_left: float) -> str | None:
    """Which alert, if any, is due now. Run hourly, each kind is sent once per gameweek."""
    for kind, lo, hi in KINDS:
        if lo < hours_left <= hi:
            return kind
    return None


def hours_left(out, now: datetime | None = None) -> float | None:
    d = out.deadline
    if d is None or str(d) == "NaT":
        return None
    now = now or datetime.now(timezone.utc)
    return (d - now).total_seconds() / 3600.0


def analyze(out, data: dict) -> dict:
    """data: the dict core.team.load_user_team returns. Returns captain, health and the roll/transfer verdict."""
    players = out.df
    ids = [int(i) for i in data["ids"]]
    info = {int(k): v for k, v in data["info"].items()}
    bank, selling = float(data["bank"]), {int(k): float(v) for k, v in data["selling"].items()}
    free_left = max(0, int(data.get("ft_estimate", 1)) - int(data.get("already_made", 0)))
    xs = safe_xp(players, 0)
    xd = dict(zip(players.index, xs))
    starters = [i for i in ids if info.get(i, {}).get("order", 99) <= 11] or ids
    cur_cap = next((i for i, v in info.items() if v.get("is_cap")), None)
    caps = insights.captain_picks(out, starters, current_captain=cur_cap, n=3)
    health = insights.squad_health(out, ids, info, bank, selling)
    verdict = {"kind": "unknown", "text": "", "moves": []}
    if len(ids) == C.SQUAD_SIZE:
        try:
            plan = optimizer.optimize(players, plan_scores(players, C.DEFAULT_HORIZON), pd.Series(xs, index=players.index),
                                      bank=bank, current_ids=ids, selling=selling, free_transfers=free_left,
                                      chip=None, strategy="Hybrid", min_value=0.0)
            if plan is not None:
                dec = decision.evaluate_transfer_decision(ids, plan.ids, free_left, players=players, bank=bank,
                                                          selling=selling, next_gw=out.next_gw)
                nm = lambda i: players.at[i, "web_name"]                                  # noqa: E731
                if dec.execute and dec.transfers:
                    moves = [f"{nm(o)} → {nm(i)}" for o, i in dec.transfers]
                    verdict = {"kind": "go", "moves": moves,
                               "text": f"Make {len(moves)} transfer{'s' if len(moves) != 1 else ''}"
                                       + (f" (−{dec.hits} pts hit)" if dec.hits else " (no hit)")}
                else:
                    later = [f"{nm(o)} → {nm(i)}" for o, i in (dec.deferred or [])][:3]
                    verdict = {"kind": "roll", "moves": later, "text": f"Roll your free transfer ({dec.ft_next} next week)"}
        except Exception:                                                                 # noqa: BLE001 - alerts must still go out
            pass
    return {"captain": caps, "health": [h for h in health if h["starter"] or h["severity"] != "minor"][:4],
            "verdict": verdict, "free_left": free_left}


def format_message(out, an: dict, hours: float, url: str = "") -> str:
    gw = out.next_gw
    d = out.deadline
    when = f"{d:%a %d %b, %H:%M} UTC" if d is not None and str(d) != "NaT" else ""
    head = f"⏰ GW{gw} deadline in {max(1, round(hours))}h" + (f" ({when})" if when else "")
    lines = [head, ""]
    v = an["verdict"]
    if v["kind"] == "go":
        lines.append(f"🔁 {v['text']}:")
        lines += [f"   • {m}" for m in v["moves"]]
    elif v["kind"] == "roll":
        lines.append(f"⏸️ {v['text']}.")
        if v["moves"]:
            lines.append("   Plans for later: " + "; ".join(v["moves"]))
    c = an["captain"]
    if c["best"]:
        b = c["best"]
        line = f"👑 Captain: {b['name']} ({b['xp']:.1f} xP{', ' + b['opponent'] if b['opponent'] else ''})"
        cur = c.get("current")
        if cur and cur.get("id") != b["id"] and c["gain"] >= 0.5:
            line += f" — you have {cur['name']} now, worth switching (+{c['gain']:.1f})"
        elif cur and cur.get("id") == b["id"]:
            line += " — already your captain ✅"
        lines.append(line)
    if an["health"]:
        lines.append("")
        lines.append("🚑 Injury news:")
        for h in an["health"]:
            rep = f" → try {h['replacement']['name']}" if h["replacement"] else ""
            lines.append(f"   • {h['name']} ({h['status']}, {h['chance']:.0f}%){rep}")
    if url:
        lines += ["", f"Open the app: {url}"]
    return "\n".join(lines)


WELCOME = ("✅ Deadline alerts are on for Ori's AI FPL manager.\n\n"
           "About 24 hours and again 3 hours before each gameweek deadline you'll get a short message with: whether to make "
           "transfers or roll your free one, who to captain, and any injury news for your squad.\n\n"
           "To stop them, open the app, Account, Deadline alerts, Switch off.")


def run(out, users: list, send, loader=None, now: datetime | None = None, url: str = "", store=None) -> list:
    """Send each linked user the alert that is due (once per gameweek and kind). Returns log lines."""
    from . import user_store
    store = store or user_store
    log = []
    h = hours_left(out, now)
    kind = due_kind(h) if h is not None else None
    if kind is None:
        return ["no alert due"]
    loader = loader or (lambda tid: team.load_user_team(tid, out.df, out.next_gw))
    for u in users:
        if store.alert_sent(u["id"], out.next_gw, kind):
            continue
        try:
            data = loader(u["team_id"])
            msg = format_message(out, analyze(out, data), h, url)
            send(u["to"], msg)
            store.mark_alert(u["id"], out.next_gw, kind)
            log.append(f"sent {kind} alert to user {u['id']}")
        except Exception as e:                                                            # noqa: BLE001
            log.append(f"failed for user {u['id']}: {type(e).__name__}: {e}")
    return log
