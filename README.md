# Ori's AI FPL manager (v3)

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
| `core/planner.py` | Fixture grid, chip signals, price watch (used by `ui/planner_pages.py`) |
| `scripts/` | `ai_weekly.py`: the Beat-the-AI weekly job |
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

## 🏆 Beat the AI (virtual manager league)
A virtual manager plays the real rules and is scored with real FPL points; every account with a linked team ID is compared
with it over the same gameweeks (page "🏆 Beat the AI").

* **Rules it follows** (`core/ai_manager.py`, audited before every save): fresh £100.0m squad (2/5/5/3, ≤3 per club), 1 free
  transfer a week banked up to 5, −4 per extra transfer, selling price = half of any rise, Wildcard / Free Hit / Triple Captain /
  Bench Boost once each per half-season (second set opens at GW20), Free Hit squads revert, WC/FH weeks don't use or add a transfer.
* **Weekly move** = the app's optimiser + Roll-vs-Transfer gatekeeper (the same engine as the AI Lab).
* **Chip timing**: each chip fires when its projected gain clears a bar (`AI_CHIP_BARS` in `core/config.py`) that falls as the
  half-season's last gameweek (GW19 / GW38) nears, and only if this week is (about) the best of the visible look-ahead —
  so Triple Captain waits for a double gameweek, Free Hit for a blank. When there are as many chips left as weeks left, it plays them.
* **Scoring** (`core/scoring.py`): captain / vice, Triple Captain, Bench Boost, automatic substitutions (formation-safe), hits.
* **Weekly job**: `scripts/ai_weekly.py`, run hourly by `.github/workflows/ai_weekly.yml`. It scores finished gameweeks and,
  inside the last 30h before a deadline, (re)decides the next one; after the deadline nothing can change. It needs the
  `DATABASE_URL` repository secret (same Postgres as the app). If the job is missed, the page itself runs one cycle when someone
  opens it (at most every 10 min), and missed gameweeks roll the squad forward like a manager who didn't log in.

### Proof engine (hash commitments, from GW19)

The AI manager's picks stay hidden until the gameweek deadline, like a real manager's. Before the deadline, when a decision is finalised inside the lead window, the weekly job seals it in `proof_locks` (`core/proof.py`, storage in `core/ai_store.py`) and the commitment is logged:

`commitment = SHA-256(salt + "\n" + canonical record + "\n" + previous commitment)`

- The canonical record binds the squad, played ids (Free Hit included), XI and bench order, captain, vice, chip, transfers, hit, free transfers before/after, bank and buy prices. The salt is random per lock and stays sealed until the deadline, so the published commitment alone reveals nothing about the picks.
- If the decision changes before the deadline, a new version row is added; every version stays visible and only the latest pre-deadline version is binding. Locks are insert-only: they are never updated or deleted (`clear_all` deliberately does not touch them); the only change ever made is marking a lock revealed, once, at or after its deadline.
- At the deadline the salt and record are revealed and anyone can recompute the commitment and check it matches. Commitments chain across gameweeks, so rewriting an old week breaks the chain. A week with no lock is reported as a gap in the chain, never backdated.
- History before GW19 (including GW8-17) has no commitments and is shown as before; the hash chain starts at GW19. Tests: `tests/test_proof.py` (engine) and `tests/test_proof_public.py` (public gating and internal hiding).

### Public proof page (no sign-in)

Add `?proof=1` to the app address for the public, shareable proof page -- no account needed. Before a deadline it shows only the binding commitment hash, when it was locked, the reveal countdown and the revealed history; the picks, salt and record are never sent to the page before the deadline. At the deadline the squad, XI, bench order, captain, vice, transfers and chip are revealed with the salt and canonical record, verification is recomputed live, and the hash chain across gameweeks is checked from the published hashes. The page also offers a JSON download of exactly that public data (sealed data excluded before the deadline) and shows GW8-17 as normal season history with detailed points (hash commitments start at GW19). The internal Beat-the-AI page hides the next gameweek's picks the same way, even for signed-in users: locked status, hash and reveal time only, until the deadline.

## More features
* **Stay signed in**: logging in sets a 30-day cookie holding a random token (only its SHA-256 hash is stored in the database,
  table `sessions`). Refreshing the page signs you straight back in; logging out, changing your password, resetting it or
  deleting the account revokes the tokens. If the browser blocks cookies the app just asks for a login after a refresh.
* **Login lockout**: 5 wrong passwords (or wrong recovery codes) for the same email lock further guesses for 15 minutes
  (table `auth_attempts`, shared by every server process). The error message never says whether the email exists.
* **📅 Fixtures** (`core/planner.py`): colour-coded difficulty grid for every club, easiest run first, double gameweeks outlined
  and blanks marked. **🎯 Chips**: per upcoming gameweek, what Triple Captain / Bench Boost would add for *your* squad and how many
  starters a Free Hit would repair, plus known double / blank gameweeks further ahead. **💰 Prices**: a rough rise / fall
  watch from this gameweek's net transfers relative to ownership (FPL's real formula is secret, so it is a hint only).
* **📝 Moves checklist** (My Squad): the transfers, chip, captain, XI and bench to copy onto the official FPL site, with a link to
  its transfers page. The app never writes to your FPL team.
* **Tests in CI**: `.github/workflows/tests.yml` runs `pytest` on every push and pull request.

## Newer pages and tools

- **Squad tab**: captain picker (best 5 options, one-click "Make captain"), squad-health banner (injuries, rotation risk, blank gameweeks), share-your-team image.
- **🗓️ Plan**: multi-week transfer planner (suggest a plan, edit it by hand, save it; saved plans reload on your next visit).
- **📅 Season**: your season so far, transfer audit, captaincy audit, and a mini-league spy comparing your captain and squad with your rivals.
- **Player database**: pick 2-4 players for a side-by-side comparison.
- **Beat the AI**: a "How accurate is the model?" report card.
- **🌙 Dark mode** toggle at the top of the sidebar.

### Deadline alerts by email or WhatsApp

Each user switches them on in **Account, Deadline alerts**: one box, where they type an email address (it starts as their account
email) or a phone number (the alerts then arrive on WhatsApp). They get a welcome message with what to expect, a "send a test"
button, and a switch-off button. About 24 hours and 3 hours before each deadline they get a short message: transfers or roll,
captain, injury news.

Setup (the sender settings are the same secrets the sign-in codes use, see the last section):

1. **Email**: add `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` (Gmail: use an "App password").
2. **WhatsApp** (optional): a Twilio account with `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_WHATSAPP_FROM`
   (`+14155238886` is Twilio's free sandbox number). With the sandbox, every phone first sends the sandbox's "join <words>" message
   to that number once. A production sender needs Meta's approval of the message template.
3. Put the same values (and `DATABASE_URL`, optionally `APP_URL`) in GitHub, Settings, Secrets and variables, Actions.

`.github/workflows/alerts.yml` runs hourly and sends once per user, per kind, per gameweek. A channel that isn't configured is
simply skipped, so email-only works fine.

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

## Sign in with a phone number or a one-time code

Accounts can have an optional phone number, and you can log in with either the email or the number. "Send me a code"
(email or text) is switched on by adding settings to Streamlit **Secrets** (they are also read as environment variables):

```toml
# Email codes (e.g. Gmail: create an "App password" in your Google account)
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = "587"
SMTP_USER = "you@gmail.com"
SMTP_PASSWORD = "your-app-password"

# Text-message codes (a Twilio account; texting costs a little per message)
TWILIO_ACCOUNT_SID = "AC..."
TWILIO_AUTH_TOKEN = "..."
TWILIO_FROM = "+1555..."
```

Without them the code option is hidden and everything else works as before. Numbers typed like `054 123 4567` are read as
Israeli by default (`FPL_DEFAULT_COUNTRY_CODE` changes that).

### Accurate rank (Phase 3)

Two labelled numbers, shown on the public proof page and the internal AI page (`ui/rank_display.py`):

- **Fair since-GW8 estimate** (`core/worldrank.py`): manager IDs drawn uniformly, stratified across the ID range, each scored over exactly the AI's gameweeks. Not-found IDs are excluded (never stored/counted as 0 points), partial-window managers are excluded from the headline cohort, and the result carries a Wilson 95% interval, percentile, sample size, found/attempted coverage and the sampled points distribution.
- **Overall-league band** (`core/overall_rank.py`): binary/interpolation search of FPL's public Overall league standings (league 314, 50/page) for the AI's points total, with the exact tied rank range. This is exact only as a *from-GW1* total and is labelled as context, not the AI's rank, because the AI started in GW8. Requests are sequential, spaced, budgeted and cached for an hour in the UI; any standings failure falls back to the sampled estimate alone.
