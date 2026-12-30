"""Near-exact overall rank for a points total, from the public Overall league.

League 314 is FPL's Overall league: every manager, 50 per page, sorted by
total points descending.  Each row carries ``total``, ``rank`` (the tied
rank: everyone on the same total shares it) and ``rank_sort`` (the row's
unique position).  Binary-searching the pages for a given total therefore
gives the exact rank band that total would hold *as a from-GW1 season
total*: ``rank_best`` is the shared tied rank, ``rank_worst`` the last
position occupied by that total.  When nobody has exactly that total the
band collapses to the single position it would slot into.

Honesty note: this is NOT the virtual AI team's rank.  The AI started in
GW8, so its total covers fewer gameweeks than the managers in league 314.
The band only answers "where would this many points sit in the Overall
league?" and the UI must label it that way.  The fair since-GW8 comparison
is the sampled estimate in ``core.worldrank``.

Requests are sequential, cached per lookup, spaced by a small delay and
bounded (``max_requests``); any failure returns ``None`` so callers can
fall back to the sampled estimate alone.
"""
from __future__ import annotations

import math
import time

OVERALL_LEAGUE_ID = 314
PAGE_SIZE = 50
DEFAULT_MAX_REQUESTS = 40  # ~18 search steps + tie-boundary search; cached 1h in UI
DEFAULT_DELAY_S = 0.1


class RankLookupError(Exception):
    """The standings could not be read well enough to place the total."""


def _default_fetch_page(page: int) -> dict:
    from core import api

    return api.fetch_league_standings(OVERALL_LEAGUE_ID, page)


def _parse_page(payload) -> tuple[list[dict], bool]:
    """(rows, has_next) from a standings payload; raises RankLookupError."""
    try:
        standings = payload["standings"]
        results = standings["results"]
        rows = [
            {
                "total": int(r["total"]),
                "rank": int(r.get("rank") or 0),
                "rank_sort": int(r.get("rank_sort") or 0),
            }
            for r in results
        ]
    except (TypeError, KeyError, ValueError) as exc:
        raise RankLookupError(f"malformed standings page: {exc!r}") from exc
    return rows, bool(standings.get("has_next"))


class _Standings:
    """Cached, budgeted, rate-spaced page access for one lookup."""

    def __init__(self, fetch_page, max_requests, delay_s, sleep):
        self._fetch = fetch_page
        self._max = max_requests
        self._delay = delay_s
        self._sleep = sleep
        self.cache: dict[int, tuple[list[dict], bool]] = {}
        self.requests = 0

    def page(self, page: int) -> tuple[list[dict], bool]:
        if page in self.cache:
            return self.cache[page]
        if self.requests >= self._max:
            raise RankLookupError("request budget exhausted")
        if self.requests and self._delay > 0:
            self._sleep(self._delay)
        self.requests += 1
        try:
            payload = self._fetch(page)
        except RankLookupError:
            raise
        except Exception as exc:  # network, HTTP, JSON: all just "unavailable"
            raise RankLookupError(f"standings fetch failed: {exc!r}") from exc
        parsed = _parse_page(payload)
        self.cache[page] = parsed
        return parsed


def _last_page(st: _Standings, total_players: int | None) -> int:
    if total_players and total_players > 0:
        return max(1, math.ceil(total_players / PAGE_SIZE))
    # Unknown field size: exponential probe, then binary search the edge.
    lo, hi = 1, 2
    while True:
        rows, has_next = st.page(hi)
        if not rows or not has_next:
            break
        lo, hi = hi, hi * 2
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        rows, _ = st.page(mid)
        if rows:
            lo = mid
        else:
            hi = mid
    # hi may itself be the last non-empty page (has_next False, rows present)
    rows, _ = st.page(hi)
    return hi if rows else lo


def overall_rank_band(points, total_players=None, fetch_page=None,
                      max_requests=DEFAULT_MAX_REQUESTS,
                      delay_s=DEFAULT_DELAY_S, sleep=time.sleep):
    """Exact rank band for ``points`` in the Overall league, or ``None``.

    Returns a dict: points, rank_best, rank_worst, tied (managers sharing
    the total, 0 when the total is unoccupied), total_players (field size
    as observed/declared), requests (pages actually fetched), and flags
    above_leader / below_last for totals outside the current field.
    Never raises: any standings failure is ``None`` (graceful fallback).
    """
    try:
        points = int(points)
    except (TypeError, ValueError):
        return None
    if not total_players and fetch_page is None:
        # Field size from bootstrap keeps the search inside the request
        # budget; without it, discovering the last page alone would use
        # most of the budget on a multi-million-manager league.
        try:
            from core import api
            total_players = int(api.fetch_bootstrap().get("total_players") or 0) or None
        except Exception:
            total_players = None
    st = _Standings(fetch_page or _default_fetch_page, max_requests,
                    delay_s, sleep)
    try:
        return _lookup(st, points, total_players)
    except RankLookupError:
        return None


def _left_page(st, points, hi_page, first):
    """Leftmost page whose minimum total is <= points (empty = below).

    Interpolation search on page minimum totals (smoothly decreasing in
    a real league) with a binary fallback whenever the interpolated
    probe hugs an edge, so the worst case stays binary-search-like.
    """
    lo, hi = 1, hi_page
    lo_val = first[-1]["total"]  # minimum of page lo (known > points here)
    hi_val = None  # minimum of page hi, once probed
    while lo < hi:
        span = hi - lo
        mid = (lo + hi) // 2
        if hi_val is not None and lo_val > points > hi_val and span > 8:
            frac = (lo_val - points) / (lo_val - hi_val)
            probe = int(lo + frac * span)
            if lo + span // 8 <= probe <= hi - span // 8:
                mid = probe
        rows, _ = st.page(mid)
        if not rows or rows[-1]["total"] <= points:
            hi = mid
            hi_val = rows[-1]["total"] if rows else 0
        else:
            lo = mid + 1
            lo_val = rows[-1]["total"]
    return lo


def _tie_end_page(st, points, start_page, hi_page):
    """First page after start_page whose maximum total is < points.

    Exponential probes then binary search: ties at low totals can span
    thousands of managers (dozens of pages), so walking page by page
    would blow the request budget.
    """
    lo = start_page  # known to contain `points`
    step = 1
    while True:
        probe = lo + step
        if probe > hi_page:
            hi = hi_page + 1
            break
        rows, _ = st.page(probe)
        if not rows or rows[0]["total"] < points:
            hi = probe
            break
        lo = probe
        step *= 2
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        rows, _ = st.page(mid)
        if not rows or rows[0]["total"] < points:
            hi = mid
        else:
            lo = mid
    return hi  # first page below the tie (may be hi_page + 1)


def _lookup(st, points, total_players):
    first, _ = st.page(1)
    if not first:
        raise RankLookupError("overall league is empty")
    # Declared field size can exceed the standings (teams created since
    # the last standings snapshot are not ranked yet), so pages near the
    # declared end may be empty; empty pages count as "below".
    if total_players and total_players > 0:
        hi_page = max(1, math.ceil(total_players / PAGE_SIZE))
    else:
        hi_page = _last_page(st, None)
    base = {"points": points, "total_players": int(total_players or 0),
            "above_leader": False, "below_last": False}
    if points > first[0]["total"]:
        return {**base, "rank_best": 1, "rank_worst": 1, "tied": 0,
                "above_leader": True, "requests": st.requests}
    if not base["total_players"]:
        base["total_players"] = hi_page * PAGE_SIZE
    page_no = _left_page(st, points, hi_page, first)
    rows, _ = st.page(page_no)
    if not rows or rows[0]["total"] < points:
        # Page below the total: either unoccupied slot (first row here)
        # or, if this page is empty / beyond the ranked field, below-last
        # when the previous page is also entirely above the total.
        if rows:
            pos = rows[0]["rank_sort"] or rows[0]["rank"]
            if not pos:
                raise RankLookupError("standings rows lack rank fields")
            return {**base, "rank_best": pos, "rank_worst": pos,
                    "tied": 0, "requests": st.requests}
        if page_no == 1:
            raise RankLookupError("overall league is empty")
        last, _ = st.page(page_no - 1)
        if not last:
            raise RankLookupError("could not place total inside standings")
        if last[-1]["total"] < points:
            pos = last[-1]["rank_sort"] + 1
            return {**base, "rank_best": pos, "rank_worst": pos,
                    "tied": 0, "requests": st.requests}
        field = (page_no - 2) * PAGE_SIZE + len(last)
        base["total_players"] = max(base["total_players"], field)
        return {**base, "rank_best": field + 1, "rank_worst": field + 1,
                "tied": 0, "below_last": True, "requests": st.requests}
    tied_rows = [r for r in rows if r["total"] == points]
    if not tied_rows:
        for r in rows:
            if r["total"] < points:
                pos = r["rank_sort"] or r["rank"]
                if not pos:
                    raise RankLookupError("standings rows lack rank fields")
                return {**base, "rank_best": pos, "rank_worst": pos,
                        "tied": 0, "requests": st.requests}
        # All rows above the total on the leftmost such page: below-last
        # if no ranked page follows, else inconsistent standings.
        if page_no < hi_page:
            nxt, _ = st.page(page_no + 1)
            if nxt:
                raise RankLookupError("could not place total inside standings")
        field = (page_no - 1) * PAGE_SIZE + len(rows)
        base["total_players"] = max(base["total_players"], field)
        return {**base, "rank_best": field + 1, "rank_worst": field + 1,
                "tied": 0, "below_last": True, "requests": st.requests}
    best = tied_rows[0]["rank"] or tied_rows[0]["rank_sort"]
    if not best:
        raise RankLookupError("standings rows lack rank fields")
    if rows[-1]["total"] > points:
        worst = tied_rows[-1]["rank_sort"] or tied_rows[-1]["rank"]
    else:
        # Tie reaches the page end: find where it actually ends.
        end_page = _tie_end_page(st, points, page_no, hi_page)
        last_tie, _ = st.page(end_page - 1)
        tied_last = [r for r in last_tie if r["total"] == points]
        if not tied_last:
            raise RankLookupError("tie boundary inconsistent")
        worst = tied_last[-1]["rank_sort"] or tied_last[-1]["rank"]
    if not worst or worst < best:
        raise RankLookupError("standings rows lack rank fields")
    return {**base, "rank_best": best, "rank_worst": worst,
            "tied": worst - best + 1, "requests": st.requests}
