"""Transfer market: over-budget moves, club filter, sorting, smart position tabs, speed."""
import os
import time

import pytest
from streamlit.testing.v1 import AppTest

from tests.test_app import at, at_no_team, click, click_key  # noqa: F401  (fixtures)


def _mkt(t):
    return [int(b.key.rsplit("_", 1)[1]) for b in t.button if (b.key or "").startswith("cbtn_mkt_")]


def _open_market(t, pos):
    t.session_state["view"], t.session_state["market_pos"], t.session_state["mk_posp"] = "market", pos, pos
    t.session_state["db_limit"] = 40
    t.run()
    assert not t.exception, t.exception


def _players(t):
    from ui import data
    return data.get_model().df


def test_over_budget_signing_is_allowed_and_warns(at_no_team):
    click(at_no_team, "Build a team here")
    t = at_no_team
    sq = t.session_state["squad"]
    vac = sq.vacancies[0]
    df = _players(t)
    cheap = df[(df.position == vac["pos"]) & df.available_next].sort_values("now_cost")
    exp = int(cheap.index[-1])
    sq.bank = 0.1                                                         # nowhere near enough money for the most expensive one
    _open_market(t, vac["pos"])
    click_key(t, f"cbtn_mkt_{exp}")
    assert any("Not enough budget" in w.value for w in t.warning)         # the profile warns instead of blocking
    click(t, "➕ Sign")
    sq = t.session_state["squad"]
    assert exp in sq.ids and sq.bank < 0


def test_over_budget_squad_shows_a_banner_on_the_pitch(at):
    sq = at.session_state["squad"]
    sq.bank = -1.3
    at.session_state["view"] = None
    at.run()
    assert not at.exception, at.exception
    assert any("Not enough budget" in e.value for e in at.error)


def test_signing_jumps_to_the_position_that_still_has_a_gap(at_no_team):
    from ui import actions
    click(at_no_team, "Build a team here")
    t = at_no_team
    sq = t.session_state["squad"]
    df = _players(t)
    sc = t.session_state["score"]

    def fill(pos, n):
        for pid in df[(df.position == pos) & df.available_next].sort_values("now_cost").index:
            if n == 0:
                return
            if sq.check_in(int(pid), allow_over=True)[0]:
                assert sq.transfer_in(int(pid), sc, allow_over=True)[0]
                n -= 1
    fill("GKP", 2); fill("FWD", 3); fill("DEF", 4); fill("MID", 4)      # one DEF and one MID still missing
    assert sorted(v["pos"] for v in sq.vacancies) == ["DEF", "MID"]
    _open_market(t, "MID")
    pid = next(p for p in _mkt(t) if sq.check_in(p, allow_over=True)[0])
    click_key(t, f"cbtn_mkt_{pid}")
    click(t, "➕ Sign")
    assert t.session_state["view"] == "market" and t.session_state["market_pos"] == "DEF"   # a defender is missing: moved there
    pid = next(p for p in _mkt(t) if t.session_state["squad"].check_in(p, allow_over=True)[0])
    click_key(t, f"cbtn_mkt_{pid}")
    click(t, "➕ Sign")
    assert len(t.session_state["squad"].ids) == 15 and t.session_state["view"] is None      # full squad: straight back to the pitch


def test_next_open_position_rules():
    from ui.actions import _next_open_position
    sq = type("S", (), {"vacancies": [{"pos": "MID"}, {"pos": "DEF"}]})()
    assert _next_open_position(sq, "MID") == "MID"                       # still a gap in midfield: stay
    assert _next_open_position(sq, "FWD") == "DEF"                       # none in attack: go to the first position with a gap
    assert _next_open_position(type("S", (), {"vacancies": []})(), "MID") is None


def test_club_filter_keeps_only_the_picked_clubs(at):
    t = at
    pos = "MID"
    _open_market(t, pos)
    df = _players(t)
    teams = sorted(df["team"].unique())[:2]
    t.session_state["mk_clubs"] = [int(x) for x in teams]
    t.run()
    assert not t.exception, t.exception
    ids = _mkt(t)
    assert ids and all(int(df.at[i, "team"]) in teams for i in ids)
    club_buttons = [b for b in t.button if (b.key or "").startswith("cbtn_club_mk_")]
    assert len(club_buttons) == len(df["team"].unique())                 # every club has a tile
    club_buttons[0].click().run()                                        # tapping a tile toggles that club
    assert not t.exception, t.exception
    assert len(t.session_state["mk_clubs"]) in (1, 3)


def test_sorting_by_price_low_to_high(at):
    t = at
    _open_market(t, "MID")
    df = _players(t)
    sq = t.session_state["squad"]
    t.session_state["db_limit"] = 8
    t.session_state["mk_sortp"], t.session_state["mk_dirp"] = "Price", "Low ↑"
    t.run()
    assert not t.exception, t.exception
    shown = sorted(float(df.at[i, "now_cost"]) for i in _mkt(t))          # cards sit in columns, so compare as a set
    pool = df[(df.position == "MID") & df.available_next & ~df.index.isin(sq.ids)]
    assert len(shown) == 8 and shown == sorted(pool["now_cost"].nsmallest(8).tolist())
    t.session_state["mk_dirp"] = "High ↓"
    t.run()
    top = sorted((float(df.at[i, "now_cost"]) for i in _mkt(t)), reverse=True)
    assert top == sorted(pool["now_cost"].nlargest(8).tolist(), reverse=True)


def test_there_is_no_sort_by_team_any_more():
    from ui.pages import SORTS
    assert "Team" not in SORTS and "team_name" not in SORTS.values()


def test_photo_lookup_never_blocks(monkeypatch):
    from core import images
    monkeypatch.setattr(images, "_resolve", lambda code: (time.sleep(1.5), "http://x/%s.png" % code)[1])
    images._KNOWN.clear(); images._QUEUED.clear()
    t0 = time.time()
    url = images.face_url_nowait(987654)
    assert time.time() - t0 < 0.4 and url                                # returns instantly with a candidate URL
