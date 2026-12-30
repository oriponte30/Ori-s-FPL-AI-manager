"""A rules-faithful virtual FPL manager ("the AI") for the Beat-the-AI league.

It plays by the real rules: a fresh £100.0m squad (15 players, 2/5/5/3, max 3 per club), then every week one free
transfer (banked up to 5, or spent), -4 per extra transfer, real selling prices (half of any rise), and one of each
chip per half-season (Wildcard, Free Hit, Triple Captain, Bench Boost; the second set opens at GW20).

Weekly decision = the app's own optimiser + Roll-vs-Transfer gatekeeper; chips fire when their projected gain clears a
bar that falls as the half-season's last gameweek approaches (see `_choose_chip`). Everything is deterministic given the
previous gameweek's record, so re-running before a deadline simply refreshes the decision with the latest news.
"""
from __future__ import annotations

from collections import Counter

import pandas as pd

from . import config as C
from . import decision, lineup, optimizer, planner, team
from .model import plan_scores, safe_xp

CHIP_NAME = {"WC": "wildcard", "FH": "freehit", "TC": "3xc", "BB": "bboost"}


def window_end(gw: int) -> int:
    return C.CHIP_SPLIT_GW if gw <= C.CHIP_SPLIT_GW else 38


def sell_price(buy: float, now: float) -> float:
    return team.selling_price_tenths(int(round(buy * 10)), int(round(now * 10))) / 10.0


# =============================================================================================================
# Rule audit (used before saving a decision, and by the tests)
# =============================================================================================================
def audit_squad(ids, players, bank: float) -> list:
    """Every squad rule; returns a list of violations (empty = legal)."""
    bad = []
    ids = [int(i) for i in ids]
    if len(ids) != C.SQUAD_SIZE or len(set(ids)) != C.SQUAD_SIZE:
        return [f"squad has {len(set(ids))} distinct players, needs {C.SQUAD_SIZE}"]
    if any(i not in players.index for i in ids):
        return ["unknown player id"]
    pos = Counter(players.at[i, "position"] for i in ids)
    for p, need in C.POS_REQUIRED.items():
        if pos[p] != need:
            bad.append(f"{pos[p]} {p}s (needs {need})")
    for t, n in Counter(players.at[i, "team"] for i in ids).items():
        if n > C.CLUB_LIMIT:
            bad.append(f"{n} players from one club")
    if bank < -1e-9:
        bad.append(f"bank is negative ({bank:.1f})")
    return bad


def audit_lineup(info: dict, ids, players) -> list:
    bad = []
    if set(info) != set(int(i) for i in ids):
        return ["lineup does not match squad"]
    if sorted(v["order"] for v in info.values()) != list(range(1, 16)):
        return ["lineup orders are not 1..15"]
    pos_of = players["position"].to_dict()
    orders = {i: v["order"] for i, v in info.items()}
    if not lineup.formation_ok(orders, pos_of, strict=True):
        bad.append("illegal formation")
    caps = [i for i, v in info.items() if v["is_cap"]]
    vices = [i for i, v in info.items() if v["is_vice"]]
    if len(caps) != 1 or len(vices) != 1 or caps == vices:
        bad.append("needs exactly one captain and a different vice-captain")
    elif info[caps[0]]["order"] > 11 or info[vices[0]]["order"] > 11:
        bad.append("captain / vice must start")
    return bad


# =============================================================================================================
# Helpers
# =============================================================================================================
def _clean(info: dict) -> dict:
    return {int(i): {"order": int(v["order"]), "is_cap": bool(v["is_cap"]), "is_vice": bool(v["is_vice"])}
            for i, v in info.items()}


def load_record(rec: dict) -> dict:
    """JSON gives string keys; turn them back into ints."""
    r = dict(rec)
    r["info"] = {int(k): v for k, v in rec["info"].items()}
    r["buy"] = {int(k): float(v) for k, v in rec["buy"].items()}
    r["ids"] = [int(i) for i in rec["ids"]]
    r["played_ids"] = [int(i) for i in rec.get("played_ids", rec["ids"])]
    return r


def chips_used_before(records: dict, gw: int) -> list:
    return [(CHIP_NAME[r["chip"]], int(g)) for g, r in sorted(records.items()) if g < gw and r.get("chip")]


def ft_after(ft_before: int, chip: str | None, n_transfers: int) -> int:
    if chip in ("WC", "FH"):
        return int(ft_before)
    return int(min(C.MAX_FREE_TRANSFERS, max(ft_before - n_transfers, 0) + 1))


def _state(prev: dict, players):
    ids = list(prev["ids"])
    selling = {i: sell_price(prev["buy"][i], float(players.at[i, "now_cost"])) for i in ids}
    return ids, selling, float(prev["bank"])


def _apply(ids, buy, bank, selling, transfers, players):
    ids, buy, selling = list(ids), dict(buy), dict(selling)
    for out, inn in transfers:
        ids[ids.index(out)] = inn
        bank += selling.pop(out) - float(players.at[inn, "now_cost"])
        buy.pop(out, None)
        buy[inn] = float(players.at[inn, "now_cost"])
        selling[inn] = buy[inn]
    return ids, buy, round(bank, 1)


def _names(players, pairs):
    return ", ".join(f"{players.at[o, 'web_name']} → {players.at[n, 'web_name']}" for o, n in pairs)


def _record(gw, ids, info, bank, buy, ft_before, ft_aft, chip, transfers, hit, reason, played_ids=None, **extra):
    rec = {"gw": int(gw), "ids": [int(i) for i in ids], "played_ids": [int(i) for i in (played_ids or ids)],
           "info": _clean(info), "bank": round(float(bank), 1), "buy": {int(k): float(v) for k, v in buy.items()},
           "ft_before": int(ft_before), "ft_after": int(ft_aft), "chip": chip,
           "transfers": [[int(a), int(b)] for a, b in transfers], "hit": int(hit), "reason": reason,
           "auto": False, "start": False}
    rec.update(extra)
    return rec


# =============================================================================================================
# Decisions
# =============================================================================================================
def start_record(out) -> dict:
    """A fresh £100.0m squad. The whole squad is bought at today's prices; no hits, no chips."""
    players, gw = out.df, out.next_gw
    plan_s = plan_scores(players, min(C.AI_PLAN_HORIZON, out.horizon))
    xp = pd.Series(safe_xp(players, 0), index=players.index)
    plan = optimizer.optimize(players, plan_s, xp, bank=C.AI_START_BUDGET, current_ids=[], selling={},
                              free_transfers=C.SQUAD_SIZE, chip=None, strategy=C.AI_STRATEGY, min_value=96.0)
    if plan is None:
        raise RuntimeError("could not build a starting squad")
    ids = list(plan.ids)
    buy = {i: float(players.at[i, "now_cost"]) for i in ids}
    bank = round(C.AI_START_BUDGET - sum(buy.values()), 1)
    info = lineup.best_lineup(ids, players["position"].to_dict(), xp.to_dict())
    reason = (f"Fresh £{C.AI_START_BUDGET:.1f}m squad built from scratch for GW{gw}: £{sum(buy.values()):.1f}m spent, "
              f"£{bank:.1f}m in the bank. Projected {plan.xp_now:.1f} points.")
    return _record(gw, ids, info, bank, buy, 1, 1, None, [], 0, reason, start=True, xp=float(plan.xp_now))


def auto_record(prev: dict, gw: int, players) -> dict:
    """A gameweek the job missed: like a real manager who didn't log in — same squad, no transfers, +1 free transfer."""
    xp = {int(i): float(v) for i, v in zip(players.index, safe_xp(players, 0))}
    ids = list(prev["ids"])
    info = lineup.best_lineup(ids, players["position"].to_dict(), xp)
    ft_b = prev["ft_after"]
    return _record(gw, ids, info, prev["bank"], prev["buy"], ft_b, ft_after(ft_b, None, 0), None, [], 0,
                   "No decision was recorded before this deadline, so the previous squad carried over unchanged.",
                   auto=True)


def special_weeks(out, lo: int, hi: int) -> dict:
    """{gw: (teams_with_2+_fixtures, teams_with_0)} for gameweeks lo..hi, from the scheduled fixtures."""
    fx = getattr(out, "fixtures", None)
    res = {}
    if fx is None or len(fx) == 0:
        return res
    teams = set(out.df["team"].unique())
    for g in range(max(lo, 1), min(hi, 38) + 1):
        sub = fx[fx["event"] == g]
        if sub.empty:
            continue
        cnt = Counter(list(sub["team_h"]) + list(sub["team_a"]))
        res[g] = (sum(1 for t in teams if cnt.get(t, 0) >= 2), sum(1 for t in teams if cnt.get(t, 0) == 0))
    return res


def _bar(chip: str, weeks_left: int) -> float:
    hi, lo = C.AI_CHIP_BARS[chip]
    return lo + (hi - lo) * min(1.0, max(0, weeks_left - 1) / C.AI_CHIP_RAMP_WEEKS)


def _choose_chip(out, players, ids0, selling0, bank0, ft, new_ids, base_plan, avail, gw, notes, chip_factor=1.0):
    """Returns (chip, payload) or (None, None). Gains are in expected points; see config.AI_CHIP_BARS."""
    pos_of = players["position"].to_dict()
    weeks_left = window_end(gw) - gw + 1
    n_avail = sum(avail.values())
    must = weeks_left <= n_avail                     # use-it-or-lose-it: as many chips left as weeks left
    H = min(out.horizon, weeks_left)
    xcol = lambda k: players[f"xp_g{k}"]             # noqa: E731
    cands = []                                       # (chip, gain, bar_nominal, ok_now, payload)

    # known blank / double gameweeks further ahead in this chip window than the model can project: worth waiting for
    later = special_weeks(out, gw + H, window_end(gw))
    later_dgw = [g for g, (dbl, _) in later.items() if dbl >= C.AI_BIG_DGW_TEAMS]
    later_bgw = [g for g, (_, blk) in later.items() if blk >= C.AI_BIG_BGW_TEAMS]

    def judge(chip, gain, future):
        bar = _bar(chip, weeks_left) * chip_factor  # Bot League persona timing; 1.0 = flagship
        wait_for = []
        if chip in ("TC", "BB"):
            wait_for = later_dgw
        elif chip == "FH":
            wait_for = sorted(set(later_dgw) | set(later_bgw))
        if wait_for and not must:
            bar = max(bar, C.AI_CHIP_BARS[chip][0])            # a better week is scheduled: only an exceptional one now
        best_future = max(future) if future else 0.0
        near = gain >= C.AI_CHIP_NEAR_BEST * best_future
        ok = must or (gain >= bar and near)
        notes.append(f"{C.CHIP_NAMES[chip]}: projected gain {gain:.1f}, bar {bar:.1f}"
                     + (f", best coming week {best_future:.1f}" if future else "")
                     + (f", saving it for GW{wait_for[0]}" if wait_for and not must else "") + (" ✔" if ok else ""))
        return ok

    if avail["TC"]:
        gains = [float(xcol(k).reindex(new_ids).max()) for k in range(1, H + 1)]
        ok = judge("TC", gains[0], gains[1:])
        cands.append(("TC", gains[0], ok, None))
    if avail["BB"]:
        def bench(k):
            xd = xcol(k).to_dict()
            inf = lineup.best_lineup(new_ids, pos_of, xd)
            return sum(xd[i] for i, v in inf.items() if v["order"] > 11)
        gains = [bench(k) for k in range(1, H + 1)]
        ok = judge("BB", gains[0], gains[1:])
        cands.append(("BB", gains[0], ok, None))
    if avail["WC"]:
        plan_s = plan_scores(players, min(C.AI_PLAN_HORIZON, out.horizon))
        xp = pd.Series(safe_xp(players, 0), index=players.index)
        wc = optimizer.optimize(players, plan_s, xp, bank=bank0, current_ids=ids0, selling=selling0, free_transfers=ft,
                                chip="WC", strategy=C.AI_STRATEGY, min_value=0.0)
        if wc is not None:
            gain = wc.objective - base_plan.objective
            ok = judge("WC", gain, [])
            cands.append(("WC", gain, ok, wc))
    if avail["FH"]:
        # Same method as the Chips page: a Free Hit team (this week's XI only) must beat the BEST NORMAL week -- the free
        # transfers (and hits) the AI could use instead -- and this week must clearly stand out from a typical week.
        weeks = [planner.freehit_week(out, ids0, bank0, selling0, k, ft) for k in range(1, (1 if must else H) + 1)]
        weeks = [w for w in weeks if w is not None]
        if weeks:
            now = weeks[0]
            gains = sorted(w["gain"] for w in weeks)
            median = gains[len(gains) // 2]
            bar = planner._hi_lo(C.FH_VS_NORMAL_BARS, weeks_left)
            if (later_dgw or later_bgw) and not must:
                bar = max(bar, C.FH_VS_NORMAL_BARS[0])                 # a better week is scheduled: only an exceptional one now
            best_future = max([w["gain"] for w in weeks[1:]] or [0.0])
            near = now["gain"] >= C.AI_CHIP_NEAR_BEST * best_future
            stands_out = len(weeks) < 3 or now["gain"] - median >= max(5.0, 0.4 * bar)
            ok = must or (now["gain"] >= bar and near and stands_out)
            notes.append(f"Free Hit: gain over the best normal week {now['gain']:.1f}, bar {bar:.1f}"
                         + (f", typical week {median:.1f}, best coming week {best_future:.1f}" if len(weeks) > 1 else "")
                         + (f", saving it for GW{sorted(set(later_dgw) | set(later_bgw))[0]}" if (later_dgw or later_bgw) and not must else "")
                         + (" ✔" if ok else ""))
            cands.append(("FH", now["gain"], ok, now["plan"]))
    ready = [c for c in cands if c[2]]
    if not ready:
        return None, None
    chip, gain, _, payload = max(ready, key=lambda c: c[1] / max(C.AI_CHIP_BARS[c[0]][1], 1.0))
    return chip, payload


def decide_week(out, prev: dict, records: dict | None = None, persona=None) -> dict:
    """The AI's squad, lineup, transfers and chip for `out.next_gw`, given the previous gameweek's record."""
    players, gw = out.df, out.next_gw
    pos_of = players["position"].to_dict()
    xp1 = pd.Series(safe_xp(players, 0), index=players.index)
    xd = xp1.to_dict()
    plan_s = plan_scores(players, min(C.AI_PLAN_HORIZON, out.horizon))
    ids0, selling0, bank0 = _state(prev, players)
    ft = int(prev["ft_after"])
    notes, lines = [], []

    # ---- normal move: optimiser proposal -> Roll-vs-Transfer gate ----------------------------------------------------
    budget = bank0 + sum(selling0.values())
    base = optimizer.optimize(players, plan_s, xp1, bank=bank0, current_ids=ids0, selling=selling0,
                              free_transfers=ft, chip=None, strategy=C.AI_STRATEGY, min_value=round(0.96 * budget, 1))
    transfers, new_ids, buy, bank = [], ids0, dict(prev["buy"]), bank0
    if base is not None and set(base.ids) != set(ids0):
        try:
            d = decision.evaluate_transfer_decision(ids0, base.ids, ft, players=players, bank=bank0, selling=selling0,
                                                    next_gw=gw, chip=None, params=(persona.gate_params() if persona else decision.GateParams()))
            lines.append(f"**{d.summary}**")
            if d.execute and d.transfers:
                t_ids, t_buy, t_bank = _apply(ids0, prev["buy"], bank0, selling0, d.transfers, players)
                if not audit_squad(t_ids, players, t_bank):
                    transfers, new_ids, buy, bank = [tuple(t) for t in d.transfers], t_ids, t_buy, t_bank
                else:
                    lines.append("Gate's move failed the rule audit, so the squad was kept.")
        except (ValueError, KeyError) as e:
            lines.append(f"Gate could not compare the proposal ({e}); squad kept.")
    else:
        lines.append("**Roll** — the optimiser found nothing better than the current squad; free transfer banked.")
    hit = max(0, len(transfers) - ft) * C.HIT_COST

    # ---- chips -----------------------------------------------------------------------------------------------------
    chips_used = chips_used_before(records or {}, gw)
    avail = team.chips_available(chips_used, gw)
    if prev.get("start") and prev["gw"] + 1 == gw:              # a squad built last week doesn't need a Wildcard / Free Hit yet
        avail = {**avail, "WC": False, "FH": False}
    try:
        chip, payload = _choose_chip(out, players, ids0, selling0, bank0, ft, new_ids, base, avail, gw, notes, chip_factor=(persona.chip_factor if persona else 1.0)) \
            if base is not None and any(avail.values()) else (None, None)
    except Exception as e:                                      # noqa: BLE001 - a chip problem must never cost the week
        chip, payload = None, None
        notes.append(f"chip check failed ({type(e).__name__}); no chip this week")

    played_ids = None
    ft_aft = ft_after(ft, None, len(transfers))
    if chip == "WC":
        w_ids = list(payload.ids)
        pairs = decision.pair_transfers(players, [i for i in ids0 if i not in w_ids], [i for i in w_ids if i not in ids0])
        w_ids2, w_buy, w_bank = _apply(ids0, prev["buy"], bank0, selling0, pairs, players)
        if not audit_squad(w_ids2, players, w_bank):
            new_ids, buy, bank, transfers, hit = w_ids2, w_buy, w_bank, [tuple(p) for p in pairs], 0
            ft_aft = ft_after(ft, "WC", 0)
            lines.append(f"**Wildcard** played: {len(pairs)} changes, no hit, free transfers untouched.")
        else:
            chip = None
    elif chip == "FH":
        played_ids = list(payload.ids)
        new_ids, buy, bank, transfers, hit = ids0, dict(prev["buy"]), bank0, [], 0
        ft_aft = ft_after(ft, "FH", 0)
        lines.append("**Free Hit** played: a one-week squad; the old squad returns next week.")
    elif chip in ("TC", "BB"):
        lines.append(f"**{C.CHIP_NAMES[chip]}** played.")
    if transfers and chip != "WC":
        lines.append("Moves: " + _names(players, transfers) + (f" (hit −{hit})" if hit else " (free)"))
    if notes:
        lines.append("Chip check — " + "; ".join(notes) + ".")

    ids_play = played_ids or new_ids
    info = lineup.best_lineup(ids_play, pos_of, xd)
    bad = audit_lineup(info, ids_play, players)
    if bad:
        raise RuntimeError("lineup failed audit: " + "; ".join(bad))
    xp_total = lineup.lineup_points(info, xd, chip)
    return _record(gw, new_ids, info, bank, buy, ft, ft_aft, chip, transfers, hit, "\n\n".join(lines),
                   played_ids=played_ids, xp=float(xp_total))
