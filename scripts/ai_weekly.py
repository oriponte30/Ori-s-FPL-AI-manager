"""Weekly job for the Beat-the-AI league. Run from GitHub Actions (see .github/workflows/ai_weekly.yml) or by hand:

    DATABASE_URL=postgresql://... python scripts/ai_weekly.py

It scores finished gameweeks and (inside the last ~30h before a deadline) refreshes the AI's decision for the next one.
Safe to run as often as you like.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import ai_runner, pipeline  # noqa: E402


def main() -> int:
    if not os.environ.get("DATABASE_URL") and "--allow-sqlite" not in sys.argv:
        print("DATABASE_URL is not set: the AI's history would be written to a throwaway local file. "
              "Set the DATABASE_URL secret (the same Postgres database the app uses), or pass --allow-sqlite.")
        return 1
    out = pipeline.load_model()
    for line in ai_runner.run_cycle(out):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
