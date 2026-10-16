"""Email + password accounts: sign up, log in, and remember each person's FPL team ID so they never type it again.

Framework-free (no Streamlit), backed by a tiny SQL table. Uses SQLite by default — zero setup, one file on disk —
and swaps to Postgres automatically if a DATABASE_URL environment variable is set, which is the only change needed
to go from "running on your laptop" to "a real multi-user website" (SQLite's single file does not survive a
redeploy on most free hosts, and gets slow under concurrent writers; Postgres does both fine).

    export DATABASE_URL=postgresql://user:pass@host/dbname      # production
    # (nothing set) -> uses fpl_auth.db next to this file        # local / development

Passwords are never stored: only a salted PBKDF2-SHA256 hash (120,000 rounds, stdlib `hashlib`, no extra
dependency). Email is the login key, stored lower-cased.
"""
from __future__ import annotations

import binascii
import hashlib
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass

from . import config as C

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
PBKDF2_ROUNDS = 120_000

_lock = threading.Lock()          # SQLite allows one writer at a time; this keeps concurrent signups from racing
_pg_pool = None


class AuthError(ValueError):
    """A problem with the input itself (bad email, weak password, wrong credentials) — safe to show the user."""


@dataclass
class User:
    id: int
    email: str
    team_id: str | None
    created_at: str


# =============================================================================================================
# Storage backend: SQLite (default) or Postgres (DATABASE_URL set). Same SQL works on both (standard syntax,
# "?" placeholders translated to "%s" for Postgres).
# =============================================================================================================
def _db_url() -> str | None:
    return os.environ.get("DATABASE_URL") or None


def _sqlite_path() -> str:
    return os.environ.get("FPL_AUTH_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "fpl_auth.db"))


@contextmanager
def _connect():
    url = _db_url()
    if url:
        global _pg_pool
        import psycopg2
        import psycopg2.pool
        if _pg_pool is None:
            _pg_pool = psycopg2.pool.ThreadedConnectionPool(1, 10, url)
        conn = _pg_pool.getconn()
        try:
            yield conn, "%s"
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            _pg_pool.putconn(conn)
    else:
        with _lock:
            conn = sqlite3.connect(_sqlite_path())
            try:
                yield conn, "?"
                conn.commit()
            finally:
                conn.close()


def init_db() -> None:
    """Create the users table if it doesn't exist yet. Safe to call every app start."""
    is_pg = _db_url() is not None
    pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ts = "TIMESTAMP DEFAULT CURRENT_TIMESTAMP" if is_pg else "TEXT DEFAULT CURRENT_TIMESTAMP"
    with _connect() as (conn, _):
        conn.cursor().execute(f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk}, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL,
                team_id TEXT, created_at {ts}
            )""")


def reset_db_for_tests(path: str) -> None:
    """Point this process at a fresh throwaway SQLite file. Test helper only."""
    os.environ["FPL_AUTH_DB"] = path
    os.environ.pop("DATABASE_URL", None)
    init_db()


# =============================================================================================================
# Passwords
# =============================================================================================================
def _hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return binascii.hexlify(digest).decode(), binascii.hexlify(salt).decode()


def _verify_password(password: str, hash_hex: str, salt_hex: str) -> bool:
    digest, _ = _hash_password(password, binascii.unhexlify(salt_hex))
    return secrets.compare_digest(digest, hash_hex)


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> None:
    if not EMAIL_RE.match(email):
        raise AuthError("That doesn't look like a valid email address.")


def validate_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"Password must be at least {MIN_PASSWORD} characters.")


def validate_team_id(team_id: str | None) -> str | None:
    if team_id is None or str(team_id).strip() == "":
        return None
    t = str(team_id).strip()
    if not t.isdigit():
        raise AuthError("Team ID must be a number (find it in the URL of your FPL 'Points' page).")
    return t


# =============================================================================================================
# Public API
# =============================================================================================================
def _row_to_user(row) -> User:
    return User(id=row[0], email=row[1], team_id=row[2], created_at=str(row[3]))


def get_user_by_email(email: str) -> User | None:
    email = normalize_email(email)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at FROM users WHERE email = {ph}", (email,))
        row = cur.fetchone()
    return _row_to_user(row) if row else None


def get_user_by_id(user_id: int) -> User | None:
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at FROM users WHERE id = {ph}", (user_id,))
        row = cur.fetchone()
    return _row_to_user(row) if row else None


def create_user(email: str, password: str, team_id: str | None = None) -> User:
    """Sign up a new account. Raises AuthError for bad input or an email already in use."""
    email = normalize_email(email)
    validate_email(email)
    validate_password(password)
    team_id = validate_team_id(team_id)
    if get_user_by_email(email) is not None:
        raise AuthError("An account with that email already exists. Try logging in instead.")
    pw_hash, salt = _hash_password(password)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"INSERT INTO users (email, password_hash, salt, team_id) VALUES ({ph}, {ph}, {ph}, {ph})",
                   (email, pw_hash, salt, team_id))
    return get_user_by_email(email)


def authenticate(email: str, password: str) -> User:
    """Log in. Raises AuthError (a single generic message, so a bad guess can't tell email vs password apart)."""
    email = normalize_email(email)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at, password_hash, salt FROM users WHERE email = {ph}",
                   (email,))
        row = cur.fetchone()
    if row is None or not _verify_password(password, row[4], row[5]):
        raise AuthError("Incorrect email or password.")
    return User(id=row[0], email=row[1], team_id=row[2], created_at=str(row[3]))


def set_team_id(user_id: int, team_id: str | None) -> str | None:
    """Remember (or clear) which FPL team this account points to."""
    team_id = validate_team_id(team_id)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET team_id = {ph} WHERE id = {ph}", (team_id, user_id))
    return team_id


def change_password(user_id: int, current_password: str, new_password: str) -> None:
    user = get_user_by_id(user_id)
    if user is None:
        raise AuthError("Account not found.")
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT password_hash, salt FROM users WHERE id = {ph}", (user_id,))
        pw_hash, salt = cur.fetchone()
    if not _verify_password(current_password, pw_hash, salt):
        raise AuthError("Your current password is incorrect.")
    validate_password(new_password)
    new_hash, new_salt = _hash_password(new_password)
    with _connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET password_hash = {ph}, salt = {ph} WHERE id = {ph}",
                              (new_hash, new_salt, user_id))


def delete_account(user_id: int) -> None:
    with _connect() as (conn, ph):
        conn.cursor().execute(f"DELETE FROM users WHERE id = {ph}", (user_id,))
