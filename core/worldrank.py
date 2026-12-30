"""Where the AI stands among ALL FPL managers since its first gameweek: a sampled estimate (framework-free).

FPL publishes no list of every team's points, so an exact rank is impossible. What is possible: draw random team ids,
read each team's public history, total their points (minus hits) from the AI's first gameweek, and see what share of the
sample the AI beats. That share, with a 95% confidence interval, scales to a rank among the `total_players` managers.
The more teams are sampled, the narrower the interval. Managers who skipped weeks keep the points they did score (0 for missing
weeks), so the rank is among everyone registered, not only among people who never missed a week.
"""
from __future__ import annotations

import json
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor

from . import api, auth

MIN_SAMPLE = 100                                        # below this, no estimate is shown
Z95 = 1.96


def init_tables() -> None:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS world_sample (entry INTEGER PRIMARY KEY, start_gw INTEGER NOT NULL, "
                    "through INTEGER NOT NULL, total INTEGER NOT NULL, weeks INTEGER NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS world_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")


def set_meta(k: str, v) -> None:
    with auth._connect() as (conn, ph):
        conn.cursor().execute(f"INSERT INTO world_meta (k, v) VALUES ({ph}, {ph}) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v",
                              (k, json.dumps(v)))


def get_meta(k: str, default=None):
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT v FROM world_meta WHERE k = {ph}", (k,))
        row = cur.fetchone()
        return json.loads(row[0]) if row else default


def season_total(history: dict | None, start: int, through: int) -> tuple[int, int]:
    """(points minus transfer hits from `start` to `through`, number of those gameweeks played) for one team's history."""
    tot, weeks = 0, 0
    for h in (history or {}).get("current", []):
        ev = int(h["event"])
        if start <= ev <= through:
            tot += int(h.get("points", 0) or 0) - int(h.get("event_transfers_cost", 0) or 0)
            weeks += 1
    return tot, weeks


def _save(rows: list, start: int, through: int) -> None:
    if not rows:
        return
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        for entry, total, weeks in rows:
            cur.execute(f"INSERT INTO world_sample (entry, start_gw, through, total, weeks) VALUES ({ph},{ph},{ph},{ph},{ph}) "
                        f"ON CONFLICT (entry) DO UPDATE SET start_gw = EXCLUDED.start_gw, through = EXCLUDED.through, "
                        f"total = EXCLUDED.total, weeks = EXCLUDED.weeks", (int(entry), start, through, int(total), int(weeks)))


def _known() -> dict:
    with auth._connect() as (conn, _):
        cur = conn.cursor()
        cur.execute("SELECT entry, start_gw, through FROM world_sample")
        return {int(e): (int(s), int(t)) for e, s, t in cur.fetchall()}


def _fetch(entry: int, fetcher):
    """('ok', history|None) for a readable/404 team, ('skip', None) for a temporary error (never counted as 0)."""
    try:
        return "ok", fetcher(entry)
    except Exception:                                   # noqa: BLE001
        return "skip", None


def stratified_ids(total_players, count, rng, exclude=(), strata=10):
    """Uniform IDs stratified across the ID space (creation-order eras)."""
    exclude=set(exclude)
    if count<=0 or total_players<=0:
        return []
    bounds=[(round(i*total_players/strata)+1, round((i+1)*total_players/strata)) for i in range(strata)]
    bounds=[(lo,hi) for lo,hi in bounds if hi>=lo]
    picked, seen = [], set()
    per, extra = divmod(count, len(bounds))
    for i,(lo,hi) in enumerate(bounds):
        want = per + (1 if i<extra else 0)
        tries=0
        while want>0 and tries < want*20+50:
            tries+=1; e=rng.randint(lo,hi)
            if e in exclude or e in seen: continue
            seen.add(e); picked.append(e); want-=1
    tries=0
    while len(picked)<count and tries < count*20+50:
        tries+=1; e=rng.randint(1,total_players)
        if e in exclude or e in seen: continue
        seen.add(e); picked.append(e)
    rng.shuffle(picked)
    return picked


def collect(start: int, through: int, total_players: int | None = None, max_new: int = 300, budget_s: float = 90.0,
            workers: int = 8, fetcher=None, rng: random.Random | None = None) -> dict:
    """Add to the sample: first re-read teams measured before `through`, then draw new random teams. Stops at `budget_s` seconds."""
    fetcher = fetcher or (lambda i: api.get_json(f"entry/{int(i)}/history/", allow_404=True))
    rng = rng or random.Random()
    init_tables()
    if not total_players:
        total_players = int(api.fetch_bootstrap().get("total_players") or 0)
    if total_players <= 0:
        return {"added": 0, "refreshed": 0}
    set_meta("total_players", int(total_players))
    known = _known()
    stale = [e for e, (s, t) in known.items() if t < through or s != start]
    fresh = stratified_ids(total_players, max_new, rng, exclude=known)
    todo = stale[:max_new] + fresh
    t0, added, refreshed, not_found, errors = time.time(), 0, 0, 0, 0

    def one(e):
        if time.time() - t0 > budget_s:
            return e, "skip", None
        st, h = _fetch(e, fetcher)
        return e, st, h

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for e, st, h in ex.map(one, todo):
            if st != "ok":
                errors += 1
                continue
            if h is None:
                # Not found (404): no such manager. Exclude it -- storing
                # it as 0 points would flatter the AI's beaten share.
                not_found += 1
                continue
            tot, wk = season_total(h, start, through)
            rows.append((e, tot, wk))
            if e in known:
                refreshed += 1
            else:
                added += 1
            if len(rows) >= 100:
                _save(rows, start, through)
                rows = []
    _save(rows, start, through)
    _record_coverage(start, through, attempted=len(todo),
                     found=added + refreshed, not_found=not_found,
                     errors=errors)
    return {"added": added, "refreshed": refreshed}


def _wilson(k: float, n: int) -> tuple[float, float, float]:
    p = k / n
    d = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / d
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / d
    return p, max(0.0, centre - half), min(1.0, centre + half)


def _coverage_key(start, through):
    return f"world_coverage_{start}_{through}"


def _record_coverage(start, through, attempted, found, not_found, errors):
    """Cumulative sampling coverage per window (best-effort, in meta)."""
    try:
        prev = coverage(start, through) or {}
        merged = {k: int(prev.get(k, 0)) + int(v) for k, v in
                  (("attempted", attempted), ("found", found),
                   ("not_found", not_found), ("errors", errors))}
        set_meta(_coverage_key(start, through), json.dumps(merged))
    except Exception:
        pass


def coverage(start, through):
    """Coverage dict for a window, or None if nothing recorded yet.

    found/attempted is the share of drawn IDs that were real managers;
    the rest were not-found IDs (excluded, never 0 points) or errors.
    """
    try:
        raw = get_meta(_coverage_key(start, through))
        data = json.loads(raw) if raw else None
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("attempted"):
        return None
    data = {k: int(data.get(k, 0)) for k in
            ("attempted", "found", "not_found", "errors")}
    data["coverage"] = data["found"] / data["attempted"]
    return data


def _percentile(sorted_totals, q):
    """Linear-interpolation percentile (q in 0..1) of a sorted list."""
    if not sorted_totals:
        return None
    if len(sorted_totals) == 1:
        return float(sorted_totals[0])
    pos = q * (len(sorted_totals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_totals) - 1)
    return sorted_totals[lo] + (sorted_totals[hi] - sorted_totals[lo]) * (pos - lo)


def summarize_totals(totals, ai_total):
    """Distribution + beaten-share summary for one cohort of totals.

    ``beats`` counts ties as half (the AI is neither above nor below a
    manager on exactly its total); ``percentile`` is beats as a percent.
    """
    totals = sorted(int(t) for t in totals)
    n = len(totals)
    if not n:
        return None
    below = sum(1 for t in totals if t < ai_total) + 0.5 * sum(
        1 for t in totals if t == ai_total)
    beats, lo, hi = _wilson(below, n)
    return {
        "n": n, "beats": beats, "beats_lo": lo, "beats_hi": hi,
        "percentile": beats * 100,
        "percentile_lo": lo * 100, "percentile_hi": hi * 100,
        "mean": sum(totals) / n,
        "min": totals[0], "max": totals[-1],
        "p10": _percentile(totals, 0.10), "p25": _percentile(totals, 0.25),
        "median": _percentile(totals, 0.50),
        "p75": _percentile(totals, 0.75), "p90": _percentile(totals, 0.90),
    }


def estimate(ai_total: int, start: int, through: int) -> dict | None:
    """The AI's place among everyone: {'n', 'total_players', 'beats' (share of managers below the AI), 'rank', 'rank_lo', 'rank_hi',
    'top_pct', 'n_full', 'top_pct_full'}; None until the sample is big enough."""
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT total, weeks FROM world_sample WHERE start_gw = {ph} AND through = {ph}", (int(start), int(through)))
        rows = [(int(t), int(w)) for t, w in cur.fetchall()]
    full_weeks = through - start + 1
    valid = [(t, w) for t, w in rows if w > 0]
    excluded_invalid = len(rows) - len(valid)  # legacy not-found 0 rows
    full = [t for t, w in valid if w >= full_weeks]
    excluded_partial = len(valid) - len(full)
    # Fair headline cohort: managers present for every week of the window,
    # exactly like the AI.  Partial-window managers had fewer gameweeks to
    # score in, so mixing them in would flatter the AI.  Only if that
    # cohort is still too small do we fall back to all valid rows, and the
    # result says so ("cohort") so the UI can label it honestly.
    if len(full) >= MIN_SAMPLE:
        cohort, cohort_name = full, "full_window"
    else:
        cohort, cohort_name = [t for t, _ in valid], "all_valid"
    n = len(cohort)
    N = int(get_meta("total_players", 0) or 0)
    cov = coverage(start, through)
    if n < MIN_SAMPLE or N <= 0:
        return {"n": n, "need": MIN_SAMPLE, "ready": False,
                "n_full": len(full), "excluded_invalid": excluded_invalid,
                "excluded_partial": excluded_partial, "cohort": cohort_name,
                "coverage": cov}
    summ = summarize_totals(cohort, ai_total)
    p, lo, hi = summ["beats"], summ["beats_lo"], summ["beats_hi"]
    out = {"ready": True, "n": n, "total_players": N, "beats": p,
           "ai_total": int(ai_total), "start_gw": int(start),
           "through_gw": int(through), "cohort": cohort_name,
           "rank": max(1, round(N * (1 - p))),
           "rank_lo": max(1, round(N * (1 - hi))),
           "rank_hi": max(1, round(N * (1 - lo))),
           "top_pct": (1 - p) * 100, "top_pct_lo": (1 - hi) * 100,
           "top_pct_hi": (1 - lo) * 100,
           "percentile": summ["percentile"],
           "percentile_lo": summ["percentile_lo"],
           "percentile_hi": summ["percentile_hi"],
           "distribution": {k: summ[k] for k in
                            ("mean", "min", "p10", "p25", "median", "p75",
                             "p90", "max")},
           "n_full": len(full), "share_full": len(full) / max(1, len(valid)),
           "excluded_invalid": excluded_invalid,
           "excluded_partial": excluded_partial,
           "coverage": cov}
    if cohort_name == "full_window":
        out["top_pct_full"] = out["top_pct"]
        out["top_pct_full_lo"] = out["top_pct_lo"]
        out["top_pct_full_hi"] = out["top_pct_hi"]
    return out
