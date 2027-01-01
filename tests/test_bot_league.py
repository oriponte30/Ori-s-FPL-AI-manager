"""Bot League tests: persona effects, isolation, proof gating,
scoring, table ordering, commentary facts."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from core import auth, league_public, league_runner, league_store, proof
from core.bot_league import (PERSONAS, PERSONA_BY_ID, START_GW,
                             adjust_players, captain_score, commentary,
                             league_table, weekly_winner)
from core.league_sharecard import render_league_card

UTC = timezone.utc
DEADLINE = datetime(2027, 1, 1, 18, 30, tzinfo=UTC)
BEFORE = DEADLINE - timedelta(hours=2)
AFTER = DEADLINE + timedelta(minutes=1)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("FPL_AUTH_DB", str(tmp_path / "t.db"))
    league_store.init_tables()
    return tmp_path


def _players():
    return pd.DataFrame({
        "xp": [6.0, 6.0, 6.0], "xp1": [5.0, 5.0, 5.0],
        "selected_by_percent": [2.0, 25.0, 60.0],
        "position": [3, 3, 4], "team": [1, 2, 3],
        "now_cost": [50, 50, 50]}, index=[1, 2, 3])


def _record(gw=START_GW, cap=1):
    ids = list(range(1, 16))
    return {"gw": gw, "ids": ids, "played_ids": ids,
            "info": {pid: {"order": i + 1, "is_cap": pid == cap,
                           "is_vice": pid == 2}
                     for i, pid in enumerate(ids)},
            "bank": 0, "buy": {pid: 50 for pid in ids},
            "ft_before": 1, "ft_after": 1, "chip": None,
            "transfers": [], "hit": 0, "reason": "test",
            "auto": True, "start": gw == START_GW}


def test_five_distinct_personas_start_gw19():
    assert START_GW == 19
    assert [p.id for p in PERSONAS] == [
        "aggressive", "conservative", "differential", "stats", "chaos"]
    gates = {p.id: p.gate_params() for p in PERSONAS}
    assert gates["aggressive"].min_gain < gates["stats"].min_gain
    assert gates["conservative"].min_gain > gates["stats"].min_gain
    assert gates["conservative"].hit_risk > gates["chaos"].hit_risk
    assert PERSONA_BY_ID["aggressive"].chip_factor < 1
    assert PERSONA_BY_ID["conservative"].chip_factor > 1


def test_persona_objective_effects():
    df = _players()
    diff = adjust_players(df, PERSONA_BY_ID["differential"])
    assert diff.loc[1, "xp"] > diff.loc[3, "xp"]
    cons = adjust_players(df, PERSONA_BY_ID["conservative"])
    assert cons.loc[3, "xp"] > cons.loc[1, "xp"]
    stats = adjust_players(df, PERSONA_BY_ID["stats"])
    assert list(stats["xp"]) == list(df["xp"])
    assert list(df["xp"]) == [6.0, 6.0, 6.0]  # flagship untouched


def test_captain_persona_rules():
    chaos = PERSONA_BY_ID["chaos"]
    cons = PERSONA_BY_ID["conservative"]
    assert captain_score(6, 2, chaos) > captain_score(6, 60, chaos)
    assert captain_score(6, 60, cons) > captain_score(6, 2, cons)


def test_store_isolation_between_bots(db):
    league_store.save_week("chaos", _record())
    league_store.save_week("stats", _record(cap=3))
    assert league_store.all_weeks("chaos")[START_GW]["info"]["1"]["is_cap"]
    assert league_store.all_weeks("stats")[START_GW]["info"]["3"]["is_cap"]
    league_store.save_result("chaos", START_GW, {"net": 70})
    assert league_store.all_results("stats") == {}
    with pytest.raises(ValueError):
        league_store.save_week("nope", _record())


def test_proof_gating_per_bot(db):
    for bid in ("chaos", "stats"):
        league_store.save_week(bid, _record())
        lock, created = league_store.lock_proof(bid, _record(), DEADLINE, now=BEFORE)
        assert created and lock["commitment"]
    sealed = league_public.build_public_league(now=BEFORE)
    assert "Bot League starts GW19" in sealed["label"]
    for bot in sealed["bots"]:
        assert bot["proof"].get("latest_revealed") is None
    revealed = league_public.build_public_league(now=AFTER)
    by_id = {b["bot_id"]: b for b in revealed["bots"]}
    assert by_id["chaos"]["proof"].get("latest_revealed")
    assert by_id["aggressive"]["proof"].get("latest_revealed") is None
    chains = {bid: proof.verify_chain(league_store.load_proof_locks(bid), first_gw=START_GW)
              for bid in ("chaos", "stats")}
    assert all(v.get("ok", v) for v in chains.values())


def test_table_ordering_movement_and_winner():
    results = {
        "chaos": {19: {"net": 50}, 20: {"net": 80}},
        "stats": {19: {"net": 70}, 20: {"net": 40}},
        "aggressive": {19: {"net": 60}, 20: {"net": 60}}}
    table = league_table(results)
    assert [r["bot_id"] for r in table[:3]] == ["chaos", "aggressive", "stats"]
    assert table[0]["total_points"] == 130 and table[0]["gw_points"] == 80
    assert table[0]["movement"] > 0
    assert weekly_winner(results, 20)["bots"] == ["chaos"]
    assert weekly_winner(results, 21) is None


def test_commentary_facts_only():
    results = {"chaos": {19: {"net": 80, "per_player": {"1": 12, "2": 1}}},
               "stats": {19: {"net": 60, "per_player": {}}}}
    rec = _record()
    rec["ownership"] = {"1": 3.0, "2": 5.0}
    rec["chip"] = "triple_captain"
    rec["hit"] = 1
    lines = commentary(results, {"chaos": {19: rec}}, 19, names={1: "Diffy", 2: "Blanky"})
    text = " ".join(lines)
    assert "Chaos" in text and "80 points" in text
    assert "Diffy" in text and "Blanky" in text
    assert "triple captain" in text
    assert commentary({}, {}, 19) == []


def test_share_card_png():
    data = {"label": "Bot League starts GW19",
            "table": league_table({"chaos": {19: {"net": 80}}}),
            "weekly_winner": {"gw": 19, "points": 80, "bots": ["chaos"]}}
    png = render_league_card(data)
    assert png[1:4] == b"PNG" and len(png) > 1000


def test_one_bot_failure_isolated_and_loud(db, monkeypatch):
    class Out:
        gw = START_GW
        df = _players()
    def boom(persona, *a, **k):
        if persona.id == "chaos":
            raise RuntimeError("chaos exploded")
        return {"bot": persona.id, "status": "sealed"}
    monkeypatch.setattr(league_runner, "run_bot", boom)
    results, log = league_runner.run_league(Out(), START_GW, DEADLINE)
    assert results["chaos"]["status"] == "failed"
    assert results["stats"]["status"] == "sealed"
    assert any("BOT LEAGUE FAILURE chaos" in x for x in log)


def test_score_finished_accepts_string_positions(monkeypatch):
    # Regression: production df position is "GKP"/"DEF"/... (str), and
    # league_runner crashed with int("GKP") before any bot could lock.
    from types import SimpleNamespace
    monkeypatch.setattr(league_runner, "PERSONAS", [])
    out = SimpleNamespace(
        df=_players().assign(position=["GKP", "DEF", "FWD"]))
    assert league_runner.score_finished(
        out, fetch=None, log=lambda m: None) is None
