"""
Ori's AI FPL manager  -  v3

Run with:   streamlit run app.py

Optional:   put your cleaned_players*.csv season files next to this file (or in ./data). Name them with the
            season year (e.g. cleaned_players_2024-25.csv) so the newest season counts most.

Layout
  core/   framework-free logic: API client, xP model, optimiser, squad rules (unit-tested)
  ui/     Streamlit layer: styles, cards, pages, callbacks
"""
from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

st.set_page_config(page_title="Ori's AI FPL manager", layout="wide", page_icon="⚽")

from core import api  # noqa: E402
from core import config as C  # noqa: E402
from core.model import safe_xp  # noqa: E402
from core.squad import Squad  # noqa: E402
from core import auth as auth_core, retention  # noqa: E402
from ui import actions, ai_page, chip_editor, data, extra_pages, admin_panel, pages, planner_pages, league_page, proof_page, session_cookie, shot_page  # noqa: E402
from ui.auth_pages import account_panel, auth_gate, phone_nudge, recovery_notice  # noqa: E402
from ui.components import header, wide_button  # noqa: E402
from ui.styles import APP_CSS, DARK_CSS, PHONE_CSS  # noqa: E402


def _score_map(players) -> dict:
    """{player id: reliability-adjusted xP}, rebuilt only when the model frame is a new object (not on every click)."""
    ss = st.session_state
    hit = ss.get("_score_cache")
    if hit is not None and hit[0] is players:
        return hit[1]
    m = dict(zip(players.index, safe_xp(players, 0)))
    ss["_score_cache"] = (players, m)
    return m


def deadline_text(out) -> str:
    d = out.deadline
    if d is None or str(d) == "NaT":
        return ""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(getattr(st.context, "timezone", None) or "UTC")
    except Exception:
        tz = timezone.utc
    local = d.astimezone(tz)
    secs = (d - datetime.now(timezone.utc)).total_seconds()
    left = ""
    if secs > 0:
        days, rem = divmod(int(secs), 86400)
        left = f" · in {days}d {rem // 3600}h" if days else f" · in {rem // 3600}h {(rem % 3600) // 60}m"
    else:
        left = " · deadline passed"
    return f"Deadline {local:%a %d %b, %H:%M}{left}"


def sidebar(out, players):
    ss = st.session_state
    with st.sidebar:
        st.toggle("🌙 Dark mode", key="dark")
        st.toggle("📱 Phone mode", key="phone", help="Lists instead of tables and a layout made for small screens. Switched on automatically on phones.")
        st.header("⚙️ Team settings")
        account_panel(); admin_panel.admin_summary_panel(ss.user)
        if ss.sync_error:
            st.error(ss.sync_error)
        sq = ss.squad
        st.number_input("Free transfers left", 0, C.MAX_FREE_TRANSFERS, key="ft_input",
                        help="Estimated from your transfer history; check the FPL site and correct it if needed.")
        info = ss.get("sync_info")
        if ss.team_id_input:
            if info and sq is not None and not ss.is_draft:
                st.caption(f"🔄 Team {info['tid']} read from FPL at {datetime.fromtimestamp(info['at']):%H:%M} · base GW{info['base_gw']} + "
                           f"{info['applied']} transfer(s) since · FPL lists {info['n_transfers']} transfers in total"
                           + (f" (latest for GW{info['last_event']})" if info.get("last_event") else "") + f" · next GW{info['next_gw']}")
                if info.get("upcoming"):
                    st.caption(f"GW{info['next_gw']} picks from FPL: {info['upcoming']}")
                nm = players["web_name"].to_dict()
                rec = " · ".join(f"GW{e} {t[5:10]} {nm.get(o, o)}→{nm.get(i, i)}" for e, t, o, i in info.get("recent", []))
                if rec:
                    st.caption("Last transfers FPL lists: " + rec)
            elif ss.is_draft:
                st.caption("✏️ You're on a draft squad (built here or from a screenshot), not your real FPL team.")
            else:
                st.caption(f"Team {ss.team_id_input} hasn't been read from FPL yet.")
            st.button("🔄 Sync my real team now", on_click=actions.sync_team, width="stretch", key="sync_now")
        if sq is not None:
            st.caption(f"Estimate: {sq.free_left} free" + (f" ({sq.already_made} already made this week)" if sq.already_made else ""))
        ss.horizon = min(ss.horizon, out.horizon)
        st.slider("Planning horizon (gameweeks)", 1, out.horizon, key="horizon",
                  help="How many upcoming gameweeks the AI plans over. 1 = this week only; 3 balances this week and the next few.")
        st.number_input("Minimum squad value (£m)", 80.0, 120.0, step=0.5, key="min_value",
                        help="Stops the AI from hoarding money in the bank.")
        with st.expander("Advanced model settings"):
            st.slider("Recent-form emphasis (half-life, GWs)", 2.0, 20.0, step=1.0, key="half_life",
                      help="A match this many gameweeks ago counts half as much as the latest one. "
                           "Lower = recent form matters more; higher = more season-long.")
        c1, c2 = st.columns(2)
        with c1:
            st.button("↩️ Reset", on_click=actions.reset_squad, width="stretch", disabled=sq is None,
                      help="Undo all changes and go back to your real squad.")
        with c2:
            st.button("♻️ Refresh", on_click=actions.refresh_data, width="stretch",
                      help="Re-download the latest FPL data.")
        f = out.flags
        bits = [f"Model built {datetime.fromtimestamp(out.built_at):%H:%M}",
                f"{f['n_live_gws']} gameweeks of form data"]
        if f["hist_matched"]:
            bits.append(f"past-season priors for {f['hist_matched']} players")
        st.caption(" · ".join(bits))


def main():
    st.markdown(APP_CSS, unsafe_allow_html=True)
    if st.session_state.get("dark"):
        st.markdown(DARK_CSS, unsafe_allow_html=True)
    if "phone" not in st.session_state:                # first visit: switch Phone mode on when the browser is a phone
        try:
            ua = str(st.context.headers.get("User-Agent", "")).lower()
        except Exception:                                # noqa: BLE001
            ua = ""
        st.session_state.phone = any(k in ua for k in ("iphone", "android", "mobile", "ipod"))
    if st.session_state.get("phone"):
        st.markdown(PHONE_CSS, unsafe_allow_html=True)
    auth_core.init_db()
    actions.init_state()
    ss = st.session_state
    actions.restore_session()                        # a returning browser with a valid cookie skips the login screen
    session_cookie.flush()                           # sends a queued "remember me" / "forget me" to the browser
    if not auth_gate():                              # shows the login/signup screen until someone is signed in
        return
    # Proof and Bot League are in-app pages (nav below). The ?proof=1 and
    # ?league=1 deep links still work, but only after sign-in -- a signed-out
    # visit always gets the login screen first.
    if proof_page.is_proof_request(st.query_params):
        proof_page.proof_page()
        return
    if league_page.is_league_request(st.query_params):
        league_page.league_page()
        return
    retention.record_weekly_return(ss, getattr(ss.user, 'id', None)); recovery_notice()                                # one-time recovery code, right after sign-up
    if not ss.observe:
        phone_nudge()                                # one line asking accounts without a phone number to add one

    try:
        with st.spinner("Loading Premier League data…"):
            out = data.get_model()
    except api.ApiError as e:
        st.error(f"Couldn't load the Premier League data: {e}")
        st.button("Try again", on_click=data.clear_model)
        return
    players = out.df

    if ss.squad is None and ss.loaded_id is None and ss.team_id_input:
        actions.sync_team()                         # first visit this session: load the account's linked team
    else:
        actions.sync_if_stale()                     # later: follow real-life transfers (auto, or via the banner)
    if ss.get("real_changed"):
        b1, b2 = st.columns([4, 1], vertical_alignment="center")
        b1.info("Your real FPL team changed (transfers, captain or chip). You have unsaved what-if edits here, so nothing was overwritten.", icon="🔄")
        b2.button("Use my real team", on_click=actions.sync_team, width="stretch")
    if ss.flash:
        msg, icon = ss.flash
        ss.flash = None
        st.toast(msg, icon=icon)

    if ss.observe:                                  # looking at someone else's squad: view-only, no tabs, no sidebar
        for k in ("phone", "dark", "league_pick", "league_manual", "season_tab", "league_cache", "wi_mode", "wi_q", "wi_gw_w"):
            if k in ss:
                ss[k] = ss[k]                       # keep the widgets' values so "Return" lands where you left
        if ss.selected is not None and ss.selected in players.index:
            pages.profile_page(ss.selected, out, players)
        else:
            extra_pages.observer_page(out, players)
        return

    sidebar(out, players)
    out = data.get_model()                          # the model may have been rebuilt by the sidebar settings
    players = out.df
    ss.score = _score_map(players)      # reliability-adjusted: lineup & captain agree with the optimiser
    sq: Squad | None = ss.squad
    if sq is not None:
        sq.attach(players)
        ss.squad = sq

    if out.stale:
        st.warning("⚠️ The FPL servers can't be reached, so you're seeing saved data. Use ♻️ Refresh to retry.")
    if ss.get("chip_edit") and ss.chip_edit["draft"] is not sq:
        ss.chip_edit = None                         # the squad was reloaded or cleared: nothing left to edit
    if sq is not None and not ss.get("chip_edit"):
        header(out.next_gw, deadline_text(out), sq, players, sq.hit_cost(ss.ft_input), ss.ft_input)

    if ss.selected is not None:
        keep = ("season_tab", "league_pick", "league_manual", "wi_mode", "wi_q", "wi_gw_w") + (("page",) if ss.profile_ro else ())
        for k in keep:
            if k in ss:
                ss[k] = ss[k]                       # a profile hides the page; keep its choices for the way back
    # ---- overlays: player profile, transfer market --------------------------------------------------------
    if ss.selected is not None and ss.selected in players.index:
        pages.profile_page(ss.selected, out, players)
        return
    if ss.view == "market" and sq is not None:
        pages.market_page(out, players)
        return

    if ss.get("chip_edit"):                         # editing a Free Hit / Wildcard team: the My Squad pitch on a copy of the squad
        chip_editor.edit_screen(out, players)
        return

    # ---- main pages (only the active one renders, so every click is fast) ------------------------------
    labels = [actions.PAGE_AI, actions.PAGE_FIX, actions.PAGE_PRICE, actions.PAGE_DB, actions.PAGE_SLEEP, actions.PAGE_PROOF, actions.PAGE_LEAGUE]
    if sq is not None:
        labels = [actions.PAGE_SQUAD, actions.PAGE_LAB, actions.PAGE_CHIPS, actions.PAGE_PLAN, actions.PAGE_SEASON] + labels
    else:
        c1, c2 = st.columns([3, 1.3])
        with c1:
            st.info("👈 Add your FPL Team ID in the account panel in the sidebar to load your real squad — "
                    "or build a brand-new one below, no FPL account needed. You can browse players meanwhile either way.")
        with c2:
            wide_button("🏗️ Build a team here", on_click=actions.start_draft_squad)
        shot_page.panel(out, players, expanded=True)
    if ss.page not in labels:
        ss.page = labels[0]
    with st.container(key="nav"):
        try:
            st.segmented_control("Page", labels, key="page", label_visibility="collapsed", width="stretch")
        except (AttributeError, TypeError):             # older Streamlit
            st.radio("Page", labels, horizontal=True, key="page", label_visibility="collapsed")
    if ss.page not in labels:                           # segmented control can be deselected
        ss.page = labels[0]

    page = ss.page
    if page == actions.PAGE_SQUAD:
        pages.squad_page(out, players, ss.horizon)
    elif page == actions.PAGE_LAB:
        pages.lab_page(out, players)
    elif page == actions.PAGE_FIX:
        planner_pages.fixtures_page(out, players)
    elif page == actions.PAGE_CHIPS:
        planner_pages.chip_page(out, players)
    elif page == actions.PAGE_PRICE:
        planner_pages.price_page(out, players)
    elif page == actions.PAGE_PROOF:
        proof_page.proof_page()
    elif page == actions.PAGE_LEAGUE:
        league_page.league_page()
    elif page == actions.PAGE_AI:
        ai_page.ai_page(out, players)
    elif page == actions.PAGE_PLAN:
        extra_pages.planner_page(out, players)
    elif page == actions.PAGE_SEASON:
        extra_pages.season_page(out, players)
    elif page == actions.PAGE_DB:
        extra_pages.players_page(out, players)
    else:
        pages.sleepers_page(out, players)


def footer():
    st.markdown("<div style='text-align:center;color:#95a5a6;font-size:12px;margin:32px 0 8px;'>"
                "Unofficial fan project. Not affiliated with, endorsed or sponsored by the Premier League or Fantasy "
                "Premier League. Predictions are estimates, not guarantees.</div>", unsafe_allow_html=True)


main()
footer()
