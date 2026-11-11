"""The app's screens. Each function renders one page; callbacks live in actions.py."""
from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd
import streamlit as st

from core import config as C
from core import decision, images, optimizer, team
from core.lineup import best_lineup, lineup_points
from core.model import safe_xp
from core.model import plan_scores
from core.squad import Squad

from . import actions, data, extra_pages, shot_page
from .components import (move_row_html, breakdown_html, draw_squad, esc, face_html, show_table, insight_notes, market_card, rating_card, state_icon,
                         wide_button)

POS_NAMES = {"GKP": "🧤 Goalkeepers", "DEF": "🛡️ Defenders", "MID": "🪄 Midfielders", "FWD": "⚔️ Forwards"}
SORTS = {"xP next GW": "xp", "xP horizon": "plan", "Price": "now_cost", "Ownership": "selected_by_percent",
         "Form": "pts_recent", "Value": "value"}
POS_ICON = {"GKP": "🧤", "DEF": "🛡️", "MID": "🪄", "FWD": "⚔️"}
BADGE = "https://resources.premierleague.com/premierleague/badges/70/t{code}.png"


def fdr_dot(d) -> str:
    return "🟢" if d <= 2 else "⚪" if d <= 3 else "🟠" if d <= 4 else "🔴"


def _rows(df: pd.DataFrame):
    return df.to_dict("records")


# =============================================================================================================
# My squad
# =============================================================================================================
def squad_page(out, players, horizon):
    ss, sq = st.session_state, st.session_state.squad
    pos_of = players["position"].to_dict()
    complete = len(sq.ids) == C.SQUAD_SIZE and not sq.vacancies
    shot_page.panel(out, players)
    if sq.bank < -1e-9:
        st.error(f"💸 Not enough budget: this squad is £{abs(sq.bank):.1f}m over. FPL won't accept it until you free up money "
                 "(swap a player for a cheaper one).")

    if complete:
        plan = plan_scores(players, horizon)
        mine = lineup_points(best_lineup(sq.ids, pos_of, plan.to_dict()), plan.to_dict())
        budget = round(sq.bank + sq.value(players), 1)
        best = data.best_possible(out.built_at, ss.half_life, horizon, budget)
        rating = int(np.clip(mine / best * 100 if best > 0 else 0, 1, 100))
        rating_card(rating, f"Your best XI scores {rating}% of the best XI buildable with your £{budget:.1f}m "
                            f"over the next {horizon} gameweek{'s' if horizon > 1 else ''}.")
        xp = ss.score
        cur = lineup_points(sq.info, xp)
        top = lineup_points(best_lineup(sq.ids, pos_of, xp), xp)
        c1, c2 = st.columns([3, 1.2])
        with c1:
            if top - cur > 0.15:
                st.info(f"✨ Your current lineup is projected at **{cur:.1f}** pts; the best arrangement of this "
                        f"squad is **{top:.1f}** (+{top - cur:.1f}).")
            else:
                st.success(f"✅ Your lineup is projected at **{cur:.1f}** pts — the best arrangement of this squad.")
        with c2:
            if top - cur > 0.15:
                wide_button("✨ Auto-pick best XI", on_click=actions.auto_lineup)
    elif sq.vacancies:
        if ss.is_draft:
            left = len(sq.vacancies)
            c1, c2 = st.columns([3, 1.3])
            with c1:
                st.info(f"🏗️ Building a new squad from scratch — £{sq.bank:.1f}m left, "
                        f"{left} slot{'s' if left != 1 else ''} to fill. Click a ➕ on the pitch to pick a "
                        "player, or let the AI draft the rest.")
            with c2:
                wide_button("🤖 Auto-build with AI", on_click=actions.auto_build_squad, type="primary")
        else:
            st.info("🧩 You have empty slots. Click a ➕ slot on the pitch to pick a replacement.")

    if ss.mode == "swap":
        src = players.loc[ss.swap_src]
        c1, c2 = st.columns([4, 1])
        c1.warning(f"🔄 Pick who to swap with **{src['web_name']}** — highlighted players are valid moves.")
        with c2:
            wide_button("Cancel swap", on_click=actions.cancel_swap)

    if complete and not ss.is_draft:
        extra_pages.health_banner(out, players, sq)
    draw_squad(sq, players, "pitch")
    st.markdown("<div class='legend'>Cards show £ price · <b>xP</b> = this model's expected points next gameweek · "
                "🚑 doubtful/injured · 🔥/❄️ form hotter/colder than the season · C/V captain/vice.</div>",
                unsafe_allow_html=True)
    if complete:
        extra_pages.captain_panel(out, players, sq)

    if complete and not ss.is_draft:
        _moves_checklist(sq, players, out)

    extra_pages.share_panel(out, players, sq)

    with st.expander("📋 Squad table (xP by gameweek)"):
        t = players.loc[sq.ids].copy()
        t["order"] = [sq.info[i]["order"] for i in t.index]
        t = t.sort_values("order")
        cols = {"web_name": "Player", "position": "Pos", "team_short": "Team", "now_cost": "£m", "xp": "xP GW+0"}
        show = t[list(cols)].rename(columns=cols)
        for k in range(2, 6):
            if f"xp_g{k}" in t:
                show[f"GW+{k - 1}"] = t[f"xp_g{k}"].round(1)
        show["Next"] = t["next_opponent"]
        show["xP GW+0"] = show["xP GW+0"].round(1)
        show_table(show)


def moves_text(sq, players, next_gw) -> list:
    """Plain-text steps to copy this squad onto the official FPL site (the app itself is read-only)."""
    steps = []
    outs = [i for i in sq.baseline_ids if i not in sq.ids]
    ins = [i for i in sq.ids if i not in sq.baseline_ids]
    if outs and len(outs) == len(ins):
        for o, n in decision.pair_transfers(players, outs, ins, bank=None, selling=None):
            steps.append(f"Transfer: sell {players.at[o, 'web_name']} ({players.at[o, 'team_short']}) → "
                         f"buy {players.at[n, 'web_name']} ({players.at[n, 'team_short']}, £{players.at[n, 'now_cost']:.1f}m)")
        hit = sq.hit_cost()
        steps.append(f"That is {len(outs)} transfer(s) with {sq.free_left} free" + (f" → a −{hit} point hit." if hit else " → no hit."))
    if sq.active_chip:
        steps.append(f"Play chip: {C.CHIP_NAMES[sq.active_chip]} (choose it on the Transfers page before confirming)")
    cap = next((i for i, v in sq.info.items() if v["is_cap"]), None)
    vice = next((i for i, v in sq.info.items() if v["is_vice"]), None)
    if cap is not None:
        steps.append(f"Captain: {players.at[cap, 'web_name']}" + (f", vice: {players.at[vice, 'web_name']}" if vice is not None else ""))
    xi = sorted((v["order"], i) for i, v in sq.info.items())
    steps.append("Starting XI: " + ", ".join(players.at[i, "web_name"] for o, i in xi if o <= 11))
    steps.append("Bench (in order): " + ", ".join(players.at[i, "web_name"] for o, i in xi if o > 11))
    return steps


def moves_html(sq, players, next_gw) -> str:
    """The checklist as a numbered timeline: transfers (out -> in), chip, captain, starting XI by line, bench."""
    from html import escape as esc
    nm = lambda i: esc(str(players.at[i, "web_name"]))          # noqa: E731
    steps, chips = [], []
    outs = [i for i in sq.baseline_ids if i not in sq.ids]
    ins = [i for i in sq.ids if i not in sq.baseline_ids]
    hit = sq.hit_cost()
    if outs and len(outs) == len(ins):
        rows = "".join(move_row_html(players, o, n) for o, n in decision.pair_transfers(players, outs, ins, bank=None, selling=None))
        pill = f"<span class='mv-pill bad'>−{hit} pt hit</span>" if hit else "<span class='mv-pill ok'>no hit</span>"
        chips.append(f"<span class='mv-chip'>🔁 {len(outs)} transfer{'s' if len(outs) != 1 else ''}</span>")
        chips.append(f"<span class='mv-chip {'bad' if hit else 'ok'}'>{'−%d pt hit' % hit if hit else 'no hit'}</span>")
        steps.append(("Make your transfers", f"{len(outs)} with {sq.free_left} free", rows, pill))
    else:
        chips.append("<span class='mv-chip'>🔁 no transfers</span>")
    if sq.active_chip:
        chips.append(f"<span class='mv-chip gold'>⚡ {esc(C.CHIP_NAMES[sq.active_chip])}</span>")
        steps.append((f"Play your {esc(C.CHIP_NAMES[sq.active_chip])}", "choose it on the Transfers page before confirming", "", ""))
    cap = next((i for i, v in sq.info.items() if v["is_cap"]), None)
    vice = next((i for i, v in sq.info.items() if v["is_vice"]), None)
    if cap is not None:
        chips.append(f"<span class='mv-chip'>👑 {nm(cap)}</span>")
        body = (f"<div class='mv-caps'><div class='mv-capcard'>{face_html(players.loc[cap])}<div><span class='mv-cap'>C</span>"
                f"<b>{nm(cap)}</b><i>captain · {esc(players.at[cap, 'team_short'])}</i></div></div>")
        if vice is not None:
            body += (f"<div class='mv-capcard vc'>{face_html(players.loc[vice])}<div><span class='mv-cap vc'>V</span>"
                     f"<b>{nm(vice)}</b><i>vice-captain · {esc(players.at[vice, 'team_short'])}</i></div></div>")
        steps.append(("Set your captain", "double points for C; V steps in if C doesn't play", body + "</div>", ""))
    xi = sorted((v["order"], i) for i, v in sq.info.items())
    starters, bench = [i for o, i in xi if o <= 11], [i for o, i in xi if o > 11]
    lines = ""
    for pos, lab in (("GKP", "GK"), ("DEF", "DEF"), ("MID", "MID"), ("FWD", "FWD")):
        ps = [i for i in starters if players.at[i, "position"] == pos]
        if ps:
            lines += (f"<div class='mv-line'><span class='mv-pos {pos}'>{lab}</span>"
                      + "".join(f"<span class='mv-p'>{nm(i)}</span>" for i in ps) + "</div>")
    steps.append(("Pick your starting XI", f"{len(starters)} players", lines, ""))
    bn = "".join(f"<span class='mv-p-b'><em>{k}</em>{nm(i)}<small>{esc(players.at[i, 'position'])}</small></span>" for k, i in enumerate(bench, 1))
    steps.append(("Order your bench", "first sub is the one who comes on first", f"<div class='mv-pl'>{bn}</div>", ""))
    out = ["<div class='mv'><div class='mv-top'>" + "".join(chips) + "</div><div class='mv-steps'>"]
    for n, (title, sub, body, pill) in enumerate(steps, 1):
        out.append(f"<div class='mv-step'><div class='mv-num'>{n}</div><div class='mv-card'><div class='mv-h'>{title}"
                   f"<span class='mv-sub'>{sub}</span>{pill}</div>{body}</div></div>")
    out.append("</div></div>")
    return "".join(out)


def _moves_checklist(sq, players, out):
    with st.expander("📝 Moves checklist — apply this on the official FPL site"):
        st.caption("This app only reads your team; it can't change it. Make these changes on the FPL site before the deadline.")
        st.markdown(moves_html(sq, players, out.next_gw), unsafe_allow_html=True)
        c1, c2 = st.columns([1, 1])
        with c1:
            try:
                st.link_button("Open the FPL transfers page ↗", "https://fantasy.premierleague.com/transfers", use_container_width=True)
            except AttributeError:
                st.markdown("[Open the FPL transfers page ↗](https://fantasy.premierleague.com/transfers)")
        with c2:
            with st.popover("📋 Copy as text", use_container_width=True):
                steps = moves_text(sq, players, out.next_gw)
                st.code("\n".join(f"{n}. {t}" for n, t in enumerate(steps, 1)), language=None)


# =============================================================================================================
# AI lab
# =============================================================================================================
def _player_label(players):
    return {i: f"{r.web_name} ({r.team_short}, £{r.now_cost:.1f}m)" for i, r in players.iterrows()}


def lab_page(out, players):
    ss, sq = st.session_state, st.session_state.squad
    horizon = ss.horizon
    st.markdown("### 🧪 What-If Board: AI Optimization")
    st.caption("The AI plans over the gameweeks set in the sidebar, counts transfer hits, and respects budget, "
               "club limits and formations.")
    c1, c2, c3 = st.columns([1, 1, 2])
    with c1:
        strategy = st.selectbox("Strategy", ["Hybrid", "Balanced", "Greedy"],
                                help="Greedy: all money into the starting XI. Balanced: a stronger bench. "
                                     "Hybrid: in between.")
    avail = team.chips_available(sq.chips_used, out.next_gw)
    chip_labels = {"WC": "Wildcard", "TC": "Triple Captain", "BB": "Bench Boost"}
    options = ["No chip"] + [lab for k, lab in chip_labels.items() if avail[k]]
    options.append("Free Hit (simulation)" if avail["FH"] else "Free Hit (simulation – chip not available)")
    with c2:
        chip_choice = st.selectbox("Chip", options)
    chip = {"Wildcard": "WC", "Triple Captain": "TC", "Bench Boost": "BB"}.get(chip_choice)
    if chip_choice.startswith("Free Hit"):
        chip = "FH"
    if sq.active_chip:
        st.info(f"You already have a chip active this gameweek ({C.CHIP_NAMES[sq.active_chip]}).")
    labels = _player_label(players)
    with c3:
        locked = st.multiselect("🔒 Lock players (must stay in the squad)", options=sorted(labels, key=lambda i: labels[i]),
                                format_func=lambda i: labels[i])

    with st.expander("⚖️ Roll-vs-Transfer engine"):
        st.checkbox("Let the engine decide whether to move or roll my free transfer", key="gate_enabled",
                    help="After the AI proposes transfers, a gatekeeper checks whether they're worth making now: it "
                         "compares your squad with the proposal over several gameweeks, counts hits, tests partial "
                         "moves, values keeping a free transfer, and blocks sells/buys that clash with next week's fixtures.")
        g1, g2, g3 = st.columns(3)
        with g1:
            st.slider("Compare over (gameweeks)", 2, max(2, min(6, out.horizon)), key="gate_horizon")
        with g2:
            st.number_input("'Good enough' margin (xP)", 0.0, 30.0, step=0.5, key="gate_min_gain",
                            help="If the best move gains less than this over the period, the engine keeps your squad.")
        with g3:
            st.number_input("Value of a banked free transfer (xP)", 0.0, 5.0, step=0.25, key="gate_flex",
                            help="What having an extra free transfer next week is worth. Rises automatically "
                                 "before blank / double gameweeks.")

    if wide_button("🧠 Run Full AI Analysis", type="primary"):
        if chip != "FH" and (len(sq.ids) < C.SQUAD_SIZE or sq.vacancies):
            st.error("❌ Your squad is incomplete. Fill all 15 slots before running the AI.")
        else:
            with st.spinner("AI evaluating transfer scenarios…"):
                free_left = max(0, ss.ft_input - sq.transfers_made())
                plan = plan_scores(players, horizon)
                kw = dict(bank=sq.bank, current_ids=sq.ids, selling=sq.selling, free_transfers=free_left,
                          strategy=strategy, locked=locked or None, min_value=ss.min_value)
                res = optimizer.optimize(players, plan, _safe(players), chip=chip, **kw)
                extra = None
                if res is not None and chip == "FH":
                    extra = optimizer.optimize(players, _safe(players), _safe(players), chip=None, **kw)
                elif res is not None and chip in ("WC", "TC", "BB"):
                    extra = optimizer.optimize(players, plan if chip == "WC" else _safe(players), _safe(players),
                                               chip=None, **kw)
            if res is None:
                st.error("❌ The AI couldn't find a valid squad. Try fewer locked players or a lower minimum squad value.")
            else:
                ss.run_counter += 1
                ss.ai_plan = dict(plan=res, normal=extra, base_ids=list(sq.ids), base_bank=sq.bank, free_left=free_left,
                                  run_id=ss.run_counter, chip=chip, horizon=horizon)

    res = ss.ai_plan
    if not res:
        return
    st.markdown("---")
    st.markdown("## 📊 AI Recommended Actions")
    plan: optimizer.Plan = res["plan"]
    if res["chip"] == "FH":
        _fh_result(res, players)
        return
    if set(sq.ids) != set(res["base_ids"]) or abs(sq.bank - res["base_bank"]) > 1e-6:
        st.warning("⚠️ Your squad changed after this analysis ran. Run the AI again for fresh advice.")
        wide_button("❌ Discard", on_click=actions.discard_plan)
        return
    _normal_result(res, players, sq, out)


def _fh_result(res, players):
    ss, sq = st.session_state, st.session_state.squad
    fh, normal = res["plan"], res["normal"]
    xp = players["xp"].to_dict()
    pos_of = players["position"].to_dict()
    hold = lineup_points(best_lineup(sq.ids, pos_of, xp), xp) if len(sq.ids) == C.SQUAD_SIZE else None
    best_normal = (normal.xp_now - normal.hit) if normal else hold
    gain = fh.xp_now - (best_normal if best_normal is not None else 0)
    xi = [i for i in sq.ids if sq.info[i]["order"] <= 11]
    blanks = sum(1 for i in xi if players.at[i, "n_fixtures"] == 0)
    doubles = sum(1 for i in xi if players.at[i, "n_fixtures"] >= 2)
    st.info("💡 FREE HIT SIMULATION — your team is not changed.")
    m1, m2, m3 = st.columns(3)
    m1.metric("Best Free Hit team", f"{fh.xp_now:.1f} xP")
    if best_normal is not None:
        m2.metric("Your best normal week (after hits)", f"{best_normal:.1f} xP")
    m3.metric("Free Hit gain", f"{gain:+.1f} xP")
    st.write(f"{blanks} of your starters have no fixture this week; {doubles} have a double gameweek.")
    if gain >= 12 or blanks >= 4:
        st.success("🔥 Strongly consider the Free Hit this week.")
    elif gain >= 6:
        st.warning("⚠️ A decent option, but probably not worth burning the chip unless a better week isn't coming.")
    else:
        st.error("❌ Save your Free Hit — the gain over a normal week is too small.")
    tmp = Squad(ids=list(fh.ids), info=fh.info, selling={}, bank=0.0).attach(players)
    draw_squad(tmp, players, "fh")
    wide_button("❌ Close simulation", on_click=actions.discard_plan)


def _run_gate(res, players, sq, out, pairs):
    """Run the Roll-vs-Transfer gatekeeper on the AI's proposal. Returns a Decision, or None if disabled/not applicable."""
    ss = st.session_state
    if not ss.gate_enabled or res["chip"] == "WC":
        return None
    params = decision.GateParams(horizon=int(ss.gate_horizon), min_gain=float(ss.gate_min_gain),
                                 flex_base=float(ss.gate_flex))
    try:
        return decision.evaluate_transfer_decision(
            res["base_ids"], res["plan"].ids, res["free_left"], players=players, bank=res["base_bank"],
            selling=sq.selling, next_gw=out.next_gw, chip=res["chip"], params=params)
    except (ValueError, KeyError) as e:                      # never let the advisor break the page
        st.caption(f"Roll-vs-Transfer engine unavailable: {e}")
        return None


def _verdict_banner(gate, pairs, executed, plan):
    """The one big, unmissable answer: make transfers now, or roll the free transfer."""
    n, m = len(executed), len(pairs) - len(executed)
    s_ = lambda k: "" if k == 1 else "S"                                         # noqa: E731
    if gate is None:
        if pairs:
            kind, icon, title = "neutral", "🧠", f"THE AI SUGGESTS {len(pairs)} TRANSFER{s_(len(pairs))}"
            sub = "The roll-vs-transfer engine is off, so tick the moves you want below."
        else:
            kind, icon, title, sub = "neutral", "✅", "NO TRANSFERS NEEDED", "Your squad is already the best fit for these gameweeks."
    elif n and not m:
        kind, icon, title = "go", "✅", f"MAKE {n} TRANSFER{s_(n)} THIS WEEK"
        sub = (f"The engine says the {'whole plan' if n > 1 else 'move'} is worth doing now"
               + (f" (−{gate.hits} pts for the extra transfer{'s' if gate.hits > 4 else ''})." if gate.hits else " — no points hit."))
    elif n and m:
        kind, icon, title = "mixed", "🟡", f"MAKE {n} NOW · WAIT ON {m}"
        sub = f"Do the {n} marked ✅ this week. The {m} marked ⏳ are better next week."
    else:
        kind, icon, title = "roll", "⏸️", "ROLL — MAKE NO TRANSFERS THIS WEEK"
        sub = (f"Keep your free transfer (you will have {gate.ft_next} next week). "
               f"The {len(pairs)} move{'s' if len(pairs) != 1 else ''} below are plans for later, not for this gameweek.")
    st.markdown(f"<div class='verdict {kind}'><div class='vicon'>{icon}</div><div><div class='vtitle'>{title}</div>"
                f"<div class='vsub'>{esc(sub)}</div></div></div>", unsafe_allow_html=True)


def _gate_panel(g):
    ss = st.session_state
    with st.container(border=True):
        st.markdown("#### Why the engine decided this")
        st.markdown(g.reason)
        c1, c2, c3 = st.columns(3)
        c1.metric("Squad xP, next " + str(len(g.per_gw)) + " GWs", f"{g.current_xp:.1f}",
                  f"{g.proposed_xp - g.current_xp:+.1f} if full plan")
        c2.metric("Hits this week", f"−{g.hits}" if g.hits else "0", f"{g.ft_next} FT next week", delta_color="off")
        c3.metric("Value of flexibility", f"{g.flex_value:.1f} xP", f"×{g.flex_multiplier:.1f} schedule factor",
                  delta_color="off")
        if g.flags.get("bypassed"):
            return
        with st.expander("How the engine decided"):
            opt = pd.DataFrame([dict(Option=o.label, **{"Hits (pts)": o.hits, "Net gain (xP)": round(o.net, 1),
                                                         "Flexibility (xP)": round(o.flex, 1),
                                                         "Score vs rolling": round(o.score, 1) if o.feasible else None,
                                                         "Verdict": o.status}) for o in g.options])
            show_table(opt)
            gw = pd.DataFrame(g.per_gw).rename(columns={"gw": "Gameweek", "current": "Current squad",
                                                         "proposed": "Full proposal", "chosen": "After engine"})
            show_table(gw.round(1))
            st.caption("Net gain = squad xP over the period minus hits, compared with your current squad. "
                       "Score adds the value of the free transfers you'd keep. Tick or untick the boxes below to override.")


def _safe(players):
    """Reliability-adjusted xP (rotation risk deducted): what the optimiser and gate rank by."""
    return pd.Series(safe_xp(players, 0), index=players.index)


def _normal_result(res, players, sq, out):
    ss = st.session_state
    plan: optimizer.Plan = res["plan"]
    base, new_ids = res["base_ids"], plan.ids
    out_df = players.loc[[i for i in base if i not in new_ids]]
    in_df = players.loc[[i for i in new_ids if i not in base]]
    pairs = decision.pair_transfers(players, out_df["id"].tolist(), in_df["id"].tolist(),
                                    bank=res["base_bank"], selling=sq.selling)    # same-position pairs, affordable first

    banner = st.container()                       # filled in below once we know which transfers are ticked
    chip = res["chip"]
    chip_txt = {"WC": " using your Wildcard", "TC": " with Triple Captain", "BB": " with Bench Boost"}.get(chip, "")
    hit_txt = f" (−{plan.hit} pts hit)" if plan.hit else ""
    gain_txt = ""
    if plan.baseline_xp is not None:
        gain_txt = f" · this week {plan.xp_now:.1f} xP vs {plan.baseline_xp:.1f} if you do nothing"
    st.markdown(f"**{plan.transfers} transfer(s){hit_txt}{chip_txt}**{gain_txt}")
    if chip in ("WC", "TC", "BB") and res["normal"] is not None:
        n = res["normal"]
        delta = plan.xp_now - (n.xp_now - n.hit)
        st.caption(f"Chip value this week: **{delta:+.1f} xP** compared with the best normal plan "
                   f"({n.xp_now - n.hit:.1f} xP after hits).")
    if plan.scenarios and chip not in ("WC",):
        with st.expander("How many transfers? (scenario comparison)"):
            tab = pd.DataFrame(plan.scenarios).rename(columns={"t": "Transfers", "hit": "Hit (pts)", "gain": "Net gain vs holding"})
            tab["Net gain vs holding"] = tab["Net gain vs holding"].round(1)
            show_table(tab[["Transfers", "Hit (pts)", "Net gain vs holding"]], signed=("Net gain vs holding",))

    gate = _run_gate(res, players, sq, out, pairs) if pairs else None
    executed = set(gate.transfers) if gate is not None else set(pairs)
    veto_note = {(v["out"], v["inn"]): v["reason"] for v in gate.vetoes} if gate is not None else {}
    _verdict_banner(gate, pairs, executed, plan)
    if gate is not None:
        _gate_panel(gate)
    gsig = "off" if gate is None else f"{st.session_state.gate_horizon}_{st.session_state.gate_min_gain}_{st.session_state.gate_flex}"

    keys = [f"approve_{res['run_id']}_{gsig}_{po}_{pi}" for po, pi in pairs]
    if pairs:
        st.markdown("### Select transfers to apply")
        b1, b2, _ = st.columns([1, 1, 3])
        with b1:
            wide_button("✔️ Approve all", on_click=actions.set_approvals, args=(keys, True), key=f"appr_all_{res['run_id']}")
        with b2:
            wide_button("✖️ Reject all", on_click=actions.set_approvals, args=(keys, False), key=f"rej_all_{res['run_id']}")
    temp_ids, temp_bank = list(base), res["base_bank"]
    sell_new = dict(sq.selling)
    n_ok = 0
    images.warm([players.at[i, "code"] for i in list(out_df.index) + list(in_df.index)])
    for (po, pi), key in zip(pairs, keys):
        p_out, p_in = players.loc[po], players.loc[pi]
        c1, ca, c2, c3 = st.columns([2.2, 0.4, 2.2, 1.1])
        d1 = p_in["xp"] - p_out["xp"]
        d3 = sum(p_in[f"xp_g{k}"] - p_out[f"xp_g{k}"] for k in range(1, min(3, out.horizon) + 1))
        rid = res["run_id"]
        with c1:
            with st.container(key=f"card_tr_{rid}_o{po}"):
                st.markdown(f"<div class='transfer-row out'><span class='tag'>OUT</span>{face_html(p_out)}"
                            f"<span class='tname'>{esc(p_out['web_name'])}</span>"
                            f"<span class='tprice'>£{sq.selling.get(po, p_out['now_cost']):.1f}m</span></div>",
                            unsafe_allow_html=True)
                st.button("open", key=f"cbtn_tr_{rid}_o{po}", on_click=actions.on_card_click, args=("tr", int(po)),
                          help=f"{p_out['full_name']} · open profile")
        with ca:
            st.markdown("<div style='text-align:center;font-size:26px;padding-top:14px;'>➜</div>", unsafe_allow_html=True)
        with c2:
            with st.container(key=f"card_tr_{rid}_i{pi}"):
                st.markdown(f"<div class='transfer-row in'><span class='tag'>IN</span>{face_html(p_in)}"
                            f"<span class='tname'>{esc(p_in['web_name'])}</span>"
                            f"<span class='tprice'>£{p_in['now_cost']:.1f}m</span>"
                            f"<span class='delta'>{d1:+.1f} xP · {d3:+.1f} over 3 GW</span></div>", unsafe_allow_html=True)
                st.button("open", key=f"cbtn_tr_{rid}_i{pi}", on_click=actions.on_card_click, args=("tr", int(pi)),
                          help=f"{p_in['full_name']} · open profile")
        with c3:
            approved = st.checkbox("Approve", value=(po, pi) in executed, key=key)
        if gate is not None:
            if (po, pi) in executed:
                st.markdown("<div class='tdo'>✅ <b>Do this one now</b> — this gameweek.</div>", unsafe_allow_html=True)
            else:
                why = veto_note.get((po, pi)) or ("The engine is rolling your free transfer this week — "
                                                   "plan this move for next week.")
                st.markdown(f"<div class='twait'>⏳ <b>NOT THIS WEEK — wait.</b> {esc(why[0].upper() + why[1:])}</div>",
                            unsafe_allow_html=True)
        st.markdown("<div style='height:18px'></div>", unsafe_allow_html=True)          # a blank line between moves
        if approved:
            n_ok += 1
            temp_ids.remove(po)
            temp_ids.append(pi)
            temp_bank += sq.selling.get(po, p_out["now_cost"]) - p_in["now_cost"]
            sell_new.pop(po, None)
            sell_new[pi] = p_in["now_cost"]
    if not pairs:
        st.info("✅ No transfers needed. Below is the best lineup for your current squad.")

    temp_bank = round(temp_bank, 1)
    teams = Counter(players.at[i, "team"] for i in temp_ids)
    valid = temp_bank >= -0.001 and len(temp_ids) == C.SQUAD_SIZE and max(teams.values()) <= C.CLUB_LIMIT
    hit_now = 0 if chip in ("WC",) else max(0, n_ok - res["free_left"]) * C.HIT_COST
    if temp_bank < -0.001:
        with banner:                                                    # right at the top of the recommendations
            st.error(f"🚫 THIS TEAM IS NOT LEGAL: it is £{-temp_bank:.1f}m over your budget. "
                     f"Reject a transfer (or approve the one that frees the money) before applying.")
    elif len(temp_ids) < C.SQUAD_SIZE:
        st.warning("⚠️ Your prospective squad has fewer than 15 players.")
    elif max(teams.values()) > C.CLUB_LIMIT:
        with banner:
            st.error("🚫 THIS TEAM IS NOT LEGAL: more than 3 players from one club.")
    else:
        st.success(f"✅ Valid squad · bank £{temp_bank:.1f}m · {n_ok} transfer(s)"
                   f"{f' · −{hit_now} pts' if hit_now else ''}")

    xp = _safe(players).to_dict()
    info = best_lineup(temp_ids, players["position"].to_dict(), xp) if len(temp_ids) == C.SQUAD_SIZE else plan.info
    st.markdown("<h3 style='text-align:center;'>📋 Proposed squad preview</h3>", unsafe_allow_html=True)
    if len(temp_ids) == C.SQUAD_SIZE:
        cap = next(i for i, v in info.items() if v["is_cap"])
        st.caption(f"Projected this week: **{lineup_points(info, xp, chip):.1f} xP** · captain {players.at[cap, 'web_name']}")
    tmp = Squad(ids=list(temp_ids), info=info, selling={}, bank=temp_bank).attach(players)
    draw_squad(tmp, players, "prev")

    d1, d2 = st.columns(2)
    with d1:
        wide_button("✅ Apply to My Squad", type="primary", disabled=not valid, on_click=actions.apply_plan,
                    args=(temp_ids, info, temp_bank, sell_new, chip))
    with d2:
        wide_button("❌ Discard all", on_click=actions.discard_plan)


# =============================================================================================================
# Player database / sleepers / market
# =============================================================================================================
def sort_controls(prefix: str) -> tuple[str, bool]:
    """Modern sort bar: pills for what to sort by and a High/Low switch. Returns (sort label, descending)."""
    first = next(iter(SORTS))
    with st.container(key=f"sortbar_{prefix}"):
        a, b = st.columns([5, 1.7], vertical_alignment="center")
        with a:
            label = st.pills("Sort by", list(SORTS), default=first, key=f"{prefix}_sortp", label_visibility="collapsed")
        with b:
            direction = st.segmented_control("Order", ["High ↓", "Low ↑"], default="High ↓", key=f"{prefix}_dirp",
                                             label_visibility="collapsed")
    return label or first, direction != "Low ↑"


def club_picker(players: pd.DataFrame, prefix: str) -> list:
    """Pick which clubs to keep: a button that opens a grid of every club with its badge. Empty selection = all clubs."""
    ss = st.session_state
    key = f"{prefix}_clubs"
    if key not in ss:
        ss[key] = []
    clubs = players.drop_duplicates("team")[["team", "team_name", "team_short", "team_code"]].sort_values("team_name")
    names = dict(zip(clubs["team"], clubs["team_short"]))
    sel = [t for t in ss[key] if t in names]
    label = ("🛡️ All clubs" if not sel else f"🛡️ {names[sel[0]]}" if len(sel) == 1 else f"🛡️ {len(sel)} clubs kept")
    with st.popover(label, width="stretch"):
        h1, h2 = st.columns([3, 1.2], vertical_alignment="center")
        h1.markdown("<div class='club-h'>Keep only these clubs<span>tap to select · none selected shows every club</span></div>",
                    unsafe_allow_html=True)
        with h2:
            st.button("Show all", key=f"{prefix}_clubs_all", on_click=actions.clear_clubs, args=(key,), disabled=not sel, width="stretch")
        cols = st.columns(4)
        for i, r in enumerate(clubs.itertuples()):
            on = r.team in sel
            with cols[i % 4]:
                with st.container(key=f"card_club_{prefix}_{r.team}"):
                    st.markdown(f"<div class='club-tile {'on' if on else ''}'>"
                                f"<img src='{BADGE.format(code=int(r.team_code))}' loading='lazy' alt=''>"
                                f"<b>{esc(r.team_short)}</b><span>{esc(r.team_name)}</span></div>", unsafe_allow_html=True)
                    st.button("club", key=f"cbtn_club_{prefix}_{r.team}", on_click=actions.toggle_club, args=(key, int(r.team)),
                              help=r.team_name)
    return sel


def _filter_sort(df, query, sort_label, descending, limit=None):
    if query:
        q = actions.norm(query)
        df = df[df["search"].str.contains(q, na=False, regex=False)]
    col = SORTS[sort_label]
    if col == "plan":
        df = df.assign(plan=plan_scores(df, st.session_state.horizon))
    df = df.sort_values(col, ascending=not descending)
    return df if limit is None else df.head(limit)


def _card_grid(df, ctx, show_pos=True, dim_fn=None, note_fn=None, warn_fn=None):
    images.prefetch(df["code"].tolist() if "code" in df else [])          # verified in the background, never blocks the page
    n = 2 if st.session_state.get("phone") else 4
    cols = st.columns(n)
    for idx, p in enumerate(_rows(df)):
        with cols[idx % n]:
            market_card(p, str(p["id"]), ctx, show_pos=show_pos, dim=bool(dim_fn and dim_fn(p)),
                        note=note_fn(p) if note_fn else "", warn=warn_fn(p) if warn_fn else "")


def db_page(out, players):
    ss = st.session_state
    st.markdown("### 📖 Full Player Database")
    c1, c2, c3 = st.columns([1.6, 1.2, 1.6], vertical_alignment="bottom")
    with c1:
        pos_f = st.multiselect("Position", list(C.POS_RANK), default=list(C.POS_RANK), key="db_pos")
    with c2:
        teams = club_picker(players, "db")
    with c3:
        query = st.text_input("Search", key="db_search", placeholder="🔍 Search a player…", label_visibility="collapsed")
    sort_label, desc = sort_controls("db")
    c6, c7 = st.columns([3, 1.2], vertical_alignment="center")
    with c6:
        max_price = st.slider("Max price (£m)", 3.9, float(players["now_cost"].max()), float(players["now_cost"].max()),
                              0.1, key="db_price")
    with c7:
        only_av = st.toggle("Available only", value=False, key="db_avail")

    df = players[players["position"].isin(pos_f) & (players["now_cost"] <= max_price)]
    if teams:
        df = df[df["team"].isin(teams)]
    if only_av:
        df = df[df["available_next"] & (df["chance_next"] >= 75)]
    df = _filter_sort(df, query, sort_label, desc)
    st.caption(f"{len(df)} players")

    shown = df.head(ss.db_limit)
    _card_grid(shown, "db")
    if len(df) > ss.db_limit:
        wide_button(f"Show more ({len(df) - ss.db_limit} left)", on_click=lambda: ss.update(db_limit=ss.db_limit + 12))


def sleepers_page(out, players):
    st.markdown("### 💎 The 'Sleeper Picks' Vault")
    st.caption("Low-owned (≤10%), fully fit players ranked by expected points per £m over your planning horizon.")
    df = players[(players["selected_by_percent"] <= 10.0) & (players["chance_next"] >= 100) & players["available_next"]].copy()
    df["plan"] = plan_scores(df, st.session_state.horizon)
    df["value_index"] = df["plan"] / df["now_cost"].clip(lower=3.9)
    cols = st.columns(4)
    for (pos, title), col in zip(POS_NAMES.items(), cols):
        with col:
            st.markdown(f"#### {title}")
            for p in _rows(df[df["position"] == pos].sort_values("value_index", ascending=False).head(5)):
                market_card(p, str(p["id"]), "sleep", show_pos=False, note=f"Value index {p['value_index']:.2f}")


def market_page(out, players):
    _market_body(players)


@st.fragment
def _market_body(players):
    """The whole transfer market is one fragment: sorting, searching and picking clubs redraw just this block, not the whole app."""
    ss, sq = st.session_state, st.session_state.squad
    if ss.view != "market" or ss.get("selected") is not None or sq is None:
        st.rerun()                                          # a click changed something outside the fragment: redraw the page
    images.prefetch(players["code"].tolist())
    pos = ss.market_pos if ss.market_pos in C.POS_RANK else "MID"
    openn = Counter(v["pos"] for v in sq.vacancies)
    over = sq.bank < -1e-9
    st.markdown(f"<div class='mk-head'><div class='t'>🛒 Transfer Market</div>"
                f"<div class='bank {'neg' if over else ''}'>Bank <b>£{sq.bank:.1f}m</b></div></div>", unsafe_allow_html=True)
    if over:
        st.warning(f"💸 Not enough budget: you're £{abs(sq.bank):.1f}m over. You can still make moves here, but this team isn't valid "
                   "on FPL until you free up money.")
    c0, c1 = st.columns([1, 4], vertical_alignment="center")
    with c0:
        wide_button("⬅️ Back to pitch", on_click=actions.close_market)
    with c1:
        if ss.get("mk_posp") not in C.POS_RANK:
            ss["mk_posp"] = pos
        picked = st.segmented_control("Position", list(C.POS_RANK), key="mk_posp", label_visibility="collapsed",
                                      format_func=lambda x: f"{POS_ICON[x]} {x}" + (f" · {openn[x]} open" if openn.get(x) else ""))
    if picked and picked != pos:
        pos = ss.market_pos = picked
        ss.db_limit = 12
    d1, d2, d3 = st.columns([2.2, 1.2, 1.2], vertical_alignment="center")
    with d1:
        query = st.text_input("Search", key="mk_search", placeholder="🔍 Search a player…", label_visibility="collapsed")
    with d2:
        clubs = club_picker(players, "mk")
    with d3:
        aff_only = st.toggle("Within budget", value=False, key="mk_aff")
    sort_label, desc = sort_controls("mk")

    mk = players[(players["position"] == pos) & (~players["id"].isin(sq.ids)) & players["available_next"]]
    if clubs:
        mk = mk[mk["team"].isin(clubs)]
    mk = _filter_sort(mk, query, sort_label, desc)
    club = Counter(players.at[i, "team"] for i in sq.ids)

    def blocked(p):
        return "3-player club limit" if club.get(p["team"], 0) >= C.CLUB_LIMIT else ""

    def short(p):
        return f"💸 £{p['now_cost'] - sq.bank:.1f}m over budget" if p["now_cost"] > sq.bank + 1e-9 else ""
    if aff_only:
        mk = mk[[short(p) == "" and blocked(p) == "" for p in _rows(mk)]]
    st.caption(f"{len(mk)} {pos} players" + (f" · {len(clubs)} club{'s' if len(clubs) != 1 else ''} kept" if clubs else ""))
    shown = mk.head(ss.db_limit)
    _card_grid(shown, "mkt", show_pos=False, dim_fn=lambda p: blocked(p) != "", note_fn=blocked, warn_fn=short)
    if len(mk) > ss.db_limit:
        wide_button(f"Show more ({len(mk) - ss.db_limit} left)", on_click=lambda: ss.update(db_limit=ss.db_limit + 12))


# =============================================================================================================
# Player profile
# =============================================================================================================
def _transfer_panel(pid, p, players, sq):
    ss = st.session_state
    pos = p["position"]
    has_slot = any(v["pos"] == pos for v in sq.vacancies)
    chip = sq.active_chip
    if has_slot:
        ok, msg = sq.check_in(pid, allow_over=True)
        after = sq.can_afford(pid)
        wide_button(f"➕ Sign {p['web_name']} (£{p['now_cost']:.1f}m) · bank after £{after:.1f}m", type="primary",
                    disabled=not ok, on_click=actions.sign_player, args=(pid,))
        if not ok:
            st.caption(f"⚠️ {msg}")
        elif after < -1e-9:
            st.warning(f"💸 Not enough budget: you'd be £{abs(after):.1f}m over. You can still sign him, but the team isn't valid on FPL until you free up money.")
        return
    same = sorted([i for i in sq.ids if players.at[i, "position"] == pos], key=lambda i: players.at[i, "xp"])
    if not same:
        st.caption("Your squad has no player in this position to replace.")
        return
    sel = st.selectbox(f"Replace which {pos}?", same, key=f"rep_{pid}",
                       format_func=lambda i: f"{players.at[i, 'web_name']} · sell £{sq.selling.get(i, players.at[i, 'now_cost']):.1f}m · xP {players.at[i, 'xp']:.1f}")
    ok, msg = sq.check_in(pid, sel, allow_over=True)
    after = sq.can_afford(pid, sel)
    after_ids = (set(sq.ids) - {sel}) | {pid}
    n = len(after_ids - set(sq.baseline_ids))
    hit = 0 if chip in ("WC", "FH") else max(0, n - ss.ft_input) * C.HIT_COST
    d = p["xp"] - players.at[sel, "xp"]
    st.caption(f"Bank after: **£{after:.1f}m** · transfers this week: {n}{f' (−{hit} pts)' if hit else ''} · "
               f"xP change next GW: **{d:+.1f}**")
    wide_button("🔁 Confirm transfer", type="primary", disabled=not ok, on_click=actions.replace_player, args=(sel, pid))
    if not ok:
        st.caption(f"⚠️ {msg}")
    elif after < -1e-9:
        st.warning(f"💸 Not enough budget: you'd be £{abs(after):.1f}m over. You can still make the move, but the team isn't valid on FPL until you free up money.")


def profile_page(pid, out, players):
    ss, sq = st.session_state, st.session_state.squad
    p = players.loc[pid]
    obs = ss.get("observe")
    ro = ss.get("profile_ro")
    in_squad = sq is not None and pid in sq.ids and not obs and not ro
    sell = sq.selling.get(pid, p["now_cost"]) if sq is not None else p["now_cost"]
    price_txt = f"Sell £{sell:.1f}m (now £{p['now_cost']:.1f}m)" if in_squad else f"Price £{p['now_cost']:.1f}m"
    news = f"<p class='accent' style='margin:6px 0 0;'>📰 {esc(p['news'])}</p>" if p["news"] else ""
    trend = ""
    if p["exposure"] >= 3:
        trend = f" · recent {p['pts_recent']:.1f} vs season {p['pts_season']:.1f} pts/app {state_icon(p)}"
    st.markdown(f"""
    <div class='dark-card'><div style='display:flex; align-items:center; gap:20px; flex-wrap:wrap;'>
        {face_html(p, 'big')}
        <div><h1>{esc(p['full_name'])}</h1>
        <h3 class='accent'>{esc(p['team_name'])} • {esc(p['position'])}</h3>
        <p style='margin:0;'>{price_txt} · <b>AI xP {p['xp']:.1f}</b> (FPL's own: {p['fpl_ep']:.1f}) · Own {p['selected_by_percent']:.1f}%{trend}</p>{news}</div>
    </div></div>""", unsafe_allow_html=True)
    if obs:
        wide_button(f"⬅️ Back to {obs['manager']}'s team", on_click=actions.close_profile)
        st.caption(f"👀 You're looking at {obs['manager']}'s squad — view only.")
    elif ro:
        wide_button(ro, on_click=actions.close_profile)
        st.caption("This is a what-if view — nothing here changes your real team.")
    elif in_squad:
        info = sq.info[pid]
        starter = info["order"] <= 11
        c1, c2, c3, c4, c5 = st.columns(5)
        with c1:
            wide_button("❌ Close", on_click=actions.close_profile)
        with c2:
            wide_button("🔄 Swap (bench/XI)", on_click=actions.start_swap, args=(pid,))
        with c3:
            wide_button("💸 Transfer out", on_click=actions.sell_player, args=(pid,))
        with c4:
            if info["is_cap"]:
                wide_button("✅ Captain", disabled=True)
            else:
                wide_button("👑 Make captain", disabled=not starter, on_click=actions.make_captain, args=(pid,))
        with c5:
            if info["is_vice"]:
                wide_button("✅ Vice", disabled=True)
            else:
                wide_button("🎖️ Make vice", disabled=(not starter or info["is_cap"]), on_click=actions.make_vice, args=(pid,))
    elif sq is None:
        wide_button("❌ Close", on_click=actions.close_profile)
        st.caption("Load your team in the sidebar to make transfers.")
    else:
        wide_button("❌ Close", on_click=actions.close_profile)
        with st.container(border=True):
            st.markdown("**Add to your squad**")
            _transfer_panel(pid, p, players, sq)

    hist = data.player_summary(pid)
    left, mid, right = st.columns(3)
    with left:
        rows = "No history available."
        if hist and hist.get("history"):
            rows = ""
            for m in reversed(hist["history"][-3:]):
                opp = esc(out.team_short.get(m["opponent_team"], "UNK"))
                loc = "(H)" if m["was_home"] else "(A)"
                rows += (f"<div><b>vs {opp} {loc}</b> ➔ <b class='accent'>{m['total_points']} pts</b><br>"
                         f"<span style='font-size:12px;'>{esc(_breakdown_txt(m))}</span><hr></div>")
        st.markdown(f"<div class='dark-card'><h3>📊 Last 3 matches</h3>{rows}</div>", unsafe_allow_html=True)
    with mid:
        rows = "No upcoming fixtures."
        if hist and hist.get("fixtures"):
            rows = ""
            for f in hist["fixtures"][:4]:
                opp = esc(out.team_short.get(f["team_a"] if f["is_home"] else f["team_h"], "UNK"))
                loc = "(H)" if f["is_home"] else "(A)"
                rows += f"<div><b>GW {f['event']}</b> vs {opp} {loc} &nbsp; {fdr_dot(f['difficulty'])}<hr></div>"
        st.markdown(f"<div class='dark-card'><h3>🔮 Next fixtures</h3>{rows}</div>", unsafe_allow_html=True)
    with right:
        gws = "".join(f"<div class='bd-row'><span class='nm'>GW {out.next_gw + k} · {esc(p.get(f'opp_g{k + 1}', ''))}</span>"
                      f"<span class='val' style='margin-left:auto'>{p.get(f'xp_g{k + 1}', 0):.1f}</span></div>"
                      for k in range(min(4, out.horizon)))
        st.markdown(f"<div class='dark-card'><h3>🧮 Why this xP? (next GW)</h3>{breakdown_html(p)}<hr>"
                    f"<div class='pmeta'>Expected minutes {p['exp_min']:.0f} · plays {p['p_play'] * 100:.0f}% of games</div>"
                    f"<h3 style='margin-top:12px;'>Next gameweeks</h3>{gws}</div>", unsafe_allow_html=True)
    _insight_card(p)


def _insight_card(p):
    notes = insight_notes(p)
    if notes:
        body = "".join(f"<div class='pmeta' style='text-align:left;margin:4px 0;'>{esc(n)}</div>" for n in notes)
        st.markdown(f"<div class='dark-card'><h3>🔎 What the model sees</h3>{body}</div>", unsafe_allow_html=True)


def _breakdown_txt(h) -> str:
    res = []
    if h["minutes"] > 0:
        res.append(f"⏱️ {h['minutes']}'")
    if h["goals_scored"] > 0:
        res.append(f"⚽ {h['goals_scored']}")
    if h["assists"] > 0:
        res.append(f"👟 {h['assists']}")
    if h["clean_sheets"] > 0:
        res.append("🛡️ CS")
    if h["saves"] >= 3:
        res.append(f"🧤 {h['saves']}")
    if h["bonus"] > 0:
        res.append(f"⭐ {h['bonus']}")
    return " | ".join(res) if res else "Did not play"
