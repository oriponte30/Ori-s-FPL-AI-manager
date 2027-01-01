"""Sending one-time login codes by email (SMTP) or text message (Twilio). Both are OPTIONAL and switched on only when
their settings exist (Streamlit secrets are also visible as environment variables):

    Email:  SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM (default SMTP_USER)
            e.g. Gmail: smtp.gmail.com / 587 / your address / a Google "App password"
    SMS:    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_FROM (a number) or TWILIO_MESSAGING_SERVICE_SID
    WhatsApp (deadline alerts): the same Twilio account + TWILIO_WHATSAPP_FROM, the WhatsApp-enabled sender
            (Twilio's sandbox number is +14155238886; people must first send it the sandbox "join" phrase)

Without them the app still works with email/phone + password (and the recovery code); only "send me a code" is hidden.
"""
from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

TEST_OUTBOX: list | None = None          # tests set this to a list to capture messages instead of sending them


class NotifyError(RuntimeError):
    """Delivery failed (provider error, bad settings). The message is safe to show."""


def _env(name: str) -> str:
    # Secrets pasted with stray whitespace/newlines must not break host lookup or auth.
    return (os.environ.get(name) or "").strip()


def _smtp_port() -> int:
    raw = _env("SMTP_PORT")
    if not raw:  # an empty secret must not crash int("") on every alert run
        return 587
    try:
        port = int(raw)
    except ValueError:
        raise NotifyError("SMTP_PORT is not a valid port number. Check the email settings.") from None
    if not 1 <= port <= 65535:
        raise NotifyError("SMTP_PORT is not a valid port number. Check the email settings.")
    return port


def email_configured() -> bool:
    return TEST_OUTBOX is not None or bool(_env("SMTP_HOST") and _env("SMTP_USER")
                                           and _env("SMTP_PASSWORD"))


def sms_configured() -> bool:
    return TEST_OUTBOX is not None or bool(os.environ.get("TWILIO_ACCOUNT_SID") and os.environ.get("TWILIO_AUTH_TOKEN")
                                           and (os.environ.get("TWILIO_FROM") or os.environ.get("TWILIO_MESSAGING_SERVICE_SID")))


def whatsapp_configured() -> bool:
    return TEST_OUTBOX is not None or bool(os.environ.get("TWILIO_ACCOUNT_SID") and os.environ.get("TWILIO_AUTH_TOKEN")
                                           and os.environ.get("TWILIO_WHATSAPP_FROM"))


def channels() -> list:
    """The channels sign-in codes can use: subset of ['email', 'sms']."""
    return [c for c, ok in (("email", email_configured()), ("sms", sms_configured())) if ok]


def alert_channels() -> list:
    """The channels deadline alerts can use: subset of ['email', 'whatsapp']."""
    return [c for c, ok in (("email", email_configured()), ("whatsapp", whatsapp_configured())) if ok]


def send_email(to: str, subject: str, body: str) -> None:
    if TEST_OUTBOX is not None:
        TEST_OUTBOX.append(("email", to, body))
        return
    if not email_configured():
        raise NotifyError("Email sending isn't set up on this site.")
    msg = EmailMessage()
    msg["From"] = _env("SMTP_FROM") or _env("SMTP_USER")
    msg["To"], msg["Subject"] = (to or "").strip(), subject
    msg.set_content(body)
    try:
        port = _smtp_port()
        # Port 465 is implicit TLS (STARTTLS on it fails every time); 587 upgrades via STARTTLS.
        with (smtplib.SMTP_SSL if port == 465 else smtplib.SMTP)(_env("SMTP_HOST"), port, timeout=15) as s:
            s.starttls() if port != 465 else None
            s.login(_env("SMTP_USER"), _env("SMTP_PASSWORD"))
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


def send_whatsapp(to: str, text: str) -> None:
    if TEST_OUTBOX is not None:
        TEST_OUTBOX.append(("whatsapp", to, text))
        return
    if not whatsapp_configured():
        raise NotifyError("WhatsApp messages aren't set up on this site.")
    import requests
    sid, token = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
    frm = os.environ["TWILIO_WHATSAPP_FROM"].removeprefix("whatsapp:")
    try:
        r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                          data={"To": f"whatsapp:{to}", "From": f"whatsapp:{frm}", "Body": text[:1500]}, auth=(sid, token), timeout=15)
    except Exception as e:                                          # noqa: BLE001
        raise NotifyError("Couldn't send the WhatsApp message right now. Try again in a minute.") from e
    if r.status_code >= 300:
        raise NotifyError("WhatsApp refused the message. Check the number, and that it joined the WhatsApp sender first.")


# ---- alert destinations: one box, an email address or a phone number ---------------------------------------------
def parse_destination(raw: str) -> tuple:
    """('email', address) or ('whatsapp', +phone) from whatever the user typed. Raises NotifyError for anything else."""
    from . import auth
    t = (raw or "").strip()
    if not t:
        raise NotifyError("Type an email address or a phone number.")
    try:
        if "@" in t:
            e = auth.normalize_email(t)
            auth.validate_email(e)
            return "email", e
        return "whatsapp", auth.normalize_phone(t)
    except auth.AuthError as e:
        raise NotifyError(str(e)) from e


def deliver(dest: str, text: str, subject: str = "FPL manager") -> None:
    """Send `text` to a stored destination: an email address, or a phone number (WhatsApp)."""
    if "@" in dest:
        send_email(dest, subject, text)
    else:
        send_whatsapp(dest, text)


def deliver_alert(dest: str, text: str) -> None:
    """The deadline alert: the first line of the message is the email subject."""
    deliver(dest, text, subject=text.splitlines()[0] if text else "FPL deadline")


def channel_ready(dest: str) -> bool:
    return email_configured() if "@" in (dest or "") else whatsapp_configured()
