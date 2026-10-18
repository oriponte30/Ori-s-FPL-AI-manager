"""Small per-account stores kept next to the accounts: the saved multi-week transfer plan, the linked Telegram chat,
and a log of which alerts were already sent."""
from __future__ import annotations

import json

from . import auth


def init_tables() -> None:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS user_plans (user_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS alert_log (user_id INTEGER NOT NULL, gw INTEGER NOT NULL, "
                    "kind TEXT NOT NULL, PRIMARY KEY (user_id, gw, kind))")


# ---- saved transfer plan -----------------------------------------------------------------------------------------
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
    d = json.loads(row[0])
    return {int(g): v for g, v in d.get("plan", {}).items()}, d.get("snapshot", {})


def clear_plan(user_id: int) -> None:
    init_tables()
    with auth._connect() as (conn, ph):
        conn.cursor().execute(f"DELETE FROM user_plans WHERE user_id = {ph}", (int(user_id),))


# ---- Telegram link -----------------------------------------------------------------------------------------------
def set_telegram(user_id: int, chat_id: str | None) -> None:
    with auth._connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET telegram_chat = {ph} WHERE id = {ph}",
                              (str(chat_id) if chat_id else None, int(user_id)))


def get_telegram(user_id: int) -> str | None:
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT telegram_chat FROM users WHERE id = {ph}", (int(user_id),))
        row = cur.fetchone()
    return row[0] if row and row[0] else None


def telegram_users() -> list:
    """[{'id', 'email', 'team_id', 'chat'}] for every account that linked Telegram and has a team."""
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("SELECT id, email, team_id, telegram_chat FROM users "
                    "WHERE telegram_chat IS NOT NULL AND team_id IS NOT NULL")
        return [{"id": r[0], "email": r[1], "team_id": r[2], "chat": r[3]} for r in cur.fetchall()]


# ---- alert log ---------------------------------------------------------------------------------------------------
def alert_sent(user_id: int, gw: int, kind: str) -> bool:
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT 1 FROM alert_log WHERE user_id = {ph} AND gw = {ph} AND kind = {ph}",
                    (int(user_id), int(gw), kind))
        return cur.fetchone() is not None


def mark_alert(user_id: int, gw: int, kind: str) -> None:
    init_tables()
    with auth._connect() as (conn, ph):
        conn.cursor().execute(f"INSERT INTO alert_log (user_id, gw, kind) VALUES ({ph}, {ph}, {ph}) "
                              f"ON CONFLICT (user_id, gw, kind) DO NOTHING", (int(user_id), int(gw), kind))
