"""The football logic added on top of the xP model: position-aware difficulty, xG-informed opponent strength, luck
checks for goals and assists, past-season conceded record, set pieces and reliability. Each test pins one rule
from the product spec against the synthetic world (no internet)."""
import copy

import numpy as np
import pandas as pd
import pytest

from core import config as C
from core import history, model, optimizer
from core.model import POS_IDX, _luck_weights, attack_share, plan_scores, position_difficulty, safe_xp
from tests.fake_data import World


@pytest.fixture(scope="module")
def world():
    return World(seed=7)


@pytest.fixture(scope="module")
def live(world):
    return pd.concat(world.live.values(), ignore_index=True)


@pytest.fixture(scope="module")
def boot(world):
    return world.bootstrap()


@pytest.fixture(scope="module")
def fx(world):
    return world.fixtures_json()


@pytest.fixture(scope="module")
def base(boot, fx, live):
    return model.build_model(boot, fx, live, None)


def edit_season(boot, ids, **cols):
    """Season totals (goals, xG, assists...) are read from the bootstrap data: edit them there (on a copy)."""
    b = copy.deepcopy(boot)
    for e in b["elements"]:
        if e["id"] in ids:
            for k, f in cols.items():
                e[k] = f(float(e[k]))
    return b


def starter(df, pos, k=0):
    return df[(df.position == pos) & (df.p_start > 0.8) & (df.status == "a")].sort_values("xp", ascending=False).index[k]


# ============================================================================================================
# 1. Difficulty depends on the position
# ============================================================================================================
def test_attackers_judged_by_opponent_defence_defenders_by_opponent_attack(base):
    tm = base.team_model
    sched = model.build_schedule(model.fixtures_frame(base.events and []) if False else
                                 model.fixtures_frame(World(seed=7).fixtures_json()), tm.row_of, base.next_gw, base.horizon)
    d_att, d_def = position_difficulty(tm, sched)
    opp, _, valid, _ = sched
    first = [(t, int(opp[t, 0, 0])) for t in range(20) if valid[t, 0, 0]]
    stingy = max(first, key=lambda p: -tm.de[p[1]])        # the opponent with the best defence
    leaky = max(first, key=lambda p: tm.de[p[1]])
    assert d_att[stingy[0], 0, 0] > d_att[leaky[0], 0, 0]                 # an attacker finds the stingy defence harder
    strong = max(first, key=lambda p: tm.att[p[1]])
    weak = min(first, key=lambda p: tm.att[p[1]])
    assert d_def[strong[0], 0, 0] > d_def[weak[0], 0, 0]                  # a defender finds the strong attack harder
    assert 1 <= d_att.min() and d_att.max() <= 5 and 1 <= d_def.min() and d_def.max() <= 5


def test_same_fixture_gets_different_difficulty_per_position(base):
    df = base.df
    differ = 0
    for t in df.team.unique():
        g = df[df.team == t].groupby("position")["pfdr_g1"].mean()
        if abs(g["FWD"] - g["DEF"]) > 0.15:
            differ += 1
    assert differ >= 10                                                    # for most clubs the two views disagree
    assert df["pfdr_g1"].between(1, 5).all()
    # the same club's goalkeeper and defenders share a view; a forward uses the attacking one
    t = df.team.iloc[0]
    g = df[df.team == t].groupby("position")["pfdr_g1"].mean()
    assert g["GKP"] == pytest.approx(g["DEF"])


def test_midfielders_blend_by_how_attacking_they_are():
    pos = np.array([POS_IDX["MID"]] * 3 + [POS_IDX["FWD"], POS_IDX["DEF"], POS_IDX["GKP"]])
    g = np.array([0.0, 0.1, 0.5, 0.4, 0.0, 0.0])
    a = np.array([0.0, 0.08, 0.3, 0.2, 0.0, 0.0])
    s = attack_share(pos, g, a)
    assert s[0] == pytest.approx(C.MID_ATT_SHARE_MIN)                      # a pure destroyer still leans on the defence view
    assert s[0] < s[1] < s[2] == pytest.approx(1.0)                        # a creator is judged like a striker
    assert s[3] == 1.0 and s[4] == 0.0 and s[5] == 0.0


def test_fixture_tag_colour_is_position_aware():
    from ui.components import fdr_class
    p = {"n_fixtures": 1, "fdr_g1": 2, "pfdr_g1": 4.4}
    assert fdr_class(p) == "f4"
    assert fdr_class({"n_fixtures": 1, "fdr_g1": 2}) == "f2"
    assert fdr_class({"n_fixtures": 0, "pfdr_g1": 3}) == "f0"


# ============================================================================================================
# 2. Opponent strength uses real goals AND xG / xGC
# ============================================================================================================
def test_team_strength_uses_match_xg(boot, fx, live, world):
    old = C.TEAM_XG_WEIGHT
    try:
        C.TEAM_XG_WEIGHT = 0.0
        plain = model.build_model(boot, fx, live, None).team_model
        C.TEAM_XG_WEIGHT = 0.5
        mixed = model.build_model(boot, fx, live, None).team_model
    finally:
        C.TEAM_XG_WEIGHT = old
    truth = np.log(world.de)
    assert not np.allclose(plain.de, mixed.de)
    # in the synthetic world xG is a less noisy view of defence than goals, so blending it must help
    assert np.corrcoef(np.log(mixed.de), truth)[0, 1] > np.corrcoef(np.log(plain.de), truth)[0, 1]


def test_a_team_that_creates_more_xg_is_rated_a_better_attack(boot, fx, live):
    lv = live.copy()
    team5 = [e["id"] for e in boot["elements"] if e["team"] == 5]
    lv.loc[lv.id.isin(team5), "expected_goals"] *= 2.5                     # same real goals, far more chances created
    before = model.build_model(boot, fx, live, None).team_model.att[4]
    after = model.build_model(boot, fx, lv, None).team_model.att[4]
    assert after > before


def test_opponent_that_concedes_more_xg_is_an_easier_game_for_attackers(boot, fx, live):
    """A club that concedes lots of xG (the OPPONENT's xG is what we count) becomes an easier fixture for forwards."""
    lv = live.copy()
    victim = 7
    mask = lv.id.isin([e["id"] for e in boot["elements"] if e["team"] != victim])
    f = pd.DataFrame(fx)
    f = f[(f.event < 8) & ((f.team_h == victim) | (f.team_a == victim))]
    opp_by_gw = {int(r.event): (r.team_a if r.team_h == victim else r.team_h) for r in f.itertuples()}
    for gw, o in opp_by_gw.items():
        lv.loc[lv.id.isin([e["id"] for e in boot["elements"] if e["team"] == o]) & (lv.gw == gw), "expected_goals"] *= 3
    b0 = model.build_model(boot, fx, live, None).team_model.de[victim - 1]
    b1 = model.build_model(boot, fx, lv, None).team_model.de[victim - 1]
    assert b1 > b0


# ============================================================================================================
# 3. Goals vs xG: skill or luck?
# ============================================================================================================
def luck(actual, expected, h_act=np.nan, h_exp=np.nan, cheap=False, minutes=900):
    fw, note = _luck_weights([actual], [expected], [minutes], [h_act], [h_exp], [cheap],
                             C.LUCK_GOAL_ABS, C.LUCK_GOAL_RATIO_HI, C.LUCK_GOAL_RATIO_LO)
    return float(fw[0]), note[0]


def test_hot_finisher_trusted_only_if_the_past_confirms_it():
    assert luck(10, 5.0, h_act=22, h_exp=14) == (C.FW_PROVEN_HOT, "hot_proven")        # always outscores xG
    assert luck(10, 5.0, h_act=13, h_exp=14) == (C.FW_HOT_UNPROVEN, "hot_unproven")    # never did before: a streak
    assert luck(10, 5.0) == (C.FW_HOT_UNKNOWN, "hot_unknown")                          # nothing to check against
    assert C.FW_PROVEN_HOT > C.FW_HOT_UNKNOWN > C.FW_HOT_UNPROVEN


def test_cold_finisher_cheap_is_a_differential_pricey_is_poor():
    assert luck(2, 6.0, cheap=True) == (C.FW_REBOUND, "cold_cheap")                    # expect a rebound: pure xG
    assert luck(2, 6.0, cheap=False) == (C.FW_COLD_PRICEY, "cold_pricey")              # believe the poor output
    assert luck(2, 6.0, h_act=8, h_exp=14, cheap=True)[1] == "cold_cheap_poor"         # cheap but historically poor too
    assert luck(2, 6.0, cheap=True)[0] < C.FW_DEFAULT < luck(2, 6.0, cheap=False)[0]


def test_normal_season_and_small_samples_are_left_alone():
    assert luck(5, 5.0) == (C.FW_DEFAULT, "")
    assert luck(9, 4.0, minutes=100)[1] == ""                                          # too few minutes to judge
    assert luck(1.0, 0.0)[1] == ""                                                     # no xG: nothing to compare with
    assert luck(7, 5.5)[1] == ""                                                       # a gap, but not an extreme one


def _hot_forward(boot, fx, live, past):
    fw_id = starter(model.build_model(boot, fx, live, None).df, "FWD")
    lv = live.copy()
    lv.loc[(lv.id == fw_id) & (lv.gw == 7), "goals_scored"] += 6                      # six goals from nowhere
    return fw_id, model.build_model(boot, fx, lv, None, past=past).df


def _seasons(goals, xg):
    return [dict(season_name=s, minutes=2800, goals_scored=int(goals), expected_goals=float(xg), assists=3,
                 expected_assists=3.0, total_points=140) for s in ("2024/25", "2023/24")]


def test_hot_streak_is_worth_more_when_proven_than_when_unproven(boot, fx, live):
    pid = starter(model.build_model(boot, fx, live, None).df, "FWD")
    proven = history.from_past_seasons({pid: _seasons(18, 12)})
    unproven = history.from_past_seasons({pid: _seasons(10, 12)})
    _, d_proven = _hot_forward(boot, fx, live, proven)
    _, d_unproven = _hot_forward(boot, fx, live, unproven)
    _, d_unknown = _hot_forward(boot, fx, live, None)
    assert d_proven.at[pid, "finish_note"] == "hot_proven" and d_unproven.at[pid, "finish_note"] == "hot_unproven"
    assert d_proven.at[pid, "xp"] > d_unknown.at[pid, "xp"] > d_unproven.at[pid, "xp"]


def test_cold_cheap_player_is_rated_above_cold_pricey_with_identical_numbers(base, boot, fx, live):
    df = base.df
    fw = df[(df.position == "MID") & (df.p_start > 0.6) & (df.minutes >= 400)].sort_values("now_cost")
    cheap, pricey = fw.index[0], fw.index[-1]
    b = edit_season(boot, {cheap, pricey}, goals_scored=lambda v: 0, expected_goals=lambda v: 5.0)
    live = live.copy()
    live.loc[live.id.isin([cheap, pricey]), "goals_scored"] = 0                          # the match data agrees: no goals
    d = model.build_model(b, fx, live, None).df
    assert d.at[cheap, "finish_note"] == "cold_cheap" and d.at[pricey, "finish_note"] == "cold_pricey"
    old = C.FW_REBOUND
    try:
        C.FW_REBOUND = C.FW_COLD_PRICEY                                                 # same player if we trusted his output
        trusted = model.build_model(b, fx, live, None).df
    finally:
        C.FW_REBOUND = old
    assert d.at[cheap, "g90"] > trusted.at[cheap, "g90"]                               # the rebound view rates him higher


# ============================================================================================================
# 4. Assists vs xA and the team's finishing
# ============================================================================================================
def test_assist_luck_uses_the_same_rules():
    fw, note = _luck_weights([8], [3.0], [900], [np.nan], [np.nan], [False], C.LUCK_ASSIST_ABS,
                             C.LUCK_ASSIST_RATIO_HI, C.LUCK_ASSIST_RATIO_LO)
    assert note[0] == "hot_unknown" and fw[0] == C.FW_HOT_UNKNOWN
    fw, note = _luck_weights([1], [4.0], [900], [np.nan], [np.nan], [True], C.LUCK_ASSIST_ABS,
                             C.LUCK_ASSIST_RATIO_HI, C.LUCK_ASSIST_RATIO_LO)
    assert note[0] == "cold_cheap" and fw[0] == C.FW_REBOUND


def test_clinical_team_lifts_a_creators_assists_wasteful_team_lowers_them(boot, fx, live):
    base = model.build_model(boot, fx, live, None).df
    mid = starter(base, "MID")
    team = int(base.at[mid, "team"])
    mates = {e["id"] for e in boot["elements"] if e["team"] == team and e["id"] != mid}
    clin = edit_season(boot, mates, expected_goals=lambda v: v * 0.3)                    # same goals from far fewer chances
    waste = edit_season(boot, mates, goals_scored=lambda v: 0)                           # chances created, none scored
    clinical, wasteful = (model.build_model(x, fx, live, None).df for x in (clin, waste))
    assert clinical.at[mid, "team_conv"] > wasteful.at[mid, "team_conv"]
    assert clinical.at[mid, "a90"] > wasteful.at[mid, "a90"]


def test_cheap_creator_on_a_wasteful_team_is_not_penalised(boot, fx, live):
    """Assists well below xA for a cheap player = rebound candidate: no team-finishing penalty is applied."""
    base = model.build_model(boot, fx, live, None).df
    mid = base[(base.position == "MID") & (base.p_start > 0.6) & (base.minutes >= 400)].sort_values("now_cost").index[0]
    team = int(base.at[mid, "team"])
    mates = {e["id"] for e in boot["elements"] if e["team"] == team and e["id"] != mid}
    b = edit_season(boot, mates, goals_scored=lambda v: 0)
    b = edit_season(b, {mid}, assists=lambda v: 0, expected_assists=lambda v: 4.0)
    live = live.copy()
    live.loc[live.id == mid, "assists"] = 0
    d = model.build_model(b, fx, live, None).df
    assert d.at[mid, "assist_note"] == "cold_cheap" and d.at[mid, "team_conv"] == 1.0   # the team is wasteful, but no penalty


# ============================================================================================================
# 5. Defenders and keepers: conceded record, now and in past seasons - attackers: ignored
# ============================================================================================================
def _def_rows(per90):
    return [dict(season_name=s, minutes=2700, goals_conceded=int(per90 * 30), expected_goals_conceded=per90 * 30,
                 expected_goals=1.0, total_points=100) for s in ("2024/25", "2023/24")]


def test_leaky_past_hurts_defenders_but_not_attackers(base, boot, fx, live):
    df = base.df
    team = 3
    ids = lambda mask: df[mask].index.tolist()           # noqa: E731
    back = ids((df.team == team) & df.position.isin(["GKP", "DEF"]) & (df.p_start > 0.5))
    rest = ids((df.team != team) & df.position.isin(["GKP", "DEF"]) & (df.p_start > 0.5))

    def run(rate):
        past = history.from_past_seasons({**{i: _def_rows(rate) for i in back}, **{i: _def_rows(1.4) for i in rest}})
        return model.build_model(boot, fx, live, None, past=past)

    leaky, stingy = run(2.2), run(0.7)
    assert leaky.team_model.de[team - 1] > stingy.team_model.de[team - 1]
    d_l, d_s = leaky.df, stingy.df
    defs = df[(df.team == team) & (df.position == "DEF") & (df.p_start > 0.8)].index
    assert d_l.loc[defs, "bd_cs"].mean() < d_s.loc[defs, "bd_cs"].mean()
    assert d_l.loc[defs, "xp_g1"].mean() < d_s.loc[defs, "xp_g1"].mean()
    att = df[(df.team == team) & df.position.isin(["MID", "FWD"]) & (df.p_start > 0.8)].index
    assert d_l.loc[att, "bd_cs"].mean() == pytest.approx(d_s.loc[att, "bd_cs"].mean(), rel=0.05)   # own xGC ignored


def test_own_club_defence_is_irrelevant_to_attackers_in_the_xp_formula(base, boot, fx, live):
    df, tm = base.df, base.team_model
    ev = model.parse_events(boot)[0]
    now = pd.Timestamp("2026-10-10", tz="UTC").to_pydatetime()
    sched = model.build_schedule(model.fixtures_frame(fx), tm.row_of, base.next_gw, base.horizon)
    avail = model.availability_matrix(df, ev, base.next_gw, base.horizon, now)
    team = 4
    leaky = copy.copy(tm)
    leaky.de = tm.de.copy()
    leaky.de[team - 1] *= 1.8                                                            # his own club defends far worse
    a = model.expected_points(df.copy(), tm, sched, avail, base.horizon, 0.0)[0]
    b = model.expected_points(df.copy(), leaky, sched, avail, base.horizon, 0.0)[0]
    pos = df.position.to_numpy()
    mine = (df.team.to_numpy() == team) & (df.p_start.to_numpy() > 0.8)
    fwd, dfn = mine & (pos == "FWD"), mine & (pos == "DEF")
    assert np.allclose(a[fwd, 0], b[fwd, 0])                                              # forwards: no effect at all
    assert (b[dfn, 0] < a[dfn, 0] - 0.05).all()                                           # defenders: clearly lower


# ============================================================================================================
# 6. Set pieces
# ============================================================================================================
def with_duty(boot, fx, live, pid, **kw):
    b = copy.deepcopy(boot)
    for e in b["elements"]:
        if e["id"] == pid:
            e.update(dict(penalties_order=None, corners_and_indirect_freekicks_order=None, direct_freekicks_order=None))
            e.update(kw)
    return model.build_model(b, fx, live, None).df


def test_set_piece_priority_penalties_then_corners_then_free_kicks(base, boot, fx, live):
    pid = starter(base.df, "MID", 2)
    none = with_duty(boot, fx, live, pid).at[pid, "xp"]
    pen = with_duty(boot, fx, live, pid, penalties_order=1).at[pid, "xp"]
    cor = with_duty(boot, fx, live, pid, corners_and_indirect_freekicks_order=1).at[pid, "xp"]
    fk = with_duty(boot, fx, live, pid, direct_freekicks_order=1).at[pid, "xp"]
    assert pen - none > cor - none > 0 and pen - none > fk - none > 0
    assert with_duty(boot, fx, live, pid, penalties_order=2).at[pid, "xp"] < pen
    assert pen - none < 0.4                                                               # a bonus, not a takeover


def test_set_piece_bonus_scales_with_club_attack_and_fades_with_own_data(base, boot, fx, live):
    d = base.df
    pen_bonus = {}
    mids = d[(d.position == "MID") & (d.minutes == d[d.position == "MID"].minutes.max())]
    best, worst = mids.team.map(lambda t: base.team_model.att[t - 1]).sort_values().index[[-1, 0]]
    for label, pid in (("strong", best), ("weak", worst)):
        pen_bonus[label] = with_duty(boot, fx, live, pid, penalties_order=1).at[pid, "sp_bonus"]
    assert pen_bonus["strong"] > pen_bonus["weak"] > 0
    early = model.build_model(boot, fx, live[live.gw <= 2], None)
    b = copy.deepcopy(boot)
    for e in b["elements"]:
        if e["id"] == best:
            e["penalties_order"] = 1
    assert model.build_model(b, fx, live[live.gw <= 2], None).df.at[best, "sp_bonus"] > pen_bonus["strong"] * 0.9
    assert early.df["sp_bonus"].max() >= 0


# ============================================================================================================
# 7. Reliability: the nailed-on player beats the coin flip
# ============================================================================================================
def test_rotation_risk_costs_points_nailed_players_barely(base):
    df = base.df
    ok = df[(df.status == "a") & (df.position.isin(["MID", "FWD"])) & (df.xp_g1 > 1.0)]
    nailed, rotating = ok[ok.p_start > 0.9], ok[ok.p_start < 0.6]
    assert len(nailed) > 5 and len(rotating) > 5
    assert (rotating.risk_g1 / rotating.xp_g1).mean() > 4 * (nailed.risk_g1 / nailed.xp_g1).mean()
    assert (df.risk_g1 <= 0.5 * df.xp_g1 + 1e-9).all() and (df.risk_g1 >= 0).all()
    assert (safe_xp(df, 0) <= df["xp_g1"].to_numpy() + 1e-9).all()
    assert (plan_scores(df, 3) <= sum(C.HORIZON_DECAY ** k * df[f"xp_g{k + 1}"] for k in range(3)) + 1e-9).all()


def test_reliability_without_risk_columns_falls_back_to_plain_xp(base):
    bare = base.df.drop(columns=[c for c in base.df.columns if c.startswith("risk_g")])
    assert np.allclose(safe_xp(bare, 0), bare["xp_g1"].to_numpy())


# ============================================================================================================
# 8. Cheaper wins ties in the optimiser (defenders from the same club, bench fodder)
# ============================================================================================================
def test_optimizer_prefers_the_cheaper_of_two_equal_defenders(base, world):
    df = base.df.copy()
    d = df.position == "DEF"
    for k in range(1, 7):                                  # every defender projects exactly the same
        df.loc[d, f"xp_g{k}"] = 4.0
        df.loc[d, f"risk_g{k}"] = 0.0
    df["xp"] = df["xp_g1"]
    ut = world.user_team()["squad"]
    sell = {i: float(df.at[i, "now_cost"]) for i in ut}
    plan = plan_scores(df, 3)
    res = optimizer.optimize(df, plan, df["xp"], 0.5, ut, sell, 2, "WC", "Greedy", None, 0.0)
    chosen = df.loc[res.ids]
    chosen_def = chosen[chosen.position == "DEF"].now_cost.sum()
    cheapest = df[d].now_cost.sort_values().head(5).sum()
    assert chosen_def <= cheapest + 0.5                                                  # five of the cheapest defenders


def test_objective_excludes_the_money_tiebreaker(base, world):
    df = base.df
    ut = world.user_team()["squad"]
    sell = {i: float(df.at[i, "now_cost"]) for i in ut}
    plan = plan_scores(df, 1)
    res = optimizer.optimize(df, plan, df["xp"], 0.5, ut, sell, 5, None, "Greedy", None, 0.0)
    ids = res.ids
    xi = [i for i, v in res.info.items() if v["order"] <= 11]
    top = sum(plan[i] for i in xi) + max(plan[i] for i in xi)
    assert res.objective <= top + 0.5 * sum(plan[i] for i in ids if i not in xi) + 1e-6   # a points total, not points minus money


# ============================================================================================================
# 9. Past seasons: sources, decay, coverage
# ============================================================================================================
def test_past_seasons_decay_and_only_count_xg_era_seasons():
    rows = [dict(season_name="2024/25", minutes=2000, goals_scored=10, expected_goals=8.0, assists=2, expected_assists=2.5,
                 goals_conceded=30, expected_goals_conceded=33.0, total_points=120),
            dict(season_name="2021/22", minutes=2000, goals_scored=14, expected_goals=0, assists=2, expected_assists=0,
                 goals_conceded=40, expected_goals_conceded=0, total_points=110)]
    h = history.from_past_seasons({7: rows}).loc[7]
    assert h["h_min"] == pytest.approx(2000 + C.HIST_DECAY ** 1 * 2000)                  # older season counts less
    assert h["h_goals"] == pytest.approx(10 + C.HIST_DECAY * 14)
    assert h["h_xg"] == pytest.approx(8.0) and h["h_g_cov"] == pytest.approx(10.0)       # the pre-xG season is excluded
    assert h["h_cov_min"] == pytest.approx(2000)
    assert h["h_gc"] == pytest.approx(30 + C.HIST_DECAY * 40)


def test_csv_history_reads_expected_columns(tmp_path):
    f = tmp_path / "cleaned_players_2024-25.csv"
    pd.DataFrame(dict(first_name=["A", "B"], second_name=["One", "Two"], minutes=[2000, 1500], goals_scored=[10, 2],
                      assists=[3, 1], bonus=[8, 1], total_points=[150, 60], yellow_cards=[2, 1], clean_sheets=[5, 4],
                      expected_goals=[8.0, 3.0], expected_assists=[2.0, 1.0], expected_goals_conceded=[30.0, 28.0],
                      goals_conceded=[29, 30])).to_csv(f, index=False)
    h = history.load_history([str(f)])
    assert h.loc["a one", "h_xg"] == pytest.approx(8.0) and h.loc["b two", "h_gc_cov"] == pytest.approx(30.0)
    old = tmp_path / "cleaned_players_2019-20.csv"
    pd.DataFrame(dict(first_name=["A"], second_name=["One"], minutes=[2000], goals_scored=[9], assists=[1], bonus=[5],
                      total_points=[100], yellow_cards=[1])).to_csv(old, index=False)
    h2 = history.load_history([str(f), str(old)])
    assert h2.loc["a one", "h_goals"] == pytest.approx(10 + C.HIST_DECAY * 9)
    assert h2.loc["a one", "h_xg"] == pytest.approx(8.0)                                 # the old file has no xG


def test_api_history_overrides_csv_and_unknown_players_stay_nan(base, boot):
    players = pd.DataFrame(boot["elements"]).head(3)
    csv = pd.DataFrame({c: [1.0] for c in history.ALL_COLS}, index=[history.norm_name(f"{players.first_name.iloc[0]} {players.second_name.iloc[0]}")])
    api_frame = history.from_past_seasons({int(players.id.iloc[0]): [dict(season_name="2024/25", minutes=900, goals_scored=3)]})
    out = history.attach_history(players, csv, api_frame)
    assert out["h_min"].iloc[0] == 900.0                                                  # API wins over the csv row
    assert out["h_min"].iloc[1:].isna().all()


def test_candidates_are_the_players_the_model_needs(boot):
    ids = history.select_candidates(boot, limit=100)
    assert len(ids) == len(set(ids)) and 0 < len(ids) <= 100
    els = pd.DataFrame(boot["elements"]).set_index("id")
    n_teams_with_gk = els.loc[ids][els.loc[ids].element_type == 1].team.nunique()
    assert n_teams_with_gk == 20                                                          # every club's main keeper
    assert history.select_candidates({"elements": []}) == []


def test_pipeline_fetches_past_seasons_once_and_survives_failures(world):
    from core import pipeline
    pipeline._PAST.clear()
    pipeline._PAST_MISS.clear()
    calls = []

    def summary(pid):
        calls.append(pid)
        if pid % 7 == 0:
            raise RuntimeError("boom")
        return {"history_past": [dict(season_name="2024/25", minutes=2000, goals_scored=5, expected_goals=6.0,
                                      expected_goals_conceded=30.0, goals_conceded=28)]}

    kw = dict(boot_fetcher=world.bootstrap, fix_fetcher=world.fixtures_json, live_fetcher=lambda g: world.live[g],
              hist_files=[], past_fetcher=summary)
    out = pipeline.load_model(**kw)
    assert len(calls) > 20 and not out.df.empty
    assert out.df["h_xg"].notna().sum() > 10
    n = len(calls)
    pipeline.load_model(**kw)
    assert len(calls) - n <= len([c for c in calls if c % 7 == 0])                        # cached: only failures are retried
    pipeline._PAST.clear()
    pipeline._PAST_MISS.clear()
