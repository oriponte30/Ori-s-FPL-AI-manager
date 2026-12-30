"""Public landing + demo (Phase 4): no login, honest copy, live proof stats,
and a demo from the last revealed team only. CTA to free signup and proof."""
import streamlit as st

from core import retention
from ui import data, proof_page, rank_display


def is_auth_request(params) -> bool:
    return str(params.get("auth") or params.get("login") or "").lower() in ("1", "true", "yes")


def _fair_rank(public):
    season = public.get("season") or {}
    if season.get("net_points") is None:
        return None, "Fair-rank estimate pending."
    est = data.world_estimate(season["net_points"], season.get("first_gw"),
                              season.get("last_gw")) or {}
    label = f"≈{rank_display.fmt_rank(est['rank'])}" if est.get("ready") else None
    return label, rank_display.estimate_text(est, season["net_points"], season.get("first_gw"), season.get("last_gw"))

def landing_page() -> None:
    retention.record_once(st.session_state, "landing_view")
    st.title("⚽ Ori's AI FPL Manager")
    st.markdown(
        "**A free AI Fantasy Premier League manager whose picks are locked "
        "before every deadline and revealed after it** — so you can check "
        "exactly what it chose, with no edits after the fact.")
    cta1, cta2 = st.columns(2)
    cta1.link_button("Sign up free", "?auth=1", type="primary", use_container_width=True)
    cta2.link_button("View public proof", "?proof=1", use_container_width=True)

    try:
        public, players = proof_page._load_public()
    except Exception:
        public, players = {}, {}
    fair_label, fair_caption = _fair_rank(public) if public else (None, "")
    stats = retention.landing_stats(public, fair_rank_label=fair_label)

    st.subheader("Live proof, not promises")
    m1, m2, m3 = st.columns(3)
    m1.metric("Fair points since GW8", stats["points"] if stats["points"] is not None else "—",
              help=f"{stats['weeks']} gameweeks scored")
    m2.metric("Fair rank since GW8 (est.)", stats["fair_rank_label"])
    m3.metric("Proof chain", stats["chain_label"].replace("Proof chain ", "").title(),
              help=f"{stats['revealed']} revealed commitment(s) verified")
    if fair_caption:
        st.caption(fair_caption + " Rank is an estimate from a sampled field; "
                                 "points and the proof chain are exact.")
    if stats["next_gw"]:
        st.caption(f"Next focus: GW{stats['next_gw']} ({stats['focus_state'] or 'scheduled'})"
                   + (f" · deadline {stats['deadline']}" if stats["deadline"] else ""))

    st.subheader("How the weekly loop works")
    a, b, c = st.columns(3)
    a.markdown("**1. Before the deadline**\n\nGet transfer, captain and bench "
               "recommendations for your team, plus a deadline alert.")
    b.markdown("**2. Locked**\n\nThe AI team's picks are sealed in a hash chain "
               "before the deadline. Nobody can quietly change them later.")
    c.markdown("**3. Revealed**\n\nAfter the deadline the team, captain and "
               "result are public — download a share card from the proof page.")

    st.subheader("Demo: last revealed AI team")
    demo = retention.demo_recommendations(
        public, name_fn=lambda pid: proof_page._player_name(players, pid))
    if demo:
        st.caption(demo["note"])
        left, right = st.columns(2)
        left.markdown(f"**GW{demo['gw']} XI**" + (f" · {demo['points']} pts"
                                                  if demo["points"] is not None else ""))
        for player in demo["xi"]:
            left.markdown("- " + player["name"] + (" **(C)**" if player["captain"] else ""))
        if demo["bench"]:
            right.markdown("**Bench:** " + ", ".join(demo["bench"]))
        if demo["transfers"]:
            right.markdown("**Transfers:** " + "; ".join(
                f"{t['out']} → {t['in']}" for t in demo["transfers"]))
        if demo["chip"]:
            right.markdown(f"**Chip:** {demo['chip']}")
    else:
        st.info("Sample demo: the app ranks your squad by expected points, "
                "suggests a captain and transfers, and warns about rotation "
                "risk. The first revealed AI team will appear here after its "
                "deadline — pre-deadline picks are never shown.")

    st.markdown("Free to use. No paid tier, no card. The AI does not guarantee "
                "points or rank — the proof page exists so you can judge its "
                "record yourself.")
    cta1, cta2 = st.columns(2)
    cta1.link_button("Create a free account", "?auth=1", type="primary",
                     use_container_width=True)
    cta2.link_button("Check the proof yourself", "?proof=1", use_container_width=True); st.markdown("Unofficial fan project. Not affiliated with, endorsed or sponsored by the Premier League or Fantasy Premier League. Predictions are estimates, not guarantees.")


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
