"""The signed-out screen (log in / sign up) and the account panel in the sidebar."""
from __future__ import annotations

import streamlit as st

from core import auth

from . import actions, extra_pages
from .components import wide_button


_LOGIN_CSS = """<style>
.login-hero { max-width:460px; margin:40px auto 8px; text-align:center; font-family:'Segoe UI',Tahoma,sans-serif; }
.login-hero h1 { font-size:2.1rem; font-weight:900; margin:0 0 6px; color:#e74c3c; line-height:1.15; }
.login-hero p { color:#5d6d7e; margin:0; font-size:15px; }
.or-line { display:flex; align-items:center; gap:10px; color:#95a5a6; font-size:12px; font-weight:800; letter-spacing:1px; margin:10px 0; }
.or-line::before, .or-line::after { content:""; flex:1; height:1px; background:#dfe6e9; }
</style>"""

_CHANNEL_LABEL = {"email": "📧 Email", "sms": "💬 Text message"}


def _mask(identifier: str) -> str:
    ident = (identifier or "").strip()
    if "@" in ident:
        name, _, dom = ident.partition("@")
        return (name[:1] + "***@" + dom)
    return "***" + ident[-3:] if len(ident) > 3 else ident


def google_available() -> bool:
    """'Continue with Google' appears only once the site owner has added an [auth] section to the Streamlit secrets."""
    try:
        import authlib  # noqa: F401
        return "auth" in st.secrets
    except Exception:                                # noqa: BLE001
        return False


def _google_signed_in_email() -> str | None:
    try:
        u = st.user
        if u.is_logged_in and u.get("email") and u.get("email_verified", True):
            return str(u.email)
    except Exception:                                # noqa: BLE001
        pass
    return None


def auth_gate() -> bool:
    """Renders the login/signup screen if nobody is signed in. Returns True once a user IS signed in."""
    ss = st.session_state
    if ss.user is not None:
        return True
    if google_available():
        email = _google_signed_in_email()
        if email:
            actions.log_in_with_google(email)        # reruns the script on success
            if ss.user is not None:
                return True

    st.markdown(_LOGIN_CSS + "<div class='login-hero'>"
                "<h1>⚽ Ori's AI FPL manager</h1>"
                "<p>Sign in to load your team automatically every time.</p></div>",
                unsafe_allow_html=True)
    _, col, _ = st.columns([1, 1.3, 1])
    with col:
        with st.container(border=True):
            if google_available():
                st.button("Continue with Google", on_click=st.login, icon=":material/login:", type="primary",
                          width="stretch", key="google_login",
                          help="One tap - no password. Works with the email you already signed up with.")
                st.markdown("<div class='or-line'>OR USE A PASSWORD</div>", unsafe_allow_html=True)
            tabs = st.tabs(["Log in", "Sign up", "Forgot password"])
            with tabs[0]:
                _login_form()
            with tabs[1]:
                _signup_form()
            with tabs[2]:
                _forgot_form()
    return False


def _code_request_form(purpose: str):
    """Step 1 of a code flow: who are you, and where should the code go?"""
    channels = auth.code_channels()
    with st.form(f"code_request_{purpose}"):
        ident = st.text_input("Email or phone number", key=f"code_ident_{purpose}")
        channel = (st.radio("Send the code by", channels, format_func=_CHANNEL_LABEL.get, horizontal=True,
                            key=f"code_channel_{purpose}") if len(channels) > 1 else channels[0])
        sent = st.form_submit_button("Send me a code", width="stretch")
    if sent:
        actions.send_login_code(ident, channel, purpose)
        st.rerun()


def _login_form():
    ss = st.session_state
    with st.form("login_form"):
        ident = st.text_input("Email or phone number", key="login_email")
        pw = st.text_input("Password", type="password", key="login_password")
        submitted = st.form_submit_button("Log in", type="primary", width="stretch")
    if submitted:
        actions.log_in(ident, pw)
    if ss.auth_error and ss.auth_error[0] == "login":
        st.error(ss.auth_error[1])
    st.caption("📱 Signed up with just an email? Log in with it once, then add your phone number and you can use that "
               "from then on.")

    st.markdown("<div class='or-line'>OR</div>", unsafe_allow_html=True)
    if not auth.code_channels():
        st.caption("📩 Signing in with a code (email or text) isn't switched on yet — the site owner can enable it in the "
                   "site settings. Meanwhile, use your password.")
        return
    pend = ss.otp_pending if ss.otp_pending and ss.otp_pending.get("purpose") == "login" else None
    if pend is None:
        st.markdown("**Get a one-time code**")
        _code_request_form("login")
        if ss.auth_error and ss.auth_error[0] == "login":
            pass
        return
    st.success(f"We sent a 6-digit code to {_mask(pend['identifier'])}. It works for {auth.CODE_MINUTES} minutes.")
    with st.form("code_verify_login"):
        code = st.text_input("Your code", key="code_value_login", max_chars=8, placeholder="123456")
        go = st.form_submit_button("Log in with code", type="primary", width="stretch")
    if go:
        actions.log_in_with_code(code)
    st.button("Use a different email / number", on_click=actions.cancel_login_code, key="code_cancel_login")


def _signup_form():
    ss = st.session_state
    with st.form("signup_form"):
        email = st.text_input("Email", key="signup_email")
        phone = st.text_input("Phone number (optional)", key="signup_phone", placeholder="054 123 4567 or +972 54 123 4567",
                              help="Lets you log in with your number and receive sign-in codes by text.")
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
            actions.sign_up(email, pw, team_id, phone)
    if ss.auth_error and ss.auth_error[0] == "signup":
        st.error(ss.auth_error[1])


def _forgot_form():
    ss = st.session_state
    if ss.reset_result == "done":
        st.success("Password changed — you can log in now.")
    channels = auth.code_channels()
    method = "Recovery code"
    if channels:
        method = st.radio("How do you want to reset it?", ["Recovery code", "A code sent to me"], horizontal=True,
                          key="forgot_method")
    if method == "Recovery code":
        _forgot_with_recovery_code()
        return
    pend = ss.otp_pending if ss.otp_pending and ss.otp_pending.get("purpose") == "forgot" else None
    if pend is None:
        _code_request_form("forgot")
        if ss.auth_error and ss.auth_error[0] == "forgot":
            st.error(ss.auth_error[1])
        return
    st.success(f"We sent a 6-digit code to {_mask(pend['identifier'])}.")
    with st.form("forgot_otp_form"):
        code = st.text_input("Your code", key="forgot_otp_code", max_chars=8, placeholder="123456")
        pw = st.text_input("New password", type="password", key="forgot_otp_pw", help=f"At least {auth.MIN_PASSWORD} characters.")
        pw2 = st.text_input("Confirm new password", type="password", key="forgot_otp_pw2")
        go = st.form_submit_button("Reset password", type="primary", width="stretch")
    if go:
        actions.reset_with_code(code, pw, pw2)
        st.rerun()
    if ss.auth_error and ss.auth_error[0] == "forgot":
        st.error(ss.auth_error[1])
    st.button("Use a different email / number", on_click=actions.cancel_login_code, key="code_cancel_forgot")


def _forgot_with_recovery_code():
    ss = st.session_state
    st.caption("Enter the email or phone you signed up with and the recovery code you were shown (and told to save) when "
               "you created the account.")
    with st.form("forgot_form"):
        email = st.text_input("Email or phone number", key="forgot_email")
        code = st.text_input("Recovery code", key="forgot_code", placeholder="XXXX-XXXX-XXXX-XXXX")
        pw = st.text_input("New password", type="password", key="forgot_password",
                           help=f"At least {auth.MIN_PASSWORD} characters.")
        pw2 = st.text_input("Confirm new password", type="password", key="forgot_password2")
        submitted = st.form_submit_button("Reset password", type="primary", width="stretch")
    if submitted:
        actions.reset_password(email, code, pw, pw2)
    if ss.auth_error and ss.auth_error[0] == "forgot":
        st.error(ss.auth_error[1])
    elif ss.reset_result and ss.reset_result != "done":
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


def phone_nudge():
    """A slim one-line prompt for signed-in accounts that have no phone number yet."""
    ss = st.session_state
    if ss.user is None or ss.user.phone or ss.phone_nudge_hidden:
        return
    with st.container(border=True, key="phone_nudge"):
        st.markdown("**📱 Add your phone number** - then you can log in with it instead of your email.")
        c1, c2, c3 = st.columns([3, 1, 1], vertical_alignment="bottom")
        c1.text_input("Phone number", key="nudge_phone", placeholder="054 123 4567 or +972 54 123 4567",
                      label_visibility="collapsed")
        with c2:
            wide_button("Save", on_click=actions.add_phone_now, key="nudge_save", type="primary")
        with c3:
            wide_button("Not now", on_click=actions.dismiss_phone_nudge, key="nudge_hide")
        if ss.auth_error and ss.auth_error[0] == "nudge":
            st.error(ss.auth_error[1])


def _has_recovery(uid: int) -> bool:
    """Looked up once per session (and again after a new code is generated), not on every rerun."""
    ss = st.session_state
    c = ss.get("_rec_cache")
    if c and c[0] == uid and not ss.get("_rec_dirty"):
        return c[1]
    v = auth.has_recovery_code(uid)
    ss["_rec_cache"], ss["_rec_dirty"] = (uid, v), False
    return v


def account_panel():
    """Sidebar block for a signed-in user: who they are, their linked team, log out."""
    ss = st.session_state
    with st.expander(f"👤 {ss.user.email}", expanded=False):
        st.text_input("Linked FPL Team ID", value=ss.user.team_id or "", key="account_team_id",
                      help="Changing this updates the team this account loads from now on.")
        st.text_input("Phone number", value=ss.user.phone or "", key="account_phone", placeholder="+972 54 123 4567",
                      help="Log in with it and (when enabled) receive sign-in codes by text. Leave empty to remove.")
        c1, c2 = st.columns(2)
        with c1:
            wide_button("💾 Save", on_click=actions.update_linked_team_and_phone)
        with c2:
            wide_button("🚪 Log out", on_click=actions.log_out)
        if ss.auth_error and ss.auth_error[0] == "account":
            st.error(ss.auth_error[1])
    extra_pages.alerts_panel()
    with st.expander("🔐 Password & recovery", expanded=False):
        with st.form("change_password_form", clear_on_submit=True):
            cur = st.text_input("Current password", type="password", key="cp_current")
            new = st.text_input("New password", type="password", key="cp_new")
            new2 = st.text_input("Confirm new password", type="password", key="cp_new2")
            if st.form_submit_button("Change password", width="stretch"):
                actions.change_password(cur, new, new2)
        if ss.auth_error and ss.auth_error[0] == "security":
            st.error(ss.auth_error[1])
        st.caption("Recovery code: " + ("set." if _has_recovery(ss.user.id) else "**not set yet.**")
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
