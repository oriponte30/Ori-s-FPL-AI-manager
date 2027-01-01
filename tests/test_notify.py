# Deadline-alert email failures must be diagnosable and per-recipient.
import smtplib
from datetime import datetime, timezone

import pytest

from core import alerts, notify


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port
        self.started_tls, self.logged_in, self.sent = False, None, None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, msg):
        self.sent = msg


class FakeSMTPSSL(FakeSMTP):
    pass


@pytest.fixture(autouse=True)
def smtp_env(monkeypatch):
    monkeypatch.setattr(notify, "TEST_OUTBOX", None)
    monkeypatch.setenv("SMTP_HOST", " smtp.example.com ")
    monkeypatch.setenv("SMTP_USER", " sender@example.com ")
    monkeypatch.setenv("SMTP_PASSWORD", " secret ")
    monkeypatch.delenv("SMTP_FROM", raising=False)
    FakeSMTP.instances.clear()
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTPSSL)


def test_empty_smtp_port_defaults_to_587_with_starttls(monkeypatch):
    monkeypatch.setenv("SMTP_PORT", " ")
    notify.send_email(" person@example.com ", "Subject", "Body")
    (server,) = FakeSMTP.instances
    assert type(server) is FakeSMTP
    assert (server.host, server.port, server.started_tls) == ("smtp.example.com", 587, True)
    assert server.logged_in == ("sender@example.com", "secret")
    assert server.sent["To"] == "person@example.com"


def test_port_465_uses_implicit_tls_without_starttls(monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "465")
    notify.send_email("person@example.com", "Subject", "Body")
    (server,) = FakeSMTP.instances
    assert type(server) is FakeSMTPSSL
    assert server.port == 465 and not server.started_tls


def test_invalid_smtp_port_is_named_in_error_detail(monkeypatch):
    monkeypatch.setenv("SMTP_PORT", "not-a-port")
    with pytest.raises(notify.NotifyError) as excinfo:
        notify.send_email("person@example.com", "Subject", "Body")
    assert "SMTP_PORT" in alerts._error_detail(excinfo.value)


def test_smtp_auth_failure_detail_is_masked(monkeypatch):
    class AuthFailSMTP(FakeSMTP):
        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials for person@example.com")

    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setattr(smtplib, "SMTP", AuthFailSMTP)
    with pytest.raises(notify.NotifyError) as excinfo:
        notify.send_email("person@example.com", "Subject", "Body")
    detail = alerts._error_detail(excinfo.value)
    assert "SMTPAuthenticationError" in detail and "535" in detail
    assert "person@example.com" not in detail and "<email>" in detail


def test_error_detail_masks_phone_numbers():
    detail = alerts._error_detail(RuntimeError("failed for +972501234567"))
    assert "+972501234567" not in detail and "<phone>" in detail


def test_deliver_continues_after_one_recipient_fails():
    finishes = []

    class Store:
        def claim_alert(self, *args, **kwargs):
            return True

        def finish_alert(self, *args, **kwargs):
            finishes.append((args, kwargs))

    sent = []

    def send(dest, message):
        if dest.startswith("bad"):
            raise notify.NotifyError("generic") from smtplib.SMTPRecipientsRefused({dest: (550, b"no")})
        sent.append(dest)

    users = [{"id": 1, "to": "bad@example.com"}, {"id": 2, "to": "good@example.com"}]
    log = []
    alerts._deliver(users, 19, "24h", lambda user, log: "message", send, Store(),
                    datetime.now(timezone.utc), log)
    assert sent == ["good@example.com"]
    assert any(line.startswith("::error::failed 24h alert for user 1:") for line in log)
    assert "bad@example.com" not in " ".join(log)
    assert any(line == "sent 24h alert to user 2" for line in log)
