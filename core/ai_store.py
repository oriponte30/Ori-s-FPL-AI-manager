"""Storage for the 'Beat the AI' virtual manager: one JSON record per gameweek plus one scored result per gameweek.

Uses the same database as the accounts (SQLite locally, Postgres when DATABASE_URL is set) via core.auth._connect.
"""
from __future__ import annotations

import json

from . import auth


def init_tables() -> None:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS ai_weeks (gw INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS ai_results (gw INTEGER PRIMARY KEY, data TEXT NOT NULL)")


def _put(table: str, gw: int, obj: dict) -> None:
    with auth._connect() as (conn, ph):
        conn.cursor().execute(
            f"INSERT INTO {table} (gw, data) VALUES ({ph}, {ph}) "
            f"ON CONFLICT (gw) DO UPDATE SET data = EXCLUDED.data", (int(gw), json.dumps(obj)))


def _all(table: str) -> dict:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute(f"SELECT gw, data FROM {table} ORDER BY gw")
        return {int(g): json.loads(d) for g, d in cur.fetchall()}


def save_week(gw: int, rec: dict) -> None:
    _put("ai_weeks", gw, rec)


def save_result(gw: int, res: dict) -> None:
    _put("ai_results", gw, res)


def all_weeks() -> dict:
    return _all("ai_weeks")


def all_results() -> dict:
    return _all("ai_results")


def clear_all() -> None:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("DELETE FROM ai_weeks")
        cur.execute("DELETE FROM ai_results")
