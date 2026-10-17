"""Patch the API client so the app runs against the synthetic world. Imported once, so the world is built once."""
import os
import tempfile

os.environ.setdefault("FPL_NO_PHOTO_CHECK", "1")      # never probe the real photo server from tests

from tests.fake_data import World
from core import api, auth, config as C

W = World(seed=7)
UT = W.user_team()

# an isolated, disposable accounts database for this test process, with one ready-made account
_AUTH_DB = os.path.join(tempfile.mkdtemp(prefix="fpl_auth_test_"), "auth.db")
auth.reset_db_for_tests(_AUTH_DB)
TEST_EMAIL, TEST_PASSWORD = "player@example.com", "testpass123"
try:
    TEST_USER = auth.create_user(TEST_EMAIL, TEST_PASSWORD, C.DEFAULT_TEAM_ID)
except auth.AuthError:
    TEST_USER = auth.get_user_by_email(TEST_EMAIL)

# a second account with no FPL team linked, for the "build a squad from scratch" flow
NOTEAM_EMAIL, NOTEAM_PASSWORD = "noteam@example.com", "testpass123"
try:
    NOTEAM_USER = auth.create_user(NOTEAM_EMAIL, NOTEAM_PASSWORD, None)
except auth.AuthError:
    NOTEAM_USER = auth.get_user_by_email(NOTEAM_EMAIL)


def _summary(pid):
    r = W.players.set_index("id").loc[pid]
    hist = [dict(opponent_team=3, was_home=True, total_points=6, minutes=90, goals_scored=1, assists=0,
                 clean_sheets=0, saves=0, bonus=2)] * 3
    return dict(history=hist, fixtures=[dict(event=8, team_a=5, team_h=int(r.team), is_home=True, difficulty=3)] * 3)


def install():
    api.fetch_bootstrap = W.bootstrap
    api.fetch_fixtures = W.fixtures_json
    api.fetch_live_gw = lambda g: W.live[g]
    api.fetch_entry_history = lambda tid: UT["history"]
    api.fetch_entry_picks = lambda tid, gw: UT["picks"].get(gw)
    api.fetch_entry_transfers = lambda tid: UT["transfers"]
    api.fetch_element_summary = _summary


install()
