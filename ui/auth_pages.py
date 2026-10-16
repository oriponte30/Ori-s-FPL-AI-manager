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
            tabs = st.tabs(["Log in", "Sign up", "Forgot password"])
            with tabs[0]:
                _login_form()
            with tabs[1]:
                _signup_form()
            with tabs[2]:
                _forgot_form()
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


def _forgot_form():
    ss = st.session_state
    st.caption("Enter the email you signed up with and the recovery code you were shown (and told to save) when "
               "you created the account.")
    with st.form("forgot_form"):
        email = st.text_input("Email", key="forgot_email")
        code = st.text_input("Recovery code", key="forgot_code", placeholder="XXXX-XXXX-XXXX-XXXX")
        pw = st.text_input("New password", type="password", key="forgot_password",
                           help=f"At least {auth.MIN_PASSWORD} characters.")
        pw2 = st.text_input("Confirm new password", type="password", key="forgot_password2")
        submitted = st.form_submit_button("Reset password", type="primary", width="stretch")
    if submitted:
        actions.reset_password(email, code, pw, pw2)
    if ss.auth_error and ss.auth_error[0] == "forgot":
        st.error(ss.auth_error[1])
    elif ss.reset_result:
        st.success("Password changed — you can log in now. Your old recovery code no longer works; "
                   "here is the new one. **Save it somewhere safe.**")
        st.code(ss.reset_result, language=None)
    st.caption("No code? Ask whoever runs this site to reset it for you.")


def recovery_notice():
    """One-time banner with the recovery code. Shown after sign-up (or after generating a new one); the code is
    never stored in plain text, so this is the only time it can be seen."""
    ss = st.session_state
    if not ss.recovery_notice:
        return
    with st.container(border=True):
        st.markdown("#### 🔑 Your recovery code")
        st.write("If you ever forget your password, this code is the **only** way to get back in. "
                 "It is shown **once** — write it down or save it in a password manager now.")
        st.code(ss.recovery_notice, language=None)
        wide_button("✅ I've saved it", on_click=actions.dismiss_recovery_notice, type="primary")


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
    with st.expander("🔐 Password & recovery", expanded=False):
        with st.form("change_password_form", clear_on_submit=True):
            cur = st.text_input("Current password", type="password", key="cp_current")
            new = st.text_input("New password", type="password", key="cp_new")
            new2 = st.text_input("Confirm new password", type="password", key="cp_new2")
            if st.form_submit_button("Change password", width="stretch"):
                actions.change_password(cur, new, new2)
        if ss.auth_error and ss.auth_error[0] == "security":
            st.error(ss.auth_error[1])
        st.caption("Recovery code: " + ("set." if auth.has_recovery_code(ss.user.id) else "**not set yet.**")
                   + " Generating a new one replaces the old one.")
        wide_button("🔑 Generate new recovery code", on_click=actions.new_recovery_code)
    with st.expander("🗑️ Delete account", expanded=False):
        st.caption("Permanently removes your account and linked team. This can't be undone.")
        with st.form("delete_account_form"):
            pw = st.text_input("Confirm with your password", type="password", key="del_password")
            if st.form_submit_button("Delete my account", width="stretch"):
                actions.delete_account(pw)
        if ss.auth_error and ss.auth_error[0] == "delete":
            st.error(ss.auth_error[1])
