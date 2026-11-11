"""Expected-points (xP) model.

Every number is built bottom-up from FPL's own scoring rules, per player, per fixture:

  xP = appearance + goals + assists + clean sheet - goals conceded + saves + bonus
       + defensive contribution + cards/misc

Inputs that drive each piece
  * Minutes      : recency-weighted start / sub / 60-minute rates, availability news, double-gameweek rotation.
  * Attack rates : xG and xA per 90 (luck-neutral) blended with real output, shrunk toward a price-based prior
                   and the player's past seasons, with exponentially decaying weights so recent matches count most.
  * Opposition   : team attack/defence strengths fitted from this season's results (Maher-style) using a blend of
                   real goals and each match's xG / xGC, shrunk toward FPL's ratings, season xG/xGA and the
                   club's past-season conceded record (fading as games are played), with home/away effects.
                   Difficulty is position-aware: attackers face the opponent's DEFENCE (goals / xG conceded),
                   defenders and keepers face the opponent's ATTACK (goals / xG scored).
  * Luck checks  : goals vs xG and assists vs xA are only trusted when past seasons confirm the skill; cheap
                   under-performers are treated as rebound candidates, pricey ones as genuinely poor.
  * Set pieces   : designated penalty / corner / free-kick takers get a modest bonus, scaled by the club's attack.
  * Clean sheets : Poisson probability the opponent scores nothing, given the minutes the player will play.
  * Saves/GC     : exact Poisson expectation of floor(saves/3) and floor(goals conceded/2).
No Streamlit imports here, so the model is unit-testable and reusable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from scipy.special import gammaln

from . import config as C
from .history import attach_history, norm_name

POS_IDX = {"GKP": 0, "DEF": 1, "MID": 2, "FWD": 3}


# =============================================================================
# small numeric helpers
# =============================================================================
def poisson_floor_expect(mean, d: int, kmax: int = 30):
    """E[floor(X / d)] for X ~ Poisson(mean). Vectorised, exact up to kmax."""
    mean = np.maximum(np.asarray(mean, dtype=float), 1e-9)
    k = np.arange(kmax + 1)
    shape = mean.shape
    m = mean.reshape(-1, 1)
    p = np.exp(k[None, :] * np.log(m) - m - gammaln(k + 1)[None, :])
    return (p * (k // d)[None, :]).sum(axis=1).reshape(shape)


def shrink(num, den, prior, k):
    """(sum of events + k * prior) / (exposure + k): Bayesian-style shrinkage of a rate toward a prior."""
    return (num + k * prior) / (den + k)


def _num(df, col, default=0.0):
    if col not in df:
        return pd.Series(default, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce").fillna(default)


# =============================================================================
# 1. Players
# =============================================================================
def prepare_players(boot: dict) -> pd.DataFrame:
    df = pd.DataFrame(boot["elements"])
    df = df[df["element_type"].isin([1, 2, 3, 4])].copy()
    teams = pd.DataFrame(boot["teams"])
    tm = teams.set_index("id")
    df["position"] = df["element_type"].map(C.POS_BY_TYPE)
    df["team_name"] = df["team"].map(tm["name"])
    df["team_short"] = df["team"].map(tm["short_name"])
    df["team_code"] = df["team"].map(tm["code"]) if "code" in tm.columns else 0
    df["now_cost"] = _num(df, "now_cost") / 10.0
    for col in ["selected_by_percent", "form", "ep_next", "ep_this", "minutes", "total_points", "expected_goals",
                "expected_assists", "expected_goals_conceded", "penalties_order",
                "corners_and_indirect_freekicks_order", "direct_freekicks_order", "cost_change_start",
                "transfers_in_event", "transfers_out_event", "bonus", "goals_scored", "assists"]:
        df[col] = _num(df, col)
    chance = pd.to_numeric(df.get("chance_of_playing_next_round"), errors="coerce")
    fallback = np.where(df["status"].isin(["i", "s", "n", "u"]), 0.0, np.where(df["status"] == "d", 50.0, 100.0))
    # API sends null for "no concern" (= 100%), but a genuine 0% must stay 0%.
    df["chance_next"] = chance.fillna(pd.Series(fallback, index=df.index))
    df["news"] = df.get("news", "").fillna("") if "news" in df else ""
    df["full_name"] = df["first_name"].astype(str) + " " + df["second_name"].astype(str)
    df["fpl_ep"] = df["ep_next"]
    df = df.reset_index(drop=True)
    return df


# =============================================================================
# 2. Schedule
# =============================================================================
def parse_events(boot: dict):
    ev = pd.DataFrame(boot["events"])
    ev["deadline"] = pd.to_datetime(ev["deadline_time"], utc=True, errors="coerce")
    nxt = ev.loc[ev["is_next"] == True, "id"]  # noqa: E712
    next_gw = int(nxt.iloc[0]) if not nxt.empty else min(38, int(ev["id"].max()))
    finished = sorted(int(i) for i in ev.loc[ev["finished"] == True, "id"])  # noqa: E712
    return ev, next_gw, finished


def fixtures_frame(raw) -> pd.DataFrame:
    f = pd.DataFrame(raw)
    if f.empty:
        return pd.DataFrame(columns=["event", "team_h", "team_a", "finished", "team_h_score", "team_a_score",
                                     "team_h_difficulty", "team_a_difficulty"])
    f = f[f["event"].notna()].copy()
    f["event"] = f["event"].astype(int)
    for c in ("team_h_score", "team_a_score"):
        f[c] = pd.to_numeric(f.get(c), errors="coerce")
    f["finished"] = f["finished"].fillna(False).astype(bool)
    return f


# =============================================================================
# 3. Team strength (attack / defence), fitted from results
# =============================================================================
@dataclass
class TeamModel:
    ids: np.ndarray                 # team ids in row order
    att: np.ndarray                 # attack multiplier (1 = league average)
    de: np.ndarray                  # goals-conceded multiplier (1 = average, <1 = good defence)
    mu_h: float
    mu_a: float
    row_of: dict = field(default_factory=dict)

    def lam(self, team_row, opp_row, home):
        """Expected goals for `team_row` against `opp_row`."""
        mu = np.where(home, self.mu_h, self.mu_a)
        return mu * self.att[team_row] * self.de[opp_row]


def _normalise(x):
    return x / np.exp(np.mean(np.log(x)))


def _fixture_xg(live, players: pd.DataFrame, fin: pd.DataFrame):
    """(xG of the home side, xG of the away side) for every finished fixture in `fin`, from the players' per-gameweek
    xG. A club's gameweek xG is split evenly over its fixtures that gameweek. NaN where unknown."""
    n = len(fin)
    nan = np.full(n, np.nan)
    if live is None or len(live) == 0 or "expected_goals" not in live or n == 0:
        return nan, nan.copy()
    team_of = players.set_index("id")["team"]
    lv = live[["id", "gw", "expected_goals"]].copy()
    lv["team"] = lv["id"].map(team_of)
    tot = lv.dropna(subset=["team"]).groupby(["team", "gw"])["expected_goals"].sum()
    cnt: dict = {}
    for side in ("team_h", "team_a"):
        for (t, e), c in fin.groupby([side, "event"]).size().items():
            cnt[(t, e)] = cnt.get((t, e), 0) + c

    def x(t, e):
        v, c = tot.get((t, e)), cnt.get((t, e), 0)
        return float(v) / c if v is not None and c else np.nan

    xh = np.array([x(t, e) for t, e in zip(fin["team_h"], fin["event"])])
    xa = np.array([x(t, e) for t, e in zip(fin["team_a"], fin["event"])])
    return xh, xa


def _hist_defence(players: pd.DataFrame, row_of: dict, n: int):
    """Past-season conceded record per club from its keepers' and defenders' own histories.
    Returns (ratio, weight): ratio > 1 = leakier than the league, weight = how much to trust it (0 = no data)."""
    ratio, weight = np.ones(n), np.zeros(n)
    need = {"h_xgc", "h_cov_min", "h_gc", "h_gc_min"}
    if not need.issubset(players.columns):
        return ratio, weight
    d = players[players["position"].isin(["GKP", "DEF"])].copy()
    d["row"] = d["team"].map(row_of)
    d = d.dropna(subset=["row"])
    d["row"] = d["row"].astype(int)
    for c in need:
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0.0)
    gx = d.groupby("row")[["h_xgc", "h_cov_min", "h_gc", "h_gc_min"]].sum().reindex(range(n)).fillna(0.0)
    lg = gx.sum()
    for kind, num, den, trust in (("xg", "h_xgc", "h_cov_min", 1.0), ("goals", "h_gc", "h_gc_min", 0.5)):
        if lg[den] <= 0 or lg[num] <= 0:
            continue
        league = lg[num] / lg[den]
        rate = np.where(gx[den] > 0, gx[num] / np.maximum(gx[den], 1.0), np.nan)
        r = np.clip(rate / league, 0.6, 1.7)
        w = np.clip(gx[den].to_numpy() / 6000.0, 0, 1) * C.HIST_TEAM_DEF_WEIGHT * trust
        use = np.isfinite(r) & (w > weight)                       # expected-goals evidence beats goals-only evidence
        ratio, weight = np.where(use, r, ratio), np.where(use, w, weight)
    return ratio, weight


def fit_team_model(boot: dict, players: pd.DataFrame, fixtures: pd.DataFrame, next_gw: int,
                   half_life: float = 8.0, live=None) -> TeamModel:
    teams = pd.DataFrame(boot["teams"]).sort_values("id").reset_index(drop=True)
    ids = teams["id"].to_numpy()
    row_of = {int(t): i for i, t in enumerate(ids)}
    n = len(ids)

    # ---- priors: FPL strength ratings, blended with luck-neutral xG / xGA -------------------------
    def mean_cols(a, b):
        if a in teams and b in teams:
            return (pd.to_numeric(teams[a], errors="coerce") + pd.to_numeric(teams[b], errors="coerce")).to_numpy() / 2
        return np.full(n, np.nan)

    s_att, s_def = mean_cols("strength_attack_home", "strength_attack_away"), mean_cols("strength_defence_home", "strength_defence_away")
    if np.isnan(s_att).any() or np.isnan(s_def).any() or (s_att <= 0).any():
        prior_att, prior_de = np.ones(n), np.ones(n)
    else:
        prior_att = np.clip((s_att / s_att.mean()) ** 2.2, 0.6, 1.7)
        prior_de = np.clip((s_def.mean() / s_def) ** 2.2, 0.6, 1.7)

    fin = fixtures[(fixtures["finished"]) & fixtures["team_h_score"].notna() & (fixtures["event"] < next_gw)]
    games = np.zeros(n)
    for col in ("team_h", "team_a"):
        for t, c in fin[col].value_counts().items():
            if t in row_of:
                games[row_of[t]] += c
    if games.min() >= 2:
        trow = players["team"].map(row_of)
        xg_for = players.groupby(trow)["expected_goals"].sum().reindex(range(n)).to_numpy()
        gk = players[players["position"] == "GKP"]
        xg_ag = gk.groupby(gk["team"].map(row_of))["expected_goals_conceded"].sum().reindex(range(n)).to_numpy()
        if np.nansum(xg_for) > 0 and np.nansum(xg_ag) > 0 and not np.isnan(xg_for).any() and not np.isnan(xg_ag).any():
            r_for = _normalise(np.clip((xg_for / games) / np.mean(xg_for / games), 0.4, 2.2))
            r_ag = _normalise(np.clip((xg_ag / games) / np.mean(xg_ag / games), 0.4, 2.2))
            prior_att = _normalise(0.5 * prior_att + 0.5 * r_for)
            prior_de = _normalise(0.5 * prior_de + 0.5 * r_ag)
    # past seasons: a club that has conceded a lot (by xGC and goals) over previous years is presumed leaky until this
    # season's games say otherwise (the prior's weight shrinks as results pile up, so the past fades gradually)
    h_ratio, h_w = _hist_defence(players, row_of, n)
    if (h_w > 0).any():
        prior_de = _normalise((1 - h_w) * prior_de + h_w * h_ratio * prior_de.mean())

    # ---- fit on results (iterative Poisson model with shrinkage toward the priors) ---------------
    if len(fin) == 0:
        return TeamModel(ids, prior_att, prior_de, C.FALLBACK_HOME_GOALS, C.FALLBACK_AWAY_GOALS, row_of)

    h = fin["team_h"].map(row_of).to_numpy()
    a = fin["team_a"].map(row_of).to_numpy()
    hg, ag = fin["team_h_score"].to_numpy(float), fin["team_a_score"].to_numpy(float)
    # every match counts as a mix of the real score and the match's xG (xG for = chances created, and the opponent's
    # xG = chances conceded), so a lucky 3-0 or an unlucky 0-1 doesn't mislead the opponent-strength estimates
    xh, xa_ = _fixture_xg(live, players, fin)
    ok = np.isfinite(xh) & np.isfinite(xa_)
    if ok.sum() >= max(10, len(fin) // 2):
        scale = max(hg[ok].sum() + ag[ok].sum(), 1.0) / max(xh[ok].sum() + xa_[ok].sum(), 1e-9)
        if 0.4 <= scale <= 2.5:                      # bring the feed's xG onto the scale of real goals (keeps the signal)
            b = C.TEAM_XG_WEIGHT
            hg, ag = np.where(ok, (1 - b) * hg + b * scale * xh, hg), np.where(ok, (1 - b) * ag + b * scale * xa_, ag)
    w = 0.5 ** ((next_gw - 1 - fin["event"].to_numpy(float)) / half_life)
    mu_h = float(np.average(hg, weights=w))
    mu_a = float(np.average(ag, weights=w))
    # a little shrinkage on league scoring levels early in the season
    n_g = len(fin)
    mu_h = (mu_h * n_g + C.FALLBACK_HOME_GOALS * 20) / (n_g + 20)
    mu_a = (mu_a * n_g + C.FALLBACK_AWAY_GOALS * 20) / (n_g + 20)
    e0, k = (mu_h + mu_a) / 2, C.TEAM_PRIOR_GAMES

    att, de = prior_att.copy(), prior_de.copy()
    for _ in range(12):
        g_for = np.bincount(h, w * hg, n) + np.bincount(a, w * ag, n)
        e_for = np.bincount(h, w * mu_h * de[a], n) + np.bincount(a, w * mu_a * de[h], n)
        att = _normalise((g_for + k * prior_att * e0) / (e_for + k * e0))
        g_ag = np.bincount(h, w * ag, n) + np.bincount(a, w * hg, n)
        e_ag = np.bincount(h, w * mu_a * att[a], n) + np.bincount(a, w * mu_h * att[h], n)
        de = _normalise((g_ag + k * prior_de * e0) / (e_ag + k * e0))
    return TeamModel(ids, np.clip(att, 0.45, 2.2), np.clip(de, 0.45, 2.2), mu_h, mu_a, row_of)


# =============================================================================
# 4. Availability (injury / suspension news) per upcoming gameweek
# =============================================================================
_DATE_RE = re.compile(r"(?:expected back|suspended until|back|return(?:s|ing)?(?: on)?)\s+(\d{1,2})\s+([A-Za-z]{3})", re.I)
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_return_date(news: str, now: datetime):
    m = _DATE_RE.search(news or "")
    if not m:
        return None
    day, mon = int(m.group(1)), _MONTHS.get(m.group(2).lower()[:3])
    if not mon:
        return None
    for year in (now.year, now.year + 1):
        try:
            d = datetime(year, mon, day, tzinfo=timezone.utc)
        except ValueError:
            return None
        if d >= now - timedelta(days=60):
            return d
    return None


def availability_matrix(df: pd.DataFrame, ev: pd.DataFrame, next_gw: int, H: int, now: datetime) -> np.ndarray:
    """P(player is fit to play) for each of the next H gameweeks, shape (n, H)."""
    n = len(df)
    out = np.ones((n, H))
    dl = {int(r.id): r.deadline for r in ev.itertuples() if pd.notna(r.deadline)}

    def gw_window(k):
        gw = next_gw + k
        start = dl.get(gw, now + timedelta(days=7 * k))
        end = dl.get(gw + 1, start + timedelta(days=7))
        return start, end

    windows = [gw_window(k) for k in range(H)]
    status = df["status"].to_numpy()
    chance = df["chance_next"].to_numpy(float)
    news = df["news"].astype(str).to_numpy()
    for i in range(n):
        st = status[i]
        if st in ("u", "n"):
            out[i, :] = 0.0
            continue
        if st == "a" and chance[i] >= 100:
            continue
        # chance-based track (the API's own number for the next round, then gradual recovery)
        c = max(0.0, min(1.0, chance[i] / 100.0))
        if st == "s":
            track = [0.0] + [0.9] * (H - 1) if c <= 0 else [c] + [min(1.0, c + (1 - c) * 0.6)] * (H - 1)
        elif c <= 0:
            track = [0.0, 0.0, 0.15, 0.3, 0.5, 0.65][:H] + [0.7] * max(0, H - 6)
        else:
            track, cur = [], c
            for _ in range(H):
                track.append(cur)
                cur = min(1.0, cur + (1 - cur) * 0.5)
        out[i, :] = track[:H]
        # date-based track ("Expected back 12 Dec")
        ret = parse_return_date(news[i], now)
        if ret is not None:
            for k, (s, e) in enumerate(windows):
                if ret <= s:
                    d_av = 0.9
                elif ret >= e:
                    d_av = 0.0
                else:
                    d_av = float(np.clip((e - ret) / (e - s), 0.15, 0.9))
                out[i, k] = min(out[i, k], d_av) if st != "a" else d_av
    return out


# =============================================================================
# 5. Player rate estimation from this season's gameweek data
# =============================================================================
def _matrices(live: pd.DataFrame, df: pd.DataFrame, gws: list[int], stats: list[str]):
    n, G = len(df), len(gws)
    row = pd.Series(np.arange(n), index=df["id"].to_numpy())
    col = {g: j for j, g in enumerate(gws)}
    out = {s: np.zeros((n, G)) for s in stats}
    if live is None or live.empty:
        return out
    lv = live[live["gw"].isin(col)].copy()
    lv = lv[lv["id"].isin(row.index)]
    ii = row.reindex(lv["id"]).to_numpy()
    jj = lv["gw"].map(col).to_numpy()
    for s in stats:
        if s in lv:
            out[s][ii, jj] = pd.to_numeric(lv[s], errors="coerce").fillna(0).to_numpy()
    return out


def _team_fixture_counts(fixtures: pd.DataFrame, team_rows: dict, gws: list[int]) -> np.ndarray:
    """(n_teams, G) number of finished fixtures each team played in each gameweek."""
    cnt = np.zeros((len(team_rows), len(gws)))
    col = {g: j for j, g in enumerate(gws)}
    fin = fixtures[fixtures["finished"] & fixtures["event"].isin(col)]
    for side in ("team_h", "team_a"):
        for (t, e), c in fin.groupby([side, "event"]).size().items():
            if t in team_rows:
                cnt[team_rows[t], col[e]] += c
    return cnt


def _linear_prior(cost, y, weight, pos_mask, fallback):
    """Weighted straight-line fit of y on price within a position; falls back to a constant."""
    m = pos_mask & (weight > 0)
    if m.sum() >= 12 and np.ptp(cost[m]) > 0.5:
        try:
            b, a = np.polyfit(cost[m], y[m], 1, w=np.sqrt(weight[m]))
            return a + b * cost
        except Exception:
            pass
    return np.full_like(cost, fallback, dtype=float)


def _long_gap_mask(zero: np.ndarray, minutes: np.ndarray) -> np.ndarray:
    """Cells that sit in a run of >=2 consecutive blank gameweeks which is later followed by an appearance."""
    n, G = zero.shape
    run_len = np.zeros((n, G))
    cur = np.zeros(n)
    for j in range(G):
        cur = np.where(zero[:, j], cur + 1, 0)
        run_len[:, j] = cur
    for j in range(G - 2, -1, -1):                       # propagate each run's final length backwards
        cont = zero[:, j] & zero[:, j + 1]
        run_len[:, j] = np.where(cont, run_len[:, j + 1], run_len[:, j])
    played_later = np.zeros((n, G), bool)
    seen = np.zeros(n, bool)
    for j in range(G - 1, -1, -1):
        played_later[:, j] = seen
        seen = seen | (minutes[:, j] > 0)
    return zero & (run_len >= 2) & played_later


def _luck_weights(actual, expected, minutes, h_act, h_exp, cheap, abs_thr, r_hi, r_lo):
    """How much of a player's REAL output (rather than his xG / xA) to trust, one weight per player.

    Rules (goals shown; assists identical):
      * hot now (goals far above xG):  confirmed by past seasons -> a real finisher, trust the goals;
                                       not confirmed -> a purple patch, take them with limited liability;
                                       no past data -> cautious.
      * cold now (goals far below xG): cheap for his position -> a rebound candidate (pure xG, i.e. a differential);
                                       pricey / average -> he really is poor, believe the output.
      * otherwise a known finisher / known poor finisher shifts the weight a little.
    Returns (weights, notes) where notes is a short code per player ('' when nothing special)."""
    actual, expected = np.asarray(actual, float), np.asarray(expected, float)
    cheap = np.asarray(cheap, bool)
    h_act, h_exp = np.nan_to_num(np.asarray(h_act, float)), np.nan_to_num(np.asarray(h_exp, float))
    n = len(actual)
    fw = np.full(n, C.FW_DEFAULT)
    note = np.full(n, "", dtype=object)
    elig = (np.asarray(minutes, float) >= C.LUCK_MIN_MINUTES) & (expected > 0)
    diff, ratio = actual - expected, (actual + 1.0) / (expected + 1.0)
    hot = elig & (diff >= abs_thr) & (ratio >= r_hi)
    cold = elig & (diff <= -abs_thr) & (ratio <= r_lo)
    h_ok = h_exp >= C.HIST_MIN_XG
    h_ratio = (h_act + 2.0) / (h_exp + 2.0)
    proven, poor = h_ok & (h_ratio >= C.PROVEN_RATIO), h_ok & (h_ratio <= C.POOR_RATIO)

    def put(mask, weight, code):
        nonlocal fw, note
        fw = np.where(mask, weight, fw)
        note = np.where(mask, code, note)

    put(proven & ~hot & ~cold, C.FW_PROVEN, "proven")
    put(poor & ~hot & ~cold, C.FW_POOR, "poor")
    put(hot & proven, C.FW_PROVEN_HOT, "hot_proven")
    put(hot & h_ok & ~proven, C.FW_HOT_UNPROVEN, "hot_unproven")
    put(hot & ~h_ok, C.FW_HOT_UNKNOWN, "hot_unknown")
    put(cold & cheap & ~poor, C.FW_REBOUND, "cold_cheap")
    put(cold & cheap & poor, C.FW_POOR, "cold_cheap_poor")
    put(cold & ~cheap, C.FW_COLD_PRICEY, "cold_pricey")
    return fw, note


def estimate_rates(df, live, fixtures, team_model, gws, half_life):
    """Adds per-player rate / minutes estimates to df (in place) and returns diagnostics."""
    n = len(df)
    pos = df["position"].map(POS_IDX).to_numpy()
    cost = df["now_cost"].to_numpy(float)
    G = len(gws)
    has_live = live is not None and not live.empty and G > 0
    stats = ["minutes", "starts", "goals_scored", "assists", "expected_goals", "expected_assists", "bonus",
             "yellow_cards", "red_cards", "own_goals", "penalties_missed", "penalties_saved", "saves",
             "defensive_contribution", "total_points"]
    M = _matrices(live if has_live else None, df, gws, stats)
    nfix = _team_fixture_counts(fixtures, team_model.row_of, gws) if G else np.zeros((len(team_model.ids), 0))
    team_row = df["team"].map(team_model.row_of).to_numpy()
    N = nfix[team_row] if G else np.zeros((n, 0))                      # opportunities per GW for each player

    # ---- recency weights (the "gradual form" knob) ------------------------------------------------
    age = (gws[-1] - np.array(gws)) if G else np.zeros(0)
    w_g = 0.5 ** (age / half_life) if G else np.zeros(0)
    minutes = M["minutes"]
    started = np.minimum(M["starts"], N)
    if G and started.sum() == 0 and minutes.sum() > 0:                  # some feeds lack 'starts'
        started = np.minimum((minutes >= 45).astype(float) * 1.0, N)
    played = np.minimum(N, np.maximum(started, (minutes > 0).astype(float)))
    zero = (minutes == 0) & (N > 0)

    # Injury-gap detection: a run of >=2 blank weeks followed by a return is an absence, not a role.
    W = w_g[None, :] * (N > 0) if G else np.zeros((n, 0))
    if G:
        W = W * np.where(_long_gap_mask(zero, minutes), 0.3, 1.0)
    Wn = W * N                                                           # exposure in "fixtures"

    exposure = Wn.sum(axis=1) if G else np.zeros(n)
    s_started = (W * started).sum(axis=1) if G else np.zeros(n)
    s_played = (W * played).sum(axis=1) if G else np.zeros(n)

    # ---- appearance model ------------------------------------------------------------------------
    h_share = df["h_share"].to_numpy(float)
    price_prior = np.where(pos == 0, np.clip(0.35 + 0.2 * (cost - 4.0), 0.3, 0.85),
                           np.clip(0.30 + 0.07 * (cost - 4.5), 0.22, 0.9))
    has_h = ~np.isnan(h_share)
    p_start0 = np.where(has_h, 0.35 * price_prior + 0.65 * np.clip(h_share * 1.15, 0.05, 0.95), price_prior)
    p_play0 = np.minimum(1.0, p_start0 + 0.25 * (1 - p_start0))
    K_APP = 0.6
    p_start = shrink(s_started, exposure, p_start0, K_APP)
    p_play = np.maximum(shrink(s_played, exposure, p_play0, K_APP), p_start)

    started_min = (W * minutes * (started > 0)).sum(axis=1) if G else np.zeros(n)
    m_start0 = np.where(pos == 0, 90.0, 78.0)
    m_start = np.clip(shrink(started_min, s_started, m_start0, 1.5), 40, 90)
    sub_weeks = (W * (played > 0) * (started == 0)) if G else np.zeros((n, 0))
    sub_min = (sub_weeks * minutes).sum(axis=1) if G else np.zeros(n)
    m_sub = np.clip(shrink(sub_min, sub_weeks.sum(axis=1) if G else np.zeros(n), 22.0, 2.0), 5, 45)
    started60 = np.minimum(started, np.floor(minutes / 60.0)) if G else np.zeros((n, 0))
    p60_given_start = np.clip(shrink((W * started60).sum(axis=1) if G else np.zeros(n), s_started, 0.88, 1.0), 0.3, 1.0)

    # ---- per-90 rates ----------------------------------------------------------------------------
    mins_w = (W * minutes).sum(axis=1) / 90.0 if G else np.zeros(n)       # weighted exposure in matches
    has_xg = has_live and (M["expected_goals"].sum() > 0)

    # ---- skill or luck? goals vs xG and assists vs xA, checked against past seasons and the player's price -----
    price_pct = pd.Series(cost).groupby(pos).rank(pct=True).to_numpy()          # 0 = cheapest of his position
    cheap = price_pct <= C.CHEAP_PCT
    mins_season = df["minutes"].to_numpy(float)
    hcol = lambda c: df[c].to_numpy(float) if c in df else np.full(n, np.nan)    # noqa: E731
    fw_g, g_note = _luck_weights(df["goals_scored"], df["expected_goals"], mins_season, hcol("h_g_cov"), hcol("h_xg"),
                                 cheap, C.LUCK_GOAL_ABS, C.LUCK_GOAL_RATIO_HI, C.LUCK_GOAL_RATIO_LO)
    fw_a, a_note = _luck_weights(df["assists"], df["expected_assists"], mins_season, hcol("h_a_cov"), hcol("h_xa"),
                                 cheap, C.LUCK_ASSIST_ABS, C.LUCK_ASSIST_RATIO_HI, C.LUCK_ASSIST_RATIO_LO)
    # assists need teammates to finish: a club that converts its chances (goals / xG above 1) turns xA into assists
    # more often than one that wastes them. Cheap players whose club is wasteful are rebound candidates: no penalty.
    T = len(team_model.ids)
    g_team = np.bincount(team_row, df["goals_scored"].to_numpy(float), T)
    x_team = np.bincount(team_row, df["expected_goals"].to_numpy(float), T)
    conv_t = (g_team + C.TEAM_CONV_PRIOR) / (x_team + C.TEAM_CONV_PRIOR)
    conv = np.clip(conv_t[team_row], *C.ASSIST_CONV_CLIP)
    conv = np.where(np.isin(a_note, ("cold_cheap",)) & (conv < 1.0), 1.0, conv)
    if has_xg:
        g_ev = (W * ((1 - fw_g[:, None]) * M["expected_goals"] + fw_g[:, None] * M["goals_scored"])).sum(axis=1)
        a_ev = (W * ((1 - fw_a[:, None]) * M["expected_assists"] * conv[:, None]
                     + fw_a[:, None] * M["assists"])).sum(axis=1)
    else:
        g_ev = (W * M["goals_scored"]).sum(axis=1) if G else np.zeros(n)
        a_ev = (W * M["assists"]).sum(axis=1) if G else np.zeros(n)
    b_ev = (W * M["bonus"]).sum(axis=1) if G else np.zeros(n)

    # season-wide (unweighted) exposure used to fit the price-based priors
    tot_mins = df["minutes"].to_numpy(float)
    prior_w = np.where(tot_mins >= 270, tot_mins, 0.0)
    season_90 = np.maximum(tot_mins / 90.0, 1e-9)
    xg90_s = np.where(tot_mins > 0, (df["expected_goals"].to_numpy(float) if has_xg else df["goals_scored"].to_numpy(float)) / season_90, 0)
    xa90_s = np.where(tot_mins > 0, (df["expected_assists"].to_numpy(float) if has_xg else df["assists"].to_numpy(float)) / season_90, 0)
    bo90_s = np.where(tot_mins > 0, df["bonus"].to_numpy(float) / season_90, 0)

    FB_G = np.array([0.0, 0.03, 0.10, 0.30])
    FB_A = np.array([0.01, 0.06, 0.12, 0.12])
    FB_B = np.array([0.12, 0.14, 0.18, 0.2])
    prior_g, prior_a, prior_b = np.zeros(n), np.zeros(n), np.zeros(n)
    for p in range(4):
        mask = pos == p
        prior_g[mask] = _linear_prior(cost, xg90_s, prior_w, pos == p, FB_G[p])[mask]
        prior_a[mask] = _linear_prior(cost, xa90_s, prior_w, pos == p, FB_A[p])[mask]
        prior_b[mask] = _linear_prior(cost, bo90_s, prior_w, pos == p, FB_B[p])[mask]
    prior_g, prior_a, prior_b = np.clip(prior_g, 0, 1.2), np.clip(prior_a, 0, 0.8), np.clip(prior_b, 0.02, 0.6)

    # blend the price prior with the player's own past seasons (real goals/assists/bonus per 90)
    h_min = df["h_min"].to_numpy(float)
    hw = np.where(np.isnan(h_min), 0.0, np.minimum(np.nan_to_num(h_min), 2500.0))
    def blend_hist(prior, col, cap):
        hv = np.nan_to_num(df[col].to_numpy(float)) / np.maximum(np.nan_to_num(h_min), 1.0) * 90.0
        hv = np.clip(hv, 0, cap)
        return np.where(hw > 0, (prior * 700.0 + hv * hw) / (700.0 + hw), prior)
    prior_g = blend_hist(prior_g, "h_goals", 1.2) * np.where(pos == 0, 0, 1)
    prior_a = blend_hist(prior_a, "h_assists", 0.8)
    prior_b = blend_hist(prior_b, "h_bonus", 0.6)

    K_RATE = 3.0
    g90 = shrink(g_ev, mins_w, prior_g, K_RATE)
    a90 = shrink(a_ev, mins_w, prior_a, K_RATE)

    # ---- set pieces: penalties > corners > free kicks, scaled by the club's attack (more shots, more penalties and
    # corners) and, for corner takers, by how well he creates (his own xA/90). Kept modest on purpose. The bonus
    # fades as his own match data accumulates, because a long-standing taker's xG / xA already contains the duty.
    att_t = team_model.att[team_row]
    orders = [df[c].to_numpy(float) for c in
              ("penalties_order", "corners_and_indirect_freekicks_order", "direct_freekicks_order")]
    pen_b, cor_b, dfk_b = (np.array([tab.get(int(o), 0.0) if o == o else 0.0 for o in od])
                           for od, tab in zip(orders, (C.SP_PEN, C.SP_CORNER, C.SP_DFK)))
    ref_xa = np.array([float(np.median(xa90_s[(pos == p) & (tot_mins >= 450)])) if ((pos == p) & (tot_mins >= 450)).sum() >= 5
                       else FB_A[p] for p in range(4)])
    deliver = np.where((cor_b > 0) & (tot_mins >= 270), np.clip(xa90_s / np.maximum(ref_xa[pos], 1e-6), 0.6, 1.5), 1.0)
    env_pen, env_cor = np.clip(att_t ** 0.7, 0.6, 1.5), np.clip(att_t ** 0.5, 0.7, 1.35)
    unseen = (1.0 - (tot_mins / 90.0) / ((tot_mins / 90.0) + C.SP_LEARN_MATCHES)) * (pos > 0)   # raw season matches
    sp_g = unseen * (pen_b * env_pen + dfk_b * env_cor)
    sp_a = unseen * (cor_b * env_cor * deliver + 0.4 * dfk_b * env_cor)
    g90, a90 = g90 + sp_g, a90 + sp_a
    b90 = shrink(b_ev, mins_w, prior_b, 4.0)

    # saves per 90 (goalkeepers)
    sv_ev = (W * M["saves"]).sum(axis=1) if G else np.zeros(n)
    gk = pos == 0
    sv_prior = 3.0
    if has_live and gk.any() and mins_w[gk].sum() > 3:
        sv_prior = float(np.clip(sv_ev[gk].sum() / mins_w[gk].sum(), 2.0, 4.5))
    sv90 = np.where(gk, shrink(sv_ev, mins_w, sv_prior, 4.0), 0.0)

    # cards / misc per 90 (rare events, heavy shrinkage toward the position average)
    def rate(stat, default):
        ev = (W * M[stat]).sum(axis=1) if G else np.zeros(n)
        out = np.zeros(n)
        for p in range(4):
            mk = pos == p
            pr = default[p]
            if has_live and mins_w[mk].sum() > 3:
                pr = 0.5 * pr + 0.5 * ev[mk].sum() / mins_w[mk].sum()
            out[mk] = shrink(ev[mk], mins_w[mk], pr, 10.0)
        return out
    yc90 = rate("yellow_cards", [0.05, 0.14, 0.12, 0.10])
    rc90 = rate("red_cards", [0.004, 0.006, 0.005, 0.005])
    og90 = rate("own_goals", [0.003, 0.012, 0.004, 0.002])
    pm90 = rate("penalties_missed", [0.0, 0.0, 0.003, 0.006])
    ps90 = np.where(gk, rate("penalties_saved", [0.012, 0, 0, 0]), 0.0)

    # defensive contributions: hit rate per 60+ minute start
    has_dc = has_live and bool(live["has_dc"].any()) if has_live and "has_dc" in live else False
    thr = df["position"].map(C.DC_THRESHOLD).to_numpy(float)
    dc_default = np.array([0.0, 0.26, 0.09, 0.04])
    if has_dc and G:
        hit = ((M["defensive_contribution"] >= thr[:, None]) & (minutes >= 60)).astype(float)
        full = (minutes >= 60).astype(float)
        num, den = (W * hit).sum(axis=1), (W * full).sum(axis=1)
        pos_prior = dc_default.copy()
        for p in (1, 2, 3):
            mk = pos == p
            if den[mk].sum() > 10:
                pos_prior[p] = float(np.clip(num[mk].sum() / den[mk].sum(), 0.01, 0.6))
        dc_rate = shrink(num, den, pos_prior[pos], 3.0)
    else:
        dc_rate = dc_default[pos]
    dc_rate = np.where(gk, 0.0, dc_rate)

    # ---- form diagnostics ------------------------------------------------------------------------
    pts = M["total_points"]
    app = (minutes > 0) & (N > 0)
    wpts = (W * pts * app).sum(axis=1) / np.maximum((W * app).sum(axis=1), 1e-9) if G else np.zeros(n)
    spts = (pts * app).sum(axis=1) / np.maximum(app.sum(axis=1), 1) if G else np.zeros(n)
    k5 = slice(max(0, G - 5), G)
    last5 = pts[:, k5].sum(axis=1) if G else np.zeros(n)

    df["p_start"], df["p_play"], df["m_start"], df["m_sub"], df["p60_start"] = p_start, p_play, m_start, m_sub, p60_given_start
    df["g90"], df["a90"], df["b90"], df["sv90"] = g90, a90, b90, sv90
    df["yc90"], df["rc90"], df["og90"], df["pm90"], df["ps90"], df["dc_rate"] = yc90, rc90, og90, pm90, ps90, dc_rate
    df["pts_recent"], df["pts_season"], df["pts_last5"] = wpts, spts, last5
    df["form_delta"] = wpts - spts
    df["exposure"] = exposure
    df["price_pct"], df["team_conv"] = price_pct, conv
    df["finish_note"], df["assist_note"] = g_note, a_note
    df["sp_bonus"] = sp_g * 1.0 + sp_a
    return {"has_live": bool(has_live), "has_xg": bool(has_xg), "has_dc": bool(has_dc)}


# =============================================================================
# 6. Expected points for upcoming gameweeks
# =============================================================================
def build_schedule(fixtures: pd.DataFrame, team_rows: dict, next_gw: int, H: int):
    """Arrays (n_teams, H, 2): opponent row, home flag, validity, FDR."""
    T = len(team_rows)
    opp = np.zeros((T, H, 2), int)
    home = np.zeros((T, H, 2), bool)
    valid = np.zeros((T, H, 2), bool)
    fdr = np.full((T, H, 2), 3.0)
    slot = np.zeros((T, H), int)
    up = fixtures[(fixtures["event"] >= next_gw) & (fixtures["event"] < next_gw + H)]
    for r in up.itertuples():
        k = int(r.event) - next_gw
        for t, o, hm, d in ((r.team_h, r.team_a, True, getattr(r, "team_h_difficulty", 3)),
                            (r.team_a, r.team_h, False, getattr(r, "team_a_difficulty", 3))):
            if t not in team_rows or o not in team_rows:
                continue
            tr = team_rows[t]
            s = slot[tr, k]
            if s >= 2:
                continue
            opp[tr, k, s], home[tr, k, s], valid[tr, k, s], fdr[tr, k, s] = team_rows[o], hm, True, d
            slot[tr, k] += 1
    return opp, home, valid, fdr


def expected_points(df: pd.DataFrame, tm: TeamModel, sched, avail: np.ndarray, H: int, ep_weight: float):
    """Fill xp columns. Returns breakdown arrays for the next gameweek."""
    opp_t, home_t, valid_t, fdr_t = sched
    n = len(df)
    team_row = df["team"].map(tm.row_of).to_numpy()
    pos = df["position"].map(POS_IDX).to_numpy()
    opp, home, valid = opp_t[team_row], home_t[team_row], valid_t[team_row]          # (n, H, 2)
    nfix = valid.sum(axis=2)                                                          # (n, H)

    mu_bar = (tm.mu_h + tm.mu_a) / 2
    venue_att = np.where(home, tm.mu_h, tm.mu_a) / mu_bar                              # own venue effect on scoring
    de_opp = tm.de[opp]                                                               # opp leakiness
    att_mult = de_opp * venue_att                                                     # scaling of goal/assist rates
    own_row = np.broadcast_to(team_row[:, None, None], opp.shape)
    # his OWN club's defence only matters to keepers and defenders; for midfielders and forwards (who only get a
    # clean-sheet point at best) it is set to the league average, so xGC history never inflates an attacker
    de_own = np.where((pos >= 2)[:, None, None], 1.0, tm.de[own_row])
    lam_opp = np.where(home, tm.mu_a, tm.mu_h) * tm.att[opp] * de_own                  # goals opp expected to score
    sv_mult = tm.att[opp] * np.where(home, tm.mu_a, tm.mu_h) / mu_bar                 # shots faced vs average

    A = lambda x: np.asarray(x, float)[:, None, None]
    # --- minutes --------------------------------------------------------------------------------
    rot = np.where(nfix >= 2, 0.92, 1.0)[:, :, None]                                   # rotation risk in a DGW
    av = avail[:, :, None]
    p_start = np.clip(A(df["p_start"]) * av * rot, 0, 1)
    p_play = np.clip(np.maximum(A(df["p_play"]) * av * (0.5 + 0.5 * rot), p_start), 0, 1)
    p_sub = np.maximum(p_play - p_start, 0)
    m_start, m_sub = A(df["m_start"]), A(df["m_sub"])
    # first game back from injury: fewer minutes
    exp_min = p_start * m_start + p_sub * m_sub
    p60 = p_start * A(df["p60_start"]) + p_sub * 0.03
    mp = np.where(p_play > 1e-9, exp_min / np.maximum(p_play, 1e-9), 0.0)             # minutes when he plays

    gp = np.array([C.GOAL_PTS[p] for p in ["GKP", "DEF", "MID", "FWD"]], float)[pos][:, None, None]
    cp = np.array([C.CS_PTS[p] for p in ["GKP", "DEF", "MID", "FWD"]], float)[pos][:, None, None]
    defender = (pos <= 1)[:, None, None]

    comp = {}
    comp["app"] = p_play * 1.0 + p60 * 1.0
    comp["goals"] = A(df["g90"]) * (exp_min / 90.0) * att_mult * gp
    comp["assists"] = A(df["a90"]) * (exp_min / 90.0) * att_mult * C.ASSIST_PTS
    comp["cs"] = p60 * np.exp(-lam_opp * 0.95) * cp
    gc_mean = lam_opp * (mp / 90.0)
    gc_pen = np.where(defender, poisson_floor_expect(gc_mean, 2), 0.0)
    comp["gc"] = -p_play * gc_pen
    sv_mean = A(df["sv90"]) * sv_mult * (mp / 90.0)
    comp["saves"] = np.where((pos == 0)[:, None, None], p_play * poisson_floor_expect(sv_mean, 3), 0.0)
    team_cs = np.exp(-lam_opp)
    cs_avg = np.exp(-mu_bar * 1.0)
    bonus_mult = np.where(defender, 0.6 + 0.4 * team_cs / cs_avg, 0.55 + 0.45 * att_mult)
    comp["bonus"] = A(df["b90"]) * (exp_min / 90.0) * np.clip(bonus_mult, 0.5, 1.8)
    comp["dc"] = p60 * A(df["dc_rate"]) * C.DC_PTS
    comp["misc"] = -(A(df["yc90"]) * 1 + A(df["rc90"]) * 3 + A(df["og90"]) * 2 + A(df["pm90"]) * 2) * (exp_min / 90.0) \
        + A(df["ps90"]) * 5 * (exp_min / 90.0)

    total = sum(comp.values()) * valid                                                 # (n, H, 2)
    per_gw = total.sum(axis=2)                                                         # (n, H)

    # early-season guard rail: lean on FPL's own ep_next while we have little data
    if ep_weight > 0:
        ep = df["fpl_ep"].to_numpy(float)
        base = per_gw[:, 0]
        mix = (1 - ep_weight) * base + ep_weight * ep
        scale = np.clip(np.where(base > 0.05, mix / np.maximum(base, 0.05), 1.0), 0.6, 1.5)
        per_gw = per_gw * scale[:, None]
        comp = {k: v * scale[:, None, None] for k, v in comp.items()}
    per_gw = np.where(avail > 0, per_gw, 0.0)

    out = {}
    for k, v in comp.items():
        out[k] = (v * valid).sum(axis=2)[:, 0]
    # reliability haircut (a human prefers the nailed-on player to a coin-flip with the same average): for each
    # fixture, points-if-he-plays X and probability p of playing his usual minutes give  risk = a * X^2 * p * (1 - p)
    p_eff = np.clip(exp_min / np.maximum(A(df["m_start"]), 1.0), 0.0, 1.0)
    x_if = np.where(p_eff > 1e-3, total / np.maximum(p_eff, 1e-3), 0.0)
    risk = (C.RISK_AVERSION * x_if ** 2 * p_eff * (1 - p_eff) * valid).sum(axis=2)
    risk = np.where(avail > 0, np.minimum(risk, 0.5 * per_gw), 0.0)
    return per_gw, out, exp_min, nfix, fdr_t[team_row], risk


def position_difficulty(tm: TeamModel, sched):
    """Difficulty 1 (easy) .. 5 (hard) of every club's fixtures, seen by an attacker and by a defender.

      attackers (and attacking midfielders): how stingy the OPPONENT'S DEFENCE is - goals and xG it concedes;
      defenders and goalkeepers:             how dangerous the OPPONENT'S ATTACK is - goals and xG it scores.
    Both include the home/away effect. Shape (clubs, H, 2), like the schedule."""
    opp_t, home_t, _, _ = sched
    mu_bar = (tm.mu_h + tm.mu_a) / 2
    venue_own = np.where(home_t, tm.mu_h, tm.mu_a) / mu_bar
    venue_opp = np.where(home_t, tm.mu_a, tm.mu_h) / mu_bar
    leak = np.maximum(tm.de[opp_t] * venue_own, 1e-6)            # goals an attacker's side expects (relative to average)
    threat = np.maximum(tm.att[opp_t] * venue_opp, 1e-6)         # goals the opponent is expected to score (relative)
    scale = np.log(C.DIFF_SCALE)
    d_att = np.clip(3.0 + 2.0 * np.log(1.0 / leak) / scale, 1.0, 5.0)
    d_def = np.clip(3.0 + 2.0 * np.log(threat) / scale, 1.0, 5.0)
    return d_att, d_def


def attack_share(pos: np.ndarray, g90: np.ndarray, a90: np.ndarray) -> np.ndarray:
    """How much a player's fixtures should be judged by the opponent's DEFENCE (1 = purely, 0 = by their attack)."""
    mid = C.MID_ATT_SHARE_MIN + (1 - C.MID_ATT_SHARE_MIN) * np.clip((g90 + a90) / C.MID_ATT_REF, 0, 1)
    return np.select([pos == 3, pos == 2], [1.0, mid], default=0.0)


# =============================================================================
# 7. Public entry point
# =============================================================================
@dataclass
class ModelOutput:
    df: pd.DataFrame
    next_gw: int
    finished: list
    deadline: object
    team_short: dict
    team_name: dict
    team_model: TeamModel
    flags: dict
    events: pd.DataFrame
    horizon: int
    stale: bool = False             # True when the live API failed and cached data was used
    built_at: float = 0.0           # unix time the model was built (also used as a cache version)
    fixtures: object = None         # the scheduled fixtures (all gameweeks), for blank / double gameweek lookups


def build_model(boot: dict, fixtures_raw, live: pd.DataFrame | None, hist: pd.DataFrame | None,
                half_life: float = C.DEFAULT_HALF_LIFE, now: datetime | None = None,
                past: pd.DataFrame | None = None) -> ModelOutput:
    now = now or datetime.now(timezone.utc)
    H = C.HORIZON_MAX
    df = prepare_players(boot)
    ev, next_gw, finished = parse_events(boot)
    H = max(1, min(H, 38 - next_gw + 1))
    fixtures = fixtures_frame(fixtures_raw)

    # only keep live data for finished gameweeks the model understands
    gws = [g for g in finished if live is not None and not live.empty and g in set(live["gw"].unique())]
    df = pd.concat([df, attach_history(df, hist, past)], axis=1)
    tm = fit_team_model(boot, df, fixtures, next_gw, live=live)
    flags = estimate_rates(df, live, fixtures, tm, gws, half_life)
    sched = build_schedule(fixtures, tm.row_of, next_gw, H)
    avail = availability_matrix(df, ev, next_gw, H, now)

    ep_weight = 0.35 * float(np.exp(-len(gws) / 3.0)) if flags["has_live"] else 0.5
    per_gw, comp, exp_min, nfix, fdr, risk = expected_points(df, tm, sched, avail, H, ep_weight)

    for k in range(H):
        df[f"xp_g{k + 1}"] = per_gw[:, k]
        df[f"risk_g{k + 1}"] = risk[:, k]
    df["xp"] = per_gw[:, 0]
    for k, v in comp.items():
        df[f"bd_{k}"] = v
    df["exp_min"] = exp_min[:, 0, :].sum(axis=1) if exp_min.ndim == 3 else exp_min[:, 0]
    df["n_fixtures"] = nfix[:, 0]
    df["avail1"] = avail[:, 0]
    # position-aware difficulty: attackers are judged by the opponent's defence, defenders by the opponent's attack
    d_att, d_def = position_difficulty(tm, sched)
    t_rows = df["team"].map(tm.row_of).to_numpy()
    share = attack_share(df["position"].map(POS_IDX).to_numpy(), df["g90"].to_numpy(float), df["a90"].to_numpy(float))
    valid_p = sched[2][t_rows]
    d_pos = share[:, None, None] * d_att[t_rows] + (1 - share[:, None, None]) * d_def[t_rows]     # (n, H, 2)
    n_p = valid_p.sum(axis=2)
    pf = np.where(n_p > 0, (d_pos * valid_p).sum(axis=2) / np.maximum(n_p, 1), 3.0)
    for k in range(H):
        df[f"pfdr_g{k + 1}"] = pf[:, k]
    df["avg_fdr"] = np.where(n_p[:, :3].sum(axis=1) > 0,
                             (d_pos[:, :3, :] * valid_p[:, :3, :]).sum(axis=(1, 2)) / np.maximum(n_p[:, :3].sum(axis=1), 1), 3.0)

    short = dict(zip(pd.DataFrame(boot["teams"])["id"], pd.DataFrame(boot["teams"])["short_name"]))
    names = dict(zip(pd.DataFrame(boot["teams"])["id"], pd.DataFrame(boot["teams"])["name"]))
    inv = {v: k for k, v in tm.row_of.items()}
    opp_t, home_t, valid_t, fdr_t = sched
    def label(trow, k):
        parts = [f"{short[inv[int(opp_t[trow, k, s])]]} ({'H' if home_t[trow, k, s] else 'A'})"
                 for s in range(2) if valid_t[trow, k, s]]
        return " / ".join(parts) if parts else "Blank"
    trows = df["team"].map(tm.row_of).to_numpy()
    cache = {(t, k): label(t, k) for t in range(len(tm.ids)) for k in range(H)}
    df["next_opponent"] = [cache[(t, 0)] for t in trows]
    for k in range(min(H, 5)):
        df[f"opp_g{k + 1}"] = [cache[(t, k)] for t in trows]
    df["fdr_g1"] = fdr_t[trows][:, 0, 0]
    # per-gameweek fixture count and mean difficulty (used by the roll-vs-transfer gatekeeper to spot blanks/doubles)
    n_slots = valid_t.sum(axis=2)
    fdr_mean = np.where(n_slots > 0, (fdr_t * valid_t).sum(axis=2) / np.maximum(n_slots, 1), 3.0)
    extra = {}
    for k in range(H):
        extra[f"nfix_g{k + 1}"] = n_slots[trows, k]
        extra[f"fdrm_g{k + 1}"] = fdr_mean[trows, k]
    df = pd.concat([df, pd.DataFrame(extra, index=df.index)], axis=1)
    df["available_next"] = df["avail1"] > 0.0
    df["value"] = df["xp"] / df["now_cost"].clip(lower=3.9)
    df["search"] = (df["full_name"] + " " + df["web_name"]).map(norm_name)
    df = df.set_index("id", drop=False)
    df.index.name = None

    deadline_row = ev.loc[ev["id"] == next_gw, "deadline"]
    deadline = deadline_row.iloc[0] if not deadline_row.empty else None
    return ModelOutput(df=df, next_gw=next_gw, finished=finished, deadline=deadline, team_short=short, team_name=names,
                       team_model=tm, flags={**flags, "n_live_gws": len(gws), "hist_matched": int(df["h_min"].notna().sum()),
                                             "ep_weight": ep_weight}, events=ev, horizon=H, fixtures=fixtures)


def plan_scores(df: pd.DataFrame, horizon: int) -> pd.Series:
    """Weighted multi-gameweek score used to choose a squad: this week counts fully, later weeks decay."""
    h = int(max(1, min(horizon, sum(c.startswith("xp_g") for c in df.columns))))
    w = np.array([C.HORIZON_DECAY ** k for k in range(h)])
    return pd.Series(np.column_stack([safe_xp(df, k) for k in range(h)]) @ w, index=df.index)


def safe_xp(df: pd.DataFrame, k: int) -> np.ndarray:
    """Reliability-adjusted xP for gameweek k+1: expected points minus a small haircut for rotation risk, so a
    nailed-on player beats a coin-flip with the same average. Falls back to plain xP when the haircut is absent."""
    x = df[f"xp_g{k + 1}"].to_numpy(float)
    r = f"risk_g{k + 1}"
    return np.maximum(x - df[r].to_numpy(float), 0.0) if r in df else x
