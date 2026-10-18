"""Thin, framework-free client for the official FPL API (no Streamlit imports here)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import API, USER_AGENT


class ApiError(RuntimeError):
    """Raised with a message that is safe to show to the user."""


def _make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    retry = Retry(total=3, backoff_factor=0.6, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET",), raise_on_status=False)
    s.mount("https://", HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16))
    return s


_SESSION = _make_session()


def get_json(path: str, timeout: float = 15.0, allow_404: bool = False):
    """GET <API>/<path>. Returns parsed JSON, or None for a 404 when allow_404=True."""
    url = f"{API}/{path.lstrip('/')}"
    try:
        r = _SESSION.get(url, timeout=timeout)
    except requests.RequestException as e:
        raise ApiError(f"Could not reach the Premier League servers ({type(e).__name__}).") from e
    if r.status_code == 404 and allow_404:
        return None
    if r.status_code == 404:
        raise ApiError("Not found (404). Check the Team ID and that the team is public.")
    if r.status_code in (502, 503) or "being updated" in r.text[:200].lower():
        raise ApiError("The FPL game is being updated right now. Try again in a few minutes.")
    if r.status_code != 200:
        raise ApiError(f"The FPL server returned an error ({r.status_code}).")
    try:
        return r.json()
    except ValueError as e:
        raise ApiError("The FPL server sent an unreadable response.") from e


# ---- League-wide data ------------------------------------------------------
def fetch_bootstrap() -> dict:
    return get_json("bootstrap-static/")


def fetch_fixtures() -> list:
    return get_json("fixtures/")


def fetch_live_raw(gw: int) -> dict:
    return get_json(f"event/{int(gw)}/live/", timeout=25)


LIVE_STATS = ["minutes", "starts", "goals_scored", "assists", "clean_sheets", "goals_conceded", "own_goals",
              "penalties_saved", "penalties_missed", "yellow_cards", "red_cards", "saves", "bonus",
              "expected_goals", "expected_assists", "expected_goals_conceded", "total_points",
              "defensive_contribution"]


def parse_live(raw: dict, gw: int) -> pd.DataFrame:
    """One row per player for a gameweek, numeric columns only."""
    rows = []
    for el in raw.get("elements", []):
        st = el.get("stats", {}) or {}
        row = {"id": el["id"], "gw": gw}
        for k in LIVE_STATS:
            try:
                row[k] = float(st.get(k, 0) or 0)
            except (TypeError, ValueError):
                row[k] = 0.0
        rows.append(row)
    df = pd.DataFrame(rows, columns=["id", "gw"] + LIVE_STATS)
    df["has_dc"] = any("defensive_contribution" in (el.get("stats") or {}) for el in raw.get("elements", [])[:50])
    return df


def fetch_live_gw(gw: int) -> pd.DataFrame:
    return parse_live(fetch_live_raw(gw), gw)


def fetch_live_many(gws, fetcher=None, workers: int = 8) -> pd.DataFrame:
    """Fetch several gameweeks in parallel. Gameweeks that fail are skipped (the model degrades gracefully)."""
    fetcher = fetcher or fetch_live_gw
    gws = list(gws)
    if not gws:
        return pd.DataFrame()

    def safe(g):
        try:
            return fetcher(g)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=min(workers, len(gws))) as ex:
        frames = [f for f in ex.map(safe, gws) if f is not None and not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ---- Per-player / per-team data -------------------------------------------
def fetch_element_summary(pid: int) -> dict:
    return get_json(f"element-summary/{int(pid)}/")


def fetch_past_seasons(ids, fetcher=None, workers: int = 8) -> dict:
    """{player_id: [history_past rows]} for several players in parallel. Players that fail are simply skipped
    (the model falls back to this season's data for them)."""
    fetcher = fetcher or fetch_element_summary
    ids = [int(i) for i in ids]
    if not ids:
        return {}

    def safe(i):
        try:
            return i, (fetcher(i) or {}).get("history_past") or []
        except Exception:
            return i, None

    with ThreadPoolExecutor(max_workers=min(workers, len(ids))) as ex:
        return {i: rows for i, rows in ex.map(safe, ids) if rows is not None}


def fetch_entry_history(team_id: int) -> dict:
    return get_json(f"entry/{int(team_id)}/history/")


def fetch_entry_picks(team_id: int, gw: int):
    return get_json(f"entry/{int(team_id)}/event/{int(gw)}/picks/", allow_404=True)


def fetch_entry_transfers(team_id: int) -> list:
    return get_json(f"entry/{int(team_id)}/transfers/")


def fetch_entry(team_id: int) -> dict:
    """A team's profile, including the leagues it is in."""
    return get_json(f"entry/{int(team_id)}/")


def fetch_league_standings(league_id: int, page: int = 1) -> dict:
    """One page (50 rows) of a classic league's table."""
    return get_json(f"leagues-classic/{int(league_id)}/standings/?page_standings={int(page)}")
