"""The newer panels and pages: captain picker, squad health, share card, season review, mini-leagues, multi-week planner,
player compare, AI report card and the Telegram alerts panel."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core import config as C
from core import insights, league, multiplan, sharecard, telegram, user_store
from core.lineup import lineup_points

from . import actions, data
from .components import esc, face_html, show_table, wide_button

TAG_LABEL = {"top": ("🥇 Top pick", "gold"), "safe": ("🛡️ Safest", "green"), "differential": ("🎯 Differential", "blue")}


def _team_id():
    ss = st.session_state
    if ss.get("is_draft") or ss.get("user") is None:
        return None
    tid = ss.get("loaded_id") or ss.user.team_id
    return str(tid) if tid else None


# =============================================================================================================
# Squad page: captain picker, squad health, share card
# =============================================================================================================
def health_banner(out, players, sq):
    rows = insights.squad_health(out, sq.ids, sq.info, sq.bank, sq.selling)
    rows = [r for r in rows if r["starter"] or r["severity"] != "minor"]
    if not rows:
        return
    items = []
    for r in rows[:6]:
        icon = {"out": "🔴", "doubt": "🟠", "minor": "🟡"}[r["severity"]]
        news = f" — {esc(r['news'])}" if r["news"] else ""
        rep = r["replacement"]
        fix = (f"<div class='hl-fix'>Replace with <b>{esc(rep['name'])}</b> ({esc(rep['team_short'])}, £{rep['price']:.1f}m, "
               f"{rep['xp3']:.1f} xP over 3 GWs)</div>") if rep else ""
        role = "starter" if r["starter"] else "bench"
        items.append(f"<div class='hl-row'><div class='hl-ic'>{icon}</div><div><div class='hl-t'><b>{esc(r['name'])}</b> "
                     f"({esc(r['team_short'])}, {role}) · {esc(r['status'])} · {r['chance']:.0f}% to play{news}</div>{fix}</div></div>")
    st.markdown("<div class='hl'><div class='hl-h'>🚑 Squad health — check these before the deadline</div>"
                + "".join(items) + "</div>", unsafe_allow_html=True)


def captain_panel(out, players, sq):
    if len(sq.ids) != C.SQUAD_SIZE or sq.vacancies:
        return
    starters = [i for i in sq.ids if sq.info.get(i, {}).get("order", 99) <= 11] or sq.ids
    cur = next((i for i, v in sq.info.items() if v.get("is_cap")), None)
    res = insights.captain_picks(out, starters, current_captain=cur, n=5)
    if not res["picks"]:
        return
    with st.container(border=True, key="cap_panel"):
        st.markdown(f"#### 👑 Captain picker · GW{out.next_gw}")
        cp = res["current"]
        best = res["best"]
        if cp is not None and cp["id"] != best["id"] and res["gain"] >= 0.5:
            st.markdown(f"<div class='tdo'>Switch the armband to <b>{esc(best['name'])}</b> — worth "
                        f"<b>+{res['gain']:.1f} xP</b> over {esc(cp['name'])}.</div>", unsafe_allow_html=True)
        elif cp is not None and cp["id"] == best["id"]:
            st.success(f"✅ {best['name']} is already your captain — the best option in your starting XI.")
        cols = st.columns(len(res["picks"]))
        for col, p in zip(cols, res["picks"]):
            tags = "".join(f"<span class='cp-tag {TAG_LABEL[t][1]}'>{TAG_LABEL[t][0]}</span>" for t in p["tags"] if t in TAG_LABEL)
            cur_tag = "<span class='cp-tag gray'>Current captain</span>" if p["is_current"] else ""
            with col:
                st.markdown(f"<div class='cp-card{' best' if p['tags'][:1] == ['top'] else ''}'>"
                            f"{face_html(players.loc[p['id']])}"
                            f"<div class='cp-name'>{esc(p['name'])}</div>"
                            f"<div class='cp-sub'>{esc(p['team_short'])} · {esc(p['position'])}</div>"
                            f"<div class='cp-xp'>{p['xp']:.1f}<span> xP</span></div>"
                            f"<div class='cp-tags'>{tags}{cur_tag}</div>"
                            f"<div class='cp-why'>{esc(p['reason'])}</div></div>", unsafe_allow_html=True)
                if not p["is_current"]:
                    wide_button("Make captain", key=f"capmk_{p['id']}", on_click=actions.make_captain, args=(p["id"],))
        st.caption("Ranked by reliability-adjusted expected points for the next gameweek (a nailed-on player beats a "
                   "coin-flip with the same average). 🎯 Differential = a strong option few managers own.")


def share_panel(out, players, sq):
    if len(sq.ids) != C.SQUAD_SIZE or sq.vacancies:
        return
    with st.expander("📤 Share your team"):
        xp = st.session_state.score
        pts = lineup_points(sq.info, xp)
        cap = next((players.at[i, "web_name"] for i, v in sq.info.items() if v.get("is_cap")), "—")
        try:
            png = sharecard.team_card(players, sq.info, f"My GW{out.next_gw} team",
                                      f"Projected {pts:.1f} xP · £{sq.bank:.1f}m in the bank",
                                      f"Captain: {cap}")
        except Exception:                                    # noqa: BLE001 - a picture is a bonus, never an error page
            st.caption("Couldn't draw the picture just now.")
            return
        st.image(png, width=360)
        st.download_button("⬇️ Download picture", png, file_name=f"gw{out.next_gw}_team.png", mime="image/png",
                           key="share_dl")


# =============================================================================================================
# Players page: browse / compare
# =============================================================================================================
def players_page(out, players):
    from . import pages
    t1, t2 = st.tabs(["📖 Browse", "⚖️ Compare"])
    with t1:
        pages.db_page(out, players)
    with t2:
        compare_panel(out, players)


def _cmp_label(players):
    return lambda i: f"{players.at[i, 'web_name']} ({players.at[i, 'team_short']}, {players.at[i, 'position']}, £{players.at[i, 'now_cost']:.1f}m)"


def compare_panel(out, players):
    st.markdown("### ⚖️ Compare players")
    st.caption("Pick two or three players to see who is better value for the next gameweek and the next five.")
    order = list(players.sort_values("xp", ascending=False).index)
    pick = st.multiselect("Players", order, key="cmp_ids", max_selections=3, format_func=_cmp_label(players),
                          placeholder="Type a name…")
    if len(pick) < 2:
        st.info("Choose at least two players.")
        return
    c = insights.compare_players(out, pick)
    win = c["winners"]
    rows = [("Price", "price", "£{:.1f}m"), ("Owned by", "own", "{:.1f}%"), ("Chance to play", "chance", "{:.0f}%"),
            ("Next opponent", "opponent", "{}"), ("xP next GW", "xp", "{:.1f}"), ("xP next 3 GWs", "xp3", "{:.1f}"),
            ("xP next 5 GWs", "xp5", "{:.1f}"), ("Recent form", "form", "{:.1f}"), ("Season points", "total_points", "{:.0f}")]
    head = "".join(f"<th>{face_html(players.loc[p['id']])}<div>{esc(p['name'])}</div><small>{esc(p['team_short'])} · "
                   f"{esc(p['position'])}</small></th>" for p in c["players"])
    body = ""
    for label, key, fmt in rows:
        cells = "".join(f"<td class='{'win' if win.get(key) == p['id'] else ''}'>{esc(fmt.format(p[key]))}</td>" for p in c["players"])
        body += f"<tr><th>{label}</th>{cells}</tr>"
    st.markdown(f"<div class='ptw'><table class='cmp'><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table></div>",
                unsafe_allow_html=True)
    if c["verdict"]:
        st.markdown(f"<div class='tdo'>{c['verdict'].replace('**', '')}</div>", unsafe_allow_html=True)


# =============================================================================================================
# Beat the AI: report card
# =============================================================================================================
def report_card_panel(weeks, results):
    rc = insights.report_card(weeks, results)
    with st.expander("📊 How accurate is the model? (the AI's report card)"):
        if not rc["n"]:
            st.caption("Appears after the first finished gameweek.")
            return
        st.markdown(insights.report_card_text(rc))
        c1, c2, c3 = st.columns(3)
        c1.metric("Average miss", f"{rc['mae']:.1f} pts")
        c2.metric("Within 10 pts", f"{rc['within10'] * 100:.0f}% of weeks")
        c3.metric("Bias", f"{rc['bias']:+.1f} pts", help="Actual minus predicted. Negative = the model was too optimistic.")
        df = pd.DataFrame({"Predicted": [r["predicted"] for r in rc["rows"]], "Actual": [r["actual"] for r in rc["rows"]]},
                          index=[f"GW{r['gw']}" for r in rc["rows"]])
        st.bar_chart(df)
        st.caption("Points before transfer hits. Football is noisy: a few weeks of misses is normal, a steady bias is not.")


# =============================================================================================================
# Season page: my season + mini-leagues
# =============================================================================================================
def season_page(out, players):
    st.markdown("### 📈 Season")
    tid = _team_id()
    if tid is None:
        st.info("Link your real FPL team (account panel in the sidebar) to see your season review and mini-leagues.")
        return
    t1, t2 = st.tabs(["📈 My season", "🏟️ Mini-leagues"])
    with t1:
        _my_season(out, players, tid)
    with t2:
        _leagues(out, players, tid)


def _my_season(out, players, tid):
    last = max(out.finished) if out.finished else 0
    if last < 1:
        st.info("No gameweeks have finished yet.")
        return
    with st.spinner("Reading your season…"):
        sd = data.season_data(tid, int(last))
    if not sd or not sd["history"]:
        st.warning("Couldn't read your season from the FPL servers. Try again in a moment.")
        return
    s = insights.season_summary(sd["history"])
    if not s["n"]:
        st.info("Nothing to review yet.")
        return
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total points", s["total"])
    c2.metric("Average per GW", f"{s['average']:.1f}")
    c3.metric("Points lost to hits", f"−{s['hits']}", help=f"{s['transfers']} transfers made so far")
    c4.metric("Points left on the bench", s["bench"])
    st.caption(f"Best week: GW{s['best'][0]} ({s['best'][1]} pts) · worst week: GW{s['worst'][0]} ({s['worst'][1]} pts)")
    if len(s["ranks"]) >= 2:
        rk = pd.DataFrame({"GW": [g for g, _ in s["ranks"]], "Overall rank": [r for _, r in s["ranks"]]})
        try:
            st.vega_lite_chart(rk, {"mark": {"type": "line", "point": True, "color": "#e74c3c"},
                                    "encoding": {"x": {"field": "GW", "type": "ordinal"},
                                                 "y": {"field": "Overall rank", "type": "quantitative",
                                                       "scale": {"reverse": True, "zero": False}}}}, width="stretch")
        except Exception:                                    # noqa: BLE001
            st.line_chart(rk.set_index("GW"))
        st.caption("Overall rank by gameweek (higher on the chart is better).")

    live = data.live_points(tuple(out.finished))
    ta = insights.transfer_audit(sd["transfers"], live, players, int(last))
    st.markdown("#### 🔁 Did your transfers pay off?")
    if ta["rows"]:
        net = ta["total"] - s["hits"]
        kind = "tdo" if net >= 0 else "twait"
        st.markdown(f"<div class='{kind}'>Over the five gameweeks after each move, the players you bought scored "
                    f"<b>{ta['total']:+.0f}</b> points compared with the players you sold; after <b>−{s['hits']}</b> in hits "
                    f"that is <b>{net:+.0f}</b> net. {ta['good']} moves paid off, {ta['bad']} didn't.</div>", unsafe_allow_html=True)
        df = pd.DataFrame([{"GW": r["gw"], "Sold": r["out"], "Bought": r["in"], "Sold pts": int(r["out_pts"]),
                            "Bought pts": int(r["in_pts"]), "Difference": int(r["diff"])} for r in reversed(ta["rows"])])
        show_table(df, signed=("Difference",))
    else:
        st.caption("No completed transfers to review yet.")

    ca = insights.captain_audit(sd["picks"], live, players)
    st.markdown("#### 👑 Captaincy")
    if ca["n"]:
        st.markdown(f"<div class='{'tdo' if ca['hit_rate'] >= 0.4 else 'twait'}'>Your captains earned <b>{ca['total_from_captain']:.0f}</b> "
                    f"points. You picked the best starter in {ca['hit_rate'] * 100:.0f}% of weeks; perfect hindsight would "
                    f"have added <b>{ca['regret']:.0f}</b> more.</div>", unsafe_allow_html=True)
        df = pd.DataFrame([{"GW": r["gw"], "Captain": r["captain"], "Pts": int(r["cap_pts"]), "Best starter": r["best"],
                            "Best pts": int(r["best_pts"]), "Missed": -int(r["regret"])} for r in reversed(ca["rows"])])
        show_table(df, signed=("Missed",))
    else:
        st.caption("No captain history to review yet.")


def _leagues(out, players, tid):
    st.caption("See what your mini-league rivals own and captain, and what that means for your picks. "
               "Squads shown are as of the last finished gameweek.")
    leagues = data.my_leagues(tid) or []
    opts = {f"{l['name']}": l["id"] for l in leagues}
    c1, c2 = st.columns([2, 1])
    with c1:
        choice = st.selectbox("Your leagues", list(opts) or ["—"], key="league_pick",
                              disabled=not opts, help="Private classic leagues your team is in.")
    with c2:
        manual = st.text_input("…or a league ID", key="league_manual", placeholder="e.g. 123456")
    lid = None
    if manual.strip().isdigit():
        lid = int(manual.strip())
    elif opts:
        lid = opts.get(choice)
    if lid is None:
        st.info("Pick one of your leagues or type a league ID (the number in the league page's web address).")
        return
    gw = max(out.finished) if out.finished else None
    if gw is None:
        st.info("Available after the first gameweek has finished.")
        return
    with st.spinner("Spying on your rivals…"):
        d = data.league_data(lid, tid, int(gw))
    if not d or not d["rows"]:
        st.warning("Couldn't read that league. Check the ID, and that the league isn't private to its members.")
        return
    rep = league.league_report(d, int(tid), out, players)
    st.markdown(f"#### {esc(rep['name'])}")
    if rep["my_rank"] is None:
        st.caption("Your team isn't among the rows read, so comparisons with you are limited.")
    elif rep["mode"] == "chasing":
        st.markdown(f"<div class='twait'>You're <b>#{rep['my_rank']}</b>, <b>{rep['gap_to_leader']}</b> points behind the leader — "
                    "differentials are how you catch up.</div>", unsafe_allow_html=True)
    else:
        st.markdown("<div class='tdo'>You're <b>top of the league</b>. Covering the template protects your lead.</div>",
                    unsafe_allow_html=True)
    if rep["cap_advice"]:
        st.markdown(f"**👑 Captain vs your rivals:** {rep['cap_advice']}")
    nm = {"WC": "WC", "FH": "FH", "TC": "TC", "BB": "BB"}
    tbl = pd.DataFrame([{"#": r["rank"], "Manager": ("⭐ " if r["me"] else "") + r["manager"], "Team": r["team"],
                         "Points": r["total"], "Gap to you": r["gap"] if r["gap"] is not None else 0, "Last GW": r["last"],
                         "Captain": r["captain"], "Shared players": r["overlap"] if r["overlap"] is not None else "—",
                         "Chips left": " ".join(nm[c] for c in r["chips"]) or "—"} for r in rep["table"]])
    show_table(tbl, signed=("Gap to you",), row_class=lambda r: "me" if str(r["Manager"]).startswith("⭐") else "")
    if rep["truncated"]:
        st.caption(f"Showing the top {len(rep['table'])} of a larger league.")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**🎯 Your differentials** (few rivals own them)")
        if rep["differentials"]:
            show_table(pd.DataFrame([{"Player": d_["name"], "Rivals owning": f"{d_['share'] * 100:.0f}%", "xP": d_["xp"]}
                                     for d_ in rep["differentials"][:8]]))
        else:
            st.caption("None — your squad looks like everyone else's.")
    with c2:
        st.markdown("**🧩 Template players you don't own** (most rivals have them)")
        if rep["missing"]:
            show_table(pd.DataFrame([{"Player": d_["name"], "Rivals owning": f"{d_['share'] * 100:.0f}%", "xP": d_["xp"]}
                                     for d_ in rep["missing"][:8]]))
        else:
            st.caption("You own every heavily-owned player.")
    if rep["captains"]:
        st.caption("Rival captains last gameweek: " + ", ".join(f"{c['name']} {c['share'] * 100:.0f}%" for c in rep["captains"]))


# =============================================================================================================
# Planner
# =============================================================================================================
def _plan_keys(gw):
    return f"plan_out_{gw}", f"plan_in_{gw}"


def _set_plan_state(out, plan: dict):
    ss = st.session_state
    for k in range(multiplan.PLAN_WEEKS):
        gw = out.next_gw + k
        ko, ki = _plan_keys(gw)
        mv = plan.get(gw, {})
        ss[ko], ss[ki] = list(mv.get("out", [])), list(mv.get("in", []))


def _read_plan(out) -> dict:
    ss = st.session_state
    plan = {}
    for k in range(multiplan.PLAN_WEEKS):
        gw = out.next_gw + k
        ko, ki = _plan_keys(gw)
        o, i = list(ss.get(ko, [])), list(ss.get(ki, []))
        if o or i:
            plan[gw] = {"out": [int(x) for x in o], "in": [int(x) for x in i]}
    return plan


def planner_page(out, players):
    ss, sq = st.session_state, st.session_state.squad
    st.markdown("### 🗓️ Multi-week transfer planner")
    st.caption("Plan your moves for the next few gameweeks, see the free transfers, hits and expected points of each step, "
               "and get warned if injury news changes the plan. Saved to your account.")
    if sq is None or len(sq.ids) != C.SQUAD_SIZE or sq.vacancies:
        st.info("Load or finish building a full 15-player squad first.")
        return
    uid = ss.user.id
    if not ss.plan_loaded:
        try:
            plan, snap = user_store.load_plan(uid)
        except Exception:                                    # noqa: BLE001
            plan, snap = {}, {}
        _set_plan_state(out, {g: v for g, v in plan.items() if g >= out.next_gw})
        ss.plan_snapshot, ss.plan_loaded = snap, True

    ft = max(0, ss.ft_input - sq.transfers_made())
    plan = _read_plan(out)
    sim = multiplan.simulate(out, sq.ids, sq.bank, sq.selling, ft, plan)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Free transfers now", ft)
    c2.metric("Bank", f"£{sq.bank:.1f}m")
    c3.metric(f"Plan vs holding ({multiplan.PLAN_WEEKS} GWs)", f"{sim['total_delta']:+.1f} xP")
    c4.metric("Hits in the plan", f"−{sim['total_hits']}" if sim["total_hits"] else "0")
    for a in multiplan.plan_alerts(out, plan, ss.plan_snapshot):
        st.warning(a)

    b1, b2, b3 = st.columns(3)
    with b1:
        if wide_button("🤖 Suggest a plan", key="plan_suggest", type="primary"):
            with st.spinner("Planning the next gameweeks…"):
                sug = multiplan.suggest(out, sq.ids, sq.bank, sq.selling, ft, weeks=3)
            _set_plan_state(out, sug)
            st.rerun()
    with b2:
        if wide_button("💾 Save plan", key="plan_save"):
            snap = multiplan.snapshot(out, plan)
            try:
                user_store.save_plan(uid, plan, snap)
                ss.plan_snapshot = snap
                actions.flash("Plan saved.", "💾")
            except Exception:                                # noqa: BLE001
                actions.flash("Couldn't save the plan right now.", "❌")
            st.rerun()
    with b3:
        if wide_button("🗑️ Clear plan", key="plan_clear"):
            _set_plan_state(out, {})
            try:
                user_store.clear_plan(uid)
            except Exception:                                # noqa: BLE001
                pass
            ss.plan_snapshot = {}
            st.rerun()

    label = _cmp_label(players)
    prev_ids = list(sq.ids)
    for w in sim["weeks"]:
        gw, ko, ki = w["gw"], *_plan_keys(w["gw"])
        has = bool(plan.get(gw))
        title = f"GW{gw}" + (f" · {w['used']} transfer{'s' if w['used'] != 1 else ''}" if w["used"] else " · no transfers")
        if w["used"]:
            title += f" · {w['delta']:+.1f} xP" + (f" · −{w['hit']} hit" if w["hit"] else "")
        with st.expander(title, expanded=has or w["k"] == 1):
            st.caption(f"{w['ft']} free transfer{'s' if w['ft'] != 1 else ''} available · bank after this week £{w['bank']:.1f}m")
            sell_opts = prev_ids
            ss[ko] = [x for x in ss.get(ko, []) if x in sell_opts]
            buy_opts = [i for i in players.sort_values("xp", ascending=False).index if i not in prev_ids]
            ss[ki] = [x for x in ss.get(ki, []) if x in buy_opts]
            c1, c2 = st.columns(2)
            with c1:
                st.multiselect("Sell", sell_opts, key=ko, format_func=label, placeholder="Players to sell")
            with c2:
                st.multiselect("Buy", buy_opts, key=ki, format_func=label, placeholder="Players to buy")
            for e in w["errors"]:
                st.error(e)
            if w["pairs"]:
                st.markdown("".join(f"<div class='transfer-row'><span class='tag'>OUT</span><span class='tname'>{esc(players.at[o, 'web_name'])}</span>"
                                    f"<span class='tprice'>→</span><span class='tag' style='background:#27ae60'>IN</span>"
                                    f"<span class='tname'>{esc(players.at[i, 'web_name'])}</span>"
                                    f"<span class='tprice'>£{players.at[i, 'now_cost']:.1f}m</span></div>" for o, i in w["pairs"]),
                            unsafe_allow_html=True)
            st.caption(f"Starting XI projected at {w['pts']:.1f} xP (holding your current squad: {w['base_pts']:.1f}).")
        prev_ids = w["ids"]
    st.caption("Projections use the model's expected points for each future gameweek. New signings are valued at today's "
               "price, so real selling prices may differ slightly.")


# =============================================================================================================
# Account panel: Telegram alerts
# =============================================================================================================
def telegram_panel():
    ss = st.session_state
    with st.expander("🔔 Deadline alerts (Telegram)"):
        if not telegram.configured():
            st.caption("Not switched on yet — the site owner needs to add a Telegram bot to the site settings.")
            return
        try:
            chat = user_store.get_telegram(ss.user.id)
        except Exception:                                    # noqa: BLE001
            st.caption("Alerts are unavailable right now.")
            return
        if chat:
            st.success("Linked ✅ — you'll get a summary about 24 hours and 3 hours before each deadline.")
            c1, c2 = st.columns(2)
            with c1:
                wide_button("Send a test", on_click=actions.telegram_test, key="tg_test")
            with c2:
                wide_button("Switch off", on_click=actions.telegram_unlink, key="tg_off")
        else:
            bot = telegram.bot_name()
            st.markdown(f"1. Open Telegram and message **@{bot or 'the bot'}**\n"
                        f"2. Send it this code: `{telegram.link_code(ss.user.id)}`\n3. Come back and press **Check**.")
            wide_button("Check", on_click=actions.telegram_check, key="tg_check", type="primary")
        if ss.tg_error:
            st.error(ss.tg_error)
