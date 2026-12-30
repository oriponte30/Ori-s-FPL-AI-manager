"""End-to-end flows through the real Streamlit script against the synthetic FPL world (no network)."""
import os

import pytest
from streamlit.testing.v1 import AppTest

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")




def _restore_shared_test_account():
    """A few tests mutate the shared, persistent test account (e.g. unlinking its team) — and since
    `ss.user` IS `fake_env.TEST_USER` (same object, passed by reference), that mutation also corrupts the
    in-memory dataclass itself, not just the DB row. Reset both, to a fixed constant rather than to
    `TEST_USER.team_id` (which may already be the corrupted value), so the suite isn't order-dependent."""
    import tests.fake_env as fake_env
    from core import auth as auth_core, config as C
    fake_env.TEST_USER.team_id = C.DEFAULT_TEAM_ID
    auth_core.set_team_id(fake_env.TEST_USER.id, C.DEFAULT_TEAM_ID)


@pytest.fixture()
def at():
    """An AppTest already signed in as the test account, with its linked team loaded — mirrors the old
    pre-auth fixture for every test that isn't specifically exercising login/signup."""
    import tests.fake_env as fake_env
    _restore_shared_test_account()
    t = _app()
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    return t


@pytest.fixture()
def at_signed_out():
    """An AppTest at the login/signup screen, nobody signed in yet."""
    _restore_shared_test_account()
    t = _app()
    t.run()
    assert not t.exception, t.exception
    return t


def click(t, label_part):
    for b in t.button:
        if label_part in (b.label or "") or label_part in (b.key or ""):
            b.click().run()
            assert not t.exception, t.exception
            return
    raise AssertionError(f"no button {label_part}")


def click_key(t, key):
    """Like click(), but an exact key match — for keys like 'cbtn_pitch_slot1' that are substrings of others

    (e.g. 'cbtn_pitch_slot12')."""
    for b in t.button:
        if b.key == key:
            b.click().run()
            assert not t.exception, t.exception
            return
    raise AssertionError(f"no button with key {key}")


def go(t, page):
    t.session_state["page"] = page
    t.run()
    assert not t.exception, t.exception


def test_first_load_shows_squad(at):
    assert at.session_state["squad"] is not None and len(at.session_state["squad"].ids) == 15
    assert any("cbtn_pitch_" in (b.key or "") for b in at.button)


def _app(timeout=60):
    # No query params: a bare signed-out visit is the original login screen.
    t = AppTest.from_file(SCRIPT, default_timeout=timeout)
    return t


def test_profile_sell_market_sign(at):
    sq = at.session_state["squad"]
    pid = next(i for i in sq.ids if sq.info[i]["order"] == 5)
    click(at, f"cbtn_pitch_{pid}")
    assert at.session_state["selected"] == pid
    click(at, "Transfer out")
    assert len(at.session_state["squad"].ids) == 14
    assert at.session_state["squad"].vacancies


def test_swap_mode(at):
    sq = at.session_state["squad"]
    a = next(i for i in sq.ids if sq.info[i]["order"] == 5)
    click(at, f"cbtn_pitch_{a}")
    click(at, "Swap (bench")
    assert at.session_state["mode"] == "swap"


def test_pages_render(at):
    from ui import actions
    for page in (actions.PAGE_LAB, actions.PAGE_DB, actions.PAGE_SLEEP, actions.PAGE_SQUAD, actions.PAGE_PROOF, actions.PAGE_LEAGUE):
        go(at, page)


def test_ai_lab_run_and_apply(at):
    from ui import actions
    go(at, actions.PAGE_LAB)
    run = [b for b in at.button if "Run" in (b.label or "") or "Optimi" in (b.label or "")]
    assert run, [b.label for b in at.button]
    run[0].click().run()
    assert not at.exception, at.exception
    apply_ = [b for b in at.button if "Apply" in (b.label or "")]
    if apply_:
        apply_[0].click().run()
        assert not at.exception, at.exception
        assert len(at.session_state["squad"].ids) == 15


def test_sidebar_settings_do_not_crash(at):
    at.session_state["half_life"] = 3.0
    at.session_state["horizon"] = 2
    at.run()
    assert not at.exception, at.exception


def test_full_transfer_flow_sell_then_sign(at):
    sq = at.session_state["squad"]
    pid = next(i for i in sq.ids if sq.info[i]["order"] == 5)
    click(at, f"cbtn_pitch_{pid}")
    click(at, "Transfer out")
    slot = [b for b in at.button if "_slot" in (b.key or "")]
    assert slot
    slot[0].click().run()                        # empty slot opens the market for that position
    assert at.session_state["view"] == "market"
    keys = [b.key for b in at.button if (b.key or "").startswith("cbtn_mkt_")]
    assert keys
    signed = False
    for k in keys[:15]:
        [b for b in at.button if b.key == k][0].click().run()
        assert not at.exception, at.exception
        sign = [b for b in at.button if "Sign" in (b.label or "") or "Transfer in" in (b.label or "")]
        if sign and not sign[0].proto.disabled:
            sign[0].click().run()
            assert not at.exception, at.exception
            signed = True
            break
        click(at, "Close") if any("Close" in (b.label or "") for b in at.button) else None
        if at.session_state["view"] != "market":
            at.session_state["view"] = "market"
            at.run()
    assert signed, "no affordable candidate could be signed"
    assert len(at.session_state["squad"].ids) == 15


def test_gatekeeper_panel_and_default_approvals(at):
    from ui import actions
    go(at, actions.PAGE_LAB)
    [b for b in at.button if "Run Full AI" in (b.label or "")][0].click().run()
    assert not at.exception, at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "class='verdict" in md
    boxes = [c for c in at.checkbox if (c.key or "").startswith("approve_")]
    assert boxes
    verdict_exec = "THIS WEEK" in md or "MAKE " in md
    assert any(c.value for c in boxes) == verdict_exec or not verdict_exec   # Roll -> nothing pre-ticked


def test_gatekeeper_can_be_switched_off(at):
    from ui import actions
    at.session_state["gate_enabled"] = False
    go(at, actions.PAGE_LAB)
    [b for b in at.button if "Run Full AI" in (b.label or "")][0].click().run()
    assert not at.exception, at.exception
    assert "Why the engine decided this" not in " ".join(m.value for m in at.markdown)
    boxes = [c for c in at.checkbox if (c.key or "").startswith("approve_")]
    assert boxes and all(c.value for c in boxes)             # old behaviour: everything pre-approved


def test_gate_settings_change_rerenders(at):
    from ui import actions
    at.session_state["ft_input"] = 2                          # not at the 5-FT cap, so the "good enough" bar applies
    go(at, actions.PAGE_LAB)
    [b for b in at.button if "Run Full AI" in (b.label or "")][0].click().run()
    before = {c.key for c in at.checkbox if (c.key or "").startswith("approve_")}
    assert "MAKE" in " ".join(m.value for m in at.markdown)
    at.session_state["gate_min_gain"] = 30.0                  # nothing clears a 30 xP bar -> the engine must roll
    at.session_state["gate_horizon"] = 2
    at.run()
    assert not at.exception, at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "ROLL — MAKE NO TRANSFERS THIS WEEK" in md
    after = {c.key for c in at.checkbox if (c.key or "").startswith("approve_")}
    assert after and after != before                           # checkboxes reset to the engine's new defaults
    assert not any(c.value for c in at.checkbox if (c.key or "").startswith("approve_"))

# =============================================================================================================
# Email authentication: the gate itself, signup, login, and the account panel
# =============================================================================================================
def test_signed_out_shows_login_screen_not_the_app(at_signed_out):
    t = at_signed_out
    assert t.session_state["user"] is None
    tabs = [getattr(e, "label", None) for e in t.tabs]
    assert "Log in" in tabs and "Sign up" in tabs
    assert not any("cbtn_pitch_" in (b.key or "") for b in t.button)   # the squad pitch never renders while signed out


def test_signup_creates_account_and_loads_app(at_signed_out):
    # a form's fields only commit to session_state when the submit button is clicked in the SAME run() — an
    # intermediate run() between .input() calls discards the form's uncommitted edits (Streamlit form semantics).
    t = at_signed_out
    t.text_input(key="signup_email").input("newfan@example.com")
    t.text_input(key="signup_password").input("brandnewpass1")
    t.text_input(key="signup_password2").input("brandnewpass1")
    t.text_input(key="signup_team_id").input("2783195")
    [b for b in t.button if b.key == "FormSubmitter:signup_form-Create account"][0].click()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"] is not None and t.session_state["user"].email == "newfan@example.com"
    assert t.session_state["squad"] is not None and len(t.session_state["squad"].ids) == 15


def test_signup_rejects_mismatched_passwords():
    t = _app()
    t.run()
    t.text_input(key="signup_email").input("mismatch@example.com")
    t.text_input(key="signup_password").input("passwordone")
    t.text_input(key="signup_password2").input("passwordtwo")
    [b for b in t.button if b.key == "FormSubmitter:signup_form-Create account"][0].click()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"] is None
    assert "match" in " ".join(e.value for e in t.error).lower()


def test_signup_duplicate_email_shows_error(at_signed_out):
    import tests.fake_env as fake_env
    t = at_signed_out
    t.text_input(key="signup_email").input(fake_env.TEST_EMAIL)
    t.text_input(key="signup_password").input("anotherpassword1")
    t.text_input(key="signup_password2").input("anotherpassword1")
    [b for b in t.button if b.key == "FormSubmitter:signup_form-Create account"][0].click()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"] is None
    assert "already exists" in " ".join(e.value for e in t.error)


def test_login_wrong_password_shows_error(at_signed_out):
    import tests.fake_env as fake_env
    t = at_signed_out
    t.text_input(key="login_email").input(fake_env.TEST_EMAIL)
    t.text_input(key="login_password").input("totally-wrong")
    [b for b in t.button if b.key == "FormSubmitter:login_form-Log in"][0].click()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"] is None
    assert "Incorrect" in " ".join(e.value for e in t.error)


def test_login_with_phone_number(at_signed_out):
    from core import auth
    auth.create_user("phoneuser@example.com", "phonepass123", None, "050 111 2222")
    t = at_signed_out
    t.text_input(key="login_email").input("050-111-2222")
    t.text_input(key="login_password").input("phonepass123")
    [b for b in t.button if b.key == "FormSubmitter:login_form-Log in"][0].click()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"] is not None and t.session_state["user"].email == "phoneuser@example.com"


def test_code_login_screen_hidden_until_a_sender_is_set_up(at_signed_out):
    assert not any("code_ident_login" in (e.key or "") for e in at_signed_out.text_input)
    assert any("isn't switched on yet" in c.value for c in at_signed_out.caption)


def test_code_login_flow_in_the_ui():
    import re
    from core import auth, notify
    notify.TEST_OUTBOX = []
    try:
        auth.create_user("codeuser@example.com", "codepass1234", None)
        t = _app()
        t.run()
        t.text_input(key="code_ident_login").input("codeuser@example.com")
        [b for b in t.button if b.key == "FormSubmitter:code_request_login-Send me a code"][0].click()
        t.run()
        assert not t.exception, t.exception
        body = notify.TEST_OUTBOX[-1][2]
        code = re.search(r"\b\d{6}\b", body).group()
        t.text_input(key="code_value_login").input(code)
        [b for b in t.button if b.key == "FormSubmitter:code_verify_login-Log in with code"][0].click()
        t.run()
        assert not t.exception, t.exception
        assert t.session_state["user"] is not None and t.session_state["user"].email == "codeuser@example.com"
    finally:
        notify.TEST_OUTBOX = None


def test_login_success_loads_linked_team(at_signed_out):
    import tests.fake_env as fake_env
    t = at_signed_out
    t.text_input(key="login_email").input(fake_env.TEST_EMAIL)
    t.text_input(key="login_password").input(fake_env.TEST_PASSWORD)
    [b for b in t.button if b.key == "FormSubmitter:login_form-Log in"][0].click()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"].email == fake_env.TEST_EMAIL
    assert t.session_state["squad"] is not None and len(t.session_state["squad"].ids) == 15


def test_log_out_returns_to_login_screen_and_clears_squad(at):
    click(at, "🚪 Log out")
    assert at.session_state["user"] is None and at.session_state["squad"] is None
    tabs = [getattr(e, "label", None) for e in at.tabs]
    assert "Log in" in tabs


def test_account_panel_can_relink_team(at):
    at.text_input(key="account_team_id").input("999999").run()
    click(at, "💾 Save")
    assert not at.exception, at.exception
    assert at.session_state["user"].team_id == "999999"
    assert at.session_state["squad"] is not None          # fake API ignores the id and still returns a squad


def test_account_panel_can_unlink_team(at):
    at.text_input(key="account_team_id").input("").run()
    click(at, "💾 Save")
    assert not at.exception, at.exception
    assert at.session_state["user"].team_id is None
    assert at.session_state["squad"] is None
    assert "Add your FPL Team ID" in " ".join(e.value for e in at.info)


def test_two_accounts_keep_separate_linked_teams():
    _restore_shared_test_account()
    from core import auth as auth_core
    try:
        u2 = auth_core.create_user("second@example.com", "secondpassword")
    except auth_core.AuthError:
        u2 = auth_core.get_user_by_email("second@example.com")
    assert u2.team_id is None
    import tests.fake_env as fake_env
    assert auth_core.get_user_by_email(fake_env.TEST_EMAIL).team_id == "2783195"


def _run_lab(at):
    from ui import actions
    go(at, actions.PAGE_LAB)
    [b for b in at.button if "Run Full AI" in (b.label or "")][0].click().run()
    assert not at.exception, at.exception


def _boxes(at):
    return [c for c in at.checkbox if (c.key or "").startswith("approve_")]


def test_ai_lab_approve_all_and_reject_all(at):
    _run_lab(at)
    if not _boxes(at):
        pytest.skip("synthetic world proposed no transfers")
    click(at, "appr_all_")
    assert all(c.value for c in _boxes(at))
    click(at, "rej_all_")
    assert not any(c.value for c in _boxes(at))
    one = _boxes(at)[0]
    one.check().run()                                     # every move can also be approved on its own
    assert not at.exception, at.exception
    assert _boxes(at)[0].value and not all(c.value for c in _boxes(at)[1:])


def test_ai_lab_lists_each_move_as_out_arrow_in(at):
    _run_lab(at)
    if not _boxes(at):
        pytest.skip("synthetic world proposed no transfers")
    html = " ".join(m.value for m in at.markdown)
    assert html.count("<span class='tag'>OUT</span>") == html.count("<span class='tag'>IN</span>") == len(_boxes(at))
    assert html.count("➜") >= len(_boxes(at))


def test_ai_lab_over_budget_team_shows_red_banner_and_blocks_apply(at):
    _run_lab(at)
    if not _boxes(at):
        pytest.skip("synthetic world proposed no transfers")
    click(at, "appr_all_")
    plan = at.session_state["ai_plan"]
    plan["base_bank"] = -80.0                               # the squad is suddenly £80m short
    at.session_state["squad"].bank = -80.0                  # (the page discards a plan if the bank moved)
    at.run()
    assert not at.exception, at.exception
    assert any("NOT LEGAL" in e.value for e in at.error)
    apply_ = [b for b in at.button if "Apply to My Squad" in (b.label or "")]
    assert apply_ and apply_[0].disabled


# ------------------------------------------------------------------ building a squad with no FPL team ID
@pytest.fixture()
def at_no_team():
    """An AppTest signed in as an account with no FPL team linked — the "build from scratch" starting point."""
    import tests.fake_env as fake_env
    t = _app()
    t.session_state["user"] = fake_env.NOTEAM_USER
    t.session_state["team_id_input"] = ""                # mirrors what log_in() sets for a user with no team linked
    t.run()
    assert not t.exception, t.exception
    return t


def test_no_team_shows_build_option_instead_of_a_squad(at_no_team):
    assert at_no_team.session_state["squad"] is None
    assert any("Build a team here" in (b.label or "") for b in at_no_team.button)


def test_build_a_team_here_starts_an_empty_draft(at_no_team):
    click(at_no_team, "Build a team here")
    sq = at_no_team.session_state["squad"]
    assert sq is not None and sq.ids == [] and len(sq.vacancies) == 15 and sq.bank == 100.0
    assert at_no_team.session_state["is_draft"] is True
    assert any("Auto-build with AI" in (b.label or "") for b in at_no_team.button)


def test_auto_build_drafts_a_legal_complete_squad(at_no_team):
    click(at_no_team, "Build a team here")
    click(at_no_team, "Auto-build with AI")
    sq = at_no_team.session_state["squad"]
    assert len(sq.ids) == 15 and not sq.vacancies
    assert sq.bank >= -1e-9
    assert sq.transfers_made() == 0                      # a fresh draft isn't counted as 15 real transfers
    assert not any("Auto-build with AI" in (b.label or "") for b in at_no_team.button)


def _first_affordable_market_pid(t):
    """Open the market for whatever position/slot is current, restricted to affordable players, and return
    the id of the first one shown (or None if nothing in the synthetic world fits)."""
    t.session_state["mk_aff"] = True
    t.run()
    assert not t.exception, t.exception
    for b in t.button:
        if (b.key or "").startswith("cbtn_mkt_"):
            return int(b.key.rsplit("_", 1)[1])
    return None


def test_manual_slot_click_opens_market_for_that_position(at_no_team):
    click(at_no_team, "Build a team here")
    sq = at_no_team.session_state["squad"]
    vac = sq.vacancies[0]
    click_key(at_no_team, f"cbtn_pitch_slot{vac['order']}")
    assert at_no_team.session_state["view"] == "market"
    assert at_no_team.session_state["market_pos"] == vac["pos"]
    # the market only lists players of that position, each with a "Sign" offer one profile-click away
    pid = _first_affordable_market_pid(at_no_team)
    assert pid is not None, "synthetic world has no affordable candidate for the first slot"
    click_key(at_no_team, f"cbtn_mkt_{pid}")
    click(at_no_team, "➕ Sign")
    sq = at_no_team.session_state["squad"]
    assert len(sq.ids) == 1 and len(sq.vacancies) == 14
    assert at_no_team.session_state["is_draft"] is True


def test_full_manual_draft_resets_transfer_baseline(at_no_team):
    click(at_no_team, "Build a team here")
    sq = at_no_team.session_state["squad"]
    guard = 0
    while sq.vacancies:
        guard += 1
        assert guard <= 30, "did not converge on a complete squad"
        on_market = at_no_team.session_state["view"] == "market"
        cur_pos = at_no_team.session_state.get("market_pos")
        # signing stays on the market for the same position while another vacancy of it remains (handy for
        # drafting two of the same position back to back) — only navigate back to the pitch once it's empty
        if not on_market or not any(v["pos"] == cur_pos for v in sq.vacancies):
            if on_market:
                click(at_no_team, "⬅️ Back to pitch")
            vac = sq.vacancies[0]
            click_key(at_no_team, f"cbtn_pitch_slot{vac['order']}")
        pid = _first_affordable_market_pid(at_no_team)
        if pid is None:
            pytest.skip("synthetic world has no affordable candidate left for this slot")
        click_key(at_no_team, f"cbtn_mkt_{pid}")
        click(at_no_team, "➕ Sign")
        sq = at_no_team.session_state["squad"]
    assert len(sq.ids) == 15 and not sq.vacancies
    assert sq.baseline_ids == sq.ids
    assert sq.transfers_made() == 0                       # a hand-built draft isn't counted as 15 real transfers


# ------------------------------------------------------------------ recovery code, change password, delete account
def _sign_up(t, email, password="brandnewpass1"):
    t.text_input(key="signup_email").input(email)
    t.text_input(key="signup_password").input(password)
    t.text_input(key="signup_password2").input(password)
    [b for b in t.button if b.key == "FormSubmitter:signup_form-Create account"][0].click()
    t.run()
    assert not t.exception, t.exception


def _submit(t, form, label):
    [b for b in t.button if b.key == f"FormSubmitter:{form}-{label}"][0].click()
    t.run()
    assert not t.exception, t.exception


def test_signup_shows_one_time_recovery_code_then_dismisses(at_signed_out):
    t = at_signed_out
    _sign_up(t, "codefan@example.com")
    code = t.session_state["recovery_notice"]
    assert code and len(code.replace("-", "")) == 16
    assert any(code in c.value for c in t.code)                      # actually displayed on the page
    click(t, "I've saved it")
    assert t.session_state["recovery_notice"] is None
    assert not any(code in c.value for c in t.code)                  # and gone: it can't be shown again


def test_forgot_password_flow_resets_and_issues_new_code(at_signed_out):
    t = at_signed_out
    _sign_up(t, "forgetful@example.com", "originalpass1")
    code = t.session_state["recovery_notice"]
    click(t, "🚪 Log out")
    t.text_input(key="forgot_email").input("forgetful@example.com")
    t.text_input(key="forgot_code").input(code)
    t.text_input(key="forgot_password").input("replacement99")
    t.text_input(key="forgot_password2").input("replacement99")
    _submit(t, "forgot_form", "Reset password")
    new_code = t.session_state["reset_result"]
    assert new_code and new_code != code
    t.text_input(key="login_email").input("forgetful@example.com")
    t.text_input(key="login_password").input("replacement99")
    _submit(t, "login_form", "Log in")
    assert t.session_state["user"] is not None


def test_forgot_password_wrong_code_shows_generic_error(at_signed_out):
    import tests.fake_env as fake_env
    t = at_signed_out
    t.text_input(key="forgot_email").input(fake_env.TEST_EMAIL)
    t.text_input(key="forgot_code").input("AAAA-AAAA-AAAA-AAAA")
    t.text_input(key="forgot_password").input("replacement99")
    t.text_input(key="forgot_password2").input("replacement99")
    _submit(t, "forgot_form", "Reset password")
    assert "Incorrect email/phone or recovery code" in " ".join(e.value for e in t.error)
    assert t.session_state["reset_result"] is None


def test_change_password_from_account_panel(at_signed_out):
    t = at_signed_out
    _sign_up(t, "changer@example.com", "firstpassword1")
    t.text_input(key="cp_current").input("firstpassword1")
    t.text_input(key="cp_new").input("secondpassword2")
    t.text_input(key="cp_new2").input("secondpassword2")
    _submit(t, "change_password_form", "Change password")
    from core import auth as auth_core
    assert auth_core.authenticate("changer@example.com", "secondpassword2")
    t.text_input(key="cp_current").input("wrong-current")
    t.text_input(key="cp_new").input("thirdpassword3")
    t.text_input(key="cp_new2").input("thirdpassword3")
    _submit(t, "change_password_form", "Change password")
    assert "current password is incorrect" in " ".join(e.value for e in t.error)


def test_generate_new_recovery_code_from_account_panel(at_signed_out):
    t = at_signed_out
    _sign_up(t, "regen@example.com")
    first = t.session_state["recovery_notice"]
    click(t, "I've saved it")
    click(t, "Generate new recovery code")
    second = t.session_state["recovery_notice"]
    assert second and second != first


def test_delete_account_needs_the_password_and_logs_out(at_signed_out):
    from core import auth as auth_core
    t = at_signed_out
    _sign_up(t, "leaver@example.com", "leavingpass1")
    t.text_input(key="del_password").input("not-my-password")
    _submit(t, "delete_account_form", "Delete my account")
    assert t.session_state["user"] is not None                       # wrong password: nothing happens
    assert "Incorrect password" in " ".join(e.value for e in t.error)
    t.text_input(key="del_password").input("leavingpass1")
    _submit(t, "delete_account_form", "Delete my account")
    assert t.session_state["user"] is None
    assert auth_core.get_user_by_email("leaver@example.com") is None


# ---- stay logged in --------------------------------------------------------------------------------------------------
def test_login_creates_a_session_and_queues_the_cookie(at_signed_out):
    import tests.fake_env as fake_env
    from core import auth as auth_core
    t = at_signed_out
    t.text_input(key="login_email").input(fake_env.TEST_EMAIL)
    t.text_input(key="login_password").input(fake_env.TEST_PASSWORD)
    _submit(t, "login_form", "Log in")
    token = t.session_state["session_token"]
    assert token and auth_core.user_from_session(token).id == fake_env.TEST_USER.id


def test_a_valid_cookie_signs_the_browser_straight_in(monkeypatch):
    import tests.fake_env as fake_env
    from core import auth as auth_core
    from ui import session_cookie
    _restore_shared_test_account()
    token = auth_core.create_session(fake_env.TEST_USER.id)
    monkeypatch.setattr(session_cookie, "read", lambda: token)
    t = _app()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"].email == fake_env.TEST_EMAIL
    assert not any(b.key == "FormSubmitter:login_form-Log in" for b in t.button)


def test_an_invalid_cookie_still_shows_the_login_screen(monkeypatch):
    from ui import session_cookie
    monkeypatch.setattr(session_cookie, "read", lambda: "garbage-token")
    t = _app()
    t.run()
    assert not t.exception, t.exception
    assert t.session_state["user"] is None
    assert any(b.key == "FormSubmitter:login_form-Log in" for b in t.button)


def test_logging_out_revokes_the_session(monkeypatch):
    import tests.fake_env as fake_env
    from core import auth as auth_core
    from ui import session_cookie
    _restore_shared_test_account()
    token = auth_core.create_session(fake_env.TEST_USER.id)
    monkeypatch.setattr(session_cookie, "read", lambda: token)
    t = _app()
    t.run()
    click(t, "Log out")
    assert auth_core.user_from_session(token) is None


def test_lab_moves_are_clickable_and_pitch_keeps_its_green_style(at):
    _run_lab(at)
    if not _boxes(at):
        pytest.skip("synthetic world proposed no transfers")
    n = len(_boxes(at))
    assert sum(1 for b in at.button if (b.key or "").startswith("cbtn_tr_")) == 2 * n      # name + photo open the profile
    from ui.styles import APP_CSS
    assert '[class*="st-key-pitch"]' in APP_CSS and '[class*="st-key-bench"]' in APP_CSS     # preview pitch is green too


def test_phone_nudge_lets_an_email_only_account_add_a_phone_and_then_log_in_with_it(at_signed_out):
    from core import auth as auth_core
    user = auth_core.create_user("nudge-me@example.com", "a-good-password1")
    t = _app()
    t.session_state["user"] = user
    t.run()
    assert not t.exception, t.exception
    assert "Add your phone number" in " ".join(m.value for m in t.markdown)
    t.text_input(key="nudge_phone").set_value("054 777 1234")
    t.button(key="nudge_save").click().run()
    assert not t.exception, t.exception
    assert auth_core.get_user_by_identifier("0547771234").email == "nudge-me@example.com"
    assert "Add your phone number" not in " ".join(m.value for m in t.markdown)     # prompt is gone for good
    assert auth_core.authenticate("054 777 1234", "a-good-password1").id == user.id


def test_phone_nudge_can_be_dismissed_and_is_not_shown_without_need():
    from core import auth as auth_core
    user = auth_core.create_user("nudge-skip@example.com", "a-good-password1")
    t = _app()
    t.session_state["user"] = user
    t.run()
    t.button(key="nudge_hide").click().run()
    assert "Add your phone number" not in " ".join(m.value for m in t.markdown)


def test_google_button_is_hidden_until_it_is_configured(at_signed_out):
    assert not [b for b in at_signed_out.button if b.key == "google_login"]


def test_signed_out_proof_and_league_links_show_login():
    # Proof/Bot League live inside the site: signed-out deep links get the
    # login screen, not the proof/league page and not a landing page.
    for param in ("proof", "league"):
        t = _app()
        t.query_params[param] = "1"
        t.run()
        assert not t.exception, t.exception
        tabs = [getattr(e, "label", None) for e in t.tabs]
        assert "Log in" in tabs and "Sign up" in tabs, (param, tabs)


def test_signed_in_proof_and_league_deep_links_still_work(at):
    for param in ("proof", "league"):
        at.query_params[param] = "1"
        at.run()
        assert not at.exception, at.exception
        del at.query_params[param]
