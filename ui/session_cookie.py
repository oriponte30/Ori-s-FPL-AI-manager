"""Stay signed in across page refreshes with a browser cookie holding a random session token.

Reading is server-side (st.context.cookies). Writing needs a tiny script that runs in the browser, so callers queue the
change (`queue_set` / `queue_clear`) and `flush()` renders it on the next run: a run that ends in st.rerun() would
otherwise never get the script to the browser. Every failure here is swallowed: without the cookie the app simply asks
for a login after a refresh, exactly as before.
"""
from __future__ import annotations

import json

import streamlit as st
import streamlit.components.v1 as components

COOKIE = "fpl_session"
DAYS = 30


def read() -> str | None:
    try:
        tok = st.context.cookies.get(COOKIE)
    except Exception:                                   # noqa: BLE001 - old Streamlit, no request context, tests...
        return None
    return tok if isinstance(tok, str) and tok else None


def queue_set(token: str) -> None:
    st.session_state.pending_cookie = ("set", token)


def queue_clear() -> None:
    st.session_state.pending_cookie = ("clear", "")


def flush() -> None:
    """Send any queued cookie change to the browser (renders an invisible script)."""
    ss = st.session_state
    pending = ss.get("pending_cookie")
    if not pending:
        return
    ss.pending_cookie = None
    action, token = pending
    value = json.dumps(token if action == "set" else "")
    age = DAYS * 86400 if action == "set" else 0
    components.html(
        f"<script>try{{var d=window.parent.document;var s=(window.parent.location.protocol==='https:')?'; Secure':'';"
        f"d.cookie='{COOKIE}='+encodeURIComponent({value})+'; path=/; max-age={age}; SameSite=Lax'+s;}}catch(e){{}}</script>",
        height=0)
