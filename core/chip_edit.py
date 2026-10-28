"""Editing a Free Hit / Wildcard team by hand (framework-free): start from the suggested squad, swap players within the budget and the
squad rules, re-pick the XI and captain, and score the result. Built on core.squad.Squad so the rules are the ones the Squad tab uses."""
from __future__ import annotations

import copy

from . import ai_manager
from .lineup import best_lineup, lineup_points
from .squad import Squad


def make_draft(plan, players) -> Squad:
    """A Squad holding a chip plan (core.optimizer.Plan). Everyone is bought at today's price (a chip squad is a fresh purchase), and the
    bank is what is left of the plan's budget (your bank plus what your current squad would sell for)."""
    ids = [int(i) for i in plan.ids]
    selling = {i: float(players.at[i, "now_cost"]) for i in ids}
    s = Squad(ids=list(ids), info=copy.deepcopy(plan.info), selling=selling, bank=round(float(plan.budget) - sum(selling.values()), 1),
              baseline_ids=list(ids))
    s.attach(players)
    s.save_snapshot()
    return s


def candidates(players, squad: Squad, out_id: int, xp: dict, limit: int = 80) -> list:
    """Players who can replace `out_id`: same position, not already in the squad, affordable, within the three-per-club limit.
    Best expected points first."""
    pos = players.at[out_id, "position"]
    pool = players.index[(players["position"] == pos) & ~players.index.isin(squad.ids)]
    ok = [int(i) for i in pool if squad.check_in(int(i), out_id)[0]]
    return sorted(ok, key=lambda i: -xp.get(i, 0.0))[:limit]


def auto_lineup(squad: Squad, players, xp: dict) -> None:
    """The best legal XI, bench order and captain for the squad as it is now."""
    squad.info = best_lineup(list(squad.ids), players["position"].to_dict(), xp)


def week_points(squad: Squad, xp: dict) -> float:
    """Projected points for one gameweek with the lineup as it stands now (XI + the captain counted twice)."""
    return lineup_points(squad.info, xp)


def issues(squad: Squad, players) -> list:
    """Every rule the squad breaks (empty = a legal squad and lineup)."""
    bad = ai_manager.audit_squad(squad.ids, players, squad.bank)
    return bad or ai_manager.audit_lineup(squad.info, squad.ids, players)


def moves_vs(squad: Squad, current_ids, players) -> list:
    """[(out_id, in_id)] pairs describing how the edited squad differs from your current squad (same position paired)."""
    from .planner import _pair_changes
    gone = [i for i in current_ids if i not in squad.ids]
    came = [i for i in squad.ids if i not in set(current_ids)]
    return _pair_changes(players, gone, came)
