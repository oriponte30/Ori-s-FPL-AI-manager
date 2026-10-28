"""Hand-edit a Free Hit / Wildcard team exactly like My Squad: the chip's squad is shown on a pitch, clicking a player opens his profile
(swap, transfer out, captain, vice), and a freed slot opens the transfer market. While you edit, the session's squad is swapped for a copy
holding the chip team, so every My Squad button works unchanged; "Done" puts your real squad back. (Rules: core.squad / core.chip_edit.)"""
from __future__ import annotations

import streamlit as st

from core import chip_edit, planner

from .components import draw_readonly_squad, draw_squad, esc, section_head, stat_tiles, wide_button


def _draft(ctx: str, plan, players):
    """The editable squad kept in the session (rebuilt when the suggested team changes)."""
    ss = st.session_state
    key = f"chipdraft_{ctx}"
    sig = tuple(sorted(int(i) for i in plan.ids))
    cur = ss.get(key)
    if not cur or cur["sig"] != sig:
        cur = {"sig": sig, "squad": chip_edit.make_draft(plan, players)}
        ss[key] = cur
    cur["squad"].attach(players)
    return cur["squad"]


def _stat(players, i, xl) -> str:
    return f"£{players.at[i, 'now_cost']:.1f}m · xP {xl.get(i, 0):.1f}"


def _src(ctx):
    return st.session_state[f"chipsrc_{ctx}"]


def _tiles(out, players, sq, src):
    xs = {k: planner._xk(out, k).to_dict() for k in src["k_weeks"]}
    pos_of = players["position"].to_dict()
    mine = 0.0 if sq.vacancies else sum(chip_edit.week_points(sq, xs[k]) for k in src["k_weeks"])
    ai = sum(planner._pts(src["plan"].ids, pos_of, xs[k]) for k in src["k_weeks"])
    tiles = [("Your version", f"{mine:.1f} xP", f"{mine - ai:+.1f} vs the suggestion", "good" if mine >= ai - 1e-6 else "bad"),
             ("Suggested team", f"{ai:.1f} xP", "", "blue")]
    if src.get("current_ids"):
        cur = sum(planner._pts(src["current_ids"], pos_of, xs[k]) for k in src["k_weeks"])
        tiles.append(("Your current squad", f"{cur:.1f} xP", f"{mine - cur:+.1f} for your version", ""))
    tiles.append(("Money left", f"£{sq.bank:.1f}m", "of the budget", "gold" if sq.bank >= -1e-9 else "bad"))
    stat_tiles(tiles)
    return xs


# ---- callbacks -----------------------------------------------------------------------------------------------------
def enter(ctx: str):
    """Start editing the Free Hit ('fh') or Wildcard ('wc') team."""
    from . import actions
    ss = st.session_state
    if ss.get("chip_edit"):
        return
    players = actions.players()
    sq = _draft(ctx, _src(ctx)["plan"], players)
    ss.chip_edit = {"ctx": ctx, "real": ss.squad, "draft": sq}
    ss.squad = sq
    ss.mode = None


def leave():
    ss = st.session_state
    ce = ss.get("chip_edit")
    if ce:
        ss.squad = ce["real"]
    ss.chip_edit = None
    ss.mode = ss.selected = ss.view = None
    from . import actions
    ss.page = actions.PAGE_CHIPS


def reset(ctx: str):
    """Back to the suggested team."""
    from . import actions
    ss = st.session_state
    ss.pop(f"chipdraft_{ctx}", None)
    ss.mode = None
    if ss.get("chip_edit"):
        sq = _draft(ctx, _src(ctx)["plan"], actions.players())
        ss.chip_edit["draft"] = ss.squad = sq


def best_xi(ctx: str):
    from . import actions
    ss = st.session_state
    chip_edit.auto_lineup(ss.squad, actions.players(), ss.score)
    ss.flash = ("Best XI and captain picked.", "✨")


# ---- the Chips tab: the team, read-only, tap to edit --------------------------------------------------------------
def summary(out, players, ctx: str, plan, k_weeks: list, label: str, current_ids=None):
    """k_weeks: the upcoming gameweek numbers (k=1 is next) the team is judged on: one for a Free Hit, several for a Wildcard."""
    st.session_state[f"chipsrc_{ctx}"] = {"plan": plan, "k_weeks": k_weeks, "label": label, "current_ids": current_ids}
    sq = _draft(ctx, plan, players)
    src = _src(ctx)
    xs = _tiles(out, players, sq, src)
    xl = xs[k_weeks[0]]
    edited = sorted(sq.ids) != sorted(int(i) for i in plan.ids) or any(sq.info[i] != plan.info.get(i) for i in sq.ids)
    c1, c2 = st.columns([3, 1.2])
    with c1:
        st.markdown(f"<div class='ai-note'>{'✏️ This is your edited version.' if edited else 'This is the suggested team.'} "
                    f"Tap any player to open his profile, change him, or make him captain.</div>", unsafe_allow_html=True)
    with c2:
        wide_button(f"✏️ Edit this {label} team", on_click=enter, args=(ctx,), type="primary", key=f"{ctx}_edit")
    draw_readonly_squad(sq.info, players, ctx=f"{ctx}e", stat=lambda i: _stat(players, i, xl), opp_k=k_weeks[0])
    if edited:
        wide_button("↩ Back to the suggestion", on_click=reset, args=(ctx,), key=f"{ctx}_reset")
    if current_ids:
        moves = chip_edit.moves_vs(sq, current_ids, players)
        if moves:
            from .planner_pages import _changes_html
            st.markdown("##### The moves (this team vs your current squad)")
            st.markdown(_changes_html(moves, players, {}), unsafe_allow_html=True)


# ---- the edit screen (replaces the page while editing) ----------------------------------------------------------------
def edit_screen(out, players):
    ss = st.session_state
    ce = ss.chip_edit
    ctx, sq = ce["ctx"], ss.squad
    src = _src(ctx)
    section_head("🛠️", f"Editing your {src['label']} team", "same as My Squad: tap a player, transfer him out, pick a replacement")
    c1, c2, c3 = st.columns([1.3, 1, 1.2])
    with c1:
        wide_button("✅ Done — back to Chips", on_click=leave, type="primary", key=f"{ctx}_done")
    with c2:
        wide_button("✨ Best XI", on_click=best_xi, args=(ctx,), key=f"{ctx}_best", disabled=bool(sq.vacancies))
    with c3:
        wide_button("↩ Back to the suggestion", on_click=reset, args=(ctx,), key=f"{ctx}_back")
    xs = _tiles(out, players, sq, src)
    xl = xs[src["k_weeks"][0]]
    bad = [] if sq.vacancies else chip_edit.issues(sq, players)
    if bad:
        st.error("This team breaks a rule: " + "; ".join(bad))
    if sq.vacancies:
        st.info(f"🧩 {len(sq.vacancies)} empty slot{'s' if len(sq.vacancies) != 1 else ''}: click a ➕ on the pitch to pick a replacement "
                f"(you have £{sq.bank:.1f}m).")
    if ss.mode == "swap":
        from . import actions
        src_p = players.loc[ss.swap_src]
        a, b = st.columns([4, 1])
        a.warning(f"🔄 Pick who to swap with **{src_p['web_name']}** — highlighted players are valid moves.")
        with b:
            wide_button("Cancel swap", on_click=actions.cancel_swap)
    draw_squad(sq, players, "pitch", stat=lambda i: _stat(players, i, xl), opp_k=src["k_weeks"][0])
