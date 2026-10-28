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


def _btn(t, label_part):
    return next(b for b in t.button if label_part in b.label)


def test_chip_team_is_edited_like_my_squad():
    t = AppTest.from_file(SCRIPT, default_timeout=180)
    import tests.fake_env as fake_env
    t.session_state["user"] = fake_env.TEST_USER
    t.run()
    t.session_state["squad"].chips_used = []                          # the test squad has played its Wildcard: give it back
    real = t.session_state["squad"]
    t.session_state["page"] = "🎯 Chips"
    t.run()
    assert not t.exception, t.exception
    assert not list(t.selectbox) or all(not s.key or not s.key.startswith(("fh_", "wc_")) for s in t.selectbox)   # no selectbox editor
    assert "Edit this Free Hit team" in " ".join(b.label for b in t.button)
    d = t.session_state["chipdraft_fh"]["squad"]
    pid = next(i for i in d.ids if d.info[i]["order"] <= 11 and i not in (j for j in d.info if d.info[j]["is_cap"]))
    before = set(d.ids)
    t.button(key=f"cbtn_fhe_{pid}").click().run()                     # tap a player: the profile opens on the chip team
    assert not t.exception, t.exception
    assert t.session_state["squad"] is d and t.session_state["selected"] == pid
    _btn(t, "Transfer out").click().run()
    assert not t.exception, t.exception
    assert pid not in t.session_state["squad"].ids and t.session_state["squad"].vacancies
    assert any("Done" in b.label for b in t.button)                    # still on the edit screen, empty slot on the pitch
    t.button(key=f"cbtn_pitch_slot{t.session_state['squad'].vacancies[0]['order']}").click().run()
    assert not t.exception, t.exception
    assert t.session_state["view"] == "market"
    mk = next(k for k in (b.key for b in t.button if b.key and b.key.startswith("cbtn_mkt_")))
    t.button(key=mk).click().run()
    assert not t.exception, t.exception
    _btn(t, "Sign").click().run()
    assert not t.exception, t.exception
    new = set(t.session_state["squad"].ids)
    assert len(new) == 15 and len(new - before) == 1 and pid not in new
    _btn(t, "Done").click().run()                                      # the real squad comes back
    assert not t.exception, t.exception
    assert t.session_state["squad"] is real and not t.session_state["chip_edit"]
    assert set(t.session_state["chipdraft_fh"]["squad"].ids) == new   # the edit is kept on the Chips tab
    _btn(t, "Back to the suggestion").click().run()
    assert pid in set(t.session_state["chipdraft_fh"]["squad"].ids)
