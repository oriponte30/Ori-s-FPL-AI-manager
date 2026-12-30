"""One cycle of the AI league job: score finished gameweeks, then (re)decide the next gameweek if its deadline is near.

Safe to run as often as you like (every few hours from a GitHub Actions cron): decisions are recomputed from the previous
gameweek's stored record, are only changed before the deadline, and only inside the `lead_hours` window (except the very
first squad, which is built at once so the page has something to show).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import ai_manager, ai_store, api, proof, scoring
from . import config as C


def _deadline(out, gw):
    ev = out.events
    row = ev.loc[ev["id"] == gw, "deadline"]
    return None if row.empty or str(row.iloc[0]) == "NaT" else row.iloc[0].to_pydatetime()



def _proof_reveal(now, log):
    """Reveal locks whose deadline passed. Runs first, before any early
    return, and a failure here must not crash the weekly job."""
    try:
        revealed = ai_store.reveal_due_proof_locks(now)
    except Exception as e:  # noqa: BLE001 - loud log, never crash the bot
        log.append(f"[proof] ERROR: revealing due proof locks failed: {e}")
        return
    for lock in revealed:
        log.append(f"GW{lock['gw']} proof lock v{lock['version']} revealed: "
                   f"{lock['commitment']} (verified: {proof.verify_lock(lock)})")


def _proof_gap(gw, log):
    """A week at/after the chain start with no lock is a visible gap.
    It is reported, never backdated or silently skipped."""
    if gw < C.AI_PROOF_FIRST_GW:
        return
    try:
        if ai_store.binding_proof_lock(gw) is None:
            log.append(f"[proof] ERROR: GW{gw} has no proof lock; "
                       "the hash chain has a gap for this week.")
    except Exception as e:  # noqa: BLE001
        log.append(f"[proof] ERROR: could not check the GW{gw} proof lock: {e}")


def _proof_lock(rec, deadline, now, log):
    """Seal a finalised decision before its deadline. Failure is loud
    and never pretends a lock exists, but does not crash the job."""
    gw = rec["gw"]
    if gw < C.AI_PROOF_FIRST_GW:
        return
    try:
        if deadline is None:
            raise ValueError("no deadline is known for this gameweek")
        lock, created = ai_store.lock_proof(rec, deadline, now=now)
    except Exception as e:  # noqa: BLE001
        log.append(f"[proof] ERROR: GW{gw} was saved but NO proof lock exists: {e}")
        if deadline is not None and deadline - now <= timedelta(hours=C.AI_PROOF_ALERT_HOURS):
            log.append(f"[proof] ALERT: GW{gw} deadline is within "
                       f"{C.AI_PROOF_ALERT_HOURS}h and there is no proof lock.")
        return
    state = "locked" if created else "lock unchanged"
    log.append(f"GW{gw} proof {state} v{lock['version']}: {lock['commitment']}")


def run_cycle(out, now: datetime | None = None, live_fetcher=None, lead_hours: float = C.AI_LEAD_HOURS) -> list:
    """Returns human-readable log lines."""
    now = now or datetime.now(timezone.utc)
    fetch = live_fetcher or api.fetch_live_gw
    log = []
    ai_store.init_tables()
    _proof_reveal(now, log)
    weeks = {g: ai_manager.load_record(r) for g, r in ai_store.all_weeks().items()}
    results = ai_store.all_results()
    pos_of = out.df["position"].to_dict()

    # ---- 1. score finished gameweeks (the latest two are re-scored: bonus points can still change) -------------------
    recent = set(out.finished[-2:])
    for gw in out.finished:
        if gw in weeks and (gw not in results or gw in recent):
            try:
                res = scoring.score_week(weeks[gw], pos_of, fetch(gw))
            except Exception as e:                            # noqa: BLE001 - never let one bad fetch stop the job
                log.append(f"GW{gw}: could not score ({e})")
                continue
            ai_store.save_result(gw, res)
            log.append(f"GW{gw}: scored {res['net']} (gross {res['gross']}, hit {res['hit']})")

    # ---- 2. decide the next gameweek ------------------------------------------------------------------------------
    gw = out.next_gw
    dl = _deadline(out, gw)
    if dl is not None and now >= dl:
        log.append(f"GW{gw}: deadline has passed; nothing to decide.")
        _proof_gap(gw, log)
        return log
    prev_gws = [g for g in weeks if g < gw]
    hours = None if dl is None else (dl - now).total_seconds() / 3600
    if prev_gws and hours is not None and hours > lead_hours:
        log.append(f"GW{gw}: deadline in {hours:.0f}h — waiting until it is within {lead_hours:.0f}h.")
        return log
    if not prev_gws:
        rec = ai_manager.start_record(out)
        log.append(f"GW{gw}: built the starting squad.")
    else:
        for g in range(max(prev_gws) + 1, gw):               # missed gameweeks roll the squad forward
            weeks[g] = ai_manager.auto_record(weeks[max(k for k in weeks if k < g)], g, out.df)
            ai_store.save_week(g, weeks[g])
            log.append(f"GW{g}: no record existed, carried the squad over.")
            _proof_gap(g, log)
        prev = weeks[max(g for g in weeks if g < gw)]
        try:
            rec = ai_manager.decide_week(out, prev, weeks)
        except Exception as e:                                # noqa: BLE001 - never leave a gameweek without a squad
            rec = ai_manager.auto_record(prev, gw, out.df)
            rec["auto"] = False
            rec["reason"] = f"The decision engine hit a problem ({type(e).__name__}: {e}), so the squad was kept and no chip played."
            log.append(f"GW{gw}: decision failed, kept the squad ({type(e).__name__}: {e}).")
        log.append(f"GW{gw}: decided — chip {rec['chip'] or 'none'}, {len(rec['transfers'])} transfer(s), hit {rec['hit']}.")
    ai_store.save_week(gw, rec)
    _proof_lock(rec, dl, now, log)
    try:  # Bot League: isolated, never breaks the flagship
        from core import league_runner
        league_runner.score_finished(out, fetch, log)
        _, league_log = league_runner.run_league(out, gw, dl, now=now)
        log.extend(league_log)
    except Exception as exc:
        log.append(f"BOT LEAGUE FAILURE (flagship unaffected): {exc}")
    return log
