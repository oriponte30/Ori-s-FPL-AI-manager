"""core/auth.py: signup/login rules, password hashing, and the linked-team field. SQLite backend, no Streamlit."""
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
    with pytest.raises(auth.AuthError, match="Incorrect email or password"):
        auth.authenticate("a@b.com", "wrongpassword")
    with pytest.raises(auth.AuthError, match="Incorrect email or password"):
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
        with pytest.raises(auth.AuthError, match="Incorrect email or recovery code"):
            auth.reset_password_with_code(email, c, "newpassword1")
    nocode = auth.create_user("n@b.com", "correcthorse")               # an account that never got a code
    with pytest.raises(auth.AuthError, match="Incorrect email or recovery code"):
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
