"""Glue: fetch league data (with caching + stale fallback), load history priors, build the model."""
from __future__ import annotations

import threading
import time

import pandas as pd

from . import api, history, model
from . import config as C

_LOCK = threading.Lock()
_LAST_GOOD: dict = {}          # last successful bootstrap/fixtures, used if the API is down
_LIVE: dict = {}               # gw -> (fetched_at, DataFrame)
_HIST: dict = {}               # signature -> DataFrame
_PAST: dict = {}               # player id -> list of past-season rows (immutable within a season, so cached for good)
_PAST_MISS: dict = {}          # player id -> time of the last failed fetch (don't hammer the API)


def _live_frames(finished: list[int], fetcher=None) -> pd.DataFrame:
    """Per-gameweek player stats for every finished gameweek. Old gameweeks are immutable, so cached for good."""
    now = time.time()
    recent = set(sorted(finished)[-2:])                     # latest GWs can still receive bonus corrections
    need = []
    with _LOCK:
        for g in finished:
            hit = _LIVE.get(g)
            ttl = C.LIVE_CACHE_SECONDS if g in recent else 10 ** 9
            if hit is None or now - hit[0] > ttl:
                need.append(g)
    if need:
        df = api.fetch_live_many(need, fetcher=fetcher)
        got = set(df["gw"].unique()) if not df.empty else set()
        with _LOCK:
            for g in got:
                _LIVE[g] = (now, df[df["gw"] == g].reset_index(drop=True))
    with _LOCK:
        frames = [_LIVE[g][1] for g in finished if g in _LIVE]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _history_frame(files) -> pd.DataFrame:
    sig = history.signature(files)
    with _LOCK:
        if sig in _HIST:
            return _HIST[sig]
    h = history.load_history(files)
    with _LOCK:
        _HIST.clear()
        _HIST[sig] = h
    return h


def _past_frame(boot: dict, fetcher=None, enabled: bool = True) -> pd.DataFrame:
    """Past seasons (with xG / xA / xGC) for the players the model needs them for. Cached forever per player."""
    if not enabled:
        return pd.DataFrame()
    now = time.time()
    want = history.select_candidates(boot)
    with _LOCK:
        need = [i for i in want if i not in _PAST and now - _PAST_MISS.get(i, 0) > 900]
    if need:
        got = api.fetch_past_seasons(need, fetcher=fetcher)
        with _LOCK:
            for i in need:
                if i in got:
                    _PAST[i] = got[i]
                else:
                    _PAST_MISS[i] = now
    with _LOCK:
        have = {i: _PAST[i] for i in want if i in _PAST}
    return history.from_past_seasons(have)


def load_model(half_life: float = C.DEFAULT_HALF_LIFE, hist_files=None, live_fetcher=None,
               boot_fetcher=None, fix_fetcher=None, past_fetcher=None, use_past: bool = True) -> model.ModelOutput:
    """Build the full model. Raises api.ApiError only when there is no data at all (not even stale)."""
    stale = False
    try:
        boot = (boot_fetcher or api.fetch_bootstrap)()
        fx = (fix_fetcher or api.fetch_fixtures)()
        with _LOCK:
            _LAST_GOOD.update(boot=boot, fx=fx, ts=time.time())
    except api.ApiError:
        with _LOCK:
            if not _LAST_GOOD:
                raise
            boot, fx = _LAST_GOOD["boot"], _LAST_GOOD["fx"]
        stale = True
    _, _, finished = model.parse_events(boot)
    live = _live_frames(finished, live_fetcher)
    hist = _history_frame(history.find_files() if hist_files is None else hist_files)
    try:
        past = _past_frame(boot, past_fetcher, use_past)
    except Exception:                                       # the extra history is a bonus, never a reason to fail
        past = None
    out = model.build_model(boot, fx, live, hist, half_life=half_life, past=past)
    out.stale = stale
    out.built_at = time.time()
    return out


def live_points(finished, fetcher=None) -> pd.DataFrame:
    """Every player's points and minutes for each finished gameweek (cached): columns id, gw, total_points, minutes, ..."""
    return _live_frames(list(finished), fetcher)
