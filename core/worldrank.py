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
    fresh: list = []
    seen = set(known)
    while len(fresh) < max_new:
        e = rng.randint(1, total_players)
        if e not in seen:
            seen.add(e)
            fresh.append(e)
    todo = stale[:max_new] + fresh
    t0, added, refreshed = time.time(), 0, 0

    def one(e):
        if time.time() - t0 > budget_s:
            return e, "skip", None
        st, h = _fetch(e, fetcher)
        return e, st, h

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for e, st, h in ex.map(one, todo):
            if st != "ok":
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
    return {"added": added, "refreshed": refreshed}


def _wilson(k: float, n: int) -> tuple[float, float, float]:
    p = k / n
    d = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / d
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / d
    return p, max(0.0, centre - half), min(1.0, centre + half)


def estimate(ai_total: int, start: int, through: int) -> dict | None:
    """The AI's place among everyone: {'n', 'total_players', 'beats' (share of managers below the AI), 'rank', 'rank_lo', 'rank_hi',
    'top_pct', 'n_full', 'top_pct_full'}; None until the sample is big enough."""
    init_tables()
    with auth._connect() as (conn, ph):
        cur = conn.cursor()
        cur.execute(f"SELECT total, weeks FROM world_sample WHERE start_gw = {ph} AND through = {ph}", (int(start), int(through)))
        rows = [(int(t), int(w)) for t, w in cur.fetchall()]
    n = len(rows)
    N = int(get_meta("total_players", 0) or 0)
    if n < MIN_SAMPLE or N <= 0:
        return {"n": n, "need": MIN_SAMPLE, "ready": False}
    below = sum(1 for t, _ in rows if t < ai_total) + 0.5 * sum(1 for t, _ in rows if t == ai_total)
    p, lo, hi = _wilson(below, n)
    out = {"ready": True, "n": n, "total_players": N, "beats": p, "ai_total": int(ai_total),
           "rank": max(1, round(N * (1 - p))), "rank_lo": max(1, round(N * (1 - hi))), "rank_hi": max(1, round(N * (1 - lo))),
           "top_pct": (1 - p) * 100, "top_pct_lo": (1 - hi) * 100, "top_pct_hi": (1 - lo) * 100}
    full_weeks = through - start + 1
    full = [t for t, w in rows if w >= full_weeks]
    out["n_full"], out["share_full"] = len(full), len(full) / n
    if len(full) >= MIN_SAMPLE:
        b = sum(1 for t in full if t < ai_total) + 0.5 * sum(1 for t in full if t == ai_total)
        pf, flo, fhi = _wilson(b, len(full))
        out["top_pct_full"] = (1 - pf) * 100
        out["top_pct_full_lo"], out["top_pct_full_hi"] = (1 - fhi) * 100, (1 - flo) * 100
    return out
