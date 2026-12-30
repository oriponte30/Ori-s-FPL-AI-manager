"""Bot League: five virtual personas reusing the flagship engine.

League starts GW19 (config.BOT_LEAGUE_START_GW), fresh and fair for
every bot. The flagship AI team and its history are untouched.
Personas differ only by explicit parameters: objective bonus
(ownership/ceiling), transfer-gate overrides, chip timing factor and
captain ownership weight. No fake randomness anywhere.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace

from core import config
from core.decision import GateParams

START_GW = config.BOT_LEAGUE_START_GW


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    tagline: str
    description: str
    low_ownership_bonus: float = 0.0
    template_bonus: float = 0.0
    ceiling_weight: float = 0.0
    captain_ownership_weight: float = 0.0
    chip_factor: float = 1.0  # <1 early chips, >1 late chips
    gate: dict = field(default_factory=dict)

    def gate_params(self) -> GateParams:
        if not self.gate:
            return GateParams()
        return replace(GateParams(), **self.gate)


PERSONAS = (
    Persona(
        "aggressive", "The Aggressor", "Hits are points in advance",
        "Takes hits when the upside is real, plays chips early and "
        "captains for ceiling, not safety.",
        ceiling_weight=0.08, captain_ownership_weight=-0.4,
        chip_factor=0.65,
        gate=dict(min_gain=0.8, hit_risk=0.4, defer_risk=0.1, noise_floor=0.1, cap_rank=3, cap_floor=4.5, max_pairs=14)),
    Persona(
        "conservative", "The Banker", "Roll, template, sleep well",
        "Rolls transfers, sticks close to the template, captains the "
        "safe pick and saves chips for late-season doubles.",
        template_bonus=0.55, ceiling_weight=-0.03,
        captain_ownership_weight=0.9, chip_factor=1.45,
        gate=dict(min_gain=3.2, hit_risk=2.0, defer_risk=0.7, noise_floor=0.6, cap_rank=8, cap_floor=6.5, max_pairs=6, bench_weight=0.1)),
    Persona(
        "differential", "The Differential Hunter",
        "Owned by nobody, feared by all",
        "Gets a real objective bonus for low-ownership players, so "
        "it climbs by owning the points others do not.",
        low_ownership_bonus=1.15, captain_ownership_weight=-0.7,
        chip_factor=0.9,
        gate=dict(min_gain=1.2, hit_risk=0.8, cap_rank=4, cap_floor=4.8)),
    Persona(
        "stats", "The Stats Believer",
        "Pure expected points, nothing else",
        "The pure expected-points optimiser - the closest sibling "
        "of the flagship AI, with no ownership or ceiling tilt."),
    Persona(
        "chaos", "Chaos", "Anti-consensus, within sane bounds",
        "Contrarian captain and differentials, early chips and "
        "cheap hits - but bounded by expected points, never random.",
        low_ownership_bonus=0.85, ceiling_weight=0.05,
        captain_ownership_weight=-1.6, chip_factor=0.75,
        gate=dict(min_gain=0.9, hit_risk=0.5, defer_risk=0.05, noise_floor=0.05, cap_rank=2, cap_floor=4.0, max_pairs=16)),
)
PERSONA_BY_ID = {p.id: p for p in PERSONAS}


def _bonus(players, persona):
    import pandas as pd
    if "selected_by_percent" in players:
        own = (pd.to_numeric(players["selected_by_percent"],
                             errors="coerce")
               .fillna(0.0).clip(0, 100))
    else:
        own = pd.Series(0.0, index=players.index)
    low = ((20.0 - own) / 20.0).clip(0, 1)
    high = ((own - 20.0) / 40.0).clip(0, 1)
    return (persona.low_ownership_bonus * low
            + persona.template_bonus * high)


def adjust_players(players, persona):
    """Copy with persona objective applied to every xp* column.
    The flagship frame is never mutated."""
    df = players.copy(deep=True)
    if persona.id == "stats":
        return df
    import pandas as pd
    bonus = _bonus(df, persona)
    for col in df.columns:
        if str(col).startswith("xp"):
            vals = pd.to_numeric(df[col], errors="coerce")
            if vals.notna().any():
                df[col] = vals * (1.0 + persona.ceiling_weight) + bonus
    df["persona_bonus"] = bonus
    return df


def adjust_out(out, persona):
    clone = copy.copy(out)
    clone.df = adjust_players(out.df, persona)
    return clone


def captain_score(xp, ownership, persona):
    own = max(0.0, min(100.0, float(ownership or 0.0)))
    return float(xp) + persona.captain_ownership_weight * (own / 50.0)


def league_table(results_by_bot, upto_gw=None):
    """Live table from {bot_id: {gw: result}}; movement vs the
    table before the latest scored GW. Deterministic ties."""
    gws = sorted({gw for r in results_by_bot.values() for gw in r
                  if upto_gw is None or gw <= upto_gw})
    latest = gws[-1] if gws else None

    def totals(cutoff):
        return {b: sum(int(x.get("gw_points", x.get("net", 0)) or 0)
                       for gw, x in r.items() if gw <= cutoff)
                for b, r in results_by_bot.items()}

    def ranks(tot):
        order = sorted(tot, key=lambda b: (-tot[b], b))
        return {b: i + 1 for i, b in enumerate(order)}

    if latest is None:
        total, prev_rank = {}, {}
    else:
        total = totals(latest)
        prev_rank = ranks(totals(latest - 1))
    rows = []
    for bid, persona in PERSONA_BY_ID.items():
        res = results_by_bot.get(bid, {})
        gw_pts = None
        if latest is not None and latest in res:
            gw_pts = int(res[latest].get("gw_points", res[latest].get("net", 0)) or 0)
        rows.append({"bot_id": bid, "name": persona.name,
                     "total_points": total.get(bid, 0),
                     "gw_points": gw_pts, "gw": latest,
                     "prev_rank": prev_rank.get(bid)})
    rows.sort(key=lambda r: (-r["total_points"],
                             -(r["gw_points"] or 0), r["bot_id"]))
    for i, row in enumerate(rows):
        row["rank"] = i + 1
        row["movement"] = (row["prev_rank"] - row["rank"]
                           if row["prev_rank"] else 0)
    return rows


def weekly_winner(results_by_bot, gw):
    scored = {b: int(r[gw].get("gw_points", r[gw].get("net", 0)) or 0)
              for b, r in results_by_bot.items() if gw in r}
    if not scored:
        return None
    best = max(scored.values())
    return {"gw": gw, "points": best,
            "bots": sorted(b for b, v in scored.items() if v == best)}


def commentary(results_by_bot, records_by_bot, gw, names=None):
    """Weekly commentary from stored facts only: winner, biggest
    differential hit/miss, chip use, hits. Nothing invented."""
    names = names or {}
    lines = []
    win = weekly_winner(results_by_bot, gw)
    if win:
        who = " and ".join(PERSONA_BY_ID[b].name for b in win["bots"])
        pts = win["points"]
        lines.append(f"GW{gw} winner: {who} with {pts} points.")
    diffs = []
    for bid, recs in records_by_bot.items():
        rec = recs.get(gw) or {}
        res = (results_by_bot.get(bid) or {}).get(gw) or {}
        per = res.get("per_player") or {}
        own = rec.get("ownership") or {}
        for pid in rec.get("played_ids") or rec.get("ids") or []:
            o = own.get(str(pid), own.get(pid))
            if o is not None and float(o) < 10 and str(pid) in per:
                diffs.append((int(per[str(pid)]), bid, pid, float(o)))
        if rec.get("chip"):
            chip = str(rec["chip"]).replace("_", " ")
            lines.append(f"{PERSONA_BY_ID[bid].name} played {chip} in GW{gw}.")
        hits = int(rec.get("hits", rec.get("hit", 0)) or 0)
        if hits:
            lines.append(f"{PERSONA_BY_ID[bid].name} took {hits} hit(s) (-{4 * hits}) in GW{gw}.")
    if diffs:
        diffs.sort(reverse=True)
        pts, bid, pid, own = diffs[0]
        lines.append(f"Biggest differential hit: {names.get(pid, pid)} ({own:.1f}% owned) scored {pts} for {PERSONA_BY_ID[bid].name}.")
        if len(diffs) > 1:
            pts, bid, pid, own = diffs[-1]
            lines.append(f"Biggest differential miss: {names.get(pid, pid)} ({own:.1f}% owned) scored {pts} for {PERSONA_BY_ID[bid].name}.")
    return lines
