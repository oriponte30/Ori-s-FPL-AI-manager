"""Button callbacks and session state. Callbacks run *before* the script reruns, so every click costs one rerun."""
from __future__ import annotations

import pandas as pd
import time

import streamlit as st

from core import api, auth, optimizer, retention, team
from core.history import norm_name as norm
from core.lineup import best_lineup
from core.model import plan_scores, safe_xp
from core import config as C
from core.squad import Squad

from . import data, session_cookie

PAGE_SQUAD, PAGE_LAB, PAGE_DB, PAGE_SLEEP = "👕 My Squad", "🧪 AI Lab", "📖 Players", "💎 Sleepers"
PAGE_AI = "🏆 Beat the AI"
PAGE_FIX, PAGE_CHIPS, PAGE_PRICE = "📅 Fixtures", "🎯 Chips", "💰 Prices"
PAGE_PLAN, PAGE_SEASON = "🗓️ Planner", "📈 Season"
PAGE_PROOF = "🔐 Proof"
PAGE_LEAGUE = "🤖 Bot League"

DEFAULTS = dict(
    squad=None, score={}, page=PAGE_SQUAD, view=None, market_pos=None, selected=None, mode=None, swap_src=None,
    ai_plan=None, flash=None, sync_error=None, loaded_id=None, team_id_input=C.DEFAULT_TEAM_ID, ft_input=1,
    horizon=C.DEFAULT_HORIZON, half_life=C.DEFAULT_HALF_LIFE, min_value=96.0, db_limit=24, run_counter=0,
    gate_enabled=True, gate_horizon=C.GATE_HORIZON, gate_min_gain=C.GATE_MIN_GAIN, gate_flex=C.GATE_FLEX_BASE,
    user=None, auth_error=None, pending_cookie=None, session_token=None, is_draft=False, recovery_notice=None, reset_result=None,
    otp_pending=None, phone_nudge_hidden=False, plan_loaded=False, plan_snapshot=None, dark=False, alert_error=None, observe=None, profile_ro=None, wi=None, chip_edit=None, shot_res=None, shot_hash=None, shot_n=0,
)


def init_state():
    ss = st.session_state
    for k, v in DEFAULTS.items():
        if k not in ss:
            ss[k] = v if not isinstance(v, (dict, list)) else type(v)(v)
    qp = st.query_params.get("team")
    if qp and "team_from_url" not in ss:
        ss.team_from_url = True
        if str(qp).strip().isdigit():
            ss.team_id_input = str(qp).strip()


def set_approvals(keys, value: bool):
    """Tick or untick every transfer-approval checkbox at once (callback, so it runs before the page redraws)."""
    for k in keys:
        st.session_state[k] = bool(value)


# ---- accounts ------------------------------------------------------------------------------------------
def sign_up(email: str, password: str, team_id: str, phone: str = ""):
    ss = st.session_state
    try:
        user = auth.create_user(email, password, team_id, phone)
    except auth.AuthError as e:
        ss.auth_error = ("signup", str(e))
        return
    retention.record_event_safe("signup"); ss.user, ss.auth_error = user, None
    _start_session(user)
    ss.recovery_notice = auth.generate_recovery_code(user.id)     # shown once, right after sign-up
    ss.team_id_input = user.team_id or ""           # no demo team for a brand-new account with no team linked
    ss.loaded_id, ss.is_draft = None, False         # let the app's first-load sync pick it up
    flash(f"Welcome! Account created for {user.email}.")
    st.rerun()                                      # the login screen already started rendering this run; jump
                                                     # straight to the app instead of waiting for another click


def log_in(identifier: str, password: str):
    ss = st.session_state
    try:
        user = auth.authenticate(identifier, password)
    except auth.AuthError as e:
        ss.auth_error = ("login", str(e))
        return
    _finish_login(user)


def send_login_code(identifier: str, channel: str, purpose: str = "login"):
    """Send a one-time code (by email or text). The screen then asks for it."""
    ss = st.session_state
    try:
        auth.request_login_code(identifier, channel)
    except auth.AuthError as e:
        ss.auth_error = (purpose, str(e))
        return
    ss.auth_error = None
    ss.otp_pending = {"identifier": identifier.strip(), "channel": channel, "purpose": purpose}


def cancel_login_code():
    st.session_state.otp_pending = None


def log_in_with_code(code: str):
    ss = st.session_state
    pend = ss.otp_pending
    if not pend:
        return
    try:
        user = auth.verify_login_code(pend["identifier"], code)
    except auth.AuthError as e:
        ss.auth_error = ("login", str(e))
        return
    ss.otp_pending = None
    _finish_login(user)


def reset_with_code(code: str, new_password: str, confirm: str):
    ss = st.session_state
    pend = ss.otp_pending
    if not pend:
        return
    if new_password != confirm:
        ss.auth_error = ("forgot", "Passwords don't match.")
        return
    try:
        auth.reset_password_with_emailed_code(pend["identifier"], code, new_password)
    except auth.AuthError as e:
        ss.auth_error = ("forgot", str(e))
        return
    ss.otp_pending, ss.auth_error, ss.reset_result = None, None, "done"


def update_phone():
    ss = st.session_state
    try:
        ss.user.phone = auth.set_phone(ss.user.id, ss.get("account_phone", ""))
    except auth.AuthError as e:
        ss.auth_error = ("account", str(e))
        return
    ss.auth_error = None
    flash("Phone number saved." if ss.user.phone else "Phone number removed.")


def _finish_login(user):
    ss = st.session_state
    ss.user, ss.auth_error, ss.reset_result = user, None, None
    _start_session(user)
    ss.team_id_input = user.team_id or ""
    ss.loaded_id, ss.is_draft = None, False
    flash(f"Welcome back, {user.email}.")
    st.rerun()


def log_in_with_google(email: str):
    """Called once Google has confirmed who this is (st.user). Any existing account with that email is reused."""
    try:
        user = auth.get_or_create_user_by_email(email)
    except auth.AuthError as e:
        st.session_state.auth_error = ("login", str(e))
        return
    _finish_login(user)


def add_phone_now():
    """The one-line 'add your phone' prompt shown to accounts that have none."""
    ss = st.session_state
    try:
        phone = auth.set_phone(ss.user.id, ss.get("nudge_phone"))
    except auth.AuthError as e:
        ss.auth_error = ("nudge", str(e))
        return
    if not phone:
        ss.auth_error = ("nudge", "Enter a phone number, e.g. 054 123 4567.")
        return
    ss.user.phone, ss.auth_error = phone, None
    flash("Phone added - you can now log in with it.", "📱")


def dismiss_phone_nudge():
    st.session_state.phone_nudge_hidden = True


def _start_session(user):
    """Remember this browser for three months (cookie holds a random token; the database holds only its hash)."""
    ss = st.session_state
    try:
        ss.session_token = auth.create_session(user.id)
        session_cookie.queue_set(ss.session_token)
    except Exception:                                # noqa: BLE001 - staying logged in is a convenience, never a blocker
        ss.session_token = None


def restore_session() -> bool:
    """On a fresh page load (nobody signed in), sign in from the browser's cookie if it holds a valid token."""
    ss = st.session_state
    if ss.user is not None:
        return True
    token = session_cookie.read()
    try:
        user = auth.user_from_session(token)
    except Exception:                                # noqa: BLE001
        user = None
    if user is None:
        return False
    ss.user, ss.session_token = user, token
    ss.team_id_input = user.team_id or ""
    ss.loaded_id, ss.is_draft = None, False
    return True


def log_out():
    ss = st.session_state
    try:
        auth.end_session(ss.session_token)
    except Exception:                                # noqa: BLE001
        pass
    ss.session_token = None
    session_cookie.queue_clear()
    ss.user = None
    ss.squad = ss.ai_plan = ss.selected = ss.view = ss.mode = ss.loaded_id = None
    ss.team_id_input = C.DEFAULT_TEAM_ID
    ss.is_draft = False
    ss.recovery_notice = ss.reset_result = None
    flash("Logged out.", "👋")
    try:
        if st.user.is_logged_in:                     # also drop the Google sign-in, or the login screen would let it straight back in
            st.logout()
    except Exception:                                # noqa: BLE001 - Google sign-in isn't configured
        pass
    st.rerun()                                      # jump straight to the login screen instead of a half-torn-down app


def reset_password(email: str, code: str, new_password: str, confirm: str):
    """'Forgot password': recovery code + new password. On success shows the NEW recovery code on the same screen."""
    ss = st.session_state
    if new_password != confirm:
        ss.auth_error = ("forgot", "Passwords don't match.")
        return
    try:
        ss.reset_result = auth.reset_password_with_code(email, code, new_password)
    except auth.AuthError as e:
        ss.auth_error, ss.reset_result = ("forgot", str(e)), None
        return
    ss.auth_error = None


def dismiss_recovery_notice():
    st.session_state.recovery_notice = None


def new_recovery_code():
    ss = st.session_state
    ss.recovery_notice = auth.generate_recovery_code(ss.user.id)
    ss["_rec_dirty"] = True
    ss.auth_error = None


def change_password(current: str, new_password: str, confirm: str):
    ss = st.session_state
    if new_password != confirm:
        ss.auth_error = ("security", "New passwords don't match.")
        return
    try:
        auth.change_password(ss.user.id, current, new_password)
    except auth.AuthError as e:
        ss.auth_error = ("security", str(e))
        return
    ss.auth_error = None
    _start_session(ss.user)                          # other browsers were signed out; keep this one signed in
    flash("Password changed.", "🔑")


def delete_account(password: str):
    """Permanently delete the signed-in account (asks for the password first), then return to the login screen."""
    ss = st.session_state
    try:
        auth.verify_password(ss.user.id, password)
    except auth.AuthError as e:
        ss.auth_error = ("delete", str(e))
        return
    auth.delete_account(ss.user.id)
    ss.session_token = None
    session_cookie.queue_clear()
    ss.user = None
    ss.squad = ss.ai_plan = ss.selected = ss.view = ss.mode = ss.loaded_id = None
    ss.team_id_input = C.DEFAULT_TEAM_ID
    ss.is_draft, ss.auth_error, ss.recovery_notice, ss.reset_result = False, None, None, None
    flash("Your account has been deleted.", "🗑️")
    st.rerun()


def update_linked_team_and_phone():
    ss = st.session_state
    if (ss.get("account_phone") or "").strip() != (ss.user.phone or ""):
        update_phone()
        if ss.auth_error:
            return
    update_linked_team()


def update_linked_team():
    ss = st.session_state
    try:
        team_id = auth.set_team_id(ss.user.id, ss.account_team_id)
    except auth.AuthError as e:
        ss.auth_error = ("account", str(e))
        return
    ss.user.team_id = team_id
    ss.auth_error = None
    if not team_id:
        ss.squad = ss.ai_plan = ss.selected = ss.view = ss.mode = None
        ss.team_id_input = ss.loaded_id = None
        ss.is_draft = False
        flash("Linked team removed.")
        return
    ss.team_id_input = team_id
    ss.loaded_id, ss.is_draft = None, False
    sync_team()
    flash("Linked team updated.")


def flash(msg: str, icon: str = "✅"):
    st.session_state.flash = (msg, icon)


def players():
    return data.get_model().df


# ---- team loading -------------------------------------------------------------------------------------
def sync_team(preloaded: dict | None = None, quiet: bool = False):
    """Load the linked FPL team. `quiet` (background refresh): keep the page the user is on and skip the 'loaded' toast."""
    ss = st.session_state
    tid = str(ss.team_id_input).strip()
    ss.loaded_id, ss.is_draft = tid, False
    if not tid.isdigit():
        ss.sync_error = "Team ID must be a number (find it in the URL of your FPL 'Points' page)."
        return
    try:
        out = data.get_model()
        raw = preloaded or team.load_user_team(tid, out.df, out.next_gw)
        sq = Squad.from_team(raw, out.next_gw)
    except api.ApiError as e:
        ss.sync_error = str(e)
        return
    except Exception as e:  # unexpected payloads
        ss.sync_error = f"Could not load your team: {e}"
        return
    ss.squad, ss.sync_error = sq, None
    ss.real_sig, ss.real_changed, ss.synced_at = _sig(sq), False, time.time()
    ss.sync_info = {"tid": tid, "at": time.time(), "next_gw": out.next_gw, "base_gw": sq.picks_gw,
                    "n_transfers": raw.get("n_transfers"), "last_event": raw.get("last_transfer_event"), "applied": len(raw.get("applied", [])),
                    "upcoming": raw.get("upcoming"), "recent": raw.get("recent", [])}
    ss.ft_input = int(sq.free_left)
    ss.ai_plan = ss.view = ss.mode = None
    if quiet:
        return
    ss.selected = None
    ss.page = PAGE_SQUAD
    st.query_params["team"] = tid
    flash(f"Team {tid} loaded.")


def _sig(sq) -> tuple:
    """What the real FPL team looks like (players, order, captains, bank, chip): used to notice real-life changes."""
    info = tuple(sorted((int(i), int(v["order"]), bool(v["is_cap"]), bool(v["is_vice"])) for i, v in sq.info.items()))
    return (tuple(sorted(int(i) for i in sq.ids)), info, round(float(sq.bank), 1), sq.active_chip, sq.already_made)


def _edited(sq) -> bool:
    """True when the user has unsaved what-if changes on top of the loaded team."""
    s = sq._snapshot
    return (sorted(sq.ids) != sorted(s.get("ids", [])) or sq.info != s.get("info") or bool(sq.vacancies)
            or sq.active_chip != s.get("active_chip"))


def sync_if_stale(every: int = 120):
    """Re-read the linked FPL team every couple of minutes. Real-life transfers/captain/chip changes show up by themselves.

    Untouched squad -> replaced silently. Squad with the user's own what-if edits -> never overwritten; a banner offers it.
    """
    ss = st.session_state
    tid = str(ss.loaded_id or "")
    if ss.squad is None or ss.is_draft or not tid.isdigit() or ss.observe:
        return
    force = bool(ss.pop("force_sync", False))
    if not force and time.time() - float(ss.get("synced_at", 0) or 0) < every:
        return
    ss.synced_at = time.time()
    try:
        out = data.get_model()
        raw = data.real_team(tid, out.next_gw)
        fresh = Squad.from_team(raw, out.next_gw)
    except Exception:                                       # noqa: BLE001  (API hiccup: keep what we have, retry later)
        return
    if _sig(fresh) == ss.get("real_sig"):
        return
    if force or not _edited(ss.squad):
        sync_team(raw, quiet=True)
        if ss.squad is not None and not ss.sync_error:
            flash("Your team was updated from FPL.", "🔄")
    else:
        ss.real_changed = True


def start_draft_squad():
    """Start a brand-new squad from inside the app — no FPL team ID or real account needed to try it out."""
    ss = st.session_state
    ss.squad = Squad.new_draft()
    ss.ft_input = 1
    ss.ai_plan = ss.selected = ss.view = ss.mode = None
    ss.loaded_id, ss.is_draft = None, True
    ss.page = PAGE_SQUAD
    flash("New squad started — £100.0m to spend. Click ➕ on the pitch, or let the AI draft it for you.", "🏗️")


def apply_screenshot(bank_key: str):
    """Make the squad read from a screenshot (ss.shot_res) the working squad."""
    from core import screenshot
    ss = st.session_state
    res = ss.get("shot_res")
    if res is None or not res.ids:
        return
    sq = screenshot.to_squad(res, players(), float(ss.get(bank_key, 0.0)), like=ss.squad)
    ss.squad = sq
    ss.loaded_id, ss.is_draft = None, True                      # a picture has no transfer history: treat it as a fresh squad
    ss.ai_plan = ss.selected = ss.view = ss.mode = None
    ss.shot_res = ss.shot_hash = None
    ss.shot_n += 1                                              # clears the uploader
    ss.page = PAGE_SQUAD
    flash("Team imported from your screenshot." if res.complete else
          f"{len(res.ids)} players imported — click ➕ on the pitch to add the rest.", "📸")


def auto_build_squad(strategy: str = "Hybrid"):
    """One-click fill for a from-scratch squad: the AI drafts a full 15 within budget, keeping anything
    already picked by hand (locked, like a Wildcard that must also keep those players)."""
    ss = st.session_state
    sq = ss.squad
    p = players()
    plan = plan_scores(p, ss.horizon)
    xp1 = pd.Series(safe_xp(p, 0), index=p.index)
    res = optimizer.optimize(p, plan, xp1, bank=sq.bank, current_ids=sq.ids, selling=sq.selling,
                             free_transfers=0, chip="WC", strategy=strategy, locked=sq.ids or None,
                             min_value=ss.min_value)
    if res is None:
        flash("Couldn't fit a full squad in the budget — try again, or free up a manually picked player.", "❌")
        return
    bank = round(res.budget - sum(p.at[i, "now_cost"] for i in res.ids), 1)
    selling = {i: p.at[i, "now_cost"] for i in res.ids}
    sq.apply_plan(res.ids, res.info, bank, selling, None)
    sq.mark_as_baseline()
    ss.ft_input, ss.view, ss.page = 1, None, PAGE_SQUAD
    flash("AI drafted your squad — tweak anything you like, or head to the AI Lab.", "🤖")


def refresh_data():
    st.session_state.force_sync = True
    data.clear_model()
    st.cache_data.clear()
    flash("Fetching the latest FPL data…", "🔄")


def reset_squad():
    ss = st.session_state
    if ss.squad is not None:
        ss.squad.reset()
    ss.ai_plan = ss.mode = ss.selected = ss.view = None
    flash("Back to your real squad.", "↩️")


# ---- navigation -------------------------------------------------------------------------------------
def open_profile(pid: int):
    st.session_state.selected = int(pid)


def close_profile():
    st.session_state.selected = None
    st.session_state.profile_ro = None


def open_rival(entry: int, manager: str, team: str, rank, total, last, gw: int, chip, picks: list, me: bool = False):
    """Start viewing another manager's squad (read-only). Everything else in the app is hidden until close_rival()."""
    ss = st.session_state
    info = {int(p["element"]): {"order": int(p["position"]), "is_cap": bool(p.get("is_captain")), "is_vice": bool(p.get("is_vice_captain"))}
            for p in picks}
    ss.observe = {"entry": int(entry), "manager": manager, "team": team, "rank": rank, "total": total, "last": last,
                  "gw": int(gw), "chip": chip, "info": info, "me": bool(me)}
    ss.selected, ss.view, ss.mode = None, None, None


def close_rival():
    ss = st.session_state
    ss.observe, ss.selected = None, None
    ss.page = PAGE_SEASON


def open_rival_by_entry(entry: int, gw: int):
    """Button callback: look the manager up in the league data that is already cached for this page."""
    ss = st.session_state
    d = ss.get("league_cache") or {}
    r = (d.get("rows") or {}).get(int(entry))
    pk = (d.get("picks") or {}).get(int(entry))
    if r and pk:
        open_rival(entry, r["manager"], r["team"], r["rank"], r["total"], r["last"], gw, pk.get("active_chip"),
                   pk.get("picks", []), me=bool(r.get("me")))


def open_market(pos: str):
    ss = st.session_state
    ss.view, ss.market_pos, ss.db_limit = "market", pos, 12
    ss.mk_posp = pos


def close_market():
    st.session_state.view = None


def on_card_click(ctx: str, pid: int):
    ss = st.session_state
    if ctx == "shot":                                         # the screenshot preview is just a picture
        return
    if ctx in ("fhe", "wce"):                                 # a player on the Free Hit / Wildcard team: edit it like My Squad
        from . import chip_editor
        chip_editor.enter(ctx[:-1])
    if ctx == "pitch" and ss.mode == "swap":
        if pid == ss.swap_src:
            ss.mode = None
            return
        ok, msg = ss.squad.swap(ss.swap_src, pid, ss.score)
        if ok:
            ss.mode = None
            flash("Swapped.", "🔄")
        else:
            flash(msg, "❌")
        return
    ss.profile_ro = ("⬅️ Back to the time machine" if ctx == "wi" else "⬅️ Back to Beat the AI" if ctx.startswith("ai") else None)
    ss.selected = int(pid)


def on_slot_click(pos: str):
    open_market(pos)


# ---- squad actions ----------------------------------------------------------------------------------
def start_swap(pid: int):
    ss = st.session_state
    ss.mode, ss.swap_src, ss.selected, ss.view, ss.page = "swap", int(pid), None, None, PAGE_SQUAD


def cancel_swap():
    st.session_state.mode = None


def sell_player(pid: int):
    ss = st.session_state
    name = players().at[pid, "web_name"]
    ok, msg = ss.squad.transfer_out(pid, ss.score)
    ss.selected = None
    ss.page, ss.view = PAGE_SQUAD, None
    flash(f"{name} sold. Click ➕ on the pitch to pick a replacement." if ok else msg, "💸" if ok else "❌")


def toggle_club(key: str, team: int):
    """Add/remove one club from a club filter (an empty list means every club)."""
    cur = list(st.session_state.get(key, []))
    cur.remove(team) if team in cur else cur.append(team)
    st.session_state[key] = cur
    st.session_state.db_limit = 12


def clear_clubs(key: str):
    st.session_state[key] = []
    st.session_state.db_limit = 12


def _over_note(sq) -> str:
    return f" Over budget by £{abs(sq.bank):.1f}m: free up money before the deadline." if sq.bank < -1e-9 else ""


def _next_open_position(sq, current: str | None) -> str | None:
    """Where to carry on after a signing: stay while this position still has an empty slot, else the first position with one."""
    open_pos = [v["pos"] for v in sq.vacancies]
    if not open_pos or current in open_pos:
        return current if open_pos else None
    return min(open_pos, key=lambda x: C.POS_RANK.get(x, 9))


def sign_player(pid: int):
    ss = st.session_state
    name = players().at[pid, 'web_name']
    ok, msg = ss.squad.transfer_in(pid, ss.score, allow_over=True)     # not enough money is a warning, not a wall
    if ok:
        ss.selected = None
        complete = not ss.squad.vacancies
        if complete:
            ss.view, ss.page = None, PAGE_SQUAD                          # 15 players: straight back to the squad
        elif ss.view == "market":
            ss.market_pos = ss.mk_posp = _next_open_position(ss.squad, ss.market_pos)   # stay if this position still has a gap, else jump to the one that has
            ss.db_limit = 12
        if complete and ss.is_draft:
            ss.squad.mark_as_baseline()               # a fresh draft, not a real transfer history
            flash(f"{name} added, squad complete!{_over_note(ss.squad)}", "🎉" if ss.squad.bank >= 0 else "💸")
        else:
            flash(f"{name} added to your squad.{_over_note(ss.squad)}", "➕" if ss.squad.bank >= 0 else "💸")
    else:
        flash(msg, "❌")


def replace_player(out_id: int, in_id: int):
    ss = st.session_state
    ok, msg = ss.squad.replace(out_id, in_id, ss.score, allow_over=True)
    if ok:
        p = players()
        flash(f"{p.at[out_id, 'web_name']} → {p.at[in_id, 'web_name']}.{_over_note(ss.squad)}", "🔁" if ss.squad.bank >= 0 else "💸")
        ss.selected, ss.view, ss.page = None, None, PAGE_SQUAD
    else:
        flash(msg, "❌")


def make_captain(pid: int):
    ok, msg = st.session_state.squad.set_captain(pid, st.session_state.score)
    flash(msg if not ok else "Captain set.", "👑" if ok else "❌")


def make_vice(pid: int):
    ok, msg = st.session_state.squad.set_vice(pid, st.session_state.score)
    flash(msg if not ok else "Vice-captain set.", "🎖️" if ok else "❌")


# ---- AI lab -----------------------------------------------------------------------------------------
def apply_plan(ids, info, bank, selling, chip):
    ss = st.session_state
    ss.squad.apply_plan(ids, info, bank, selling, chip)
    ss.ai_plan = None
    ss.page = PAGE_SQUAD
    flash("Applied. Remember to make these moves on the FPL site before the deadline.", "✅")


def discard_plan():
    st.session_state.ai_plan = None


def go_page(page: str):
    st.session_state.page = page


def auto_lineup():
    ss = st.session_state
    sq = ss.squad
    if len(sq.ids) == C.SQUAD_SIZE and not sq.vacancies:
        sq.info = best_lineup(sq.ids, players()["position"].to_dict(), ss.score)
        flash("Best XI and captain picked.", "✨")


# ---- deadline alerts (email or WhatsApp) -------------------------------------------------------------------------
def alerts_save():
    """Switch alerts on (or change where they go): one box, an email address or a phone number."""
    from core import alerts, notify, user_store
    ss = st.session_state
    try:
        kind, dest = notify.parse_destination(ss.get("alert_dest", ""))
        if not notify.channel_ready(dest):
            raise notify.NotifyError("Email sending isn't set up on this site yet." if kind == "email"
                                     else "WhatsApp isn't set up on this site yet.")
        notify.deliver(dest, alerts.WELCOME, subject="Deadline alerts are on")
        user_store.set_alert_to(ss.user.id, dest)
    except notify.NotifyError as e:
        ss.alert_error = str(e)
        return
    ss.alert_error = None
    flash("Alerts switched on." if kind == "email" else "Alerts switched on (WhatsApp).", "🔔")


def alerts_off():
    from core import user_store
    user_store.set_alert_to(st.session_state.user.id, None)
    st.session_state.alert_error = None
    flash("Deadline alerts switched off.", "🔕")


def alerts_test():
    from core import notify, user_store
    ss = st.session_state
    dest = user_store.get_alert_to(ss.user.id)
    try:
        notify.deliver(dest, "🔔 Test message from Ori's AI FPL manager. Alerts are working.", subject="Test: FPL alerts")
    except notify.NotifyError as e:
        ss.alert_error = str(e)
        return
    ss.alert_error = None
    flash("Test message sent.", "🔔")
