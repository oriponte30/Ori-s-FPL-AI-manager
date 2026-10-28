"""Hand-edit a Free Hit / Wildcard squad: start from the suggested team, swap players, move the armband, and watch the projected points
change. (The rules come from core.squad / core.chip_edit, so it can't produce an illegal team.)"""
from __future__ import annotations

import streamlit as st

from core import chip_edit, planner
from core import config as C

from .components import draw_readonly_squad, esc, section_head, show_table, stat_tiles

import pandas as pd

POS_ORDER = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}


def _name(players, i, xp, with_price=True) -> str:
    p = players.loc[i]
    flag = " 🚑" if float(p.get("chance_next", 100)) < 75 else ""
    base = f"{p['position']} · {p['web_name']} ({p['team_short']})"
    return base + (f" · £{p['now_cost']:.1f}m · {xp.get(i, 0.0):.1f} xP" if with_price else "") + flag


def _draft(ctx: str, plan, players):
    """The editable squad kept in the session (rebuilt when the suggested team changes)."""
    ss = st.session_state
    key = f"chipdraft_{ctx}"
    sig = tuple(sorted(int(i) for i in plan.ids))
    cur = ss.get(key)
    if not cur or cur["sig"] != sig:
        cur = {"sig": sig, "squad": chip_edit.make_draft(plan, players), "msg": ""}
        ss[key] = cur
    cur["squad"].attach(players)
    return cur


# ---- actions (callbacks) -------------------------------------------------------------------------------------------
def _swap(ctx, plan, players, xl):
    ss = st.session_state
    d = ss[f"chipdraft_{ctx}"]
    o, n = ss.get(f"{ctx}_out"), ss.get(f"{ctx}_in")
    if o is None or n is None:
        d["msg"] = "Pick the player to remove and the player to bring in."
        return
    ok, msg = d["squad"].replace(int(o), int(n), xl)
    d["msg"] = (f"✅ {players.at[int(o), 'web_name']} → {players.at[int(n), 'web_name']}" if ok else f"❌ {msg}")
    if ok:
        ss[f"{ctx}_in"] = None
        ss[f"{ctx}_out"] = None


def _lineup_swap(ctx, xl):
    ss = st.session_state
    d = ss[f"chipdraft_{ctx}"]
    a, b = ss.get(f"{ctx}_sa"), ss.get(f"{ctx}_sb")
    if a is None or b is None:
        return
    ok, msg = d["squad"].swap(int(a), int(b), xl)
    d["msg"] = "✅ Swapped." if ok else f"❌ {msg}"


def _captain(ctx, xl):
    ss = st.session_state
    d = ss[f"chipdraft_{ctx}"]
    pid = ss.get(f"{ctx}_cap")
    if pid is not None:
        ok, msg = d["squad"].set_captain(int(pid), xl)
        d["msg"] = "✅ Captain changed." if ok else f"❌ {msg}"


def _auto(ctx, players, xl):
    d = st.session_state[f"chipdraft_{ctx}"]
    chip_edit.auto_lineup(d["squad"], players, xl)
    d["msg"] = "✅ Best XI and captain picked."


def _reset(ctx):
    ss = st.session_state
    ss.pop(f"chipdraft_{ctx}", None)
    for k in ("out", "in", "sa", "sb", "cap"):
        ss.pop(f"{ctx}_{k}", None)


# ---- the editor ------------------------------------------------------------------------------------------------------
def editor(out, players, ctx: str, plan, k_weeks: list, label: str, current_ids=None, ai_points: float | None = None):
    """k_weeks: the upcoming gameweek numbers (k=1 is next) the squad is judged on: one for a Free Hit, several for a Wildcard."""
    ss = st.session_state
    if ss.get("selected") is not None:                      # a card was clicked: leave the fragment so the profile opens
        st.rerun()
    d = _draft(ctx, plan, players)
    sq = d["squad"]
    xs = {k: planner._xk(out, k).to_dict() for k in k_weeks}
    xl = xs[k_weeks[0]]                                     # the first week decides the XI and the captain
    xp_edit = [chip_edit.week_points(sq, xs[k]) for k in k_weeks]
    pos_of = players["position"].to_dict()
    xp_ai = [planner._pts(plan.ids, pos_of, xs[k]) for k in k_weeks]
    cur = [planner._pts(current_ids, pos_of, xs[k]) for k in k_weeks] if current_ids else None
    bad = chip_edit.issues(sq, players)

    section_head("🛠️", f"Edit this {label} team", "swap players, change the captain, see the points change")
    tiles = [("Your version", f"{sum(xp_edit):.1f} xP", f"{sum(xp_edit) - sum(xp_ai):+.1f} vs the suggestion",
              "good" if sum(xp_edit) >= sum(xp_ai) - 1e-6 else "bad"),
             ("Suggested team", f"{sum(xp_ai):.1f} xP", "", "blue")]
    if cur is not None:
        tiles.append(("Your current squad", f"{sum(cur):.1f} xP", f"{sum(xp_edit) - sum(cur):+.1f} for your version", ""))
    tiles.append(("Money left", f"£{sq.bank:.1f}m", "of the budget", "gold" if sq.bank >= 0 else "bad"))
    stat_tiles(tiles)
    if bad:
        st.error("This team breaks a rule: " + "; ".join(bad))
    if len(k_weeks) > 1:
        rows = [{"Gameweek": f"GW{out.next_gw + k - 1}", "Your version": round(a, 1), "Suggested": round(b, 1),
                 **({"Current squad": round(c, 1)} if cur is not None else {})}
                for k, a, b, c in zip(k_weeks, xp_edit, xp_ai, cur or [0] * len(k_weeks))]
        show_table(pd.DataFrame(rows))
    if d["msg"]:
        st.markdown(f"<div class='ai-note'>{esc(d['msg'])}</div>", unsafe_allow_html=True)

    pitch, ctrl = st.columns([1.6, 1], gap="large")
    with pitch:
        draw_readonly_squad(sq.info, players, ctx=f"{ctx}e", stat=lambda i: f"xP {xl.get(i, 0):.1f}",
                            show_opp=False)
    with ctrl:
        st.markdown("##### 🔁 Swap a player")
        order = sorted(sq.ids, key=lambda i: (POS_ORDER[pos_of[i]], -xl.get(i, 0)))
        out_id = st.selectbox("Remove", order, index=None, key=f"{ctx}_out", placeholder="Choose a player to remove",
                              format_func=lambda i: _name(players, i, xl))
        if out_id is not None:
            cands = chip_edit.candidates(players, sq, int(out_id), xl)
            free = round(sq.bank + players.at[int(out_id), "now_cost"], 1)
            st.selectbox("Bring in", cands, index=None, key=f"{ctx}_in", placeholder=f"Best {pos_of[int(out_id)]}s you can afford (up to £{free:.1f}m)",
                         format_func=lambda i: _name(players, i, xl))
            if not cands:
                st.caption("No one fits: every option is over budget or would break the three-per-club limit.")
        st.button("Swap", key=f"{ctx}_swapbtn", on_click=_swap, args=(ctx, plan, players, xl), type="primary", width="stretch",
                  disabled=out_id is None)
        st.markdown("##### 👑 Captain and lineup")
        xi = [i for i in sorted(sq.info, key=lambda i: sq.info[i]["order"]) if sq.info[i]["order"] <= 11]
        capnow = next((i for i in xi if sq.info[i]["is_cap"]), None)
        st.selectbox("Captain", xi, index=xi.index(capnow) if capnow in xi else None, key=f"{ctx}_cap", on_change=_captain,
                     args=(ctx, xl), format_func=lambda i: _name(players, i, xl, False) + f" · {xl.get(i, 0):.1f} xP")
        bench = [i for i in sorted(sq.info, key=lambda i: sq.info[i]["order"]) if sq.info[i]["order"] > 11]
        c1, c2 = st.columns(2)
        c1.selectbox("Starter", xi, index=None, key=f"{ctx}_sa", placeholder="Starter to bench", format_func=lambda i: _name(players, i, xl, False))
        c2.selectbox("Bench", bench, index=None, key=f"{ctx}_sb", placeholder="Sub to start", format_func=lambda i: _name(players, i, xl, False))
        st.button("Swap starter and bench player", key=f"{ctx}_lswap", on_click=_lineup_swap, args=(ctx, xl), width="stretch")
        b1, b2 = st.columns(2)
        b1.button("✨ Best XI", key=f"{ctx}_auto", on_click=_auto, args=(ctx, players, xl), width="stretch",
                  help="Re-pick the best starting XI, bench order and captain for this squad")
        b2.button("↩ Back to the suggestion", key=f"{ctx}_reset", on_click=_reset, args=(ctx,), width="stretch")
    if current_ids:
        moves = chip_edit.moves_vs(sq, current_ids, players)
        if moves:
            from .planner_pages import _changes_html
            st.markdown("##### The moves (your version vs your current squad)")
            st.markdown(_changes_html(moves, players, {}), unsafe_allow_html=True)
