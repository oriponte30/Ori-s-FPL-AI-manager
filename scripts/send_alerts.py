"""Hourly deadline (24h/3h) + reveal alerts, by email or WhatsApp. Run from GitHub Actions or by hand:

    DATABASE_URL=postgresql://... SMTP_HOST=... SMTP_USER=... SMTP_PASSWORD=... python scripts/send_alerts.py

Each user gets each alert once per gameweek (claim-before-send dedupe in alert_log),
so running it as often as you like is safe. Phase 4: failures are visible —
missing config exits non-zero; per-recipient failed sends are logged loudly
(::error:: + step summary + alert_log) and retry next run, without failing
the whole workflow hourly for one bad recipient/channel.
"""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import alerts, api, notify, pipeline, user_store  # noqa: E402


def _summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("## Deadline alerts\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")


def _fail(lines, message):
    lines.append(message)
    print(f"::error::{message}")
    _summary(lines)
    return 1


def _events(now):
    """(next_gw, next_deadline, last_gw, last_deadline) from the FPL bootstrap."""
    rows = []
    for event in api.fetch_bootstrap().get("events") or []:
        raw = event.get("deadline_time")
        if not raw:
            continue
        deadline = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        rows.append((int(event["id"]), deadline))
    rows.sort(key=lambda r: r[1])
    upcoming = [r for r in rows if r[1] > now]
    passed = [r for r in rows if r[1] <= now]
    nxt = upcoming[0] if upcoming else (None, None)
    last = passed[-1] if passed else (None, None)
    return nxt[0], nxt[1], last[0], last[1]


def main() -> int:
    lines = []
    if not os.environ.get("DATABASE_URL"):
        return _fail(lines, "DATABASE_URL is not set; alerts cannot run. "
                            "Add the secret (the same Postgres database the app uses).")
    try:
        all_users = user_store.alert_users()
    except Exception as exc:
        return _fail(lines, f"Could not load alert users: {exc}")
    if not all_users:
        lines.append("No users have alerts switched on; nothing to send.")
        print(lines[-1])
        _summary(lines)
        return 0
    if not notify.alert_channels():
        return _fail(lines, f"{len(all_users)} user(s) opted in but no email (SMTP_*) "
                            "or WhatsApp (TWILIO_*) channel is configured.")
    users = [u for u in all_users if notify.channel_ready(u["to"])]
    unready = len(all_users) - len(users)
    if unready:
        lines.append(f"{unready} opted-in user(s) have no ready channel for their destination.")
        print(f"::warning::{lines[-1]}")
    now = datetime.now(timezone.utc)
    url = os.environ.get("APP_URL", "")
    try:
        next_gw, next_deadline, last_gw, last_deadline = _events(now)
    except Exception as exc:
        return _fail(lines, f"Could not load FPL deadlines: {exc}")
    if next_deadline is not None:
        hours = (next_deadline - now).total_seconds() / 3600.0
        if alerts.due_kind(hours):
            try:
                out = pipeline.load_model()
            except Exception as exc:
                return _fail(lines, f"Deadline alert due for GW{next_gw} but model load failed: {exc}")
            lines += alerts.run(out, users, notify.deliver_alert, now=now, url=url)
        else:
            lines.append(f"No deadline alert due for GW{next_gw} ({hours:.1f}h left).")
    if last_deadline is not None:
        lines += alerts.run_reveal(last_gw, last_deadline, users,
                                   notify.deliver_alert, now=now, url=url)
    for line in lines:
        print(line)
    _summary(lines)
    failed = [line for line in lines if "failed" in line]
    if failed or unready:
        print(f"::error::{len(failed)} alert send(s) failed; see alert_log for detail. "
              "Failed alerts retry on the next run.")
        # Per-recipient failures are logged above (::error::/summary/alert_log);
        # failing the whole workflow hourly for one recipient only spams.
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
