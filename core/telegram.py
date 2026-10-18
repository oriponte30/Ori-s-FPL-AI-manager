"""Telegram alerts through a free bot (https://core.telegram.org/bots). Settings come from environment variables
(Streamlit secrets are also visible as environment variables):

    TELEGRAM_BOT_TOKEN   the token BotFather gives you
    TELEGRAM_BOT_NAME    the bot's username without the @ (shown to users so they know whom to message)
"""
from __future__ import annotations

import hashlib
import hmac
import os

import requests


class TelegramError(RuntimeError):
    """A message safe to show to the user."""


TEST_OUTBOX: list | None = None          # tests: a list that collects (chat_id, text) instead of calling Telegram
TEST_UPDATES: list | None = None         # tests: fake getUpdates results


def configured() -> bool:
    return TEST_OUTBOX is not None or bool(os.environ.get("TELEGRAM_BOT_TOKEN"))


def bot_name() -> str:
    return (os.environ.get("TELEGRAM_BOT_NAME") or "").lstrip("@")


def link_code(user_id: int) -> str:
    """A stable code only this server can produce for this account (so nobody can link someone else's account)."""
    key = (os.environ.get("TELEGRAM_BOT_TOKEN") or "test-key").encode()
    return "FPL-" + hmac.new(key, f"tg-link:{int(user_id)}".encode(), hashlib.sha256).hexdigest()[:8].upper()


def _call(method: str, **params):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise TelegramError("Telegram isn't set up on this site yet.")
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=params, timeout=15)
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise TelegramError("Couldn't reach Telegram. Try again in a moment.") from e
    if not data.get("ok"):
        raise TelegramError("Telegram refused the request. Check the bot token and that you started the chat.")
    return data["result"]


def send(chat_id: str, text: str) -> None:
    if TEST_OUTBOX is not None:
        TEST_OUTBOX.append((str(chat_id), text))
        return
    _call("sendMessage", chat_id=str(chat_id), text=text[:4000], disable_web_page_preview=True)


def find_chat_for_code(code: str) -> str | None:
    """Look through the bot's recent messages for one containing `code`; returns that chat's id."""
    updates = TEST_UPDATES if TEST_UPDATES is not None else _call("getUpdates", limit=100, timeout=0)
    code = code.strip().upper()
    for u in reversed(updates or []):
        m = u.get("message") or {}
        if code in str(m.get("text", "")).upper():
            return str((m.get("chat") or {}).get("id"))
    return None
