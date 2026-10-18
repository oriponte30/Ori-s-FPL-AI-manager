"""Mini-league spy (core)."""
import copy

import pytest

from core import api, league
from tests.fake_env import UT


def _entry_picks(base_ids, cap_idx, offset=0):
    ids = list(base_ids)
    picks = [dict(element=int(e), position=k + 1, is_captain=(k == cap_idx), is_vice_captain=(k == cap_idx + 1),
                  multiplier=2 if k == cap_idx else 1) for k, e in enumerate(ids)]
    return dict(active_chip=None, picks=picks, entry_history={})


@pytest.fixture()
def fake_league(monkeypatch, out):
    base = list(UT["squad"])
    my_gw = out.next_gw - 1
    rows = [dict(entry=100 + k, entry_name=f"Team {k}", player_name=f"Rival {k}", rank=k + 1, total=500 - 10 * k,
                 event_total=50 + k) for k in range(6)]
    rows[3]["entry"] = 2783195                                   # that's me, ranked 4th
    picks = {}
    for k, r in enumerate(rows):
        ids = list(base)
        if r["entry"] != 2783195:
            ids[9] = base[(k + 3) % 15] if base[(k + 3) % 15] not in ids else ids[9]        # a different captain pool
        picks[r["entry"]] = _entry_picks(ids, 9 if r["entry"] != 2783195 else 10)
    hist = {r["entry"]: {"chips": [{"name": "wildcard", "event": 2}] if r["rank"] % 2 else []} for r in rows}
    monkeypatch.setattr(api, "fetch_league_standings",
                        lambda lid, page=1: {"league": {"id": lid, "name": "Friends"},
                                             "standings": {"results": rows, "has_next": False}})
    monkeypatch.setattr(api, "fetch_entry_picks", lambda e, gw: picks.get(int(e)))
    monkeypatch.setattr(api, "fetch_entry_history", lambda e: hist.get(int(e)))
    return rows, picks


def test_my_leagues_keeps_only_private_leagues():
    entry = {"leagues": {"classic": [{"id": 1, "name": "Overall", "league_type": "s"},
                                     {"id": 2, "name": "Friends", "league_type": "x"}]}}
    assert league.my_leagues(entry) == [{"id": 2, "name": "Friends"}]
    assert league.my_leagues({}) == []


def test_fetch_league_includes_me_even_when_outside_the_top(fake_league, out):
    d = league.fetch_league(55, 2783195, out.next_gw - 1, max_rivals=3)
    assert 2783195 in [int(r["entry"]) for r in d["rows"]] and len(d["rows"]) == 3
    assert set(d["picks"]) == {int(r["entry"]) for r in d["rows"]}


def test_league_report_shapes(fake_league, out):
    d = league.fetch_league(55, 2783195, out.next_gw - 1)
    rep = league.league_report(d, 2783195, out, out.df)
    assert rep["name"] == "Friends" and rep["my_rank"] == 4 and rep["mode"] == "chasing"
    assert rep["gap_to_leader"] == 30 and rep["n_rivals"] == 5
    me = next(r for r in rep["table"] if r["me"])
    assert me["gap"] == 0 and next(r for r in rep["table"] if r["rank"] == 1)["gap"] == 30
    assert all(r["overlap"] is None for r in rep["table"] if r["me"])
    assert rep["cap_advice"] and rep["cap_options"]
    # almost everyone owns the same 15 players, so there is nothing "missing" and nothing differential
    assert rep["missing"] == [] and rep["differentials"] == []
    assert any(set(r["chips"]) <= {"WC", "FH", "TC", "BB"} for r in rep["table"])


def test_league_report_flags_differentials_and_template_gaps(fake_league, out):
    rows, picks = fake_league
    mine = picks[2783195]
    odd = int(out.df.index[0])
    for p in mine["picks"]:
        if p["element"] == odd:
            pass
    mine["picks"][5]["element"] = odd                             # a player nobody else owns
    rep = league.league_report(league.fetch_league(55, 2783195, out.next_gw - 1), 2783195, out, out.df)
    assert odd in [d["id"] for d in rep["differentials"]]
    assert rep["missing"], "the player I swapped away is now owned by every rival but not by me"
