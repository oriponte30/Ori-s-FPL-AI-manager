"""Storage for the 'Beat the AI' virtual manager: one JSON record per gameweek plus one scored result per gameweek.

Uses the same database as the accounts (SQLite locally, Postgres when DATABASE_URL is set) via core.auth._connect.
"""
from __future__ import annotations

import json

from . import auth, proof


def init_tables() -> None:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS ai_weeks (gw INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS ai_results (gw INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        # Additive and idempotent: safe on the production database, and
        # created here (not by a destructive migration) like the tables above.
        cur.execute("CREATE TABLE IF NOT EXISTS proof_locks (gw INTEGER NOT NULL, version INTEGER NOT NULL, schema_version INTEGER NOT NULL, commitment TEXT NOT NULL UNIQUE, prev_hash TEXT NOT NULL, locked_at TEXT NOT NULL, deadline TEXT NOT NULL, revealed_at TEXT, salt TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY (gw, version))")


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
        # Deliberately never touches proof_locks: commitments are insert-only
        # history and must survive any reset of weeks/results.
        cur.execute("DELETE FROM ai_weeks")
        cur.execute("DELETE FROM ai_results")


# --- Proof locks (core.proof) -------------------------------------------------
# Insert-only: a lock's content is never updated or deleted. If the decision
# changes before the deadline a new version row is added and every version
# stays visible; the latest pre-deadline version is the binding one. The one
# permitted update is revealed_at NULL -> timestamp, exactly once, at reveal.
_PROOF_COLS = ("gw, version, schema_version, commitment, prev_hash, locked_at, "
               "deadline, revealed_at, salt, record")


def _lock_from_row(row) -> dict:
    gw, version, schema, commitment, prev_hash, locked_at, deadline, revealed_at, salt, record = row
    return {"gw": int(gw), "version": int(version), "schema_version": int(schema),
            "commitment": commitment, "prev_hash": prev_hash,
            "locked_at": locked_at, "deadline": deadline,
            "revealed_at": revealed_at, "salt": salt,
            "record": json.loads(record)}


def _proof_locks(cur, ph: str, gw: int | None = None) -> list[dict]:
    if gw is None:
        cur.execute(f"SELECT {_PROOF_COLS} FROM proof_locks ORDER BY gw, version")
    else:
        cur.execute(f"SELECT {_PROOF_COLS} FROM proof_locks WHERE gw = {ph} "
                    "ORDER BY gw, version", (int(gw),))
    return [_lock_from_row(row) for row in cur.fetchall()]


def load_proof_locks(gw: int | None = None) -> list[dict]:
    init_tables()
    with auth._connect() as (conn, ph):
        return _proof_locks(conn.cursor(), ph, gw)


def binding_proof_lock(gw: int) -> dict | None:
    return proof.binding_lock(load_proof_locks(gw), gw)


def _prev_commitment(locks: list[dict], gw: int) -> str:
    earlier = [lock for lock in locks if lock["gw"] < gw]
    binding = proof.binding_locks(earlier)
    if not binding:
        return proof.GENESIS_HASH
    return binding[max(binding)]["commitment"]


def lock_proof(record: dict, deadline, now=None) -> tuple[dict, bool]:
    """Seal a decision, or return the existing lock if it is unchanged.

    Returns (lock, created). Re-deciding the same picks (the hourly job
    does this) creates no new version; a changed decision before the
    deadline becomes the next version. Raises if called at/after the
    deadline — a late commitment must never be fabricated."""
    init_tables()
    canonical = proof.canonical_record(record)
    gw = canonical["gw"]
    for _attempt in range(3):
        try:
            with auth._connect() as (conn, ph):
                cur = conn.cursor()
                locks = _proof_locks(cur, ph)
                existing = proof.binding_lock(locks, gw)
                if existing is not None and existing["record"] == canonical:
                    return existing, False
                version = max((lock["version"] for lock in locks
                               if lock["gw"] == gw), default=0) + 1
                lock = proof.create_lock(record, deadline,
                                         _prev_commitment(locks, gw),
                                         now=now, version=version)
                cur.execute(
                    f"INSERT INTO proof_locks ({_PROOF_COLS}) VALUES "
                    f"({', '.join([ph] * 10)})",
                    (lock["gw"], lock["version"], lock["schema_version"],
                     lock["commitment"], lock["prev_hash"], lock["locked_at"],
                     lock["deadline"], lock["revealed_at"], lock["salt"],
                     json.dumps(lock["record"], sort_keys=True)))
            return lock, True
        except Exception as exc:  # a concurrent cycle won the version race
            if type(exc).__name__ != "IntegrityError":
                raise
    raise RuntimeError(f"could not insert a proof lock for GW{gw} (version race)")


def reveal_due_proof_locks(now=None) -> list[dict]:
    """Reveal every lock whose deadline has passed. Idempotent: a lock is
    revealed at most once, and never before its deadline."""
    from datetime import datetime, timezone
    now = proof.parse_time(now or datetime.now(timezone.utc))
    init_tables()
    revealed = []
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        for lock in _proof_locks(cur, ph):
            if lock["revealed_at"] or not proof.is_reveal_due(lock, now):
                continue
            cur.execute(f"UPDATE proof_locks SET revealed_at = {ph} "
                        f"WHERE gw = {ph} AND version = {ph} AND revealed_at IS NULL",
                        (now.isoformat(), lock["gw"], lock["version"]))
            if cur.rowcount == 1:
                revealed.append({**lock, "revealed_at": now.isoformat()})
    return revealed
