"""Hourly deadline alerts (24h and 3h before each deadline), sent by email or WhatsApp. Run from GitHub Actions or by hand:

    DATABASE_URL=postgresql://... SMTP_HOST=... SMTP_USER=... SMTP_PASSWORD=... python scripts/send_alerts.py

Each user gets each alert once per gameweek, so running it as often as you like is safe.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import alerts, notify, pipeline, user_store  # noqa: E402


def main() -> int:
    if not os.environ.get("DATABASE_URL"):
        print("DATABASE_URL is not set: skipping. Add the secret (the same Postgres database the app uses) to turn alerts on.")
        return 0                                         # not an error: a failing hourly job would email its owner every hour
    if not notify.alert_channels():
        print("No email (SMTP_*) or WhatsApp (TWILIO_*) settings found: skipping, nothing to send with.")
        return 0
    users = [u for u in user_store.alert_users() if notify.channel_ready(u["to"])]
    if not users:
        print("no users have alerts switched on (or their channel isn't set up)")
        return 0
    out = pipeline.load_model()
    for line in alerts.run(out, users, notify.deliver_alert, url=os.environ.get("APP_URL", "")):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
