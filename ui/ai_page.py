"""🏆 Beat the AI: a rules-faithful virtual manager vs. the real FPL teams of everyone with an account.

The page shows, top to bottom: the AI's squad for the gameweek being played right now with every player's live points, its
points this gameweek and across the season, the comparison with real managers (from the AI's first gameweek only), the squad
the sealed commitment for the next gameweek (picks hidden until the deadline), and the past gameweeks."""
from __future__ import annotations

import time
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from core import worldrank
from core import ai_live, ai_manager, ai_moves, ai_store, auth, proof, proof_public, team
from core import config as C

from . import data, extra_pages
from . import charts
from .components import draw_readonly_squad, esc, player_rows, section_head, stat_tiles

POS_ORDER = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}


def _label(players, pid, info=None) -> str:
    p = players.loc[pid]
    tag = ""
    if info and info.get("is_cap"):
        tag = " (C)"
    elif info and info.get("is_vice"):
        tag = " (V)"
    return f"{p['web_name']}{tag}"


def _squad_rows(players, rec, ctx):
    items = []
    for pid in sorted(rec["played_ids"], key=lambda i: rec["info"][i]["order"]):
        v = rec["info"][pid]
        p = players.loc[pid]
        badges = [("C", "")] if v.get("is_cap") else [("V", "v")] if v.get("is_vice") else []
        items.append({"pid": pid, "badges": badges, "cls": "" if v["order"] <= 11 else "bench",
                      "sub": f"<b>{esc(p['team_short'])}</b> · {esc(p['position'])} · £{float(p['now_cost']):.1f}m · "
                             + ("XI" if v["order"] <= 11 else f"bench {v['order'] - 11}"),
                      "big": f"{float(p['xp']):.1f}", "bigsub": "xP next GW"})
    player_rows(players, items, ctx)


def _result_rows(players, r, gw):
    """One finished gameweek: every player with his points (captain ×2, auto-subs marked)."""
    subs_in = {b for _, b in r["autosubs"]}
    subs_out = {a for a, _ in r["autosubs"]}
    items = []
    for x in sorted(r["players"], key=lambda x: (x["role"] != "xi", -x["pts"] * x["mult"])):
        pid = x["id"]
        if pid not in players.index:
            continue
        badges = []
        if x["mult"] > 1:
            badges.append(("C", ""))
        if pid in subs_in:
            badges.append(("↔ IN", "g"))
        if pid in subs_out:
            badges.append(("↔ OUT", "r"))
        shown = x["pts"] * max(x["mult"], 1)
        items.append({"pid": pid, "badges": badges, "cls": "sub" if pid in subs_in else "out" if pid in subs_out else "bench" if x["role"] != "xi" else "",
                      "big": str(shown), "bigsub": (f"{x['pts']} × {x['mult']}" if x["mult"] > 1 else "pts"),
                      "tone": "neg" if shown < 0 else "hi" if shown >= 8 else ""})
    player_rows(players, items, f"aigw{gw}")


# ---- which gameweek is being played ------------------------------------------------------------------------------------
def current_gw(out, weeks: dict, now: datetime | None = None):
    """The latest gameweek the AI has a squad for whose deadline has passed (in progress, or finished but not yet in the
    stored results), or None when the AI hasn't had a deadline yet."""
    now = now or datetime.now(timezone.utc)
    started = []
    for g in weeks:
        row = out.events.loc[out.events["id"] == g, "deadline"]
        if not row.empty and str(row.iloc[0]) != "NaT" and row.iloc[0].to_pydatetime() <= now:
            started.append(g)
    return max(started) if started else None


def gw_phase(out, cur) -> str:
    """'final' (FPL has closed the gameweek), 'over' (every match has been played, FPL is still confirming bonus points) or 'live'.
    One answer for the whole tab, so the badge, the tiles and the tables can't disagree."""
    if cur is None:
        return "live"
    if cur in out.finished:
        return "final"
    status = ai_live.team_status(out.fixtures, cur)
    return "over" if status and all(v == "done" for v in status.values()) else "live"


# ---- the comparison with real managers --------------------------------------------------------------------------------
def _comparison(start_gw: int, done_gws: list, live_gw, ai_done: list, ai_live, users, me_id):
    """Rows and cumulative series for the AI and every linked manager, counting only gameweeks from the AI's first one."""
    rows = [{"Manager": "🤖 The AI", "_tot": sum(ai_done) + (ai_live or 0), "_live": ai_live,
             "_best": max(ai_done + ([ai_live] if ai_live is not None else []) or [0]), "_me": False}]
    series = {"The AI": list(ai_done) + ([ai_live] if ai_live is not None else [])}
    gws = list(done_gws) + ([live_gw] if live_gw is not None else [])
    for uid, email, tid in users:
        hist = data.entry_gameweeks(tid)
        if hist is None:
            continue
        by = {int(h["event"]): int(h.get("points", 0)) - int(h.get("event_transfers_cost", 0) or 0)
              for h in hist if int(h["event"]) >= start_gw}
        if not all(g in by for g in done_gws):
            continue                                        # joined late / missing weeks: not comparable
        pts = [by[g] for g in done_gws]
        live = by.get(live_gw) if live_gw is not None else None
        if live is not None:
            pts = pts + [live]
        name = auth.display_name(email) + (" (you)" if uid == me_id else "")
        rows.append({"Manager": name, "_tot": sum(pts), "_live": live, "_best": max(pts or [0]), "_me": uid == me_id})
        series[name] = pts
    return rows, series, gws


def _standings(out, weeks, results, cur, live_net, me):
    start_gw = min(weeks)
    done = sorted(g for g in results if g >= start_gw and g != cur)
    ai_done = [int(results[g]["net"]) for g in done]
    live_known = cur is not None and live_net is not None
    rows, series, gws = _comparison(start_gw, done, cur if live_known else None, ai_done, live_net if live_known else None,
                                    auth.list_linked_users(), me)
    if not gws:
        st.info(f"The comparison starts with GW{start_gw}, the AI's first gameweek. It appears here once that gameweek has begun.")
        return
    ordered = sorted(rows, key=lambda r: -r["_tot"])
    top = max((r["_tot"] for r in ordered), default=1) or 1
    last = gws[-1]
    section_head("📊", "You vs the AI", f"GW{start_gw}" + (f" to GW{last}" if last != start_gw else "") + " · the AI's first gameweek is GW"
                 + str(start_gw))
    lb = []
    for n, r in enumerate(ordered, 1):
        kind = "ai" if "The AI" in r["Manager"] else "me" if r["_me"] else ""
        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(n, str(n))
        live = f"GW{cur}: {int(r['_live'])}" if live_known and r["_live"] is not None else "GW" + str(cur) + ": —" if live_known else ""
        lb.append(f"<div class='lb-r {kind}'><div class='lb-rk'>{medal}</div><div><div class='lb-n'>{esc(r['Manager'])}</div>"
                  f"<div class='lb-bar'><div style='width:{max(4, r['_tot'] / top * 100):.0f}%'></div></div></div>"
                  f"<div class='lb-t'><b>{int(r['_tot'])}</b><span>{esc(live)}{' · ' if live else ''}best {int(r['_best'])}</span></div></div>")
    st.markdown("<div class='lb'>" + "".join(lb) + "</div>", unsafe_allow_html=True)
    mine = next((r for r in rows if r["_me"]), None)
    ai_total = rows[0]["_tot"]
    if mine:
        diff = mine["_tot"] - ai_total
        if diff > 0:
            st.markdown(f"<div class='aiv win'>🎉 You're {diff} points ahead of the AI.</div>", unsafe_allow_html=True)
        elif diff < 0:
            st.markdown(f"<div class='aiv lose'>🤖 The AI leads you by {-diff} points. Time to catch up.</div>", unsafe_allow_html=True)
        else:
            st.markdown("<div class='aiv tie'>⚖️ Level with the AI.</div>", unsafe_allow_html=True)
    elif me is not None:
        st.caption(f"Link your real FPL team (account panel) to join the table. Your points from GW{start_gw} onward are compared.")
    if gws:
        cum = {}
        for k, v in series.items():
            if k == "The AI" or "(you)" in k:
                tot, acc = 0, []
                for x in v:
                    tot += x
                    acc.append(tot)
                cum[k] = acc
        charts.line_chart(cum, [f"GW{g}" for g in gws], "Points race", "cumulative points from the AI's first gameweek")
    st.caption(f"Everyone is scored on real FPL points minus transfer hits, only for gameweeks the AI has played (GW{start_gw} on)."
               + (" The latest gameweek is still in progress." if live_known and gw_phase(out, cur) != "final" else ""))


# ---- the AI against every manager -------------------------------------------------------------------------------------
def _everyone_section(out, weeks, results, cur, live_net=None):
    """The AI's score each gameweek next to the average and the highest score of ALL managers in the game (public numbers).
    The gameweek in progress is included as soon as FPL publishes its average (marked 'so far' until the week is final).
    FPL doesn't publish every team's points, so an exact rank among millions can't be worked out from these alone."""
    ev = out.events
    if "average_entry_score" not in ev.columns:
        return
    ev = ev.set_index("id")
    start = min(weeks)
    rows, waiting = [], None
    for g in sorted(set(results) | ({cur} if cur is not None else set())):
        if g < start or g not in ev.index:
            continue
        live = g == cur and g not in out.finished
        net = live_net if g == cur and live_net is not None else (int(results[g]["net"]) if g in results else None)
        if net is None or (not live and g not in out.finished):
            continue
        avg = ev.at[g, "average_entry_score"]
        if avg is None or pd.isna(avg) or float(avg) <= 0:
            if live:
                waiting = g
            continue
        top = ev.at[g, "highest_score"] if "highest_score" in ev.columns else None
        rows.append((g, int(net), float(avg), None if top is None or pd.isna(top) else float(top), live))
    if not rows:
        if waiting:
            section_head("🌍", "The AI vs every FPL manager", f"GW{start} on")
            st.caption(f"GW{waiting} joins this comparison as soon as FPL publishes that week's average score.")
        return
    ai, avg = sum(r[1] for r in rows), sum(r[2] for r in rows)
    beat = sum(1 for r in rows if r[1] > r[2])
    provisional = any(r[4] for r in rows)
    section_head("🌍", "The AI vs every FPL manager", f"GW{start} on · the average and the best of the whole game")
    stat_tiles([("Vs the average manager", f"{ai - avg:+.0f}", f"AI {ai} · average {avg:.0f}", "good" if ai >= avg else "bad"),
                ("Weeks above average", f"{beat} / {len(rows)}", "gameweeks the AI out-scored the average", "gold"),
                ("Best week", str(max(r[1] for r in rows)), "the AI's top gameweek", "blue")])
    series = ["The AI", "Average manager"] + (["Top score"] if all(r[3] is not None for r in rows) else [])
    cols = ["#4cc9f0", "#fbbf24", "#a78bfa"][:len(series)]
    charts.bar_chart([(f"GW{g}" + (" ·live" if lv else ""), [a, round(av), *([round(t)] if len(series) == 3 else [])])
                      for g, a, av, t, lv in rows], series, cols,
                     "Gameweek scores", "the AI against the average and the highest-scoring manager of every gameweek")
    st.caption("FPL doesn't publish the points of every single team, so the average and the top score of every gameweek are the public yardstick. "
               + (f"GW{rows[-1][0]} is still in progress, so its numbers move until the week is final." if provisional else ""))


def _world_section(out, weeks, results):
    """The AI's estimated rank among every FPL manager since its first gameweek (a random-sample estimate, labelled as such)."""
    start = min(weeks)
    done = [g for g in sorted(out.finished) if g >= start]
    if not done or any(g not in results for g in done):
        return
    through = done[-1]
    ai_total = sum(int(results[g]["net"]) for g in done)
    data.world_kick(start, through)
    est = data.world_estimate(ai_total, start, through)
    section_head("🌐", "The AI's rank in the world", f"GW{start} to GW{through} · estimated from a random sample of managers")
    if not est or not est.get("ready"):
        n = est["n"] if est else 0
        st.markdown(f"<div class='ai-note'>Collecting the sample: <b>{n}</b> random managers so far. The estimate appears at "
                    f"{worldrank.MIN_SAMPLE} and sharpens as more are added (a scheduled job adds about 2,000 every 6 hours).</div>",
                    unsafe_allow_html=True)
        return

    def m(x):
        return f"{x / 1e6:.2f}M" if x >= 1e6 else f"{x / 1e3:.0f}k" if x >= 1e4 else f"{x:,}"
    top = est["top_pct"]
    stat_tiles([("Estimated world rank", "≈ " + m(est["rank"]), f"of {m(est['total_players'])} managers · 95% range {m(est['rank_lo'])} to {m(est['rank_hi'])}", "gold"),
                ("Better than", f"{est['beats'] * 100:.1f}%", "of all managers since GW" + str(start), "good" if est["beats"] >= 0.5 else "bad"),
                ("AI's points", str(est["ai_total"]), f"GW{start} to GW{through}, after hits", "blue")])
    pos = min(98, max(2, est["beats"] * 100))
    st.markdown("<div style='position:relative;height:10px;border-radius:6px;margin:10px 4px 4px;background:linear-gradient(90deg,#ff6b81,#fbbf24,#34d399)'>"
                f"<div style='position:absolute;left:{pos:.1f}%;top:-5px;width:4px;height:20px;border-radius:2px;background:#fff;box-shadow:0 0 0 2px #0d1b2a'></div></div>"
                "<div style='display:flex;justify-content:space-between;font-size:12px;opacity:.7;margin:0 4px 6px'><span>Last</span><span>Average</span><span>First</span></div>",
                unsafe_allow_html=True)
    extra = ""
    if "top_pct_full" in est:
        extra = (f" Among managers who played every week since GW{start}: top {est['top_pct_full']:.1f}% "
                 f"(range {est['top_pct_full_lo']:.1f}% to {est['top_pct_full_hi']:.1f}%).")
    st.caption(f"This is an estimate, not an exact rank: FPL doesn't publish every team's points, so {est['n']:,} randomly chosen teams were read and "
               f"the AI was compared with them. About top {top:.1f}% of everyone.{extra} Weeks a manager didn't play count as 0 points. "
               "The range narrows as the sample grows.")


# ---- live section -----------------------------------------------------------------------------------------------------
def _live_section(out, players, weeks, results, cur):
    """The AI's squad for gameweek `cur` with every player's points. Returns the AI's net points for it (or None)."""
    rec = weeks[cur]
    df = data.ai_live_frame(cur, int(time.time() // 60))
    phase = gw_phase(out, cur)
    finished = phase == "final"
    if df is None or df.empty:
        res = None
    else:
        pos_of = players["position"].to_dict()
        team_of = players["team"].to_dict()
        res = ai_live.score_live(rec, pos_of, team_of, df, ai_live.team_status(out.fixtures, cur))
    stored = results.get(cur)
    net = res["net"] if res else (int(stored["net"]) if stored else None)
    done = [g for g in results if g != cur and g >= min(weeks)]
    season = sum(int(results[g]["net"]) for g in done) + (net or 0)
    waiting, playing = (0, 0) if res is None else ai_live.still_to_play(res)
    pill = {"final": "<span class='live-pill final'><i></i>Final</span>",
            "over": "<span class='live-pill final'><i></i>Full time · FPL is confirming bonus points</span>"}.get(
        phase, "<span class='live-pill'><i></i>Live</span>")
    section_head("🤖", f"The AI's team · GW{cur}")
    st.markdown(pill + f" <span style='color:#6b7a89;font-size:13px'>updated {datetime.now().strftime('%H:%M')}"
                + ("" if finished else " · refreshes every minute") + "</span>", unsafe_allow_html=True)
    tiles = []
    if net is None:
        tiles.append(("This gameweek", "—", "live points are unavailable right now", ""))
    else:
        sub = f"{res['gross']} gross" + (f" − {res['hit']} hit" if res["hit"] else "") if res else ""
        tiles.append((f"GW{cur} points", str(net), sub, "good" if net > 0 else ""))
    tiles.append(("Season total", str(season), f"GW{min(weeks)}" + (f" to GW{cur}" if cur != min(weeks) else "") + " (incl. live)", "gold"))
    if res is not None:
        best = max(res["players"], key=lambda r: r["pts"] * r["mult"], default=None)
        if best and best["pts"] * best["mult"] > 0 and best["id"] in players.index:
            tiles.append(("Top scorer", players.at[best["id"], "web_name"], f"{best['pts'] * best['mult']} pts"
                          + (" (captain)" if best["mult"] > 1 else ""), "blue"))
        if waiting:
            tiles.append(("Still to play", str(waiting), "starters yet to kick off" + (f" · {playing} playing now" if playing else ""), ""))
        elif playing:
            tiles.append(("Playing now", str(playing), "starters on the pitch", ""))
        else:
            tiles.append(("Starters done", "All 11", "every starter's match is over", "good"))
    chip = rec.get("chip")
    if chip:
        tiles.append(("Chip played", C.CHIP_NAMES.get(chip, chip), "", "gold"))
    stat_tiles(tiles)
    if res is not None:
        def stat(pid):
            return ai_live.player_text(int(pid), res)[0]

        def css(pid):
            return ai_live.player_text(int(pid), res)[1]
        draw_readonly_squad(rec["info"], players, ctx="ailive", stat=stat, css=css, show_opp=False)
        st.markdown("<div class='legend'>Points per player, live from the FPL API. <b>C</b> = captain (points doubled), "
                    "<b>↔</b> = automatic substitute (only applied once a player's match is over), grey = yet to play. A red dot "
                    "marks a match in progress.</div>", unsafe_allow_html=True)
    else:
        draw_readonly_squad(rec["info"], players, ctx="ailive")
        st.warning("Live points couldn't be loaded just now. The squad is shown without them; try again in a minute.")
    return net


def next_section_model(events, weeks, cur, locks, now=None):
    """What the next-gameweek section may show, as plain data.

    The bot's next picks are hidden until the deadline, exactly like a
    real manager's team -- for logged-in users too. This model therefore
    contains only the gameweek, its deadline, the countdown and the
    public commitment view (hash + locked-at) from
    core.proof_public; it never reads the sealed week's squad, captain,
    transfers, chip or reason. Pure and unit-tested with sentinel picks.
    """
    now = now or datetime.now(timezone.utc)
    deadlines = proof_public.deadline_map(events)
    hidden = proof_public.hidden_gws(weeks, deadlines, now, cur)
    if not hidden:
        later = [g for g in weeks if cur is None or g > cur]
        return {"state": "none" if not later else "visible",
                "gw": None, "deadline": None, "countdown": "",
                "commitment": None, "commitments": []}
    gw = hidden[0]
    deadline = deadlines.get(gw)
    rows = [r for r in (locks or []) if int(r.get("gw") or -1) == gw]
    binding = proof.binding_lock(rows, gw) if rows else None
    views = [proof_public.commitment_view(
        row,
        binding=binding is not None and int(row.get("version") or 0)
        == int(binding.get("version") or 0),
        deadline=deadline, now=now) for row in rows]
    binding_view = next((v for v in views if v["binding"]), None)
    seconds = None
    if deadline is not None:
        seconds = max(0.0, (deadline - now).total_seconds())
    return {
        "state": proof_public.LOCKED_SEALED if binding_view
                 else proof_public.AWAITING_LOCK,
        "gw": gw,
        "deadline": deadline.isoformat() if deadline else None,
        "countdown": proof_public.countdown_text(seconds),
        "commitment": binding_view,
        "commitments": views,
    }


def visible_moves(moves, weeks, events, cur, now=None):
    """Moves with every still-sealed gameweek removed.

    A planned move (transfer, chip, captain change, lineup swap) is a
    pick, so it stays hidden until that gameweek's deadline -- the moves
    list must not become a side channel around the sealed squad.
    Returns (visible_moves, hidden_gameweeks).
    """
    now = now or datetime.now(timezone.utc)
    deadlines = proof_public.deadline_map(events)
    hidden = set(proof_public.hidden_gws(weeks, deadlines, now, cur))
    # A move for a week with no stored record is still gated by deadline.
    hidden |= {int(m["gw"]) for m in moves or []
               if not proof_public.is_revealed(m["gw"], deadlines, now)
               and (cur is None or int(m["gw"]) > cur)}
    visible = [m for m in moves or [] if int(m["gw"]) not in hidden]
    return visible, sorted(hidden)


def _next_section(out, players, weeks, cur):
    """Next gameweek: locked status + commitment hash, never the picks."""
    later = [g for g in weeks if cur is None or g > cur]
    locks = []
    if later:
        try:
            locks = ai_store.load_proof_locks()
        except Exception:
            locks = []  # storage hiccup: still show sealed, never picks
    model = next_section_model(out.events, weeks, cur, locks)
    if model["state"] == "none":
        st.markdown("<div class='ai-note'>The AI picks its next squad about "
                    "30 hours before the next deadline, using the latest "
                    "team news. Its commitment hash will appear here "
                    "then; the picks stay hidden until the deadline.</div>",
                    unsafe_allow_html=True)
        return
    if model["state"] == "visible":
        return  # deadline passed: the live section above shows the team
    gw = model["gw"]
    section_head("\U0001f512", f"AI squad for GW{gw}",
                 "hidden until the deadline, like a real manager's team")
    binding = model["commitment"]
    if binding is None:
        st.markdown("<div class='ai-note'>\u23f3 <b>Awaiting lock.</b> "
                    "No commitment has been published for this gameweek "
                    "yet. When the bot locks its picks, the hash appears "
                    "here and on the public proof page; the picks "
                    "themselves are revealed at the deadline.</div>",
                    unsafe_allow_html=True)
    else:
        st.markdown("<div class='ai-note'>\U0001f512 <b>Locked \u00b7 "
                    "sealed.</b> The picks are committed by hash and "
                    "hidden until the deadline. Nobody \u2014 logged in "
                    "or not \u2014 sees the squad, captain, transfers "
                    "or chip before then.</div>", unsafe_allow_html=True)
        st.code(binding["commitment"], language=None)
        st.caption(f"Commitment (version {binding['version']}, binding) "
                   f"\u00b7 locked {binding.get('locked_at') or ''} \u00b7 "
                   f"deadline {model.get('deadline') or ''}"
                   + (f" \u00b7 reveal in {model['countdown']}"
                      if model.get("countdown") else ""))
        others = [v for v in model["commitments"] if not v["binding"]]
        if others:
            with st.expander("All commitment versions for this gameweek"):
                for view in model["commitments"]:
                    st.code(view["commitment"], language=None)
                    st.caption(f"version {view['version']}"
                               + (" \u00b7 binding" if view["binding"] else "")
                               + f" \u00b7 locked {view.get('locked_at') or ''}")
    st.caption("Public proof page: add ?proof=1 to the app address "
               "\u2014 no sign-in needed. At the deadline the picks, "
               "salt and record are revealed there and the hash can be "
               "recomputed by anyone.")


def _moves_section(out, players, weeks, results, cur):
    """Every gameweek where the AI did something: transfers, a chip, a hit, lineup swaps, a new captain, automatic subs."""
    moves, hidden_move_gws = visible_moves(
        ai_moves.all_moves(weeks, results, players), weeks, out.events, cur)
    section_head("🔁", "The AI's moves", "only gameweeks where it changed something")
    for gw in hidden_move_gws:
        st.markdown(f"<div class='mv-card plan'><div class='mv-h'><b>GW{gw}</b>"
                    "<span class='mv-plan'>\U0001f512 sealed until the deadline</span>"
                    "</div><div class='mv-l'>Transfers, chip, captain and lineup "
                    "for this gameweek are hidden until its deadline, like a "
                    "real manager's moves.</div></div>", unsafe_allow_html=True)
    if not moves:
        st.markdown("<div class='ai-note'>No moves yet. The AI hasn't made a transfer, played a chip, changed its lineup or had an automatic "
                    "substitution. Each one appears here the moment it happens.</div>", unsafe_allow_html=True)
        return
    from .planner_pages import _CHIP_CSS, _changes_html
    st.markdown(_CHIP_CSS, unsafe_allow_html=True)
    for m in moves:
        gw = m["gw"]
        planned = False  # sealed weeks were filtered out above; shown moves are final
        bits = []
        if m["chip"]:
            bits.append(f"<span class='mv-chip'>{esc(C.CHIP_NAMES.get(m['chip'], m['chip']))}</span>")
        if m["transfers"]:
            bits.append(f"{len(m['transfers'])} transfer{'s' if len(m['transfers']) != 1 else ''}")
        if m["hit"]:
            bits.append(f"<span class='mv-hit'>−{m['hit']} hit</span>")
        if m["autosubs"]:
            bits.append(f"{len(m['autosubs'])} auto-sub{'s' if len(m['autosubs']) != 1 else ''}")
        if m["to_xi"] or m["to_bench"]:
            bits.append("lineup change")
        if m["captain"]:
            bits.append("new captain")
        head = f"<div class='mv-h'><b>GW{gw}</b>" + ("<span class='mv-plan'>planned · can still change</span>" if planned else "") + \
               "<span class='mv-bits'>" + " · ".join(bits) + "</span></div>"
        body = []
        if m["transfers"]:
            body.append("<div class='mv-k'>Transfers</div>" + _changes_html(m["transfers"], players, {}))
        if m["one_week"]:
            body.append("<div class='mv-k'>Free Hit team (this week only)</div>" + _changes_html(m["one_week"], players, {}))
        nm = lambda i: esc(players.at[i, "web_name"]) if i in players.index else "?"          # noqa: E731
        lines = []
        for a, b in zip(m["to_bench"], m["to_xi"]):
            lines.append(f"<div class='mv-l'>↔ <b>{nm(b)}</b> starts, <b>{nm(a)}</b> to the bench</div>")
        for i in m["to_xi"][len(m["to_bench"]):]:
            lines.append(f"<div class='mv-l'>⬆️ <b>{nm(i)}</b> moves into the XI</div>")
        for i in m["to_bench"][len(m["to_xi"]):]:
            lines.append(f"<div class='mv-l'>⬇️ <b>{nm(i)}</b> moves to the bench</div>")
        if m["captain"]:
            lines.append(f"<div class='mv-l'>👑 Armband: <b>{nm(m['captain'][0])}</b> ➜ <b>{nm(m['captain'][1])}</b></div>")
        for a, b in m["autosubs"]:
            lines.append(f"<div class='mv-l'>🔄 Auto-sub: <b>{nm(b)}</b> came on for <b>{nm(a)}</b></div>")
        if lines:
            body.append("<div class='mv-k'>Lineup</div>" + "".join(lines))
        st.markdown(f"<div class='mv-card {'plan' if planned else ''}'>{head}{''.join(body)}</div>", unsafe_allow_html=True)


def _history(players, weeks, results, cur):
    past = sorted((g for g in results if g != cur), reverse=True)
    if not past:
        return
    section_head("📜", "Past gameweeks", f"GW{cur} is shown live above" if cur is not None else "")
    for g in past:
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
            _result_rows(players, r, g)


def ai_page(out, players):
    ss = st.session_state
    section_head("🏆", "Beat the AI", "a virtual manager with real rules vs. real FPL teams")
    st.markdown("<div class='ai-note'>The AI starts with a fresh £100.0m squad, gets 1 free transfer a week (bank up to 5), takes −4 per "
                "extra transfer, uses real selling prices and one of each chip per half-season. Its squad is locked at every deadline and "
                "scored with real FPL points: captain, auto-subs, chips and hits. Beat it over the same gameweeks.</div>",
                unsafe_allow_html=True)
    for line in data.run_ai_cycle(int(out.built_at // 3600)):
        if line.startswith("error"):
            st.warning("The AI league couldn't update just now: " + line[6:])
    weeks, results = data.ai_league(int(out.built_at // 60))
    if not weeks:
        st.info("The AI hasn't started yet. Its first squad appears here shortly before the next deadline.")
        return
    me = ss.user.id if ss.get("user") else None
    cur = current_gw(out, weeks)

    if cur is not None:
        running = gw_phase(out, cur) != "final"
        st.fragment(run_every=60 if running else None)(_live_fragment)(out, players, weeks, results, cur, me)
    else:
        st.info(f"The AI's first gameweek is GW{min(weeks)}. Its squad is locked at the deadline and live points start then.")
        _standings(out, weeks, results, None, None, me)
    if cur is None:
        _everyone_section(out, weeks, results, cur)
        _world_section(out, weeks, results)
    _moves_section(out, players, weeks, results, cur)
    _next_section(out, players, weeks, cur)
    _history(players, weeks, results, cur)
    if results:
        extra_pages.report_card_panel(weeks, results)


def _live_fragment(out, players, weeks, results, cur, me):
    """The live squad and the comparison, refreshed together every minute while matches are on."""
    ss = st.session_state
    if ss.get("selected") is not None:                      # a player card was clicked: leave the fragment so his profile opens
        st.rerun()
    net = _live_section(out, players, weeks, results, cur)
    _standings(out, weeks, results, cur, net, me)
    _everyone_section(out, weeks, results, cur, net)
    _world_section(out, weeks, results)
