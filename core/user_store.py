"""Small per-account stores kept next to the accounts: the saved multi-week transfer plan, where alerts are sent,
and a log of which alerts were claimed/sent/failed (Phase 4: claim-before-send dedupe, visible failures)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from . import auth

_ALERT_COLUMNS = {"status": "TEXT", "detail": "TEXT", "attempts": "INTEGER NOT NULL DEFAULT 0",
                  "updated_at": "TEXT"}


def _alert_columns(cur, ph) -> set:
    if ph == "?":
        cur.execute("PRAGMA table_info(alert_log)")
        return {row[1] for row in cur.fetchall()}
    cur.execute("SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'alert_log'")
    return {row[0] for row in cur.fetchall()}


def init_tables() -> None:
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS user_plans (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS alert_log (user_id INTEGER NOT NULL, gw INTEGER NOT NULL, "
                    "kind TEXT NOT NULL, PRIMARY KEY (user_id, gw, kind))")
        existing = _alert_columns(cur, ph)
        for name, decl in _ALERT_COLUMNS.items():
            if name not in existing:
                cur.execute(f"ALTER TABLE alert_log ADD COLUMN {name} {decl}")


# ---- saved transfer plan -------------------------------------------------------------------------
def save_plan(user_id: int, plan: dict, snapshot: dict | None = None) -> None:
    init_tables()
    blob = json.dumps({"plan": {str(g): v for g, v in plan.items()}, "snapshot": snapshot or {}})
    with auth._connect() as (conn, ph):
        conn.cursor().execute(
            f"INSERT INTO user_plans (user_id, data) VALUES ({ph}, {ph}) "
            f"ON CONFLICT (user_id) DO UPDATE SET data = EXCLUDED.data", (int(user_id), blob))


def load_plan(user_id: int) -> tuple[dict, dict]:
    """(plan {gw: {'out','in'}}, snapshot {player id: chance to play when it was saved}); empty if nothing saved."""
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT data FROM user_plans WHERE user_id = {ph}", (int(user_id),))
        row = cur.fetchone()
    if not row:
        return {}, {}
    raw = json.loads(row[0])
    return {int(g): v for g, v in (raw.get("plan") or {}).items()}, raw.get("snapshot") or {}


def clear_plan(user_id: int) -> None:
    init_tables()
    with auth._connect() as (conn, ph):
        conn.cursor().execute(f"DELETE FROM user_plans WHERE user_id = {ph}", (int(user_id),))


# ---- deadline alerts ------------------------------------------------------------------------------
def set_alert_prefs(user_id: int, alert_to: str | None) -> None:
    with auth._connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET alert_to = {ph} WHERE id = {ph}",
                              (alert_to, int(user_id)))


def get_alert_prefs(user_id: int) -> str | None:
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT alert_to FROM users WHERE id = {ph}", (int(user_id),))
        row = cur.fetchone()
    return row[0] if row else None


def alert_users() -> list[dict]:
    """Everyone who opted in to alerts. No linked team required: deadline
    alerts fall back to a generic message and reveal alerts need no team."""
    init_tables()
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("SELECT id, email, phone, team_id, alert_to FROM users "
                    "WHERE alert_to IS NOT NULL")
        rows = cur.fetchall()
    return [{"id": r[0], "email": r[1], "phone": r[2], "team_id": r[3], "alert_to": r[4], "to": r[4]}
            for r in rows]


def _iso(now=None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def alert_sent(user_id: int, gw: int, kind: str) -> bool:
    """True only if actually sent (legacy rows with NULL status were sent)."""
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT status FROM alert_log WHERE user_id = {ph} AND gw = {ph} AND kind = {ph}",
                    (int(user_id), int(gw), kind))
        row = cur.fetchone()
    return bool(row) and row[0] in (None, "sent")


def alert_status(user_id: int, gw: int, kind: str) -> dict | None:
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute("SELECT status, detail, attempts, updated_at FROM alert_log "
                    f"WHERE user_id = {ph} AND gw = {ph} AND kind = {ph}",
                    (int(user_id), int(gw), kind))
        row = cur.fetchone()
    if not row:
        return None
    return {"status": row[0], "detail": row[1], "attempts": row[2], "updated_at": row[3]}


def claim_alert(user_id: int, gw: int, kind: str, now=None, stale_minutes: int = 30) -> bool:
    """Atomically claim an alert before sending; True for exactly one caller.

    Sent/skipped/legacy rows and fresh claims are never reclaimed. Failed
    rows, and claims stale for `stale_minutes` (crashed run), may retry."""
    init_tables()
    ts = now or datetime.now(timezone.utc)
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        verb = "INSERT OR IGNORE" if ph == "?" else "INSERT"
        suffix = "" if ph == "?" else " ON CONFLICT DO NOTHING"
        cur.execute(f"{verb} INTO alert_log (user_id, gw, kind, status, attempts, updated_at) "
                    f"VALUES ({ph}, {ph}, {ph}, 'claimed', 1, {ph}){suffix}",
                    (int(user_id), int(gw), kind, ts.isoformat()))
        if cur.rowcount == 1:
            return True
        cur.execute("SELECT status, updated_at FROM alert_log "
                    f"WHERE user_id = {ph} AND gw = {ph} AND kind = {ph}",
                    (int(user_id), int(gw), kind))
        row = cur.fetchone()
        if not row:
            return False
        status, updated_at = row
        retry = status == "failed"
        if status == "claimed" and updated_at:
            try:
                claimed_at = datetime.fromisoformat(updated_at)
                if claimed_at.tzinfo is None:
                    claimed_at = claimed_at.replace(tzinfo=timezone.utc)
                retry = claimed_at <= ts - timedelta(minutes=stale_minutes)
            except ValueError:
                retry = True
        if not retry:
            return False
        cur.execute("UPDATE alert_log SET status = 'claimed', detail = NULL, "
                    "attempts = attempts + 1, updated_at = " + ph +
                    f" WHERE user_id = {ph} AND gw = {ph} AND kind = {ph} AND status = {ph}",
                    (ts.isoformat(), int(user_id), int(gw), kind, status))
        return cur.rowcount == 1


def finish_alert(user_id: int, gw: int, kind: str, status: str,
                 detail: str | None = None, now=None) -> None:
    """Record the outcome (sent/failed/skipped) so failures are visible."""
    if status not in ("sent", "failed", "skipped"):
        raise ValueError(f"bad alert status: {status!r}")
    init_tables()
    with auth._connect() as (conn, ph):
        conn.cursor().execute(
            f"INSERT INTO alert_log (user_id, gw, kind, status, detail, attempts, updated_at) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, 1, {ph}) "
            "ON CONFLICT (user_id, gw, kind) DO UPDATE SET status = EXCLUDED.status, "
            "detail = EXCLUDED.detail, updated_at = EXCLUDED.updated_at",
            (int(user_id), int(gw), kind, status, (detail or "")[:500] or None, _iso(now)))


def mark_alert(user_id: int, gw: int, kind: str) -> None:
    finish_alert(user_id, gw, kind, "sent")
