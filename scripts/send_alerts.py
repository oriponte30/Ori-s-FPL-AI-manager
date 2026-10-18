"""Hourly Telegram deadline alerts (24h and 3h before each deadline). Run from GitHub Actions or by hand:

    DATABASE_URL=postgresql://... TELEGRAM_BOT_TOKEN=... python scripts/send_alerts.py

Each user gets each alert once per gameweek, so running it as often as you like is safe.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import alerts, pipeline, telegram, user_store  # noqa: E402


def main() -> int:
    if not os.environ.get("DATABASE_URL"):
        print("DATABASE_URL is not set: set the secret (the same Postgres database the app uses).")
        return 1
    if not telegram.configured():
        print("TELEGRAM_BOT_TOKEN is not set: nothing to send with.")
        return 1
    users = user_store.telegram_users()
    if not users:
        print("no users have linked Telegram")
        return 0
    out = pipeline.load_model()
    for line in alerts.run(out, users, telegram.send, url=os.environ.get("APP_URL", "")):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
