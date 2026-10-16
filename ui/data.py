"""Streamlit-cached data access. Heavy lifting is shared across all visitors (cache_resource)."""
from __future__ import annotations

import streamlit as st

from core import api, history, pipeline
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
