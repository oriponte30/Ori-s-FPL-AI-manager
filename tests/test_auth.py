"""core/auth.py: signup/login rules, password hashing, and the linked-team field. SQLite backend, no Streamlit."""
import re
import tempfile

import pytest

from core import auth


@pytest.fixture(autouse=True)
def fresh_db():
    auth.reset_db_for_tests(tempfile.mktemp(suffix=".db"))
    yield


def test_signup_and_login():
    u = auth.create_user("Player@Example.com", "correcthorse", "123456")
    assert u.email == "player@example.com"            # stored lower-cased
    assert u.team_id == "123456"
    logged_in = auth.authenticate("player@example.com", "correcthorse")
    assert logged_in.id == u.id
    # case-insensitive email on login too
    assert auth.authenticate("PLAYER@example.com", "correcthorse").id == u.id


def test_wrong_password_and_unknown_email_give_the_same_generic_error():
    auth.create_user("a@b.com", "correcthorse")
    with pytest.raises(auth.AuthError, match="Incorrect email/phone or password"):
        auth.authenticate("a@b.com", "wrongpassword")
    with pytest.raises(auth.AuthError, match="Incorrect email/phone or password"):
        auth.authenticate("nobody@b.com", "whatever1")


def test_duplicate_email_rejected():
    auth.create_user("dup@example.com", "correcthorse")
    with pytest.raises(auth.AuthError, match="already exists"):
        auth.create_user("DUP@example.com", "anotherpassword")


def test_password_and_email_validation():
    with pytest.raises(auth.AuthError, match="valid email"):
        auth.create_user("not-an-email", "correcthorse")
    with pytest.raises(auth.AuthError, match="at least"):
        auth.create_user("ok@example.com", "short")


def test_team_id_must_be_numeric():
    u = auth.create_user("x@example.com", "correcthorse")
    with pytest.raises(auth.AuthError, match="must be a number"):
        auth.set_team_id(u.id, "not-a-number")
    assert auth.set_team_id(u.id, " 42 ") == "42"
    assert auth.set_team_id(u.id, "") is None            # clearing the linked team is allowed
    assert auth.get_user_by_id(u.id).team_id is None


def test_signup_without_a_team_id_is_fine():
    u = auth.create_user("noteam@example.com", "correcthorse")
    assert u.team_id is None


def test_change_password():
    u = auth.create_user("pw@example.com", "oldpassword")
    with pytest.raises(auth.AuthError, match="current password is incorrect"):
        auth.change_password(u.id, "wrongold", "newpassword1")
    auth.change_password(u.id, "oldpassword", "newpassword1")
    assert auth.authenticate("pw@example.com", "newpassword1").id == u.id
    with pytest.raises(auth.AuthError, match="Incorrect"):
        auth.authenticate("pw@example.com", "oldpassword")


def test_delete_account():
    u = auth.create_user("bye@example.com", "correcthorse")
    auth.delete_account(u.id)
    assert auth.get_user_by_id(u.id) is None
    with pytest.raises(auth.AuthError):
        auth.authenticate("bye@example.com", "correcthorse")


def test_password_hash_is_salted_and_not_reversible():
    h1, s1 = auth._hash_password("samepassword")
    h2, s2 = auth._hash_password("samepassword")
    assert s1 != s2 and h1 != h2                          # different random salt each time
    assert auth._verify_password("samepassword", h1, s1)
    assert not auth._verify_password("wrongpassword", h1, s1)
    assert "samepassword" not in h1 and "samepassword" not in s1


# ------------------------------------------------------------------ password recovery
def test_recovery_code_resets_password_and_is_single_use():
    u = auth.create_user("lost@example.com", "oldpassword")
    code = auth.generate_recovery_code(u.id)
    assert len(code.replace("-", "")) == 16 and code.count("-") == 3
    new_code = auth.reset_password_with_code("LOST@example.com", code.lower().replace("-", " "), "freshpassword1")
    assert auth.authenticate("lost@example.com", "freshpassword1").id == u.id
    with pytest.raises(auth.AuthError, match="Incorrect"):
        auth.authenticate("lost@example.com", "oldpassword")
    assert new_code != code
    with pytest.raises(auth.AuthError, match="recovery code"):          # the used code is dead
        auth.reset_password_with_code("lost@example.com", code, "anotherpass1")
    auth.reset_password_with_code("lost@example.com", new_code, "anotherpass1")   # the new one works


def test_recovery_failures_share_one_generic_error():
    u = auth.create_user("a@b.com", "correcthorse")
    code = auth.generate_recovery_code(u.id)
    for email, c in (("a@b.com", "AAAA-AAAA-AAAA-AAAA"), ("nobody@b.com", code), ("a@b.com", "")):
        with pytest.raises(auth.AuthError, match="Incorrect email/phone or recovery code"):
            auth.reset_password_with_code(email, c, "newpassword1")
    nocode = auth.create_user("n@b.com", "correcthorse")               # an account that never got a code
    with pytest.raises(auth.AuthError, match="Incorrect email/phone or recovery code"):
        auth.reset_password_with_code(nocode.email, code, "newpassword1")


def test_recovery_rejects_weak_new_password_without_burning_the_code():
    u = auth.create_user("w@b.com", "correcthorse")
    code = auth.generate_recovery_code(u.id)
    with pytest.raises(auth.AuthError, match="at least"):
        auth.reset_password_with_code("w@b.com", code, "short")
    auth.reset_password_with_code("w@b.com", code, "longenough1")      # same code still valid


def test_regenerating_the_code_invalidates_the_old_one():
    u = auth.create_user("r@b.com", "correcthorse")
    assert not auth.has_recovery_code(u.id)
    old = auth.generate_recovery_code(u.id)
    assert auth.has_recovery_code(u.id)
    auth.generate_recovery_code(u.id)
    with pytest.raises(auth.AuthError):
        auth.reset_password_with_code("r@b.com", old, "newpassword1")


def test_verify_password():
    u = auth.create_user("v@b.com", "correcthorse")
    auth.verify_password(u.id, "correcthorse")
    with pytest.raises(auth.AuthError, match="Incorrect password"):
        auth.verify_password(u.id, "nope")


def test_old_database_without_recovery_columns_is_upgraded():
    import os, sqlite3
    path = tempfile.mktemp(suffix=".db")
    c = sqlite3.connect(path)                                            # the schema the first release created
    c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, "
              "password_hash TEXT NOT NULL, salt TEXT NOT NULL, team_id TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.commit()
    c.close()
    auth.reset_db_for_tests(path)                                        # runs init_db -> migration
    auth.init_db()                                                       # and is safe to run again
    u = auth.create_user("old@b.com", "correcthorse")
    assert auth.reset_password_with_code(u.email, auth.generate_recovery_code(u.id), "newpassword1")


# ---- rate limiting ---------------------------------------------------------------------------------------------------
def test_login_locks_after_repeated_failures_and_a_success_resets_the_count():
    auth.create_user("lock@b.com", "correcthorse")
    for _ in range(auth.MAX_FAILURES - 1):
        with pytest.raises(auth.AuthError, match="Incorrect email/phone or password"):
            auth.authenticate("lock@b.com", "nope-nope")
    assert auth.authenticate("lock@b.com", "correcthorse")            # a success clears the failures
    for _ in range(auth.MAX_FAILURES):
        with pytest.raises(auth.AuthError, match="Incorrect email/phone or password"):
            auth.authenticate("lock@b.com", "nope-nope")
    with pytest.raises(auth.AuthError, match="Too many failed attempts"):
        auth.authenticate("lock@b.com", "correcthorse")               # even the right password waits out the lockout


def test_lockout_also_covers_unknown_emails_without_revealing_anything():
    for _ in range(auth.MAX_FAILURES):
        with pytest.raises(auth.AuthError, match="Incorrect email/phone or password"):
            auth.authenticate("ghost@b.com", "whatever1")
    with pytest.raises(auth.AuthError, match="Too many failed attempts"):
        auth.authenticate("ghost@b.com", "whatever1")


def test_lockout_expires(monkeypatch):
    auth.create_user("exp@b.com", "correcthorse")
    for _ in range(auth.MAX_FAILURES):
        with pytest.raises(auth.AuthError):
            auth.authenticate("exp@b.com", "nope-nope")
    real = auth.time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + auth.LOCKOUT_SECONDS + 5)
    assert auth.authenticate("exp@b.com", "correcthorse")


def test_recovery_code_guessing_is_rate_limited():
    u = auth.create_user("rc@b.com", "correcthorse")
    auth.generate_recovery_code(u.id)
    for _ in range(auth.MAX_FAILURES):
        with pytest.raises(auth.AuthError, match="Incorrect email/phone or recovery code"):
            auth.reset_password_with_code("rc@b.com", "AAAA-AAAA-AAAA-AAAA", "newpassword1")
    with pytest.raises(auth.AuthError, match="Too many failed attempts"):
        auth.reset_password_with_code("rc@b.com", "AAAA-AAAA-AAAA-AAAA", "newpassword1")


def test_password_checks_for_sensitive_actions_are_rate_limited():
    u = auth.create_user("pw@b.com", "correcthorse")
    for _ in range(auth.MAX_FAILURES):
        with pytest.raises(auth.AuthError, match="Incorrect password"):
            auth.verify_password(u.id, "wrong-wrong")
    with pytest.raises(auth.AuthError, match="Too many failed attempts"):
        auth.verify_password(u.id, "correcthorse")


# ---- stay-logged-in sessions -----------------------------------------------------------------------------------------
def test_session_token_round_trip_and_only_the_hash_is_stored():
    u = auth.create_user("s@b.com", "correcthorse")
    token = auth.create_session(u.id)
    assert auth.user_from_session(token).id == u.id
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("SELECT token_hash FROM sessions")
        assert [r[0] for r in cur.fetchall()] == [auth._token_hash(token)]
        assert token not in auth._token_hash(token)
    assert auth.user_from_session("not-a-real-token") is None
    assert auth.user_from_session(None) is None and auth.user_from_session("x" * 500) is None


def test_session_expires(monkeypatch):
    u = auth.create_user("e@b.com", "correcthorse")
    token = auth.create_session(u.id, days=1)
    real = auth.time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + 2 * 86400)
    assert auth.user_from_session(token) is None


def test_logout_revokes_only_that_token():
    u = auth.create_user("l@b.com", "correcthorse")
    a, b = auth.create_session(u.id), auth.create_session(u.id)
    auth.end_session(a)
    assert auth.user_from_session(a) is None and auth.user_from_session(b)


def test_password_change_and_reset_revoke_every_session():
    u = auth.create_user("pc@b.com", "correcthorse")
    t1 = auth.create_session(u.id)
    auth.change_password(u.id, "correcthorse", "anotherpass1")
    assert auth.user_from_session(t1) is None
    code = auth.generate_recovery_code(u.id)
    t2 = auth.create_session(u.id)
    auth.reset_password_with_code("pc@b.com", code, "thirdpass123")
    assert auth.user_from_session(t2) is None


def test_deleting_an_account_removes_its_sessions():
    u = auth.create_user("d@b.com", "correcthorse")
    token = auth.create_session(u.id)
    auth.delete_account(u.id)
    assert auth.user_from_session(token) is None
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM sessions")
        assert cur.fetchone()[0] == 0


# ---- phone numbers and one-time codes -----------------------------------------------------------------------------
@pytest.fixture()
def outbox():
    from core import notify
    notify.TEST_OUTBOX = []
    yield notify.TEST_OUTBOX
    notify.TEST_OUTBOX = None


def test_phone_numbers_are_normalised():
    assert auth.normalize_phone("054-123 4567") == "+972541234567"
    assert auth.normalize_phone("+972 54 123 4567") == "+972541234567"
    assert auth.normalize_phone("00972541234567") == "+972541234567"
    assert auth.normalize_phone("  ") is None
    for bad in ("12", "abc", "541234567", "+1"):
        with pytest.raises(auth.AuthError):
            auth.normalize_phone(bad)


def test_login_with_email_or_phone_and_phone_is_unique():
    u = auth.create_user("a@b.com", "correcthorse", None, "054 123 4567")
    assert u.phone == "+972541234567"
    assert auth.authenticate("054-123-4567", "correcthorse").id == u.id
    assert auth.authenticate("a@b.com", "correcthorse").id == u.id
    with pytest.raises(auth.AuthError, match="phone number already exists"):
        auth.create_user("c@d.com", "correcthorse", None, "+972541234567")
    with pytest.raises(auth.AuthError, match="Incorrect"):
        auth.authenticate("0541234567", "wrongwrong1")


def test_set_and_clear_phone():
    u = auth.create_user("a@b.com", "correcthorse")
    assert auth.set_phone(u.id, "0541234567") == "+972541234567"
    assert auth.get_user_by_id(u.id).phone == "+972541234567"
    assert auth.set_phone(u.id, "") is None
    other = auth.create_user("c@d.com", "correcthorse", None, "0549999999")
    with pytest.raises(auth.AuthError, match="Another account"):
        auth.set_phone(u.id, "0549999999")
    assert other.phone


def test_code_login_by_email_and_by_text(outbox):
    u = auth.create_user("a@b.com", "correcthorse", None, "0541234567")
    auth.request_login_code("a@b.com", "email")
    kind, to, body = outbox[-1]
    assert kind == "email" and to == "a@b.com"
    code = re.search(r"\b\d{6}\b", body).group()
    assert auth.verify_login_code("a@b.com", code).id == u.id
    with pytest.raises(auth.AuthError, match="wrong or has expired"):        # single use
        auth.verify_login_code("a@b.com", code)
    auth.request_login_code("0541234567", "sms")
    kind, to, body = outbox[-1]
    assert kind == "sms" and to == "+972541234567"
    code = re.search(r"\b\d{6}\b", body).group()
    assert auth.verify_login_code("054-123-4567", code).id == u.id


def test_code_login_does_not_reveal_unknown_accounts_and_limits_guesses(outbox):
    auth.create_user("a@b.com", "correcthorse")
    auth.request_login_code("nobody@b.com", "email")                          # same silent reply, nothing sent
    assert outbox == []
    auth.request_login_code("a@b.com", "email")
    for _ in range(auth.MAX_FAILURES):
        with pytest.raises(auth.AuthError, match="wrong or has expired"):
            auth.verify_login_code("a@b.com", "000000")
    with pytest.raises(auth.AuthError, match="Too many"):
        auth.verify_login_code("a@b.com", "000000")


def test_code_expires(outbox, monkeypatch):
    auth.create_user("a@b.com", "correcthorse")
    auth.request_login_code("a@b.com", "email")
    code = re.search(r"\b\d{6}\b", outbox[-1][2]).group()
    real = auth._now
    monkeypatch.setattr(auth, "_now", lambda: real() + auth.CODE_MINUTES * 60 + 5)
    with pytest.raises(auth.AuthError, match="wrong or has expired"):
        auth.verify_login_code("a@b.com", code)


def test_reset_password_with_emailed_code_signs_out_other_browsers(outbox):
    u = auth.create_user("a@b.com", "correcthorse")
    token = auth.create_session(u.id)
    auth.request_login_code("a@b.com", "email")
    code = re.search(r"\b\d{6}\b", outbox[-1][2]).group()
    auth.reset_password_with_emailed_code("a@b.com", code, "brandnewpass1")
    assert auth.authenticate("a@b.com", "brandnewpass1").id == u.id
    assert auth.user_from_session(token) is None


def test_codes_unavailable_without_a_provider():
    from core import notify
    assert notify.TEST_OUTBOX is None
    auth.create_user("a@b.com", "correcthorse")
    with pytest.raises(auth.AuthError, match="isn't set up"):
        auth.request_login_code("a@b.com", "email")


def test_google_sign_in_reuses_the_existing_email_account_and_creates_new_ones():
    first = auth.create_user("g-existing@example.com", "a-good-password1")
    again = auth.get_or_create_user_by_email("G-Existing@Example.com")
    assert again.id == first.id                                   # same account, whichever way it is reached
    fresh = auth.get_or_create_user_by_email("g-new@example.com")
    assert fresh.id != first.id and fresh.email == "g-new@example.com"
    with pytest.raises(auth.AuthError):
        auth.authenticate("g-new@example.com", "anything-else-1")  # the random password is not guessable


def test_device_login_lasts_three_months():
    assert auth.SESSION_DAYS == 90
