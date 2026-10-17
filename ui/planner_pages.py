"""Fixtures & difficulty, Chip planner and Price watch pages."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import ai_manager, planner, team
from core import config as C

from .components import esc, face_html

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


_PRICE_CSS = """<style>
.pw-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:10px; margin-bottom:10px; }
.pw-card { display:flex; gap:12px; align-items:center; padding:10px 12px; border-radius:14px; background:rgba(255,255,255,.92);
  border:1px solid #dfe6e9; border-left:7px solid #b2bec3; box-shadow:0 2px 8px rgba(0,0,0,.08); font-family:'Segoe UI',Tahoma,sans-serif; }
.pw-card.up { border-left-color:#27ae60; background:linear-gradient(90deg,rgba(46,204,113,.20),rgba(255,255,255,.92) 60%); }
.pw-card.down { border-left-color:#e74c3c; background:linear-gradient(90deg,rgba(231,76,60,.20),rgba(255,255,255,.92) 60%); }
.pw-card .face { width:58px; height:58px; }
.pw-main { flex:1; min-width:0; }
.pw-name { font-weight:800; font-size:16px; color:#2c3e50; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.pw-sub { font-size:12px; color:#636e72; }
.pw-row { display:flex; justify-content:space-between; align-items:center; margin-top:4px; font-size:13px; color:#2c3e50; }
.pw-badge { font-weight:800; font-size:12px; padding:2px 8px; border-radius:999px; color:#fff; background:#95a5a6; white-space:nowrap; }
.pw-card.up .pw-badge { background:#27ae60; } .pw-card.down .pw-badge { background:#e74c3c; }
.pw-bar { height:6px; border-radius:3px; background:#dfe6e9; margin-top:6px; overflow:hidden; }
.pw-bar > div { height:100%; border-radius:3px; }
.pw-card.up .pw-bar > div { background:#27ae60; } .pw-card.down .pw-bar > div { background:#e74c3c; }
.pw-net.up { color:#1e8449; font-weight:800; } .pw-net.down { color:#c0392b; font-weight:800; }
.pw-yours { margin-left:4px; }
</style>"""


def _price_card(r: dict, mine: bool) -> str:
    cls = "up" if r["pressure"] > 0.3 else "down" if r["pressure"] < -0.3 else ""
    arrow = "▲" if cls == "up" else "▼" if cls == "down" else "▬"
    width = int(min(1.0, abs(r["pressure"]) / 2.0) * 100)
    net = int(r["net"])
    change = ""
    if r.get("changed"):
        change = f" · <b>{'+' if r['changed'] > 0 else ''}{r['changed']:.1f}m</b> this GW"
    return (f"<div class='pw-card {cls}'>{face_html(r)}<div class='pw-main'>"
            f"<div class='pw-name'>{esc(r['web_name'])}{'<span class=pw-yours>⭐</span>' if mine else ''}</div>"
            f"<div class='pw-sub'>{esc(r['team_short'])} · {esc(r['position'])} · £{r['now_cost']:.1f}m · {r['selected_by_percent']:.1f}% owned{change}</div>"
            f"<div class='pw-row'><span class='pw-net {cls}'>{net:+,} net</span>"
            f"<span class='pw-badge'>{arrow} {esc(r['signal'])}</span></div>"
            f"<div class='pw-bar'><div style='width:{width}%'></div></div></div></div>")


def _price_grid(df, mine):
    cards = "".join(_price_card(r, r["id"] in mine) for r in df.to_dict("records"))
    st.markdown(f"<div class='pw-grid'>{cards}</div>", unsafe_allow_html=True)


def price_page(out, players):
    st.markdown("### 💰 Price watch")
    st.warning("A rough guide only. FPL's real price-change formula is secret, so this ranks players by this gameweek's net "
               "transfers relative to how many managers own them. Treat it as a hint, not a prediction.")
    st.markdown(_PRICE_CSS, unsafe_allow_html=True)
    d = planner.price_watch(players)
    sq = st.session_state.squad
    mine = set(sq.ids) if sq is not None else set()
    n = st.slider("Players to show", 6, 40, 18, key="pw_n")
    t1, t2, t3 = st.tabs(["🟢 Rising", "🔴 Falling", "⭐ Your squad"])
    with t1:
        _price_grid(d.sort_values("pressure", ascending=False).head(n), mine)
    with t2:
        _price_grid(d.sort_values("pressure").head(n), mine)
    with t3:
        if mine:
            _price_grid(d[d["id"].isin(mine)].sort_values("pressure"), mine)
        else:
            st.info("Load your squad to see which of your players might change price.")
