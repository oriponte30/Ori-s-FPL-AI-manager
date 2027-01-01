"""Bot League weekly cycle, integrated with the flagship cycle.

Each persona decides in the same decision window, with the same
engine (core.ai_manager) on persona-adjusted expected points, and
is sealed with the same proof chain (core.proof via
core.league_store) before the deadline, revealed at the deadline.
One bot failing never breaks the others or the flagship: failures
are isolated per bot and reported loudly in the returned log.
League starts GW19 fresh; flagship history is unchanged.
"""
from __future__ import annotations

import traceback
from datetime import datetime, timezone

from core import ai_manager, league_store, scoring
from core.bot_league import PERSONAS, START_GW, adjust_out, captain_score


def _now(now):
    return now or datetime.now(timezone.utc)


def _repick_captain(rec, players, persona):
    """Persona captain rule within sane bounds: only XI players
    whose xp is within 2.5 of the best XI xp can be captain."""
    if persona.captain_ownership_weight == 0 or not rec.get("info"):
        return rec
    rows = {int(i): r for i, r in players.iterrows()}
    xp_col = next((c for c in players.columns
                   if str(c).startswith("xp")), None)
    if xp_col is None:
        return rec
    cand = []
    for pid, v in rec["info"].items():
        if int(v.get("order", 99)) > 11:
            continue
        row = rows.get(int(pid))
        if row is None:
            continue
        cand.append((float(row[xp_col]), int(pid),
                     float(row.get("selected_by_percent", 0) or 0)))
    if not cand:
        return rec
    best_xp = max(c[0] for c in cand)
    sane = [c for c in cand if c[0] >= best_xp - 2.5]
    ranked = sorted(sane, key=lambda c: captain_score(c[0], c[2], persona), reverse=True)
    rec = dict(rec)
    info = {k: dict(v) for k, v in rec["info"].items()}
    for v in info.values():
        v["is_cap"] = v["is_vice"] = False
    info[next(k for k in info if int(k)==ranked[0][1])]["is_cap"] = True
    rec["info"] = info
    if len(ranked) > 1:
        info[next(k for k in info if int(k)==ranked[1][1])]["is_vice"] = True
    return rec


def _ownership_snapshot(rec, players):
    if "selected_by_percent" not in players:
        return rec
    own = {int(i): float(r["selected_by_percent"] or 0)
           for i, r in players.iterrows()}
    rec = dict(rec)
    rec["ownership"] = {str(pid): own.get(int(pid), 0.0)
                        for pid in rec.get("ids") or []}
    return rec


def run_bot(persona, out, gw, deadline, live_df=None, now=None):
    """One bot, one GW. Raises on failure; caller isolates."""
    now = _now(now)
    weeks = league_store.all_weeks(persona.id)
    adj = adjust_out(out, persona)
    if gw < START_GW:
        return {"bot": persona.id, "status": "not_started", "gw": gw}
    if not weeks:
        if gw != START_GW:
            raise RuntimeError(f"{persona.id}: no GW{START_GW} squad; refusing late start")
        rec = ai_manager.start_record(adj)
    elif gw in weeks and league_store.binding_proof_lock(persona.id, gw):
        rec = weeks[gw]
    else:
        prev_gw = max(g for g in weeks if g < gw)
        rec = ai_manager.decide_week(adj, weeks[prev_gw], weeks, persona=persona)
    rec = _repick_captain(rec, out.df, persona)
    rec = _ownership_snapshot(rec, out.df)
    rec["bot"] = persona.id
    rec["league_start_gw"] = START_GW
    league_store.save_week(persona.id, rec)
    lock, created = league_store.lock_proof(persona.id, rec, deadline, now=now)
    league_store.reveal_due_proof_locks(now, bot_id=persona.id)
    result = None
    if live_df is not None and len(live_df):
        pos_of = {int(i): str(r["position"])
                  for i, r in out.df.iterrows()}
        scored = scoring.score_week(rec, pos_of, live_df)
        if scored is not None:
            result = dict(scored)
            result["gw_points"] = int(result.get("net", 0) or 0)
            league_store.save_result(persona.id, gw, result)
    return {"bot": persona.id, "status": "sealed", "gw": gw,
            "commitment": lock["commitment"], "created": created,
            "result": result}


def run_league(out, gw, deadline, live_df=None, now=None, personas=PERSONAS):
    """Run every bot in isolation. Returns (results, log_lines).
    A failing bot is loud in the log and never stops the rest."""
    results, log = {}, []
    for persona in personas:
        try:
            res = run_bot(persona, out, gw, deadline, live_df=live_df, now=now)
            results[persona.id] = res
            log.append(f"BOT LEAGUE {persona.id} GW{gw}: " + res["status"])
        except Exception as exc:
            results[persona.id] = {"bot": persona.id, "status": "failed", "error": str(exc)}
            log.append(f"BOT LEAGUE FAILURE {persona.id} GW{gw}: {exc}")
            log.append(traceback.format_exc())
    return results, log


def score_finished(out, fetch, log):
    """Score finished GWs for every bot with real FPL rules via
    scoring.score_week (autosubs, captain, chips, hits).
    Isolated per bot; failures are loud, never fatal."""
    pos_of = {int(i): str(r["position"])
              for i, r in out.df.iterrows()}
    for persona in PERSONAS:
        try:
            weeks = league_store.all_weeks(persona.id)
            results = league_store.all_results(persona.id)
            for gw in sorted(weeks):
                if gw in results or gw >= out.gw:
                    continue
                live = fetch(gw)
                if live is None or not len(live):
                    continue
                scored = scoring.score_week(weeks[gw], pos_of, live)
                if scored is None:
                    continue
                result = dict(scored)
                result["gw_points"] = int(result.get("net", 0) or 0)
                league_store.save_result(persona.id, gw, result)
                log.append(f"BOT LEAGUE {persona.id} GW{gw} scored " + str(result["gw_points"]))
        except Exception as exc:
            log.append(f"BOT LEAGUE SCORING FAILURE {persona.id}: {exc}")
            log.append(traceback.format_exc())
