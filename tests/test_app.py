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
    t = AppTest.from_file(SCRIPT, default_timeout=60)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    return t


@pytest.fixture()
def at_signed_out():
    """An AppTest at the login/signup screen, nobody signed in yet."""
    _restore_shared_test_account()
    t = AppTest.from_file(SCRIPT, default_timeout=60)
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


def go(t, page):
    t.session_state["page"] = page
    t.run()
    assert not t.exception, t.exception


def test_first_load_shows_squad(at):
    assert at.session_state["squad"] is not None and len(at.session_state["squad"].ids) == 15
    assert any("cbtn_pitch_" in (b.key or "") for b in at.button)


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
    for page in (actions.PAGE_LAB, actions.PAGE_DB, actions.PAGE_SLEEP, actions.PAGE_SQUAD):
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
    keys = [b.key for b in at.button if (b.key or "").startswith("cbtn_") and "pitch" not in b.key]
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
    assert "Engine verdict" in md
    boxes = [c for c in at.checkbox if (c.key or "").startswith("approve_")]
    assert boxes
    verdict_exec = "EXECUTE" in md
    assert any(c.value for c in boxes) == verdict_exec or not verdict_exec   # Roll -> nothing pre-ticked


def test_gatekeeper_can_be_switched_off(at):
    from ui import actions
    at.session_state["gate_enabled"] = False
    go(at, actions.PAGE_LAB)
    [b for b in at.button if "Run Full AI" in (b.label or "")][0].click().run()
    assert not at.exception, at.exception
    assert "Engine verdict" not in " ".join(m.value for m in at.markdown)
    boxes = [c for c in at.checkbox if (c.key or "").startswith("approve_")]
    assert boxes and all(c.value for c in boxes)             # old behaviour: everything pre-approved


def test_gate_settings_change_rerenders(at):
    from ui import actions
    at.session_state["ft_input"] = 2                          # not at the 5-FT cap, so the "good enough" bar applies
    go(at, actions.PAGE_LAB)
    [b for b in at.button if "Run Full AI" in (b.label or "")][0].click().run()
    before = {c.key for c in at.checkbox if (c.key or "").startswith("approve_")}
    assert "Engine verdict: EXECUTE" in " ".join(m.value for m in at.markdown)
    at.session_state["gate_min_gain"] = 30.0                  # nothing clears a 30 xP bar -> the engine must roll
    at.session_state["gate_horizon"] = 2
    at.run()
    assert not at.exception, at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "Engine verdict: ROLL" in md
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
    t = AppTest.from_file(SCRIPT, default_timeout=60)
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
    assert html.count("<b>OUT</b>") == html.count("<b>IN</b>") == len(_boxes(at))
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
