"""Admin analytics panel (sidebar, signed-in admins only).

The Phase 4 public landing entry was removed at Ori's request: signed-out
visitors get the original login screen, and proof / Bot League are in-app
pages after sign-in. The analytics summary that lived alongside the landing
page is kept here so admin reporting stays intact.
"""
import streamlit as st
from core import retention


def admin_summary_panel(user) -> None:
    """Analytics summary, visible only to ADMIN_EMAILS allowlist members."""
    allowlist = None
    try:
        allowlist = st.secrets.get("ADMIN_EMAILS")
    except Exception:
        allowlist = None
    if not retention.is_admin(getattr(user, "email", None), allowlist):
        return
    with st.expander("📊 Analytics (admin)"):
        try:
            rows = retention.analytics_summary()
        except Exception as exc:
            st.warning(f"Analytics unavailable: {exc}")
            return
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.caption("Event counts only — no emails, IPs or third-party trackers.")
