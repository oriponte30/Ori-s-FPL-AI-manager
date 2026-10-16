# Ori's Elite AI FPL Manager (v3)

Streamlit app: load your FPL team, see expected points (xP) for every player, and let an optimiser suggest
transfers, chips and captaincy.

```
pip install -r requirements.txt
streamlit run app.py
```

## Layout
| Path | What |
|---|---|
| `app.py` | Entry point: sidebar, routing between pages |
| `core/` | Framework-free logic (unit-tested): `api`, `model` (xP), `optimizer`, `lineup`, `squad`, `team`, `history`, `pipeline`, `decision` (Roll-vs-Transfer gatekeeper), `auth` (accounts), `config` |
| `ui/` | Streamlit layer: `styles` (CSS), `components` (cards, pitch), `pages`, `auth_pages` (login/signup, account panel), `actions` (callbacks), `data` (caching) |
| `tests/` | `test_core.py`, `test_app.py` (end-to-end with a synthetic FPL world, no internet needed) |

Run tests: `pip install -r requirements-dev.txt && pytest`.
Run the app offline against the synthetic world: `streamlit run tests/run_fake_app.py`.

## Configuration
* **Default team ID**: env var `FPL_DEFAULT_TEAM_ID` (falls back to 2783195). Signed-in accounts link their own team instead
  (see "Accounts" below).
* **Past seasons**: put `cleaned_players*.csv` files next to `app.py` (or in `./data`). Include the season in the file name
  (e.g. `cleaned_players_2024-25.csv`); newer seasons count more (each older season × 0.7). Optional.
* **Images**: `FACE_URLS` and `SHIRT_URL` in `core/config.py`. If FPL changes its image hosting, edit them there.
  Faces fall back to a silhouette automatically.
* **Model knobs**: `core/config.py` (half-life, horizon decay, finishing weight, strategies…). The recent-form half-life is
  also adjustable in the sidebar.
* **Accounts database**: env var `DATABASE_URL` (Postgres connection string) in production, or `FPL_AUTH_DB` to override the
  local SQLite file path. See "Accounts" below.

## Accounts
Everyone signs in with an email + password before they can use the app; each account remembers one FPL team ID, so nobody
has to type it in every session. The account panel (sidebar, once signed in) lets you change or remove the linked team,
or log out.

* **No FPL account yet?** A signed-in account with no team ID linked gets a "🏗️ Build a team here" button instead of the
  usual squad. It starts an empty 15-slot draft (£100.0m budget, no real FPL team required): fill each ➕ slot from the
  market by hand, or click "🤖 Auto-build with AI" to have the optimiser draft the rest (or all of it) within budget,
  keeping anything already picked. Once all 15 slots are filled it behaves like a normal loaded squad — My Squad, the
  AI Lab, transfers — except there's nothing to sync back to the real FPL site (`core/squad.py: Squad.new_draft`).
* **Forgot your password?** There is no email service, so every account gets a one-time **recovery code** at sign-up
  (shown once, stored only as a salted hash). The login screen's "Forgot password" tab takes email + recovery code + a new
  password, resets it and issues a fresh code. Accounts that predate this get one from the sidebar:
  account panel -> "Password & recovery" -> "Generate new recovery code". That panel also has Change password, and
  "Delete account" (asks for the password). Older databases are upgraded automatically (two nullable columns are added).
* **Passwords** are never stored — only a salted PBKDF2-SHA256 hash (120,000 rounds, Python's stdlib `hashlib`, no extra
  dependency). A login failure always shows the same generic "Incorrect email or password" message, so a wrong guess can't
  reveal whether an email exists.
* **Storage** is SQLite by default (`fpl_auth.db`, created automatically next to `app.py`) — nothing to set up locally.
  Set the `DATABASE_URL` environment variable to a Postgres connection string
  (`postgresql://user:pass@host/dbname`) and the app switches to Postgres with **no code changes**. Do this before a real
  multi-user deployment: most free hosts wipe their filesystem on every redeploy, which would delete a SQLite file (and
  every account in it) along with it; Postgres persists properly and handles concurrent users. A free Postgres database
  (e.g. Supabase, Neon, Railway) is enough to start.
* **`fpl_auth.db` is gitignored** — don't commit it (it holds real users' password hashes once the app is live).
* Local dev needs nothing extra. A Postgres deployment additionally needs `psycopg2-binary` (commented out in
  `requirements.txt` — uncomment it, or `pip install psycopg2-binary`, only when `DATABASE_URL` is set).

## How xP works
For every player, every upcoming gameweek and every fixture (double gameweeks are summed, blanks are 0):
1. **Form with gradual recency** – each past gameweek is weighted by `0.5^(age/half_life)` (default half-life 6 GWs), so the
   whole season counts but recent matches count progressively more. Rates are shrunk towards a price-based prior and
   past-season data when a player has few minutes.
2. **Minutes** – chance of playing from news/status (return dates parsed), recent starts, injury gaps, rotation risk in DGWs.
3. **Team strength** – a Maher-style attack/defence model fitted on real results. Each match's "goals" are a blend of real goals
   and the match's **xG** (`TEAM_XG_WEIGHT`), so a stingy defence or sharp attack is recognised by chances, not just luck. The
   defensive prior also uses the club's **goals/xGC conceded in past seasons** (fading as this season's games pile up).
4. **Position-aware fixture difficulty** – for GKs/defenders a hard match is an opponent with a strong *attack*; for forwards and
   attacking midfielders (blend by how attacking the mid is) a hard match is an opponent with a strong *defence*. Shown as a 1–5
   tag on every card and used by the gatekeeper. A player's own club defence affects defenders/GKs only, never MID/FWD.
5. **Goals/assists: skill or luck?** Goals far above xG are trusted only if past seasons confirm the player always outscores xG
   (otherwise taken with limited weight); goals far below xG make a *cheap* player a rebound differential (pure xG) but a
   pricey player is believed. Assists use the same rules and are scaled by how well the team converts its chances.
6. **Set pieces** – penalties > corners > free kicks, modest, scaled by the club's attack and fading as the taker's own data grows.
7. **Reliability** – a rotation-risk haircut (`RISK_AVERSION`) so a nailed-on player beats a coin-flip starter; the optimiser also
   values unspent money slightly (`MONEY_VALUE`), so between equal defenders it picks the cheaper one.
8. **Event expectations** – goals, assists, clean sheets, goals conceded, saves (exact Poisson expectations), bonus,
   defensive contributions, cards/misc, each at FPL's points values.
9. Early in the season it blends with FPL's own `ep_next`.

The optimiser (`scipy.optimize.milp`) maximises a planning-horizon score (default 3 GWs, 0.7 decay), counts −4 hits, respects
budget (real selling prices), ≤3 per club, formations and your locks, and supports Wildcard, Free Hit (simulation),
Triple Captain and Bench Boost.

## Roll-vs-Transfer gatekeeper (`core/decision.py`)
After the optimiser proposes transfers, `evaluate_transfer_decision(current_squad, proposed_squad, available_ft, players=...)`
decides whether to **Execute** (all or only some of them) or **Roll** the free transfer, and explains why.

```python
from core.decision import evaluate_transfer_decision, GateParams
d = evaluate_transfer_decision(squad, plan, free_transfers, players=out.df, next_gw=out.next_gw)
d.execute, d.action      # True/False, "Execute"/"Roll"
d.reason                 # explanation (markdown);  `execute, why = d` also works
d.transfers, d.deferred  # what to do now / what to hold back
```

What it weighs (all tunable in `core/config.py`, the AI Lab "Roll-vs-Transfer engine" panel, or `GateParams`):
1. **Multi-gameweek xP** – best XI + captain re-picked every week over the next 4 GWs (slightly discounted), current vs proposed squad.
2. **Hits and partial execution** – every subset of the proposed transfers is tested; each transfer beyond your free ones costs 4 points
   (plus a 1 xP safety margin), so "just the priority transfer, no hit" is compared with "all of them, −8".
3. **Flexibility value** – keeping a free transfer is worth `GATE_FLEX_BASE` (1.75 xP) with diminishing returns for each further one,
   or the plan-specific value of doing the rest next week without a hit, whichever is larger.
4. **Good-enough threshold** – if the best move nets less than `GATE_MIN_GAIN` (2.0 xP) the squad is kept. The bar relaxes when your
   free-transfer bank is already full (a transfer would be wasted anyway).
5. **Fixture timing (wait a week)** – using the position-aware difficulty: no selling a fit player with an easy next fixture unless
   the replacement is a premium captaincy option; no buying a player who has a blank, a hard fixture for his position, or an xP
   dip this week unless he still scores about as much as the player he replaces or that player can't play. The explanation says
   "wait a week for X … buy him for GWn instead" and the free transfer is banked. Rolling is credited with the deferred purchase.
6. **Structural shifts and BGW/DGW** – combos where one move only pays because it funds another are flagged; blank or double
   gameweeks in the next 2–4 weeks multiply the value of a banked transfer (growing exponentially as they get closer, scaled by
   how many of your starters are affected).
Chips: Wildcard / Free Hit bypass the gate; Triple Captain / Bench Boost are valued in the current week.

## Deploying
Streamlit Community Cloud / any host: push this folder, set the main file to `app.py`. The FPL API is public; the model is
cached for 10 minutes and shared across users. For more than a handful of users, set `DATABASE_URL` to a Postgres database
first (see "Accounts" above) — without it, accounts live in a local SQLite file that most free hosts erase on redeploy.

## Known limitations
* The FPL API has no per-team penalty or corner counts, so the set-piece environment is proxied by club attack strength.
* Past-season stats come from each player's `element-summary` (≈160 shortlisted players, fetched once and cached); a failure just falls back to this season's data.
* Free-transfer count is estimated from history (editable in the sidebar).
* Face-image URL for the current season is a best guess; adjust `FACE_URLS` if photos don't show.
* The defensive-contribution field name in FPL's live API is assumed; the model falls back gracefully if absent.
