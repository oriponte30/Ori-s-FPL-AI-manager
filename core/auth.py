"""Email (or phone) + password accounts, plus one-time codes sent by email / text: sign up, log in, and remember each person's FPL team ID so they never type it again.

Framework-free (no Streamlit), backed by a tiny SQL table. Uses SQLite by default — zero setup, one file on disk —
and swaps to Postgres automatically if a DATABASE_URL environment variable is set, which is the only change needed
to go from "running on your laptop" to "a real multi-user website" (SQLite's single file does not survive a
redeploy on most free hosts, and gets slow under concurrent writers; Postgres does both fine).

    export DATABASE_URL=postgresql://user:pass@host/dbname      # production
    # (nothing set) -> uses fpl_auth.db next to this file        # local / development

Passwords are never stored: only a salted PBKDF2-SHA256 hash (120,000 rounds, stdlib `hashlib`, no extra
dependency). Email is the login key, stored lower-cased. Forgotten passwords are reset with a one-time recovery code
(see "Password recovery" below).
"""
from __future__ import annotations

import binascii
import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

from . import config as C
from . import notify

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
CODE_MINUTES = 10                 # a one-time login code stays valid this long
DEFAULT_COUNTRY_CODE = os.environ.get("FPL_DEFAULT_COUNTRY_CODE", "+972")   # used for numbers typed like 054-123-4567
PBKDF2_ROUNDS = 120_000

_lock = threading.Lock()          # SQLite allows one writer at a time; this keeps concurrent signups from racing
_pg_pool = None
_pg_pool_lock = threading.Lock()


class AuthError(ValueError):
    """A problem with the input itself (bad email, weak password, wrong credentials) — safe to show the user."""


@dataclass
class User:
    id: int
    email: str
    team_id: str | None
    created_at: str
    phone: str | None = None


# =============================================================================================================
# Storage backend: SQLite (default) or Postgres (DATABASE_URL set). Same SQL works on both (standard syntax,
# "?" placeholders translated to "%s" for Postgres).
# =============================================================================================================
def _db_url() -> str | None:
    return os.environ.get("DATABASE_URL") or None


def _sqlite_path() -> str:
    return os.environ.get("FPL_AUTH_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "fpl_auth.db"))


def _get_pg_pool(url):
    # Create the shared pool exactly once. Streamlit serves sessions on
    # separate threads, so two cold-start threads could otherwise both
    # see _pg_pool is None, create two pools, and the second would
    # overwrite the global -- leaving the first thread to putconn() a
    # connection into a pool that never issued it (PoolError: trying to
    # put unkeyed connection). Callers keep the returned local reference
    # so putconn always goes back to the issuing pool.
    global _pg_pool
    if _pg_pool is None:
        with _pg_pool_lock:
            if _pg_pool is None:
                import psycopg2.pool

                _pg_pool = psycopg2.pool.ThreadedConnectionPool(1, 10, url)
    return _pg_pool


def _return_pg_conn(pool, conn, key, close=False):
    # Never let putconn crash the caller: if the pool no longer knows
    # this connection (already returned, or pool replaced/closed),
    # psycopg2 raises PoolError. Close the connection instead so it
    # does not leak and does not mask the real result or error.
    try:
        pool.putconn(conn, key, close=close or bool(getattr(conn, "closed", False)))
    except Exception:
        try:
            conn.close()
        except Exception:
            pass


@contextmanager
def _connect():
    url = _db_url()
    if url:
        pool = _get_pg_pool(url)
        # Unique key per checkout: psycopg2's default key is the thread
        # id, so a nested _connect() on one thread would get the SAME
            # connection and its putconn would leave the outer putconn unkeyed.
        key = object()
        conn = pool.getconn(key)
        broken = False
        try:
            yield conn, "%s"
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                broken = True
            raise
        finally:
            _return_pg_conn(pool, conn, key, close=broken)
    else:
        with _lock:
            conn = sqlite3.connect(_sqlite_path())
            try:
                yield conn, "?"
                conn.commit()
            finally:
                conn.close()


_DB_READY: set = set()          # databases already initialised in this process


def init_db() -> None:
    """Create the tables if they don't exist yet. After the first run per process and database this is a no-op
    (it used to cost several network round trips on every single click)."""
    ident = _db_url() or _sqlite_path()
    if ident in _DB_READY:
        return
    _init_db_now()
    _DB_READY.add(ident)


def _init_db_now() -> None:
    is_pg = _db_url() is not None
    pk = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    ts = "TIMESTAMP DEFAULT CURRENT_TIMESTAMP" if is_pg else "TEXT DEFAULT CURRENT_TIMESTAMP"
    with _connect() as (conn, _):
        conn.cursor().execute(f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk}, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL,
                team_id TEXT, created_at {ts}
            )""")
        _add_missing_columns(conn)
        cur = conn.cursor()
        cur.execute(f"""CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at BIGINT NOT NULL)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS auth_attempts (
            id {pk}, key TEXT NOT NULL, ts BIGINT NOT NULL)""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS login_codes (
            user_id INTEGER PRIMARY KEY, code_hash TEXT NOT NULL, expires_at BIGINT NOT NULL)""")
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_phone_idx ON users (phone)")


# Columns added after the first release. `CREATE TABLE IF NOT EXISTS` never alters an existing table, so a database
# created by an older version (e.g. the live Postgres one) is upgraded here, once, the first time it is opened.
_LATER_COLUMNS = ("recovery_hash", "recovery_salt", "phone", "telegram_chat", "alert_to")


def _add_missing_columns(conn) -> None:
    cur = conn.cursor()
    if _db_url():
        # current_schema(): Supabase also has its own auth.users table (with a phone column) - only look at ours.
        cur.execute("SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'users' AND table_schema = current_schema()")
        have = {r[0] for r in cur.fetchall()}
    else:
        cur.execute("PRAGMA table_info(users)")
        have = {r[1] for r in cur.fetchall()}
    for col in _LATER_COLUMNS:
        if col not in have:
            cur.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")


def reset_db_for_tests(path: str) -> None:
    """Point this process at a fresh throwaway SQLite file. Test helper only."""
    os.environ["FPL_AUTH_DB"] = path
    os.environ.pop("DATABASE_URL", None)
    _DB_READY.clear()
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


def normalize_phone(raw: str | None) -> str | None:
    """'054-123 4567' -> '+972541234567'. Empty -> None. Raises AuthError if it can't be a phone number."""
    t = re.sub(r"[\s\-().]", "", raw or "")
    if not t:
        return None
    if t.startswith("00"):
        t = "+" + t[2:]
    if t.startswith("0"):
        t = DEFAULT_COUNTRY_CODE + t[1:]
    elif not t.startswith("+"):
        raise AuthError("Phone numbers need the country code, e.g. +972 54 123 4567.")
    if not re.fullmatch(r"\+\d{8,15}", t):
        raise AuthError("That doesn't look like a valid phone number.")
    return t


def looks_like_phone(identifier: str) -> bool:
    return "@" not in (identifier or "") and bool(re.search(r"\d", identifier or ""))


def _identifier(identifier: str) -> tuple:
    """('email'|'phone', normalised value). A bad phone number just won't match any account."""
    ident = (identifier or "").strip()
    if looks_like_phone(ident):
        try:
            return "phone", normalize_phone(ident) or ""
        except AuthError:
            return "phone", ""
    return "email", normalize_email(ident)


# =============================================================================================================
# Public API
# =============================================================================================================
def _row_to_user(row) -> User:
    return User(id=row[0], email=row[1], team_id=row[2], created_at=str(row[3]), phone=row[4] if len(row) > 4 else None)


def get_user_by_email(email: str) -> User | None:
    email = normalize_email(email)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at, phone FROM users WHERE email = {ph}", (email,))
        row = cur.fetchone()
    return _row_to_user(row) if row else None


def get_user_by_identifier(identifier: str) -> User | None:
    """Look an account up by email OR phone number."""
    kind, val = _identifier(identifier)
    if not val:
        return None
    if kind == "email":
        return get_user_by_email(val)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at, phone FROM users WHERE phone = {ph}", (val,))
        row = cur.fetchone()
    return _row_to_user(row) if row else None


def get_user_by_id(user_id: int) -> User | None:
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at, phone FROM users WHERE id = {ph}", (user_id,))
        row = cur.fetchone()
    return _row_to_user(row) if row else None


def list_linked_users(limit: int = 60) -> list:
    """Accounts that linked a real FPL team ID: [(user_id, email, team_id)] (used by the Beat-the-AI league)."""
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id FROM users WHERE team_id IS NOT NULL AND team_id <> '' "
                    f"ORDER BY id LIMIT {int(limit)}")
        return [(int(r[0]), r[1], r[2]) for r in cur.fetchall()]


def display_name(email: str) -> str:
    """Public nickname for a leaderboard: first two letters of the email name + stars (never the full address)."""
    local = (email or "").split("@")[0]
    return (local[:2] + "***") if len(local) > 2 else (local[:1] + "***")


# =============================================================================================================
# Rate limiting: too many wrong guesses for the same email (or account) lock further guesses for a few minutes.
# Counted in the database so it holds across restarts and across every server process.
# =============================================================================================================
MAX_FAILURES = 5
LOCKOUT_SECONDS = 15 * 60


def _now() -> int:
    return int(time.time())


def _check_rate_limit(key: str) -> None:
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT COUNT(*) FROM auth_attempts WHERE key = {ph} AND ts > {ph}", (key, _now() - LOCKOUT_SECONDS))
        n = cur.fetchone()[0]
    if n >= MAX_FAILURES:
        raise AuthError("Too many failed attempts. Please wait about 15 minutes and try again.")


def _record_failure(key: str) -> None:
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"DELETE FROM auth_attempts WHERE ts < {ph}", (_now() - LOCKOUT_SECONDS,))
        cur.execute(f"INSERT INTO auth_attempts (key, ts) VALUES ({ph}, {ph})", (key, _now()))


def _clear_failures(key: str) -> None:
    with _connect() as (conn, ph):
        conn.cursor().execute(f"DELETE FROM auth_attempts WHERE key = {ph}", (key,))


# =============================================================================================================
# "Stay logged in": a random token kept in a browser cookie. Only its SHA-256 hash is stored, so a leaked database
# can't be used to sign in. Tokens expire, and all of an account's tokens are revoked when its password changes.
# =============================================================================================================
SESSION_DAYS = 90


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user_id: int, days: int = SESSION_DAYS) -> str:
    token = secrets.token_urlsafe(32)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"DELETE FROM sessions WHERE expires_at < {ph}", (_now(),))
        cur.execute(f"INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ({ph}, {ph}, {ph})",
                    (_token_hash(token), user_id, _now() + days * 86400))
    return token


def user_from_session(token: str | None) -> User | None:
    if not token or not isinstance(token, str) or len(token) > 200:
        return None
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT user_id FROM sessions WHERE token_hash = {ph} AND expires_at > {ph}",
                    (_token_hash(token), _now()))
        row = cur.fetchone()
    return get_user_by_id(row[0]) if row else None


def end_session(token: str | None) -> None:
    if token:
        with _connect() as (conn, ph):
            conn.cursor().execute(f"DELETE FROM sessions WHERE token_hash = {ph}", (_token_hash(token),))


def end_all_sessions(user_id: int) -> None:
    with _connect() as (conn, ph):
        conn.cursor().execute(f"DELETE FROM sessions WHERE user_id = {ph}", (user_id,))


def create_user(email: str, password: str, team_id: str | None = None, phone: str | None = None) -> User:
    """Sign up a new account. Raises AuthError for bad input or an email / phone already in use."""
    email = normalize_email(email)
    validate_email(email)
    validate_password(password)
    team_id = validate_team_id(team_id)
    phone = normalize_phone(phone)
    if get_user_by_email(email) is not None:
        raise AuthError("An account with that email already exists. Try logging in instead.")
    if phone and get_user_by_identifier(phone) is not None:
        raise AuthError("An account with that phone number already exists. Try logging in instead.")
    pw_hash, salt = _hash_password(password)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"INSERT INTO users (email, password_hash, salt, team_id, phone) VALUES ({ph}, {ph}, {ph}, {ph}, {ph})",
                   (email, pw_hash, salt, team_id, phone))
    return get_user_by_email(email)


def authenticate(identifier: str, password: str) -> User:
    """Log in with email OR phone number + password. Raises AuthError (one generic message, so a bad guess can't
    tell which part was wrong)."""
    kind, val = _identifier(identifier)
    key = "login:" + val
    _check_rate_limit(key)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, email, team_id, created_at, phone, password_hash, salt FROM users WHERE {kind} = {ph}", (val,))
        row = cur.fetchone() if val else None
    if row is None or not _verify_password(password, row[5], row[6]):
        _record_failure(key)
        raise AuthError("Incorrect email/phone or password.")
    _clear_failures(key)
    return User(id=row[0], email=row[1], team_id=row[2], created_at=str(row[3]), phone=row[4])


def get_or_create_user_by_email(email: str) -> User:
    """Sign in with a provider-verified email (Google). Finds the existing account with that email - so an account made
    with email + password simply becomes reachable by Google too - or creates one with a random, unusable password."""
    user = get_user_by_email(email)
    if user is not None:
        return user
    return create_user(email, secrets.token_urlsafe(32))


def set_phone(user_id: int, phone: str | None) -> str | None:
    """Add, change or clear (empty) the phone number on an account."""
    phone = normalize_phone(phone)
    if phone:
        other = get_user_by_identifier(phone)
        if other is not None and other.id != user_id:
            raise AuthError("Another account already uses that phone number.")
    with _connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET phone = {ph} WHERE id = {ph}", (phone, user_id))
    return phone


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
    key = f"pw:{user_id}"
    _check_rate_limit(key)
    if not _verify_password(current_password, pw_hash, salt):
        _record_failure(key)
        raise AuthError("Your current password is incorrect.")
    _clear_failures(key)
    validate_password(new_password)
    new_hash, new_salt = _hash_password(new_password)
    with _connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET password_hash = {ph}, salt = {ph} WHERE id = {ph}",
                              (new_hash, new_salt, user_id))
    end_all_sessions(user_id)                        # every other browser must sign in again with the new password


# =============================================================================================================
# Password recovery. There is no email service, so every account gets a one-time RECOVERY CODE (shown once, kept
# only as a salted hash, like the password). Forgot your password? Email + recovery code + new password resets it
# and issues a fresh code. 16 characters from a 32-letter alphabet = 80 bits, so guessing one is not feasible.
# =============================================================================================================
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"      # no 0/O/1/I: nothing to misread when written down
_CODE_LEN = 16


def _normalize_code(code: str) -> str:
    return re.sub(r"[\s-]", "", (code or "")).upper()


def _format_code(raw: str) -> str:
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def generate_recovery_code(user_id: int) -> str:
    """Create (or replace) this account's recovery code and return it. Only its hash is stored: this is the
    one and only time the plain code exists, so the caller must show it to the user right away."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LEN))
    h, salt = _hash_password(raw)
    with _connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET recovery_hash = {ph}, recovery_salt = {ph} WHERE id = {ph}",
                              (h, salt, user_id))
    return _format_code(raw)


def has_recovery_code(user_id: int) -> bool:
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT recovery_hash FROM users WHERE id = {ph}", (user_id,))
        row = cur.fetchone()
    return bool(row and row[0])


def reset_password_with_code(email: str, code: str, new_password: str) -> str:
    """Forgot-password reset. Returns the NEW recovery code (the used one stops working). A wrong email, a wrong
    code and an account with no code all give the same generic error, like login does."""
    generic = AuthError("Incorrect email/phone or recovery code.")
    kind, val = _identifier(email)
    key = "reset:" + val
    _check_rate_limit(key)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT id, recovery_hash, recovery_salt FROM users WHERE {kind} = {ph}", (val,))
        row = cur.fetchone() if val else None
    if row is None or not row[1] or not row[2]:
        _record_failure(key)
        raise generic
    if not _verify_password(_normalize_code(code), row[1], row[2]):
        _record_failure(key)
        raise generic
    _clear_failures(key)
    validate_password(new_password)                  # checked only after the code is proven, so it leaks nothing
    new_hash, new_salt = _hash_password(new_password)
    with _connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET password_hash = {ph}, salt = {ph} WHERE id = {ph}",
                              (new_hash, new_salt, row[0]))
    end_all_sessions(row[0])
    return generate_recovery_code(row[0])


# =============================================================================================================
# One-time login codes, sent by email or text. 6 digits, valid CODE_MINUTES, single use, stored only as a hash, and
# limited both on requests (so nobody can spam an inbox) and on wrong guesses.
# =============================================================================================================
def _code_hash(user_id: int, code: str) -> str:
    return hashlib.sha256(f"{user_id}:{''.join(str(code or '').split())}".encode()).hexdigest()


def code_channels() -> list:
    """Delivery channels that are set up on this site: subset of ['email', 'sms'] (empty = code login unavailable)."""
    return notify.channels()


def request_login_code(identifier: str, channel: str) -> None:
    """Send a one-time code to the account's email or phone. Replies the same way whether or not the account exists
    (nobody can probe which emails/numbers are registered). Raises AuthError only for unusable requests."""
    if channel not in code_channels():
        raise AuthError("Sending codes by " + ("text message" if channel == "sms" else "email") + " isn't set up on this site yet.")
    _kind, val = _identifier(identifier)
    key = "otpreq:" + (val or "none")
    _check_rate_limit(key)
    _record_failure(key)                                         # counts requests too: at most 5 per 15 minutes
    user = get_user_by_identifier(identifier)
    if user is None or (channel == "sms" and not user.phone):
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"DELETE FROM login_codes WHERE user_id = {ph}", (user.id,))
        cur.execute(f"INSERT INTO login_codes (user_id, code_hash, expires_at) VALUES ({ph}, {ph}, {ph})",
                    (user.id, _code_hash(user.id, code), _now() + CODE_MINUTES * 60))
    text = f"Your Ori's AI FPL manager code is {code}. It expires in {CODE_MINUTES} minutes. Didn't ask for it? Ignore this."
    try:
        if channel == "sms":
            notify.send_sms(user.phone, text)
        else:
            notify.send_email(user.email, "Your sign-in code", text)
    except notify.NotifyError as e:
        raise AuthError(str(e)) from e


def verify_login_code(identifier: str, code: str) -> User:
    """Check a one-time code (single use). Wrong, expired and unknown all give the same message."""
    generic = AuthError("That code is wrong or has expired. Request a new one.")
    _kind, val = _identifier(identifier)
    key = "otp:" + (val or "none")
    _check_rate_limit(key)
    user = get_user_by_identifier(identifier)
    ok = False
    if user is not None:
        with _connect() as (conn, ph):
            cur = conn.cursor()
            cur.execute(f"SELECT code_hash, expires_at FROM login_codes WHERE user_id = {ph}", (user.id,))
            row = cur.fetchone()
        ok = bool(row and row[1] > _now() and secrets.compare_digest(row[0], _code_hash(user.id, code)))
    if not ok:
        _record_failure(key)
        raise generic
    with _connect() as (conn, ph):
        conn.cursor().execute(f"DELETE FROM login_codes WHERE user_id = {ph}", (user.id,))
    _clear_failures(key)
    return user


def reset_password_with_emailed_code(identifier: str, code: str, new_password: str) -> None:
    """Forgot-password via a code sent by email/text: prove the code, then set the new password."""
    validate_password(new_password)
    user = verify_login_code(identifier, code)
    new_hash, new_salt = _hash_password(new_password)
    with _connect() as (conn, ph):
        conn.cursor().execute(f"UPDATE users SET password_hash = {ph}, salt = {ph} WHERE id = {ph}",
                              (new_hash, new_salt, user.id))
    end_all_sessions(user.id)


def verify_password(user_id: int, password: str) -> None:
    """Raise AuthError unless `password` is this account's current password (for sensitive actions)."""
    key = f"pw:{user_id}"
    _check_rate_limit(key)
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT password_hash, salt FROM users WHERE id = {ph}", (user_id,))
        row = cur.fetchone()
    if row is None or not _verify_password(password or "", row[0], row[1]):
        _record_failure(key)
        raise AuthError("Incorrect password.")
    _clear_failures(key)


def delete_account(user_id: int) -> None:
    with _connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"DELETE FROM users WHERE id = {ph}", (user_id,))
        cur.execute(f"DELETE FROM sessions WHERE user_id = {ph}", (user_id,))
        cur.execute(f"DELETE FROM login_codes WHERE user_id = {ph}", (user_id,))
