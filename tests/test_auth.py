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
