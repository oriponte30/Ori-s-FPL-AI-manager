"""Streamlit-cached data access. Heavy lifting is shared across all visitors (cache_resource)."""
from __future__ import annotations

import streamlit as st

from core import (ai_manager, ai_runner, ai_store, api, history, league,
                  overall_rank, pipeline, team, worldrank)
from core import config as C
from core.model import plan_scores
from core.optimizer import best_possible_points


@st.cache_resource(ttl=C.CACHE_SECONDS, show_spinner=False, max_entries=6)
def _model(half_life: float, hist_sig: tuple):
    return pipeline.load_model(half_life=half_life)


def get_model(half_life: float | None = None):
    hl = float(st.session_state.get("half_life", C.DEFAULT_HALF_LIFE) if half_life is None else half_life)
    return _model(round(hl, 1), history.signature())


def clear_model():
    _model.clear()


@st.cache_data(ttl=1800, show_spinner=False, max_entries=500)
def player_summary(pid: int):
    try:
        return api.fetch_element_summary(int(pid))
    except Exception:
        return None


@st.cache_data(ttl=C.CACHE_SECONDS, show_spinner=False, max_entries=64)
def best_possible(version: float, half_life: float, horizon: int, budget: float) -> float:
    out = get_model(half_life)
    return best_possible_points(out.df, plan_scores(out.df, horizon), budget)


# ---- "Beat the AI" league -----------------------------------------------------------------------------------------
@st.cache_resource(ttl=600, show_spinner=False)
def run_ai_cycle(version: int):
    """Self-healing fallback for the weekly job: at most once per 10 minutes per server, a viewer's visit runs one cycle."""
    try:
        return ai_runner.run_cycle(get_model(C.DEFAULT_HALF_LIFE))
    except Exception as e:                                  # noqa: BLE001
        return [f"error: {e}"]


@st.cache_data(ttl=60, show_spinner=False)
def ai_league(version: int):
    ai_store.init_tables()
    return ({g: ai_manager.load_record(r) for g, r in ai_store.all_weeks().items()}, ai_store.all_results())


@st.cache_data(ttl=300, show_spinner=False, max_entries=8)
def world_estimate(ai_total: int, start: int, through: int):
    """The AI's estimated place among all managers (see core.worldrank), or None if the sample table can't be read."""
    try:
        return worldrank.estimate(int(ai_total), int(start), int(through))
    except Exception:                                       # noqa: BLE001
        return None


@st.cache_resource(ttl=1800, show_spinner=False)
def world_kick(start: int, through: int):
    """Top up the random sample in a background thread, at most every 30 minutes per server (the scheduled job does the bulk)."""
    import threading

    def run():
        try:
            worldrank.collect(int(start), int(through), max_new=150, budget_s=60, workers=6)
        except Exception:                                   # noqa: BLE001
            pass
    threading.Thread(target=run, daemon=True).start()
    return True


@st.cache_data(ttl=60, show_spinner=False, max_entries=8)
def ai_live_frame(gw: int, minute: int):
    """Every player's live points and minutes for a gameweek (re-fetched at most once a minute), or None if the API is down."""
    try:
        return api.fetch_live_gw(int(gw))
    except Exception:                                       # noqa: BLE001
        return None


@st.cache_data(ttl=1800, show_spinner=False, max_entries=200)
def entry_gameweeks(team_id: str):
    """[{event, points, event_transfers_cost}] for a real FPL team, or None if it can't be read."""
    try:
        return api.fetch_entry_history(int(team_id)).get("current", [])
    except Exception:
        return None


@st.cache_data(ttl=120, show_spinner=False, max_entries=100)
def real_team(team_id: str, next_gw: int) -> dict:
    """The linked FPL team as it stands right now (squad, bank, chips), re-read at most every 2 minutes."""
    return team.load_user_team(team_id, get_model().df, next_gw)


# ---- season review / leagues --------------------------------------------------------------------------------------
@st.cache_data(ttl=1800, show_spinner=False, max_entries=100)
def season_data(team_id: str, last_finished: int):
    """History, transfers and every finished gameweek's picks for a real FPL team. Returns None if unreadable."""
    from concurrent.futures import ThreadPoolExecutor
    try:
        tid = int(team_id)
        hist = api.fetch_entry_history(tid)
        transfers = api.fetch_entry_transfers(tid)
    except Exception:                                       # noqa: BLE001
        return None

    def one(gw):
        try:
            return gw, api.fetch_entry_picks(tid, gw)
        except Exception:                                   # noqa: BLE001
            return gw, None

    with ThreadPoolExecutor(max_workers=8) as ex:
        picks = {gw: p for gw, p in ex.map(one, range(1, last_finished + 1)) if p}
    return {"history": hist, "transfers": transfers, "picks": picks}


def live_points(finished: tuple):
    return pipeline.live_points(list(finished))


@st.cache_data(ttl=1800, show_spinner=False, max_entries=100)
def my_leagues(team_id: str):
    try:
        return league.my_leagues(api.fetch_entry(int(team_id)))
    except Exception:                                       # noqa: BLE001
        return None


@st.cache_data(ttl=600, show_spinner=False, max_entries=40)
def league_data(league_id: int, team_id: str, gw: int):
    try:
        return league.fetch_league(int(league_id), int(team_id), int(gw))
    except Exception:                                       # noqa: BLE001
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def overall_band(ai_total):
    """Exact Overall-league (314) rank band for a points total, cached 1h.

    Context only (from-GW1 label is applied by the display layer); None
    on any standings failure so the page falls back to the estimate.
    """
    total_players = None
    try:
        total_players = int(worldrank.get_meta("total_players", 0) or 0) or None
    except Exception:
        pass
    return overall_rank.overall_rank_band(ai_total, total_players=total_players)
