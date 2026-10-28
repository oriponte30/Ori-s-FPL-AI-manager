"""Editing a Free Hit / Wildcard team by hand: the rules and the page."""
import os

import pytest
from streamlit.testing.v1 import AppTest

from core import chip_edit, planner

SCRIPT = os.path.join(os.path.dirname(__file__), "run_fake_app.py")


@pytest.fixture(scope="module")
def fh(out):
    from tests.fake_env import UT
    sell = {i: float(out.df.at[i, "now_cost"]) for i in UT["squad"]}
    return planner.freehit_week(out, UT["squad"], 0.5, sell, 1, 1)


def test_draft_matches_the_plan_and_is_legal(out, fh):
    sq = chip_edit.make_draft(fh["plan"], out.df)
    assert sorted(sq.ids) == sorted(fh["plan"].ids) and sq.bank >= -1e-6
    assert chip_edit.issues(sq, out.df) == []
    xd = planner._xk(out, 1).to_dict()
    assert chip_edit.week_points(sq, xd) == pytest.approx(fh["fh_xp"], abs=1e-6)


def test_candidates_respect_position_budget_and_club_limit(out, fh):
    sq = chip_edit.make_draft(fh["plan"], out.df)
    xd = planner._xk(out, 1).to_dict()
    victim = next(i for i in sq.ids if out.df.at[i, "position"] == "MID")
    cands = chip_edit.candidates(out.df, sq, victim, xd)
    assert cands and all(out.df.at[c, "position"] == "MID" and c not in sq.ids for c in cands)
    assert [xd[c] for c in cands] == sorted((xd[c] for c in cands), reverse=True)
    for c in cands[:10]:
        assert sq.check_in(c, victim)[0]
    ok, _ = sq.replace(victim, cands[-1], xd)                    # a swap keeps the squad legal
    assert ok and chip_edit.issues(sq, out.df) == []
    assert victim not in sq.ids and cands[-1] in sq.ids


def test_a_worse_swap_lowers_the_projection_and_auto_lineup_never_hurts(out, fh):
    sq = chip_edit.make_draft(fh["plan"], out.df)
    xd = planner._xk(out, 1).to_dict()
    before = chip_edit.week_points(sq, xd)
    starter = max((i for i in sq.ids if sq.info[i]["order"] <= 11 and out.df.at[i, "position"] == "FWD"), key=lambda i: xd[i])
    worst = chip_edit.candidates(out.df, sq, starter, xd)[-1]
    sq.replace(starter, worst, xd)
    assert chip_edit.week_points(sq, xd) <= before + 1e-9
    mid = chip_edit.week_points(sq, xd)
    chip_edit.auto_lineup(sq, out.df, xd)
    assert chip_edit.week_points(sq, xd) >= mid - 1e-9 and chip_edit.issues(sq, out.df) == []


def test_moves_vs_current_squad(out, fh):
    from tests.fake_env import UT
    sq = chip_edit.make_draft(fh["plan"], out.df)
    moves = chip_edit.moves_vs(sq, UT["squad"], out.df)
    assert all(a in UT["squad"] and b in sq.ids for a, b in moves)


def test_chips_page_has_a_working_editor_for_free_hit_and_wildcard():
    t = AppTest.from_file(SCRIPT, default_timeout=180)
    import tests.fake_env as fake_env
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    t.session_state["squad"].chips_used = []                          # the test squad has played its Wildcard: give it back
    t.session_state["page"] = "🎯 Chips"
    t.run()
    assert not t.exception, t.exception
    keys = {s.key for s in t.selectbox}
    assert {"fh_out", "wc_out", "fh_cap", "wc_cap"} <= keys
    html = " ".join(m.value for m in t.markdown)
    assert "Edit this Free Hit team" in html and "Edit this Wildcard team" in html
    # swap one Free Hit player for a candidate through the page itself
    # swap one Free Hit player through the page itself
    d = t.session_state["chipdraft_fh"]["squad"]
    victim = d.ids[0]
    before = set(d.ids)
    t.selectbox(key="fh_out").set_value(victim).run()
    assert not t.exception, t.exception
    inn = t.selectbox(key="fh_in")
    assert len(inn.options) > 0                                       # there is someone to bring in
    inn.select_index(0).run()
    t.button(key="fh_swapbtn").click().run()
    assert not t.exception, t.exception
    after = set(t.session_state["chipdraft_fh"]["squad"].ids)
    assert len(after - before) == 1 and victim not in after
    t.button(key="fh_reset").click().run()                            # back to the suggestion
    assert victim in set(t.session_state["chipdraft_fh"]["squad"].ids)
