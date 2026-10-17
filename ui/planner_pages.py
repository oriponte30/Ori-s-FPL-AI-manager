"""Fixtures & difficulty, Chip planner and Price watch pages."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import ai_manager, planner, team
from core import config as C

from .components import esc

_DIFF_BG = {1: "#2ecc71", 2: "#a9e5b8", 3: "#ecf0f1", 4: "#f5b7b1", 5: "#e74c3c"}
_DIFF_FG = {1: "#0b3d1d", 2: "#0b3d1d", 3: "#2c3e50", 4: "#5a1a14", 5: "#ffffff"}


def _cell(fixtures) -> str:
    if not fixtures:
        return "<td style='background:#2c3e50;color:#fff;text-align:center;'>—</td>"
    d = round(sum(f["diff"] for f in fixtures) / len(fixtures))
    label = "<br>".join(f"{esc(f['opp'])} ({'H' if f['home'] else 'A'})" for f in fixtures)
    border = "border:2px solid #8e44ad;" if len(fixtures) > 1 else ""
    return (f"<td style='background:{_DIFF_BG[d]};color:{_DIFF_FG[d]};text-align:center;font-weight:700;"
            f"font-size:13px;white-space:nowrap;padding:4px 6px;{border}'>{label}</td>")


def fixtures_page(out, players):
    st.markdown("### 📅 Fixtures & difficulty")
    n = st.slider("Gameweeks to show", 3, 8, 6, key="fx_n")
    grid = planner.fixture_grid(out, n)
    if not grid["rows"]:
        st.info("No fixture list available right now.")
        return
    st.caption("Easiest run first (average FPL difficulty over the window). Green = easy, red = hard, "
               "purple outline = double gameweek, dark = no game. FPL's own 1–5 ratings.")
    spec = planner.special_gameweeks(grid)
    if spec:
        st.info(" · ".join(f"**GW{g}**: " + ", ".join(
            x for x in ((f"{d} clubs play twice" if d else ""), (f"{b} clubs blank" if b else "")) if x) for g, d, b in spec))
    head = "".join(f"<th style='padding:4px 6px;'>GW{g}</th>" for g in grid["gws"])
    body = "".join(f"<tr><td style='font-weight:800;padding:4px 8px;white-space:nowrap;'>{esc(r['short'])}</td>"
                   + "".join(_cell(r["cells"][g]) for g in grid["gws"]) + "</tr>" for r in grid["rows"])
    st.markdown(f"<div style='overflow-x:auto;'><table style='border-collapse:separate;border-spacing:3px;width:100%;'>"
                f"<thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></div>", unsafe_allow_html=True)


def chip_page(out, players):
    ss = st.session_state
    sq = ss.squad
    st.markdown("### 🎯 Chip planner")
    if sq is None or len(sq.ids) != C.SQUAD_SIZE:
        st.info("Load or finish building a 15-man squad first — the planner scores each chip against your own players.")
        return
    gw = out.next_gw
    avail = team.chips_available(sq.chips_used, gw)
    window = ai_manager.window_end(gw)
    st.caption(f"Chip set for GW{1 if gw <= C.CHIP_SPLIT_GW else C.CHIP_SPLIT_GW + 1}–{window}: "
               + " · ".join(f"{'✅' if ok else '❌'} {C.CHIP_NAMES[k]}" for k, ok in avail.items())
               + (f". Use them before the GW{window} deadline." if window == C.CHIP_SPLIT_GW else "."))
    if sq.active_chip:
        st.warning(f"{C.CHIP_NAMES[sq.active_chip]} is already active for GW{gw}.")
    horizon = st.slider("Gameweeks to look ahead", 3, out.horizon, min(6, out.horizon), key="chip_h")
    df = planner.chip_signals(out, sq.ids, horizon)
    st.dataframe(df, hide_index=True, width="stretch")
    st.caption("Triple Captain / Bench Boost: expected extra points with your CURRENT squad (no transfers). "
               "'Starters without a game' is what a Free Hit would repair. Higher is better for TC and BB.")
    tips = []
    if avail["TC"]:
        b = df.loc[df["Triple Captain (+xP)"].idxmax()]
        tips.append(f"**Triple Captain:** best week in view is GW{int(b['GW'])} (+{b['Triple Captain (+xP)']} xP).")
    if avail["BB"]:
        b = df.loc[df["Bench Boost (+xP)"].idxmax()]
        tips.append(f"**Bench Boost:** best week in view is GW{int(b['GW'])} (+{b['Bench Boost (+xP)']} xP) — "
                    "it usually peaks in a double gameweek after you've built a strong bench.")
    if avail["FH"]:
        b = df.loc[df["Starters without a game"].idxmax()]
        if b["Starters without a game"] > 0:
            tips.append(f"**Free Hit:** GW{int(b['GW'])} leaves {int(b['Starters without a game'])} of your starters "
                        "without a game — a candidate.")
        else:
            tips.append("**Free Hit:** none of your starters blanks in this window, so there is no obvious need yet.")
    if avail["WC"]:
        tips.append("**Wildcard:** use the 🧪 AI Lab with the Wildcard chip to see how much a full rebuild would gain.")
    for t in tips:
        st.markdown("- " + t)
    later = ai_manager.special_weeks(out, gw + horizon, window)
    if later:
        st.info("Further ahead in this chip window: " + " · ".join(
            f"GW{g}" + (f" ({d} clubs double)" if d else "") + (f" ({b} clubs blank)" if b else "")
            for g, (d, b) in later.items() if d or b))
    st.caption("The 🏆 AI manager plays its chips with the same logic: it waits for the best week and uses them before they expire.")


def price_page(out, players):
    st.markdown("### 💰 Price watch")
    st.warning("A rough guide only. FPL's real price-change formula is secret, so this ranks players by this gameweek's net "
               "transfers relative to how many managers own them. Treat it as a hint, not a prediction.")
    d = planner.price_watch(players)
    sq = st.session_state.squad
    mine = set(sq.ids) if sq is not None else set()
    d["Yours"] = d["id"].map(lambda i: "⭐" if i in mine else "")

    def show(df):
        cols = ["Yours", "web_name", "team_short", "position", "now_cost", "selected_by_percent", "net", "signal"]
        view = df[cols].rename(columns={"web_name": "Player", "team_short": "Club", "position": "Pos", "now_cost": "Price £m",
                                        "selected_by_percent": "Owned %", "net": "Net transfers", "signal": "Signal"})
        st.dataframe(view, hide_index=True, width="stretch")

    t1, t2, t3 = st.tabs(["🔼 Rising", "🔽 Falling", "⭐ Your squad"])
    with t1:
        show(d.sort_values("pressure", ascending=False).head(20))
    with t2:
        show(d.sort_values("pressure").head(20))
    with t3:
        if mine:
            show(d[d["id"].isin(mine)].sort_values("pressure"))
        else:
            st.info("Load your squad to see which of your players might change price.")
