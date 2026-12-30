"""Public Bot League view: the ONLY league data a public page may
render. Per bot it reuses core.proof_public.build_public_proof as
the gatekeeper, so a sealed GW exposes commitment + deadline only
and picks appear only after the deadline reveal. Table and
commentary are built from revealed/scored facts only.
"""
from __future__ import annotations

from datetime import datetime, timezone

from core import league_store, proof_public
from core.bot_league import (PERSONAS, START_GW, commentary,
                             league_table, weekly_winner)


def build_public_league(events=None, now=None, names=None,
                        weeks_by_bot=None, results_by_bot=None,
                        locks_by_bot=None):
    now = now or datetime.now(timezone.utc)
    weeks_by_bot = (league_store.weeks_by_bot()
                    if weeks_by_bot is None else weeks_by_bot)
    results_by_bot = (league_store.results_by_bot()
                      if results_by_bot is None else results_by_bot)
    if locks_by_bot is None:
        league_store.reveal_due_proof_locks(now)
    bots = []
    revealed_records = {}
    for persona in PERSONAS:
        locks = (league_store.load_proof_locks(persona.id)
                 if locks_by_bot is None
                 else locks_by_bot.get(persona.id, []))
        bot_events = events
        if bot_events is None:
            bot_events = {x["gw"]: x["deadline"] for x in locks if x.get("deadline")}
        public = proof_public.build_public_proof(
            locks, weeks_by_bot.get(persona.id, {}),
            results_by_bot.get(persona.id, {}), bot_events,
            now=now, first_gw=START_GW)
        bots.append({"bot_id": persona.id, "name": persona.name,
                     "tagline": persona.tagline,
                     "description": persona.description,
                     "proof": public})
        revealed_records[persona.id] = {
            gw: rec for gw, rec in
            (weeks_by_bot.get(persona.id) or {}).items()
            if _is_revealed(public, gw)}
    table = league_table(results_by_bot)
    latest = table[0]["gw"] if table else None
    lines = (commentary(results_by_bot, revealed_records, latest,
                        names=names) if latest else [])
    return {"start_gw": START_GW,
            "label": f"Bot League starts GW{START_GW} - fresh and fair for every bot; flagship history unchanged",
            "bots": bots, "table": table,
            "weekly_winner": (weekly_winner(results_by_bot, latest)
                              if latest else None),
            "commentary": lines, "commentary_gw": latest}


def _is_revealed(public, gw):
    for entry in public.get("weeks") or public.get("entries") or []:
        if int(entry.get("gw", -1)) == int(gw):
            return bool(entry.get("revealed") or entry.get("record")
                        or entry.get("xi"))
    return False
