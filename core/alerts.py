"""Deadline alerts, framework-free so a scheduled job can run them without Streamlit: about a day before and
again a few hours before, each user who opted in gets their captain, the roll/transfer verdict and any
squad warnings by email or WhatsApp. Phase 4 adds a reveal alert after the deadline, wide catch-up windows,
claim-before-send dedupe, a generic fallback when personalization fails, and alert_log outcomes
(sent/failed/skipped) so failures are visible, never silent.

The model build + send lives in scripts/send_alerts.py (run by .github/workflows/alerts.yml). Everything here
is pure or takes injected callables, so tests mock the send and never message a real user.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pandas as pd

from . import config as C
from . import decision, insights, optimizer, team
from .model import plan_scores, safe_xp

KINDS = (("24h", 4.0, 30.0), ("3h", 0.0, 4.0))  # (kind, hours-left lower bound exclusive, upper bound inclusive)
REVEAL_WINDOW_HOURS = 48.0  # reveal alert stays due this long after the deadline (catch-up)


def due_kind(hours_left: float) -> str | None:
    """Which alert, if any, is due now. Run hourly, each kind is sent once per gameweek."""
    for kind, lo, hi in KINDS:
        if lo < hours_left <= hi:
            return kind
    return None


def due_reveal(hours_left: float) -> bool:
    """Reveal alert is due from the deadline for REVEAL_WINDOW_HOURS after it."""
    return -REVEAL_WINDOW_HOURS < hours_left <= 0.0


def due_kinds(hours_left: float) -> list[str]:
    kind = due_kind(hours_left)
    if kind:
        return [kind]
    return ["reveal"] if due_reveal(hours_left) else []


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
                nm = lambda i: players.at[i, "web_name"]  # noqa: E731
                if dec.execute and dec.transfers:
                    moves = [f"{nm(o)} → {nm(i)}" for o, i in dec.transfers]
                    verdict = {"kind": "go", "moves": moves,
                               "text": f"Make {len(moves)} transfer{'s' if len(moves) != 1 else ''}"
                               + (f" (−{dec.hits} pts hit)" if dec.hits else " (no hit)")}
                else:
                    later = [f"{nm(o)} → {nm(i)}" for o, i in (dec.deferred or [])][:3]
                    verdict = {"kind": "roll", "moves": later, "text": f"Roll your free transfer ({dec.ft_next} next week)"}
        except Exception:  # noqa: BLE001 - alerts must still go out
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


def format_generic_message(out, hours: float, url: str = "") -> str:
    """Deadline alert without personalization (no linked team, or analysis failed).

    The alert still lands; personalization is a bonus, not a dependency.
    """
    d = out.deadline
    when = f"{d:%a %d %b, %H:%M} UTC" if d is not None and str(d) != "NaT" else ""
    head = f"⏰ GW{out.next_gw} deadline in {max(1, round(hours))}h" + (f" ({when})" if when else "")
    lines = [head, "",
             "Check your captain, transfers and bench before the deadline.",
             "The AI team is locked before the deadline and revealed after it."]
    if url:
        lines += ["", f"Open the app: {url}", f"{url.rstrip('/')}?proof=1"]
    return "\n".join(lines)


def format_reveal_message(gw: int, url: str = "") -> str:
    lines = [f"🔓 GW{gw} deadline passed — the AI team is revealed", "",
             "Squad, captain and proof chain are now public. "
             "Download the share card from the proof page."]
    if url:
        lines += ["", f"See the reveal: {url.rstrip('/')}?proof=1", url]
    return "\n".join(lines)


WELCOME = ("✅ Deadline alerts are on for Ori's AI FPL manager.\n\n"
           "About 24 hours and again 3 hours before each gameweek deadline you'll get a short message with: whether to make "
           "transfers or roll your free one, who to captain, and any injury news for your squad. "
           "After the deadline you'll also get a reveal message once the AI team is public.\n\n"
           "To stop them, open the app, Account, Deadline alerts, Switch off.")


def _claim(store, user_id, gw, kind, now) -> bool:
    if hasattr(store, "claim_alert"):
        return bool(store.claim_alert(user_id, gw, kind, now=now))
    return not store.alert_sent(user_id, gw, kind)


def _finish(store, user_id, gw, kind, status, detail=None, now=None) -> None:
    if hasattr(store, "finish_alert"):
        store.finish_alert(user_id, gw, kind, status, detail=detail, now=now)
    elif status == "sent":
        store.mark_alert(user_id, gw, kind)


def _error_detail(exc: BaseException) -> str:
    """Real failure reason for alert_log/workflow logs, with addresses masked.

    NotifyError messages are user-safe and generic, so walk __cause__ to the
    provider exception (SMTP auth/refused, Twilio, ...) that actually failed;
    otherwise every failure looks identical and cannot be diagnosed.
    """
    parts, seen, cur = [], set(), exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", str(cur))
        text = re.sub(r"\+?\d[\d -]{7,}\d", "<phone>", text)
        text = " ".join(text.split())[:300]
        code = getattr(cur, "smtp_code", None) or getattr(cur, "code", None)
        label = type(cur).__name__ + (f" {code}" if code else "")
        parts.append(f"{label}: {text}" if text else label)
        cur = cur.__cause__ or cur.__context__
    return " <- ".join(parts)


def _deliver(users, gw, kind, message_for, send, store, now, log) -> None:
    for user in users:
        if not _claim(store, user["id"], gw, kind, now):
            continue  # already claimed/sent: dedupe, alert_log already has the row
        try:
            send(user["to"], message_for(user, log))
        except Exception as exc:  # noqa: BLE001 - recorded in alert_log, retried next run
            _finish(store, user["id"], gw, kind, "failed", detail=_error_detail(exc)[:500], now=now)
            log.append(f"::error::failed {kind} alert for user {user['id']}: {_error_detail(exc)}")
        else:
            _finish(store, user["id"], gw, kind, "sent", now=now)
            log.append(f"sent {kind} alert to user {user['id']}")


def run(out, users: list[dict], send, loader=None, now: datetime | None = None,
        url: str = "", store=None) -> list[str]:
    """Send the due alert to each user who hasn't had it. Returns a log.

    Catch-up: if the 24h run was delayed/missed and only the 3h window is left,
    the 24h alert is recorded as skipped (superseded) in alert_log and the 3h
    alert still goes out with the true time left — one message, not two.
    """
    from . import user_store
    store = store or user_store
    now = now or datetime.now(timezone.utc)
    loader = loader or (lambda tid: team.load_user_team(tid, out.df, out.next_gw))
    hours = hours_left(out, now)
    if hours is None:
        return ["no deadline"]
    kind = due_kind(hours)
    if kind is None:
        return ["no alert due"]
    log: list[str] = []
    if kind == "3h":
        for user in users:
            if _claim(store, user["id"], out.next_gw, "24h", now):
                _finish(store, user["id"], out.next_gw, "24h", "skipped",
                        detail="superseded by 3h alert", now=now)

    def message_for(user, log):
        if not user.get("team_id"):
            return format_generic_message(out, hours, url)
        try:
            return format_message(out, analyze(out, loader(user["team_id"])), hours, url)
        except Exception as exc:  # noqa: BLE001 - generic alert still lands
            log.append(f"warning personalized analysis failed for user {user['id']}: {exc}; sent generic")
            return format_generic_message(out, hours, url)

    _deliver(users, out.next_gw, kind, message_for, send, store, now, log)
    return log


def run_reveal(gw: int, deadline, users: list[dict], send,
               now: datetime | None = None, url: str = "", store=None) -> list[str]:
    """Reveal alert for a just-passed deadline; deduped like the others."""
    from . import user_store
    store = store or user_store
    now = now or datetime.now(timezone.utc)
    if deadline is None or str(deadline) == "NaT":
        return ["no deadline"]
    hours = (deadline - now).total_seconds() / 3600.0
    if not due_reveal(hours):
        return ["no reveal alert due"]
    log: list[str] = []
    _deliver(users, gw, "reveal", lambda user, log: format_reveal_message(gw, url),
             send, store, now, log)
    return log
