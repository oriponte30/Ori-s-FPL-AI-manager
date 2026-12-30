"""Bot League storage: ai_store patterns, isolated per bot.

Each persona has its own squad/bank/transfers/chips state in its
weekly record, its own results and its own proof hash chain.
Flagship tables (ai_weeks/ai_results/proof_locks) are never touched.
Proof locks are insert-only, exactly like core.ai_store.
"""
from __future__ import annotations

import json

from core import auth, proof
from core.bot_league import PERSONA_BY_ID

_COLS = ("bot_id, gw, version, schema_version, commitment, "
         "prev_hash, locked_at, deadline, revealed_at, salt, record")


def _check(bot_id):
    if bot_id not in PERSONA_BY_ID:
        raise ValueError(f"unknown bot: {bot_id}")


def init_tables() -> None:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS bot_league_weeks "
                    "(bot_id TEXT, gw INTEGER, data TEXT, "
                    "PRIMARY KEY (bot_id, gw))")
        cur.execute("CREATE TABLE IF NOT EXISTS bot_league_results "
                    "(bot_id TEXT, gw INTEGER, data TEXT, "
                    "PRIMARY KEY (bot_id, gw))")
        cur.execute("CREATE TABLE IF NOT EXISTS "
                    "bot_league_proof_locks (bot_id TEXT, gw INTEGER, "
                    "version INTEGER, schema_version INTEGER, "
                    "commitment TEXT UNIQUE, prev_hash TEXT, "
                    "locked_at TEXT, deadline TEXT, revealed_at TEXT, "
                    "salt TEXT, record TEXT, "
                    "PRIMARY KEY (bot_id, gw, version))")


def _put(table, bot_id, gw, obj):
    _check(bot_id)
    init_tables()
    with auth._connect() as (conn, ph):
        conn.cursor().execute(
            f"INSERT INTO {table} (bot_id, gw, data) "
            f"VALUES ({ph}, {ph}, {ph}) "
            "ON CONFLICT(bot_id, gw) DO UPDATE SET data=excluded.data",
            (bot_id, int(gw), json.dumps(obj)))


def save_week(bot_id, record):
    _put("bot_league_weeks", bot_id, record["gw"], record)


def save_result(bot_id, gw, result):
    _put("bot_league_results", bot_id, gw, result)


def _all(table, bot_id=None):
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        if bot_id is None:
            cur.execute(f"SELECT bot_id, gw, data FROM {table} "
                        "ORDER BY bot_id, gw")
        else:
            _check(bot_id)
            cur.execute(f"SELECT bot_id, gw, data FROM {table} "
                        f"WHERE bot_id={ph} ORDER BY gw", (bot_id,))
        rows = cur.fetchall()
    out = {}
    for bid, gw, data in rows:
        out.setdefault(bid, {})[int(gw)] = json.loads(data)
    return out


def weeks_by_bot():
    return _all("bot_league_weeks")


def results_by_bot():
    return _all("bot_league_results")


def all_weeks(bot_id):
    return _all("bot_league_weeks", bot_id).get(bot_id, {})


def all_results(bot_id):
    return _all("bot_league_results", bot_id).get(bot_id, {})


def _locks(bot_id, conn, ph):
    cur = conn.cursor()
    cur.execute(f"SELECT {_COLS} FROM bot_league_proof_locks "
                f"WHERE bot_id={ph} ORDER BY gw, version", (bot_id,))
    locks = []
    for row in cur.fetchall():
        d = dict(zip(_COLS.replace(" ", "").split(","), row))
        d.pop("bot_id")
        d["gw"] = int(d["gw"])
        d["version"] = int(d["version"])
        d["schema_version"] = int(d["schema_version"])
        d["record"] = json.loads(d["record"])
        locks.append(d)
    return locks


def load_proof_locks(bot_id):
    _check(bot_id)
    init_tables()
    with auth._connect() as (conn, ph):
        return _locks(bot_id, conn, ph)


def binding_proof_lock(bot_id, gw):
    return proof.binding_lock(load_proof_locks(bot_id), gw)


def _prev_commitment(locks, gw):
    earlier = [x for x in locks if x["gw"] < gw]
    binding = proof.binding_locks(earlier)
    if not binding:
        return proof.GENESIS_HASH
    return binding[max(binding)]["commitment"]


def lock_proof(bot_id, record, deadline, now=None):
    """Seal one bot decision; (lock, created). Same rules as
    flagship: insert-only, pre-deadline re-lock is a new version
    chained to the previous commitment, never after deadline."""
    _check(bot_id)
    init_tables()
    gw = int(record["gw"])
    with auth._connect() as (conn, ph):
        locks = _locks(bot_id, conn, ph)
        bound = proof.binding_lock(locks, gw)
        if bound is not None and bound["record"] == proof.canonical_record(record):
            return bound, False
        version = bound["version"] + 1 if bound else 1
        prev = (bound["commitment"] if bound
                else _prev_commitment(locks, gw))
        lock = proof.create_lock(record, deadline, prev, version=version, now=now)
        marks = ", ".join([ph] * 11)
        conn.cursor().execute(
            f"INSERT INTO bot_league_proof_locks ({_COLS}) VALUES ({marks})",
            (bot_id, lock["gw"], lock["version"], lock["schema_version"],
             lock["commitment"], lock["prev_hash"], lock["locked_at"],
             lock["deadline"], lock["revealed_at"], lock["salt"],
             json.dumps(lock["record"])))
        return lock, True


def reveal_due_proof_locks(now, bot_id=None):
    """Stamp revealed_at on due locks. Returns {(bot, gw): stamp}."""
    init_tables()
    bots = [bot_id] if bot_id else list(PERSONA_BY_ID)
    out = {}
    for bid in bots:
        _check(bid)
        with auth._connect() as (conn, ph):
            locks = _locks(bid, conn, ph)
            cur = conn.cursor()
            for lock in locks:
                if lock["revealed_at"]:
                    continue
                if proof.is_reveal_due(lock, now):
                    stamp = proof.parse_time(now).isoformat()
                    cur.execute(
                        f"UPDATE bot_league_proof_locks SET revealed_at={ph} "
                        f"WHERE bot_id={ph} AND gw={ph} AND version={ph}",
                        (stamp, bid, lock["gw"], lock["version"]))
                    out[(bid, lock["gw"])] = stamp
    return out


def clear_all():
    """Weeks/results only; proof locks are never deleted."""
    init_tables()
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("DELETE FROM bot_league_weeks")
        cur.execute("DELETE FROM bot_league_results")
