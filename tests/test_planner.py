"""Fixtures grid, chip signals and price watch (core) plus smoke tests for their pages."""
import os

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from core import planner

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")


def test_fixture_grid_shape_and_ordering(out):
    g = planner.fixture_grid(out, 6)
    assert g["gws"] == list(range(out.next_gw, out.next_gw + 6))
    assert len(g["rows"]) == 20
    avgs = [r["avg"] for r in g["rows"]]
    assert avgs == sorted(avgs)                                    # easiest run first
    for r in g["rows"]:
        for gw in g["gws"]:
            for f in r["cells"][gw]:
                assert 1 <= f["diff"] <= 5 and f["opp"]


def test_fixture_grid_finds_the_double_and_blank_gameweek(out):
    g = planner.fixture_grid(out, 6)
    spec = {gw: (d, b) for gw, d, b in planner.special_gameweeks(g)}
    assert out.next_gw + 1 in spec
    d, b = spec[out.next_gw + 1]
    assert d >= 1 and b >= 1


def test_fixture_grid_stops_at_gameweek_38(out):
    import dataclasses
    late = dataclasses.replace(out, next_gw=36)
    assert planner.fixture_grid(late, 8)["gws"] == [36, 37, 38]


def test_chip_signals_for_a_real_squad(out):
    from tests.fake_env import UT
    df = planner.chip_signals(out, UT["squad"], 6)
    assert list(df["GW"]) == list(range(out.next_gw, out.next_gw + 6))
    assert (df["Triple Captain (+xP)"] > 0).all() and (df["Bench Boost (+xP)"] >= 0).all()
    assert (df["Starters without a game"] >= 0).all()


def test_price_watch_ranks_net_buying_as_rising(out):
    d = out.df.copy()
    d.loc[d.index[0], "transfers_in_event"] = 900_000.0
    d.loc[d.index[1], "transfers_out_event"] = 900_000.0
    w = planner.price_watch(d).set_index("id")
    assert w.loc[d.index[0], "pressure"] > 0.8 and w.loc[d.index[0], "signal"] == "Likely rise"
    assert w.loc[d.index[1], "pressure"] < -0.8 and w.loc[d.index[1], "signal"] == "Likely fall"
    assert w["pressure"].between(-3, 3).all()


@pytest.fixture()
def at():
    import tests.fake_env as fake_env
    from tests.test_app import _restore_shared_test_account
    _restore_shared_test_account()
    t = AppTest.from_file(SCRIPT, default_timeout=90)
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    assert not t.exception, t.exception
    return t


@pytest.mark.parametrize("page,needle", [("📅 Fixtures", "Fixtures & difficulty"), ("🎯 Chips", "Chip planner"),
                                         ("💰 Prices", "Price watch")])
def test_pages_render(at, page, needle):
    at.session_state["page"] = page
    at.run()
    assert not at.exception, at.exception
    assert any(needle in m.value for m in at.markdown)


def test_fixtures_page_marks_double_gameweeks(at):
    at.session_state["page"] = "📅 Fixtures"
    at.run()
    html = " ".join(m.value for m in at.markdown)
    assert "border:2px solid #8e44ad" in html and "<table" in html


def test_moves_checklist_lists_transfers_captain_and_xi(at):
    from ui import pages
    sq = at.session_state["squad"].copy()
    players = None
    import tests.fake_env as fake_env
    from core import model
    players = model.build_model(fake_env.W.bootstrap(), fake_env.W.fixtures_json(),
                                pd.concat(fake_env.W.live.values(), ignore_index=True), None).df
    sold = next(i for i in sq.ids if players.at[i, "position"] == "MID")
    bought = next(i for i in players.index if players.at[i, "position"] == "MID" and i not in sq.ids)
    sq.ids[sq.ids.index(sold)] = bought
    sq.info[bought] = sq.info.pop(sold)
    steps = pages.moves_text(sq, players, 8)
    text = "\n".join(steps)
    assert f"sell {players.at[sold, 'web_name']}" in text and f"buy {players.at[bought, 'web_name']}" in text
    assert "Captain:" in text and "Starting XI:" in text and "Bench (in order):" in text


def test_squad_page_has_checklist_and_footer(at):
    assert any("Moves checklist" in e.label for e in at.expander)
    assert any("Not affiliated" in m.value or "not affiliated" in m.value.lower() for m in at.markdown)


def test_footer_also_shows_on_the_login_screen():
    t = AppTest.from_file(SCRIPT, default_timeout=60)
    t.run()
    assert any("not affiliated" in m.value.lower() for m in t.markdown)


def test_price_page_shows_colour_coded_player_cards(at):
    at.session_state["page"] = "💰 Prices"
    at.run()
    assert not at.exception, at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "pw-card up" in html and "pw-card down" in html          # both a riser and a faller are shown
    assert "class='face" in html or 'class="face' in html           # with a player photo
    assert "pw-badge" in html and "pw-bar" in html
