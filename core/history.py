"""Past-season priors. Two optional sources, merged per player (the API wins where both exist):

  * cleaned_players*.csv files (vaastav-style) next to the app: goals, assists, bonus, minutes, and - when the
    file has them (2022-23 onwards) - expected goals / assists / goals conceded.
  * the official API's per-player `history_past` (every previous season of that player, with xG / xA / xGC),
    fetched only for the players the model needs it for (see `select_candidates`) and cached for good.

Every season is weighted by HIST_DECAY ** (how many seasons ago), so the further back, the less it counts.
The app works without either source.
"""
from __future__ import annotations

import glob
import os
import re
import unicodedata

import numpy as np
import pandas as pd

from . import config as C
from .config import HIST_DECAY

WANTED = ["first_name", "second_name", "total_points", "minutes", "goals_scored", "assists", "bonus",
          "clean_sheets", "yellow_cards", "saves", "expected_goals", "expected_assists", "expected_goals_conceded",
          "goals_conceded"]
SEASON_MINUTES = 38 * 90

BASE_COLS = ["h_min", "h_pts", "h_goals", "h_assists", "h_bonus", "h_yc", "h_share"]
# xG-era columns. *_cov quantities only count seasons in which expected stats exist, so ratios compare like with like.
X_COLS = ["h_cov_min", "h_xg", "h_xa", "h_xgc", "h_g_cov", "h_a_cov", "h_gc_cov", "h_gc", "h_gc_min"]
ALL_COLS = BASE_COLS + X_COLS


def norm_name(s) -> str:
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", "", s.lower()).strip()


def find_files(extra_dirs=()) -> list[str]:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bases = {here, os.getcwd(), *extra_dirs}
    bases |= {os.path.join(b, "data") for b in list(bases)}
    files = set()
    for b in bases:
        files.update(glob.glob(os.path.join(b, "cleaned_players*.csv")))
    return sorted(files)


def signature(files=None) -> tuple:
    files = find_files() if files is None else files
    return tuple((f, os.path.getmtime(f)) for f in files)


def _season_key(path):
    m = re.search(r"(19|20)\d{2}", os.path.basename(path))
    return (int(m.group(0)) if m else 0, os.path.getmtime(path))


def _col(t: pd.DataFrame, name: str):
    return pd.to_numeric(t[name], errors="coerce").fillna(0.0).to_numpy() if name in t else np.zeros(len(t))


# =============================================================================================================
# Source 1: csv files
# =============================================================================================================
def load_history(files) -> pd.DataFrame:
    """Decay-weighted totals per player over past seasons. Newest season (year in filename) weighs most.

    Returns a frame indexed by normalised full name with the ALL_COLS columns (decay-weighted sums)."""
    files = sorted(files, key=_season_key, reverse=True)
    parts = []
    for rank, f in enumerate(files):
        try:
            t = pd.read_csv(f, usecols=lambda c: c in WANTED, encoding="utf-8")
        except Exception:
            continue
        if not {"first_name", "second_name", "minutes"}.issubset(t.columns):
            continue
        w = HIST_DECAY ** rank
        t["key"] = (t["first_name"].astype(str) + " " + t["second_name"].astype(str)).map(norm_name)
        t = t.drop_duplicates("key", keep=False)            # namesakes: ambiguous, so skip
        t = t.reset_index(drop=True)
        out = pd.DataFrame({"key": t["key"]})
        for col, name in (("minutes", "h_min"), ("total_points", "h_pts"), ("goals_scored", "h_goals"),
                          ("assists", "h_assists"), ("bonus", "h_bonus"), ("yellow_cards", "h_yc")):
            out[name] = _col(t, col) * w
        out["h_avail"] = w * SEASON_MINUTES
        # xG-era columns: only for files that actually carry expected stats
        has_x = any(c in t for c in ("expected_goals", "expected_assists", "expected_goals_conceded")) and \
            float(_col(t, "expected_goals").sum() + _col(t, "expected_assists").sum()
                  + _col(t, "expected_goals_conceded").sum()) > 0
        mins = _col(t, "minutes")
        cov = (mins > 0) if has_x else np.zeros(len(t), bool)
        out["h_cov_min"] = np.where(cov, mins, 0.0) * w
        out["h_xg"] = np.where(cov, _col(t, "expected_goals"), 0.0) * w
        out["h_xa"] = np.where(cov, _col(t, "expected_assists"), 0.0) * w
        out["h_xgc"] = np.where(cov, _col(t, "expected_goals_conceded"), 0.0) * w
        out["h_g_cov"] = np.where(cov, _col(t, "goals_scored"), 0.0) * w
        out["h_a_cov"] = np.where(cov, _col(t, "assists"), 0.0) * w
        out["h_gc_cov"] = np.where(cov, _col(t, "goals_conceded"), 0.0) * w
        has_gc = "goals_conceded" in t
        out["h_gc"] = (_col(t, "goals_conceded") * w) if has_gc else 0.0
        out["h_gc_min"] = (mins * w) if has_gc else 0.0
        parts.append(out)
    if not parts:
        return pd.DataFrame()
    agg = pd.concat(parts).groupby("key").sum()
    agg["h_share"] = (agg["h_min"] / agg["h_avail"]).clip(0, 1)
    return agg.drop(columns="h_avail")[ALL_COLS]


# =============================================================================================================
# Source 2: the API's per-player past seasons
# =============================================================================================================
def _f(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def from_past_seasons(past: dict) -> pd.DataFrame:
    """{player_id: [history_past rows from element-summary]} -> frame indexed by player id with ALL_COLS."""
    rows = {}
    for pid, seasons in (past or {}).items():
        if not seasons:
            continue
        seasons = sorted(seasons, key=lambda s: str(s.get("season_name", "")), reverse=True)
        acc = {c: 0.0 for c in ALL_COLS}
        wsum = 0.0
        for rank, s in enumerate(seasons):
            w = HIST_DECAY ** rank
            wsum += w
            mins = _f(s.get("minutes"))
            acc["h_min"] += w * mins
            acc["h_pts"] += w * _f(s.get("total_points"))
            acc["h_goals"] += w * _f(s.get("goals_scored"))
            acc["h_assists"] += w * _f(s.get("assists"))
            acc["h_bonus"] += w * _f(s.get("bonus"))
            acc["h_yc"] += w * _f(s.get("yellow_cards"))
            acc["h_gc"] += w * _f(s.get("goals_conceded"))
            acc["h_gc_min"] += w * mins
            xg, xa, xgc = _f(s.get("expected_goals")), _f(s.get("expected_assists")), _f(s.get("expected_goals_conceded"))
            if mins > 0 and (xg + xa + xgc) > 0:                      # this season has expected stats
                acc["h_cov_min"] += w * mins
                acc["h_xg"] += w * xg
                acc["h_xa"] += w * xa
                acc["h_xgc"] += w * xgc
                acc["h_g_cov"] += w * _f(s.get("goals_scored"))
                acc["h_a_cov"] += w * _f(s.get("assists"))
                acc["h_gc_cov"] += w * _f(s.get("goals_conceded"))
        acc["h_share"] = min(1.0, acc["h_min"] / (wsum * SEASON_MINUTES)) if wsum else 0.0
        rows[int(pid)] = acc
    if not rows:
        return pd.DataFrame(columns=ALL_COLS)
    return pd.DataFrame.from_dict(rows, orient="index")[ALL_COLS]


def select_candidates(boot: dict, limit: int | None = None) -> list[int]:
    """Players whose past seasons the model really needs (so we don't download ~800 histories):
      * anyone whose goals or assists this season are far from xG / xA (is it skill or a purple patch?),
      * each club's main goalkeeper and two main defenders (their past xGC/goals conceded describe the club's defence).
    Returns ids, most useful first, at most `limit`."""
    limit = C.PAST_FETCH_MAX if limit is None else limit
    els = pd.DataFrame(boot.get("elements", []))
    if els.empty:
        return []
    for c in ("minutes", "goals_scored", "expected_goals", "assists", "expected_assists"):
        els[c] = pd.to_numeric(els.get(c), errors="coerce").fillna(0.0)
    els = els[els["minutes"] >= C.LUCK_MIN_MINUTES]
    if els.empty:
        return []
    gap = np.maximum((els["goals_scored"] - els["expected_goals"]).abs(),
                     (els["assists"] - els["expected_assists"]).abs() * 1.2)
    lucky = els[gap >= min(C.LUCK_GOAL_ABS, C.LUCK_ASSIST_ABS)].assign(_gap=gap).sort_values("_gap", ascending=False)
    defence = []
    for _, g in els[els["element_type"].isin([1, 2])].groupby("team"):
        gk = g[g["element_type"] == 1].sort_values("minutes", ascending=False).head(1)
        df_ = g[g["element_type"] == 2].sort_values("minutes", ascending=False).head(2)
        defence += list(gk["id"]) + list(df_["id"])
    ids = list(dict.fromkeys([int(i) for i in defence] + [int(i) for i in lucky["id"]]))
    return ids[:limit]


# =============================================================================================================
# Attach to the current player table
# =============================================================================================================
def attach_history(players: pd.DataFrame, hist: pd.DataFrame, past: pd.DataFrame | None = None) -> pd.DataFrame:
    """Add the h_* columns (NaN when a player has no history) aligned to players' index.

    `hist` is the csv frame (indexed by normalised name), `past` the API frame (indexed by player id)."""
    out = pd.DataFrame(np.nan, index=players.index, columns=ALL_COLS)
    if hist is not None and not hist.empty:
        keys = (players["first_name"].astype(str) + " " + players["second_name"].astype(str)).map(norm_name)
        dup = keys.duplicated(keep=False)                               # namesakes in the current game
        m = hist.reindex(keys.to_numpy())
        for c in ALL_COLS:
            if c not in m:
                m[c] = np.nan
        m.index = players.index
        m.loc[dup.to_numpy(), :] = np.nan
        out = m[ALL_COLS].copy()
    if past is not None and not past.empty:
        ids = players["id"].to_numpy() if "id" in players else players.index.to_numpy()
        pm = past.reindex(ids)
        pm.index = players.index
        have = pm["h_min"].notna().to_numpy()
        if have.any():
            out.loc[have, ALL_COLS] = pm.loc[have, ALL_COLS].to_numpy()
    return out
