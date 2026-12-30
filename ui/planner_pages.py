"""Fixtures & difficulty, Chip planner and Price watch pages."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import ai_manager, images, planner, team
from core import config as C

from . import chip_editor
from .components import draw_readonly_squad, esc, face_html

_DIFF_BG = {1: "#2ecc71", 2: "#a9e5b8", 3: "#ecf0f1", 4: "#f5b7b1", 5: "#e74c3c"}
_DIFF_FG = {1: "#0b3d1d", 2: "#0b3d1d", 3: "#2c3e50", 4: "#5a1a14", 5: "#ffffff"}


def _cell(fixtures) -> str:
    if not fixtures:
        return "<td style='background:#dfe6e9;color:#636e72;text-align:center;border-radius:8px;'>—</td>"
    d = round(sum(f["diff"] for f in fixtures) / len(fixtures))
    label = "<br>".join(f"{esc(f['opp'])} ({'H' if f['home'] else 'A'})" for f in fixtures)
    border = "border:2px solid #8e44ad;" if len(fixtures) > 1 else ""
    return (f"<td style='background:{_DIFF_BG[d]};color:{_DIFF_FG[d]};text-align:center;font-weight:700;"
            f"font-size:13px;white-space:nowrap;padding:6px 8px;border-radius:8px;{border}'>{label}</td>")


def fixtures_page(out, players):
    st.markdown("### 📅 Fixtures & difficulty")
    n = st.slider("Gameweeks to show", 3, 8, 6, key="fx_n")
    grid = planner.fixture_grid(out, n)
    if not grid["rows"]:
        st.info("No fixture list available right now.")
        return
    st.caption("Easiest run first (average FPL difficulty over the window). Green = easy, red = hard, "
               "purple outline = double gameweek, grey = no game. FPL's own 1–5 ratings.")
    spec = planner.special_gameweeks(grid)
    if spec:
        st.info(" · ".join(f"**GW{g}**: " + ", ".join(
            x for x in ((f"{d} clubs play twice" if d else ""), (f"{b} clubs blank" if b else "")) if x) for g, d, b in spec))
    head = "".join(f"<th style='padding:4px 6px;'>GW{g}</th>" for g in grid["gws"])
    body = "".join(f"<tr><td style='font-weight:800;padding:4px 8px;white-space:nowrap;'>{esc(r['short'])}</td>"
                   + "".join(_cell(r["cells"][g]) for g in grid["gws"]) + "</tr>" for r in grid["rows"])
    st.markdown(f"<div style='overflow-x:auto;'><table style='border-collapse:separate;border-spacing:3px;width:100%;'>"
                f"<thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></div>", unsafe_allow_html=True)


_CHIP_CSS = """<style>
.cp-row { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:10px; margin:4px 0 14px; }
.cp-mini { border-radius:16px; padding:12px 14px; background:rgba(255,255,255,.92); border:1px solid #e3e8ee; box-shadow:0 3px 10px rgba(0,0,0,.07);
  font-family:'Segoe UI',Tahoma,sans-serif; display:flex; gap:10px; align-items:center; }
.cp-mini .ic { font-size:28px; } .cp-mini .nm { font-weight:800; color:#1b2733; } .cp-mini .st { font-size:12px; font-weight:700; color:#636e72; }
.cp-mini.use { border-left:6px solid #27ae60; } .cp-mini.decent { border-left:6px solid #f0a500; } .cp-mini.hold { border-left:6px solid #2e86de; }
.cp-mini.used, .cp-mini.locked { border-left:6px solid #b2bec3; opacity:.75; }
.cp-hero { display:flex; gap:18px; align-items:center; border-radius:20px; padding:20px 24px; margin:6px 0 16px; color:#1b2733;
  font-family:'Segoe UI',Tahoma,sans-serif; box-shadow:0 8px 24px rgba(0,0,0,.10); flex-wrap:wrap; }
.cp-hero .ic { font-size:52px; line-height:1; }
.cp-hero .body { flex:1; min-width:220px; }
.cp-hero .stat { font-size:12px; font-weight:900; letter-spacing:1.2px; text-transform:uppercase; color:#44525f; }
.cp-hero .head { font-size:28px; font-weight:900; line-height:1.15; margin:2px 0 6px; }
.cp-hero .sub { font-size:15px; color:#33414d; }
.cp-hero .pill { font-weight:900; font-size:14px; padding:6px 16px; border-radius:999px; color:#fff; white-space:nowrap; }
.cp-hero.use { background:linear-gradient(90deg,rgba(46,204,113,.38),rgba(255,255,255,.94)); border:2px solid #27ae60; } .cp-hero.use .pill { background:#27ae60; }
.cp-hero.decent { background:linear-gradient(90deg,rgba(240,165,0,.36),rgba(255,255,255,.94)); border:2px solid #f0a500; } .cp-hero.decent .pill { background:#e09b00; }
.cp-hero.hold { background:linear-gradient(90deg,rgba(52,152,219,.30),rgba(255,255,255,.94)); border:2px solid #2e86de; } .cp-hero.hold .pill { background:#2e86de; }
.cp-hero.used, .cp-hero.locked { background:rgba(255,255,255,.88); border:2px solid #b2bec3; } .cp-hero.used .pill, .cp-hero.locked .pill { background:#95a5a6; }
.cp-weeks { display:grid; grid-template-columns:repeat(auto-fit,minmax(104px,1fr)); gap:10px; margin:4px 0 12px; }
.cp-wk { position:relative; border-radius:16px; padding:12px 10px 10px; background:rgba(255,255,255,.92); border:1px solid #e3e8ee; text-align:center;
  box-shadow:0 3px 10px rgba(0,0,0,.07); font-family:'Segoe UI',Tahoma,sans-serif; }
.cp-wk.best { border:2px solid #27ae60; background:linear-gradient(180deg,rgba(46,204,113,.22),rgba(255,255,255,.95)); box-shadow:0 6px 18px rgba(39,174,96,.30); }
.cp-wk .g { font-size:12px; font-weight:900; letter-spacing:1px; color:#636e72; } .cp-wk .v { font-size:22px; font-weight:900; color:#1b2733; margin:4px 0; }
.cp-wk .b { height:7px; border-radius:4px; background:#e6ebf1; overflow:hidden; } .cp-wk .b > div { height:100%; border-radius:4px; background:linear-gradient(90deg,#2e86de,#27ae60); }
.cp-wk .tg { font-size:11px; font-weight:800; margin-top:6px; min-height:16px; }
.cp-wk .tg .d { color:#7d3cc4; } .cp-wk .tg .k { color:#c0392b; }
.cp-wk .star { position:absolute; top:-10px; left:50%; transform:translateX(-50%); background:#27ae60; color:#fff; font-size:10px; font-weight:900; padding:2px 8px; border-radius:999px; letter-spacing:.8px; }
.cp-note { font-size:13px; color:#5d6d7e; margin:2px 0 6px; font-family:'Segoe UI',Tahoma,sans-serif; }
.cp-card { background:rgba(255,255,255,.93); border:1px solid #e3e8ee; border-radius:18px; padding:16px 20px; margin:10px 0 14px;
  box-shadow:0 4px 16px rgba(0,0,0,.07); font-family:'Segoe UI',Tahoma,sans-serif; color:#1b2733; }
.cp-card h4 { margin:0 0 8px; font-size:18px; font-weight:900; color:#1b2733; }
.cp-card ul { margin:6px 0 4px 18px; padding:0; } .cp-card li { margin:5px 0; font-size:15px; }
.cp-card .muted { color:#5d6d7e; font-size:13px; margin-top:6px; }
.cp-stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; margin:6px 0 12px; }
.cp-stat { border-radius:14px; padding:10px 14px; background:rgba(255,255,255,.92); border:1px solid #e3e8ee; box-shadow:0 3px 10px rgba(0,0,0,.06); }
.cp-stat .l { font-size:12px; font-weight:800; color:#636e72; text-transform:uppercase; letter-spacing:.6px; } .cp-stat .n { font-size:26px; font-weight:900; }
.cp-stat.good { border-color:#27ae60; background:linear-gradient(180deg,rgba(46,204,113,.20),rgba(255,255,255,.95)); } .cp-stat.good .n { color:#1e8449; }
.cp-cap { display:flex; gap:14px; align-items:center; padding:10px 12px; border-radius:14px; border:1px solid #e3e8ee; background:rgba(255,255,255,.9); margin:8px 0; }
.cp-cap.first { border:2px solid #27ae60; background:linear-gradient(90deg,rgba(46,204,113,.24),rgba(255,255,255,.94) 70%); }
.cp-cap .rk { font-size:24px; font-weight:900; width:34px; text-align:center; } .cp-cap .nm { font-weight:900; font-size:17px; }
.cp-cap .fx { font-size:13px; color:#44525f; } .cp-cap .xp { margin-left:auto; font-size:20px; font-weight:900; color:#1e8449; white-space:nowrap; }
.cp-chg { display:grid; grid-template-columns:1fr 28px 1fr; gap:8px; align-items:center; margin:6px 0; }
.cp-chg .ar { text-align:center; font-size:20px; }
.cp-later { background:rgba(255,255,255,.9); border:1px dashed #b39ddb; border-radius:14px; padding:10px 14px; font-size:14px; color:#44337a; margin-top:6px; }
</style>"""

_LEVEL_TXT = {"use": "GOOD TIME", "decent": "OKAY", "hold": "KEEP IT", "used": "USED", "locked": "UNAVAILABLE"}
_HOW = {
    "TC": "Triple Captain: your captain's points count ×3 instead of ×2. The number is the extra expected points the chip adds "
          "with your CURRENT squad (no transfers). The tallest bar is your best week; a double gameweek for your captain is ideal.",
    "BB": "Bench Boost: your four bench players score too. The number is the expected points your bench would add that week "
          "(current squad, no transfers). It peaks when the bench is strong and everyone has a game — often a double gameweek.",
    "FH": "Free Hit: swap the whole squad for ONE gameweek, then your old squad returns. Each number is how much better the best "
          "possible starting XI would be than your best option with normal transfers. Every week shows some gain, so look for a "
          "week that clearly stands out — blanks, or your players facing each other.",
    "WC": "Wildcard: unlimited free transfers that stay. Each number is how many more points the Wildcard squad is expected to score "
          "that week than your current squad. It looks several weeks ahead, so it is best before a run of good fixtures or when "
          "several players are injured.",
}


def _week_tile(w: dict) -> str:
    tags = (f"<span class='d'>⚡ {w['dbl']} double</span>" if w["dbl"] else "") + (
        f" <span class='k'>⛔ {w['blk']} blank</span>" if w["blk"] else "")
    star = "<div class='star'>★ BEST</div>" if w["best"] else ""
    return (f"<div class='cp-wk {'best' if w['best'] else ''}'>{star}<div class='g'>GW{w['gw']}</div>"
            f"<div class='v'>{esc(w['label'])}</div><div class='b'><div style='width:{w['pct']}%'></div></div>"
            f"<div class='tg'>{tags}</div></div>")


_DIFF_WORD = {1: "very easy", 2: "easy", 3: "medium", 4: "tough", 5: "very tough"}


def _fx_text(fixtures) -> str:
    if not fixtures:
        return "no game"
    txt = " + ".join(f"{'home' if f['home'] else 'away'} vs {f['opp']} ({_DIFF_WORD[int(f['diff'])]}, {int(f['diff'])}/5)"
                     for f in fixtures)
    return ("double gameweek: " if len(fixtures) > 1 else "") + txt


def _stat(label, value, good=False) -> str:
    return f"<div class='cp-stat {'good' if good else ''}'><div class='l'>{esc(label)}</div><div class='n'>{value}</div></div>"


def _tc_extra(x, players):
    opts = x["options"]
    if not opts:
        return
    top = opts[0]
    rows = []
    for n, o in enumerate(opts, 1):
        warn = " 🚑 doubtful" if o["doubtful"] else ""
        rows.append(f"<div class='cp-cap {'first' if n == 1 else ''}'><div class='rk'>{'👑' if n == 1 else n}</div><div>"
                    f"<div class='nm'>{esc(o['name'])} <span style='font-weight:600;color:#636e72'>{esc(o['team_short'])} · "
                    f"{esc(o['position'])}</span>{warn}</div><div class='fx'>{esc(_fx_text(o['fixtures']))}</div></div>"
                    f"<div class='xp'>{o['xp']:.1f} xP</div></div>")
    why = (f"{esc(top['name'])} has the highest expected points in your squad in GW{x['gw']} ({top['xp']:.1f}): "
           f"{esc(_fx_text(top['fixtures']))}.")
    if len(opts) > 1:
        why += f" That is {top['xp'] - opts[1]['xp']:.1f} xP more than {esc(opts[1]['name'])}."
    st.markdown(f"<div class='cp-card'><h4>Who to captain in GW{x['gw']}</h4>{''.join(rows)}"
                f"<p style='margin:8px 0 2px'><b>Why:</b> {why}</p>"
                f"<div class='muted'>Normally your captain scores double. With the chip he scores triple — so the chip adds "
                f"one more copy of his points (about +{top['xp']:.1f} xP). Pick a nailed-on player with a good fixture, "
                f"ideally at home or in a double gameweek.</div></div>", unsafe_allow_html=True)


def _bb_extra(x):
    rows = "".join(f"<div class='cp-cap'><div class='rk'>{i}</div><div><div class='nm'>{esc(b['name'])} <span style='font-weight:600;"
                   f"color:#636e72'>{esc(b['team_short'])} · {esc(b['position'])}</span></div><div class='fx'>{esc(_fx_text(b['fixtures']))}"
                   f"</div></div><div class='xp'>{b['xp']:.1f} xP</div></div>" for i, b in enumerate(x["bench"], 1))
    total = sum(b["xp"] for b in x["bench"])
    st.markdown(f"<div class='cp-card'><h4>What Bench Boost would add in GW{x['gw']}: +{total:.1f} xP</h4>{rows}"
                "<ul><li><b>How it works:</b> for one gameweek your 4 bench players score points too, so you get 15 players' "
                "points instead of 11.</li><li><b>Best time:</b> when all 4 bench players have a game — ideally a double "
                "gameweek — and they are real players, not 4.0m fillers.</li><li><b>Prepare:</b> in the weeks before, "
                "spend a little on the bench so the chip pays off more.</li></ul></div>", unsafe_allow_html=True)


def _changes_html(changes, players, sells) -> str:
    rows = []
    for o, i in changes:
        po, pi = players.loc[o], players.loc[i]
        rows.append(f"<div class='cp-chg'><div class='transfer-row out'><span class='tag'>OUT</span>{face_html(po)}"
                    f"<span class='tname'>{esc(po['web_name'])}</span><span class='tprice'>{esc(po['team_short'])}</span></div>"
                    f"<div class='ar'>➜</div><div class='transfer-row in'><span class='tag'>IN</span>{face_html(pi)}"
                    f"<span class='tname'>{esc(pi['web_name'])}</span><span class='tprice'>{esc(pi['team_short'])} · "
                    f"£{pi['now_cost']:.1f}m</span></div></div>")
    return "".join(rows)


def _fh_extra(x, players, out=None, ids=None):
    w = x["week"]
    reasons = "".join(f"<li>{esc(r)}</li>" for r in x["reasons"])
    st.markdown(f"<div class='cp-card'><h4>Why GW{w['gw']} is the week to look at</h4><ul>{reasons}</ul></div>", unsafe_allow_html=True)
    st.markdown("<div class='cp-stats'>" + _stat("Your best XI", f"{w['cur_xp']:.0f} xP") + _stat("Best normal transfers", f"{w['normal_xp']:.0f} xP")
                + _stat("Free Hit XI", f"{w['fh_xp']:.0f} xP", True) + "</div>", unsafe_allow_html=True)
    st.markdown(f"#### 🎩 The Free Hit team for GW{w['gw']}")
    st.caption("Built for this one gameweek only: all that matters is the best starting XI and captain. The bench is just the "
               "cheapest legal filler and later gameweeks are ignored — after the week your old squad returns. Tap a player for his profile.")
    if out is None:
        draw_readonly_squad(w["plan"].info, players, "fh")
        return
    chip_editor.summary(out, players, "fh", w["plan"], [w["k"]], "Free Hit", current_ids=ids)


def _wc_extra(x, players, out=None, ids=None):
    plan = x["plan"]
    cur = sum(k["cur_xp"] for k in plan["weeks"])
    new = sum(k["wc_xp"] for k in plan["weeks"])
    st.markdown("<div class='cp-stats'>" + _stat(f"Your squad, next {plan['horizon']} GWs", f"{cur:.0f} xP")
                + _stat("Wildcard squad", f"{new:.0f} xP", True) + _stat("Players changed", str(len(plan["changes"]))) + "</div>",
                unsafe_allow_html=True)
    st.markdown("#### 🃏 The Wildcard squad to build")
    st.caption(f"Planned for the next {plan['horizon']} gameweeks (later weeks count slightly less): good fixtures, a settled "
               "starting XI and a bench that will actually play. Tap a player for his profile.")
    if out is None:
        draw_readonly_squad(plan["plan"].info, players, "wc")
        if plan["changes"]:
            st.markdown("##### The moves")
            st.markdown(_changes_html(plan["changes"], players, {}), unsafe_allow_html=True)
        return
    chip_editor.summary(out, players, "wc", plan["plan"], list(range(1, plan["horizon"] + 1)), "Wildcard", current_ids=ids)


def _chip_tab(rep: dict, players=None, out=None, ids=None):
    lvl = rep["level"]
    status = {"used": "Already used", "locked": "Not available", "active": "Active this week"}.get(
        rep["status"], f"Available · use {'before the GW' + str(rep['window']) + ' deadline' if rep['window'] == C.CHIP_SPLIT_GW else 'before the season ends'}")
    st.markdown(f"<div class='cp-hero {lvl}'><div class='ic'>{rep['icon']}</div><div class='body'>"
                f"<div class='stat'>{esc(rep['name'])} · {esc(status)}</div><div class='head'>{esc(rep['headline'])}</div>"
                f"<div class='sub'>{esc(rep['detail'])}</div></div>"
                f"<div class='pill'>{_LEVEL_TXT.get(lvl, '')}</div></div>", unsafe_allow_html=True)
    if rep["weeks"]:
        title = {"FH": "How much a Free Hit would add each week (over your best normal transfers)",
                 "WC": "How much a Wildcard squad would add each week (over your current squad)"}.get(
            rep["chip"], "Next gameweeks (your current squad)")
        st.markdown(f"<div class='cp-note'><b>{esc(title)}</b></div>"
                    f"<div class='cp-weeks'>{''.join(_week_tile(w) for w in rep['weeks'])}</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='cp-note'>{esc(_HOW[rep['chip']])}</div>", unsafe_allow_html=True)
    x = rep.get("extra")
    if x and players is not None:
        {"tc": lambda: _tc_extra(x, players), "bb": lambda: _bb_extra(x), "fh": lambda: _fh_extra(x, players, out, ids),
         "wc": lambda: _wc_extra(x, players, out, ids)}[x["type"]]()
    if rep["later"] and rep["status"] == "available":
        st.markdown(f"<div class='cp-later'>🔭 <b>Further ahead in this chip window:</b> {esc(rep['later'])}</div>",
                    unsafe_allow_html=True)


@st.cache_resource(ttl=900, show_spinner=False, max_entries=24)
def _chip_reps(key, _out, ids, used, gw, active, bank, selling, ft):
    """The slow chip search, shared by every visit with the same squad (also survives a page reload)."""
    return planner.chip_report(_out, list(ids), list(used), gw, 6, active, bank,
                               dict(selling), ft)


def chip_page(out, players):
    ss = st.session_state
    sq = ss.squad
    st.markdown("### 🎯 Chips")
    if sq is None or len(sq.ids) != C.SQUAD_SIZE:
        st.info("Load or finish building a 15-man squad first — the chip advice is based on your own players.")
        return
    gw = out.next_gw
    st.markdown(_CHIP_CSS, unsafe_allow_html=True)
    key = (tuple(sorted(sq.ids)), round(sq.bank, 1), gw, int(ss.ft_input), tuple(map(tuple, sq.chips_used)), sq.active_chip,
           int(out.built_at // 600))
    cache = ss.get("_chip_cache")
    if cache and cache[0] == key:
        reps = cache[1]
    else:
        with st.spinner("Working out the best chip moments and squads…"):
            reps = _chip_reps(key, out, tuple(sq.ids), tuple(map(tuple, sq.chips_used)), gw, sq.active_chip, sq.bank,
                              tuple(sorted(dict(sq.selling).items())), int(ss.ft_input))
        ss["_chip_cache"] = (key, reps)
    st.markdown("<div class='cp-row'>" + "".join(
        f"<div class='cp-mini {r['level']}'><div class='ic'>{r['icon']}</div><div><div class='nm'>{esc(r['name'])}</div>"
        f"<div class='st'>{esc(r['headline'] if r['status'] != 'available' else ('Best: GW' + str(r['best_gw']) if r['best_gw'] and r['level'] != 'hold' else 'Keep it'))}</div></div></div>"
        for r in reps.values()) + "</div>", unsafe_allow_html=True)
    marks = {"used": "✔", "locked": "🚫", "active": "▶"}
    labels = [f"{r['icon']} {r['name']}" + (f" {marks[r['status']]}" if r["status"] in marks else "") for r in reps.values()]
    for tab, rep in zip(st.tabs(labels), reps.values()):
        with tab:
            _chip_tab(rep, players, out, list(sq.ids))
    st.caption("The 🏆 AI manager judges its chips the same way: it waits for a clearly good week and uses them before they expire.")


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
    images.warm(df["code"].tolist())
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
