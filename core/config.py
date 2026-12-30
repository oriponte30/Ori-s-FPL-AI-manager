"""Constants shared by every module. Tweak model behaviour here, not deep in the code."""
import os

API = "https://fantasy.premierleague.com/api"
USER_AGENT = "Mozilla/5.0 (compatible; FPL-AI-Manager/3.0)"

# ---- Positions -------------------------------------------------------------
POS_BY_TYPE = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
POS_RANK = {"GKP": 1, "DEF": 2, "MID": 3, "FWD": 4}
POS_REQUIRED = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}
POS_XI_LIMITS = {"GKP": (1, 1), "DEF": (3, 5), "MID": (2, 5), "FWD": (1, 3)}
SQUAD_SIZE = 15

# ---- Season rules ----------------------------------------------------------
CHIP_SPLIT_GW = 19          # first chip set must be used by the GW19 deadline; second set opens at GW20
MAX_FREE_TRANSFERS = 5
HIT_COST = 4
CLUB_LIMIT = 3
CHIP_CODES = {"wildcard": "WC", "freehit": "FH", "3xc": "TC", "bboost": "BB"}
CHIP_NAMES = {"WC": "Wildcard", "FH": "Free Hit", "TC": "Triple Captain", "BB": "Bench Boost"}

# ---- FPL scoring (points per event) ---------------------------------------
GOAL_PTS = {"GKP": 10, "DEF": 6, "MID": 5, "FWD": 4}
CS_PTS = {"GKP": 4, "DEF": 4, "MID": 1, "FWD": 0}
ASSIST_PTS = 3
DC_PTS = 2
DC_THRESHOLD = {"GKP": 999, "DEF": 10, "MID": 12, "FWD": 12}   # CBIT for DEF, CBIRT for MID/FWD

# ---- Model knobs -----------------------------------------------------------
HORIZON_MAX = 6              # how many gameweeks ahead xP is computed
DEFAULT_HORIZON = 3          # gameweeks the optimiser plans over
HORIZON_DECAY = 0.7          # a gameweek further away counts 70% of the one before
DEFAULT_HALF_LIFE = 6.0      # recent-form memory: a match this many GWs ago counts half as much
FINISHING_WEIGHT = 0.25      # share of a player's goal/assist rate taken from real output (rest = xG/xA)
HIST_DECAY = 0.7             # each older season counts 70% of the one after it
PAST_FETCH_MAX = 160         # at most this many players' past seasons are downloaded from the API (cached for good)
TEAM_PRIOR_GAMES = 5.0       # strength of the FPL-rating prior when estimating team attack/defence
FALLBACK_HOME_GOALS = 1.50
FALLBACK_AWAY_GOALS = 1.20

# ---- Opponent strength: expected goals (xG) / expected goals conceded (xGC) -------------------------------
TEAM_XG_WEIGHT = 0.5         # share of each past match's "goals" taken from the match's xG (rest = real goals)
HIST_TEAM_DEF_WEIGHT = 0.30  # max weight of past-season goals/xG conceded in a team's defensive prior (fades as games pile up)
DIFF_SCALE = 1.55            # opponent 55% stingier / leakier than average = difficulty 1 / 5 on the 1-5 scale
MID_ATT_SHARE_MIN = 0.60     # a midfielder's difficulty is at least 60% "opponent defence" (rest = opponent attack)
MID_ATT_REF = 0.35           # goals+assists per 90 at which a midfielder counts as a pure attacker

# ---- Finishing / creativity luck (goals vs xG, assists vs xA) ------------------------------------------------
LUCK_MIN_MINUTES = 360       # need this many minutes this season before a gap to xG/xA is judged
LUCK_GOAL_ABS = 1.5          # goals - xG beyond this (and the ratio below) = extreme
LUCK_GOAL_RATIO_HI, LUCK_GOAL_RATIO_LO = 1.30, 0.75
LUCK_ASSIST_ABS = 1.2        # assists - xA beyond this (and the ratio below) = extreme
LUCK_ASSIST_RATIO_HI, LUCK_ASSIST_RATIO_LO = 1.35, 0.70
HIST_MIN_XG = 3.0            # past seasons need this much (decay-weighted) xG/xA before they can confirm a skill
PROVEN_RATIO, POOR_RATIO = 1.12, 0.88      # past goals / xG at or beyond these = proven finisher / proven poor
FW_DEFAULT = FINISHING_WEIGHT              # how much real output (vs xG) counts normally
FW_PROVEN_HOT = 0.70         # hot now AND hot in past seasons: it's skill, trust the real goals
FW_HOT_UNPROVEN = 0.08       # hot now but never before: a purple patch, almost ignore the surplus
FW_HOT_UNKNOWN = 0.12        # hot now, no past data to check: be cautious
FW_PROVEN = 0.45             # a known above-average finisher (not extreme right now)
FW_POOR = 0.35               # a known below-average finisher (not extreme right now)
FW_REBOUND = 0.0             # cold but cheap for his position: bank on a rebound (pure xG)
FW_COLD_PRICEY = 0.65        # cold and not cheap: believe the poor output
CHEAP_PCT, ASSIST_CONV_CLIP = 0.40, (0.80, 1.25)   # "cheap for his position" percentile; team-finishing multiplier on xA
TEAM_CONV_PRIOR = 6.0        # shrinkage (in xG) of a team's goals/xG conversion ratio toward 1

# ---- Set pieces (extra goals/assists per 90 for designated takers; the API has no team penalty counts) ---
SP_PEN = {1: 0.075, 2: 0.020, 3: 0.008}    # penalties: first / second / third choice (goals per 90)
SP_CORNER = {1: 0.030, 2: 0.012}           # corners & indirect free kicks (assists per 90)
SP_DFK = {1: 0.012, 2: 0.004}              # direct free kicks (goals per 90; plus a smaller assist share)
SP_LEARN_MATCHES = 8.0       # matches of data after which a taker's own numbers already reflect the duty

# ---- Reliability (human preference for players who actually play) -----------------------------------------
RISK_AVERSION = 0.15         # xP haircut = RISK_AVERSION * (points if he plays)^2 * p(1-p)  (rotation risk)
MONEY_VALUE = 0.05           # xP per GBP m of unspent squad money in the optimiser (cheaper wins ties)

# ---- Optimiser strategies: (bench weight, max bench price in GBP m) --------
STRATEGY_PARAMS = {
    "Greedy": (0.0, 18.5),
    "Hybrid": (0.05, 20.5),
    "Balanced": (0.15, 23.5),
    "Free Hit Mode": (0.0, 17.5),
}

# ---- Roll-vs-Transfer gatekeeper (core/decision.py) --------------------------------------------------
GATE_HORIZON = 4              # gameweeks compared: current squad vs proposed squad
GATE_DECAY = 0.9              # a gameweek further away counts 90% of the one before (forecast uncertainty)
GATE_BENCH_WEIGHT = 0.05      # bench points count a little (injury cover) when valuing a squad
GATE_FLEX_BASE = 1.75         # xP value of arriving next week with 2 free transfers instead of 1
GATE_FLEX_GAMMA = 0.6         # each further banked free transfer is worth 60% of the previous one
GATE_MIN_GAIN = 2.0           # "good enough" threshold: net gain (after hits) below this -> roll
GATE_NOISE_FLOOR = 0.3        # smaller threshold when the free transfer would be lost anyway (bank already full)
GATE_HIT_RISK = 1.0           # extra xP a paid-for (-4) transfer must clear on top of the threshold
GATE_DEFER_REALISATION = 0.5  # share of a delayed plan's value counted as certain (news, prices and plans change)
GATE_DEFER_RISK = 0.3         # xP lost per delayed transfer (price rises, injuries to the target)
GATE_GREEN_FDR = 2            # immediate fixture at or below this = "green": don't sell
GATE_RED_FDR = 4              # immediate fixture at or above this = "red": don't buy
GATE_CAP_RANK = 6             # a replacement ranked this high on next-GW xP counts as a captaincy option
GATE_CAP_FLOOR = 5.5          # ...and must project at least this many points
GATE_LOOKAHEAD = 3            # how many gameweeks beyond the next one are scanned for blank / double gameweeks
GATE_BGW_AMP = 2.0            # flexibility multiplier added by a full-strength blank gameweek
GATE_DGW_AMP = 1.5            # ...and by a full-strength double gameweek
GATE_SCHEDULE_DECAY = 0.5     # exp(-0.5 per week of distance): the nearer the event, the more a spare FT is worth
GATE_MULT_CAP = 4.0
GATE_HARD_PFDR = 3.7          # position-aware difficulty (1-5) at or above this = a hard fixture: wait before buying
GATE_EASY_PFDR = 2.3          # ...at or below this = an easy fixture: don't sell
GATE_DIP_RATIO = 0.72         # a target whose GW1 xP is under this share of his GW2-3 average is "dipping": wait
GATE_DIP_MIN_XP = 3.0         # ...if he's a real option (his GW2-3 average is at least this)

# ---- "Beat the AI" virtual manager (core/ai_manager.py) ----------------------------------------------------
AI_STRATEGY = "Balanced"
AI_PLAN_HORIZON = 3
AI_START_BUDGET = 100.0
AI_LEAD_HOURS = 30            # the weekly job only (re)decides inside this window before a deadline
AI_PROOF_FIRST_GW = 19
BOT_LEAGUE_START_GW = 19  # Bot League: fresh fair start, flagship history unchanged        # hash-commitment chain starts here; earlier weeks have no locks
AI_PROOF_ALERT_HOURS = 1      # log a loud alert if no lock exists this close to a deadline
# Chip fires when its projected gain reaches a bar that falls from the first to the second number as the window's
# last gameweek (GW19 / GW38) approaches; it must also be (about) the best week in the visible look-ahead.
AI_CHIP_BARS = {"TC": (9.0, 5.0), "BB": (16.0, 8.0), "FH": (22.0, 12.0), "WC": (14.0, 7.0)}
AI_CHIP_RAMP_WEEKS = 10       # bar is at its high value with >= this many gameweeks left in the chip window
AI_BIG_DGW_TEAMS = 4          # a gameweek where this many clubs play twice counts as a real double gameweek
AI_BIG_BGW_TEAMS = 3          # ...and this many clubs blanking counts as a real blank gameweek
AI_CHIP_NEAR_BEST = 0.97      # fire only if this week's gain >= 97% of the best look-ahead week

# ---- App -------------------------------------------------------------------
CACHE_SECONDS = 600
LIVE_CACHE_SECONDS = 3600
DEFAULT_TEAM_ID = os.environ.get("FPL_DEFAULT_TEAM_ID", "2783195")

# ---- Images (edit here if FPL changes its image hosting) --------------------------------------------
# Several face URLs are layered; whichever exists is shown (a failed image simply stays invisible).
FACE_URLS = [
    "https://resources.premierleague.com/premierleague26/photos/players/110x140/{code}.png",
    "https://resources.premierleague.com/premierleague25/photos/players/110x140/{code}.png",
    "https://resources.premierleague.com/premierleague/photos/players/110x140/p{code}.png",
]
SHIRT_URL = "https://fantasy.premierleague.com/dist/img/shirts/standard/shirt_{code}{gk}-66.webp"

# ---- Chip planner (Chips page) ------------------------------------------------------------------------------------
FH_VS_NORMAL_BARS = (14.0, 8.0)   # Free Hit must beat the BEST normal week (free transfers, hits counted) by this many xP:
                                  # (many gameweeks left, few gameweeks left). Keeps it from being "recommended" every week.
WC_HORIZON = 6                    # a Wildcard squad is built for this many gameweeks ahead...
WC_DECAY = 0.9                    # ...with a later gameweek counting 90% of the one before (a normal week uses 70%)
WC_VS_NORMAL_BARS = (28.0, 14.0)  # extra plan-score a Wildcard must add over the best normal moves to be worth it now (many / few weeks left)
