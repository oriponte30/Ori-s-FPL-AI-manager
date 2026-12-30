"""Deadline alerts, framework-free so a scheduled job can run them without Streamlit: about a day before the deadline and
again a few hours before, each user who opted in gets their captain, the roll/transfer verdict and any squad warnings, by
email or WhatsApp. Phase 4 adds a reveal alert after the deadline, wide catch-up windows, claim-before-send dedupe, a
generic fallback when personalization fails, and alert_log outcomes (sent/failed/skipped) so failures are visible."""
from __future__ import annotations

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
    """data: the dict core.team.load_user_team returns. Captain, the roll/transfer verdict, and any squad warnings."""
    df = out.df
    squad = team.squad_of(df, data["ids"], data["info"], out.next_gw)
    mine = squad.xp.copy()
    mine["xp"] = safe_xp(mine, "xp", 1)
    xi, bench = optimizer.pick_xi(mine, locked_out={i for i in data["ids"]
                                                    if data["info"][i].get("multiplier", 1) == 0})
    xd = df[df["id"].isin(data["ids"])]
    cap = insights.captain_pick(xi, xd, data["info"], out.flags, out.next_gw)
    ctx = decision.Context(gw=out.next_gw, bank=float(data["bank"]), free_transfers=int(data["free_transfers"]),
                           chips={k: int(v) for k, v in (data.get("chips") or {}).items()},
                           flags=dict(out.flags), built_at=out.built_at, horizon=out.horizon)
    plan = optimizer.optimize(df, data["ids"], data["info"], ctx.free_transfers, ctx.bank, out.next_gw, out.horizon,
                              flags=out.flags)
    keep_held = pd.DataFrame([(i, 0) for i in data["ids"] if data["info"][i].get("multiplier", 1) == 0],
                             columns=["id", "multiplier"])
    verdict = decision.decide(ctx, plan, {int(s) for s in (plan.get("sell_ids") or [])}, df, data["ids"], data["info"])
    health = insights.squad_health(df, data["ids"], data["info"], out.flags, out.next_gw)
    return {"captain": cap, "verdict": verdict,
            "health": [h for h in health if h["starter"] or h["severity"] != "minor"][:5]}


def format_message(out, an: dict, hours: float, url: str) -> str:
    v = an["verdict"]
    lines = [f"⚽ GW{out.next_gw} deadline in {hours:.0f}h — {out.deadline:%a %d %b, %H:%M} UTC", ""]
    if v["kind"] == "go":
        lines.append("🔁 " + v["headline"])
        lines.append("Make " + ", ".join(f"{o} → {i}" for o, i in v["moves"]) + f" ({v['sub']}).")
    elif v["kind"] == "roll":
        lines.append("✋ Roll your free transfer — " + v["sub"] + ".")
    else:
        lines.append("✋ " + v["headline"] + " — " + v["sub"] + ".")
    cap = an["captain"]
    own = f" (yours: {cap['own']})" if cap.get("own") and cap["own"] != cap["best"] else ""
    lines.append(f"👑 Captain: {cap['best']} ({cap['xp']:.1f} xP){own}")
    lines += [f"{h['icon']} {h['text']}" for h in an["health"]]
    if url:
        lines += ["", url]
    return "\n".join(lines)


def format_generic_message(out, hours: float, url: str) -> str:
    """Deadline alert without personalization (no linked team, or analysis failed).
    The alert still lands; personalization is a bonus, not a dependency."""
    lines = [f"⚽ GW{out.next_gw} deadline in {hours:.0f}h — {out.deadline:%a %d %b, %H:%M} UTC", "",
             "Check your captain, transfers and bench before the deadline.",
             "The AI team is locked before the deadline and revealed after it."]
    if url:
        lines += ["", url, f"{url.rstrip('/')}?proof=1"]
    return "\n".join(lines)


def format_reveal_message(gw: int, url: str) -> str:
    lines = [f"🔓 GW{gw} deadline passed — the AI team is revealed", "",
             "Squad, captain and proof chain are now public. "
             "Download the share card from the proof page."]
    if url:
        lines += ["", f"See the reveal: {url.rstrip('/')}?proof=1", url]
    return "\n".join(lines)


WELCOME = ("✅ Deadline alerts are on. You'll get a message about a day before each deadline, "
           "again a few hours before it, and a reveal message once the AI team is public, "
           "with your captain, the transfer verdict and any squad warnings. "
           "Turn them off any time in the app.")


def _claim(store, user_id, gw, kind, now) -> bool:
    if hasattr(store, "claim_alert"):
        return bool(store.claim_alert(user_id, gw, kind, now=now))
    return not store.alert_sent(user_id, gw, kind)


def _finish(store, user_id, gw, kind, status, detail=None, now=None) -> None:
    if hasattr(store, "finish_alert"):
        store.finish_alert(user_id, gw, kind, status, detail=detail, now=now)
    elif status == "sent":
        store.mark_alert(user_id, gw, kind)


def _deliver(users, gw, kind, message_for, send, store, now, log) -> None:
    for user in users:
        if not _claim(store, user["id"], gw, kind, now):
            continue  # already claimed/sent: dedupe, alert_log already has the row
        try:
            send(user["to"], message_for(user, log))
        except Exception as exc:
            _finish(store, user["id"], gw, kind, "failed", detail=str(exc), now=now)
            log.append(f"failed {kind} alert for user {user['id']}: {exc}")
        else:
            _finish(store, user["id"], gw, kind, "sent", now=now)
            log.append(f"sent {kind} alert to user {user['id']}")


def run(out, users: list[dict], send, loader=None, now: datetime | None = None,
        url: str = "", store=None) -> list[str]:
    """Send the due alert to each user who hasn't had it. Returns a log.

    Catch-up: if the 24h run was delayed/missed and only the 3h window is left,
    the 24h alert is recorded as skipped (superseded) and the 3h alert still
    goes out with the true time left — one message, not two, and not zero."""
    from . import user_store
    store = store or user_store
    now = now or datetime.now(timezone.utc)
    loader = loader or (lambda tid: team.load_user_team(tid, out.df, out.next_gw))
    hours = hours_left(out, now)
    if hours is None:
        return ["no deadline"]
    kind = due_kind(hours)
    if kind is None:
        return [f"no alert due ({hours:.1f}h left)"]
    log: list[str] = []
    if kind == "3h":
        for user in users:
            if _claim(store, user["id"], out.next_gw, "24h", now):
                _finish(store, user["id"], out.next_gw, "24h", "skipped",
                        detail="superseded by 3h alert", now=now)
                log.append(f"skipped 24h alert for user {user['id']} (superseded by 3h)")

    def message_for(user, log):
        if not user.get("team_id"):
            return format_generic_message(out, hours, url)
        try:
            return format_message(out, analyze(out, loader(user["team_id"])), hours, url)
        except Exception as exc:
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
        return [f"no reveal alert due ({hours:.1f}h left)"]
    log: list[str] = []
    _deliver(users, gw, "reveal", lambda user, log: format_reveal_message(gw, url),
             send, store, now, log)
    return log
