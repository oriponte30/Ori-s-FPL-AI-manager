"""The signed-out screen (log in / sign up) and the account panel in the sidebar."""
from __future__ import annotations

import streamlit as st

from core import auth

from . import actions
from .components import wide_button


def auth_gate() -> bool:
    """Renders the login/signup screen if nobody is signed in. Returns True once a user IS signed in."""
    ss = st.session_state
    if ss.user is not None:
        return True

    st.markdown(
        "<div style='max-width:420px;margin:48px auto 0;text-align:center;'>"
        "<h1 style='margin-bottom:4px;'>⚽ Ori's Elite AI FPL Manager</h1>"
        "<p style='color:#7f8c8d;'>Sign in to load your team automatically every time.</p></div>",
        unsafe_allow_html=True)
    _, col, _ = st.columns([1, 1.3, 1])
    with col:
        with st.container(border=True):
            tabs = st.tabs(["Log in", "Sign up"])
            with tabs[0]:
                _login_form()
            with tabs[1]:
                _signup_form()
    return False


def _login_form():
    ss = st.session_state
    with st.form("login_form"):
        email = st.text_input("Email", key="login_email")
        pw = st.text_input("Password", type="password", key="login_password")
        submitted = st.form_submit_button("Log in", type="primary", width="stretch")
    if submitted:
        actions.log_in(email, pw)
    if ss.auth_error and ss.auth_error[0] == "login":
        st.error(ss.auth_error[1])


def _signup_form():
    ss = st.session_state
    with st.form("signup_form"):
        email = st.text_input("Email", key="signup_email")
        pw = st.text_input("Password", type="password", key="signup_password",
                           help=f"At least {auth.MIN_PASSWORD} characters.")
        pw2 = st.text_input("Confirm password", type="password", key="signup_password2")
        team_id = st.text_input("Your FPL Team ID (optional — add it now or later)", key="signup_team_id",
                                help="The number in the URL of your FPL 'Points' page: "
                                     "fantasy.premierleague.com/entry/<ID>/…")
        submitted = st.form_submit_button("Create account", type="primary", width="stretch")
    if submitted:
        if pw != pw2:
            ss.auth_error = ("signup", "Passwords don't match.")
        else:
            actions.sign_up(email, pw, team_id)
    if ss.auth_error and ss.auth_error[0] == "signup":
        st.error(ss.auth_error[1])


def account_panel():
    """Sidebar block for a signed-in user: who they are, their linked team, log out."""
    ss = st.session_state
    with st.expander(f"👤 {ss.user.email}", expanded=False):
        st.text_input("Linked FPL Team ID", value=ss.user.team_id or "", key="account_team_id",
                      help="Changing this updates the team this account loads from now on.")
        c1, c2 = st.columns(2)
        with c1:
            wide_button("💾 Save", on_click=actions.update_linked_team)
        with c2:
            wide_button("🚪 Log out", on_click=actions.log_out)
        if ss.auth_error and ss.auth_error[0] == "account":
            st.error(ss.auth_error[1])
