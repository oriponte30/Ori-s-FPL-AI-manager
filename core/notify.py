"""Sending one-time login codes by email (SMTP) or text message (Twilio). Both are OPTIONAL and switched on only when
their settings exist (Streamlit secrets are also visible as environment variables):

    Email:  SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM (default SMTP_USER)
            e.g. Gmail: smtp.gmail.com / 587 / your address / a Google "App password"
    SMS:    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_FROM (a number) or TWILIO_MESSAGING_SERVICE_SID

Without them the app still works with email/phone + password (and the recovery code); only "send me a code" is hidden.
"""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

TEST_OUTBOX: list | None = None          # tests set this to a list to capture messages instead of sending them


class NotifyError(RuntimeError):
    """Delivery failed (provider error, bad settings). The message is safe to show."""


def email_configured() -> bool:
    return TEST_OUTBOX is not None or bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_USER")
                                           and os.environ.get("SMTP_PASSWORD"))


def sms_configured() -> bool:
    return TEST_OUTBOX is not None or bool(os.environ.get("TWILIO_ACCOUNT_SID") and os.environ.get("TWILIO_AUTH_TOKEN")
                                           and (os.environ.get("TWILIO_FROM") or os.environ.get("TWILIO_MESSAGING_SERVICE_SID")))


def channels() -> list:
    """The delivery channels that are set up: subset of ['email', 'sms']."""
    return [c for c, ok in (("email", email_configured()), ("sms", sms_configured())) if ok]


def send_email(to: str, subject: str, body: str) -> None:
    if TEST_OUTBOX is not None:
        TEST_OUTBOX.append(("email", to, body))
        return
    if not email_configured():
        raise NotifyError("Email sending isn't set up on this site.")
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM") or os.environ["SMTP_USER"]
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=15) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
    except Exception as e:                                          # noqa: BLE001
        raise NotifyError("Couldn't send the email right now. Try again in a minute.") from e


def send_sms(to: str, text: str) -> None:
    if TEST_OUTBOX is not None:
        TEST_OUTBOX.append(("sms", to, text))
        return
    if not sms_configured():
        raise NotifyError("Text messages aren't set up on this site.")
    import requests
    sid, token = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
    data = {"To": to, "Body": text}
    if os.environ.get("TWILIO_MESSAGING_SERVICE_SID"):
        data["MessagingServiceSid"] = os.environ["TWILIO_MESSAGING_SERVICE_SID"]
    else:
        data["From"] = os.environ["TWILIO_FROM"]
    try:
        r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", data=data,
                          auth=(sid, token), timeout=15)
    except Exception as e:                                          # noqa: BLE001
        raise NotifyError("Couldn't send the text message right now. Try again in a minute.") from e
    if r.status_code >= 300:
        raise NotifyError("Couldn't send the text message right now. Check the number and try again.")
