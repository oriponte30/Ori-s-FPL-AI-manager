"""🏆 Beat the AI: a rules-faithful virtual manager vs. the real FPL teams of everyone with an account."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import ai_manager, auth, team
from core import config as C

from . import data, extra_pages
from .components import draw_readonly_squad, show_table

POS_ORDER = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}


def _label(players, pid, info=None) -> str:
    p = players.loc[pid]
    tag = ""
    if info and info.get("is_cap"):
        tag = " (C)"
    elif info and info.get("is_vice"):
        tag = " (V)"
    return f"{p['web_name']}{tag}"


def _squad_table(players, rec) -> pd.DataFrame:
    rows = []
    for pid in rec["played_ids"]:
        v = rec["info"][pid]
        p = players.loc[pid]
        rows.append({"Slot": "XI" if v["order"] <= 11 else f"Bench {v['order'] - 11}", "Pos": p["position"],
                     "Player": _label(players, pid, v), "Club": p["team_short"], "Price £m": float(p["now_cost"]),
                     "xP next GW": round(float(p["xp"]), 1), "_o": v["order"]})
    df = pd.DataFrame(rows).sort_values("_o")
    return df.drop(columns="_o").reset_index(drop=True)


def _human_totals(results: dict, users, me_id):
    gws = sorted(results)
    rows, series = [], {}
    for uid, email, tid in users:
        hist = data.entry_gameweeks(tid)
        if hist is None:
            continue
        by = {int(h["event"]): int(h.get("points", 0)) - int(h.get("event_transfers_cost", 0) or 0) for h in hist}
        if not all(g in by for g in gws):
            continue                                        # joined late / missing weeks: not comparable
        pts = [by[g] for g in gws]
        name = auth.display_name(email) + (" (you)" if uid == me_id else "")
        rows.append({"Manager": name, "Total": sum(pts), "Best GW": max(pts), "Last GW": pts[-1], "_me": uid == me_id})
        series[name] = pts
    return rows, series


def ai_page(out, players):
    ss = st.session_state
    st.markdown("### 🏆 Beat the AI")
    st.caption("A virtual manager plays the real rules — a fresh £100.0m squad, 1 free transfer a week (bank up to 5), −4 per "
               "extra transfer, real selling prices, one of each chip per half-season. Its squad is locked at each "
               "deadline and scored with real FPL points (captain, autosubs, chips, hits). Beat it over the same gameweeks.")
    for line in data.run_ai_cycle(int(out.built_at // 3600)):
        if line.startswith("error"):
            st.warning("The AI league couldn't update just now: " + line[6:])
    weeks, results = data.ai_league(int(out.built_at // 60))
    if not weeks:
        st.info("The AI hasn't started yet — its first squad appears here shortly before the next deadline.")
        return

    start_gw = min(weeks)
    me = ss.user.id if ss.get("user") else None

    # ---- standings ---------------------------------------------------------------------------------------------------
    if results:
        gws = sorted(results)
        ai_pts = [int(results[g]["net"]) for g in gws]
        rows = [{"Manager": "🤖 The AI", "Total": sum(ai_pts), "Best GW": max(ai_pts), "Last GW": ai_pts[-1], "_me": False}]
        hum, series = _human_totals(results, auth.list_linked_users(), me)
        rows += hum
        table = pd.DataFrame(rows).sort_values("Total", ascending=False).reset_index(drop=True)
        table.insert(0, "#", range(1, len(table) + 1))
        st.markdown(f"#### Standings · GW{gws[0]}–GW{gws[-1]}")
        show_table(table.drop(columns="_me"), row_class=lambda r: "ai" if "The AI" in str(r["Manager"])
                   else "me" if "(you)" in str(r["Manager"]) else "")
        mine = next((r for r in rows if r["_me"]), None)
        if mine:
            diff = mine["Total"] - sum(ai_pts)
            st.success(f"You're {diff} points ahead of the AI. 🎉") if diff > 0 else st.error(
                f"The AI leads you by {-diff} points.") if diff < 0 else st.info("Level with the AI.")
        elif me is not None:
            st.caption("Link your real FPL team (account panel) and have played every gameweek shown to join the table.")
        if len(gws) >= 2:                                   # a line needs at least two points
            chart = pd.DataFrame({"The AI": ai_pts, **{k: v for k, v in series.items() if "(you)" in k}}, index=gws).cumsum()
            st.line_chart(chart)
        st.caption("Humans are scored on their real FPL points minus transfer hits for the same gameweeks the AI has played.")
        extra_pages.report_card_panel(weeks, results)
    else:
        st.info(f"The AI starts with GW{start_gw}. Standings appear after that gameweek finishes.")

    # ---- the AI's upcoming squad -----------------------------------------------------------------------------------
    nxt = weeks.get(max(weeks))
    st.markdown(f"#### 🔮 AI squad for GW{nxt['gw']}")
    chips_used = ai_manager.chips_used_before(weeks, nxt["gw"] + 1)
    left = [C.CHIP_NAMES[k] for k, ok in team.chips_available(chips_used, nxt["gw"] + 1).items() if ok]
    if results:                                                # the AI's running season total, right above its squad
        net = [int(results[g]["net"]) for g in sorted(results)]
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("🏆 Season points", sum(net))
        s2.metric("Last GW", net[-1], delta=net[-1] - round(sum(net) / len(net)), help="Delta vs the AI's average week")
        s3.metric("Best GW", max(net))
        s4.metric("Avg per GW", f"{sum(net) / len(net):.1f}", help=f"Over {len(net)} gameweeks played")
    c1, c2, c3 = st.columns(3)
    c1.metric("Free transfers next week", nxt["ft_after"])
    c2.metric("Bank", f"£{nxt['bank']:.1f}m")
    c3.metric("Chip this week", C.CHIP_NAMES.get(nxt["chip"], "—"))
    draw_readonly_squad(nxt["info"], players)
    st.markdown("<div class='legend'>Cards show £ price · xP = expected points next gameweek · C/V captain/vice. "
                "A Free Hit squad is the one-week team that is actually played.</div>", unsafe_allow_html=True)
    with st.expander("📋 Squad table"):
        show_table(_squad_table(players, nxt))
    st.markdown(nxt["reason"])
    st.caption("Chips still available this half-season: " + (", ".join(left) or "none") + ". The squad can still change until "
               "the deadline as team news arrives.")

    # ---- history ---------------------------------------------------------------------------------------------------
    if results:
        st.markdown("#### 📜 Past gameweeks")
        for g in sorted(results, reverse=True):
            r, rec = results[g], weeks.get(g)
            title = f"GW{g}: {r['net']} pts" + (f" · {C.CHIP_NAMES[r['chip']]}" if r.get("chip") else "") + (
                f" · hit −{r['hit']}" if r["hit"] else "")
            with st.expander(title):
                cap = r.get("captain")
                if cap is not None and cap in players.index:
                    st.write(f"Captain: **{players.at[cap, 'web_name']}**" + (" (vice stepped in)" if r["captain_was_vice"] else ""))
                for a, b in r["autosubs"]:
                    st.write(f"Auto-sub: {players.at[a, 'web_name']} → {players.at[b, 'web_name']}")
                if rec:
                    st.markdown(rec["reason"])
                show_table(pd.DataFrame([{"Player": players.at[x["id"], "web_name"], "Pts": x["pts"], "×": x["mult"],
                                          "Role": x["role"]} for x in r["players"] if x["id"] in players.index]))
