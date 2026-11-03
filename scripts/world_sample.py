"""Grow the random sample of FPL managers used to estimate the AI's world rank. Safe to run any time; exits 0 when there's nothing to do."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import ai_store, api, model, worldrank  # noqa: E402


def main(max_new: int = 2000) -> int:
    ai_store.init_tables()
    weeks = ai_store.all_weeks()
    if not weeks:
        print("The AI has no squads yet; nothing to compare.")
        return 0
    boot = api.fetch_bootstrap()
    _, _, finished = model.parse_events(boot)
    start = min(weeks)
    done = [g for g in finished if g >= start]
    if not done:
        print("No finished gameweek since the AI started.")
        return 0
    res = worldrank.collect(start, max(done), int(boot.get("total_players") or 0), max_new=max_new, budget_s=600, workers=10)
    print(f"world sample GW{start}-GW{max(done)}: {res}")
    return 0


if __name__ == "__main__":
    sys.exit(main(int(os.environ.get("WORLD_SAMPLE_SIZE", "2000"))))
