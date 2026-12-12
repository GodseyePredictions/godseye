# Soccer engine build plan

The order of work for `model/soccer/`. Read `SPEC.md` (the design) and the platform rules in the root `CLAUDE.md` before
any phase. Work one phase at a time, top to bottom. A phase is done only when its checks pass; then tick it here, commit,
and start the next. Stop and report to the owner when a phase says so, when a data source cannot supply what the phase
needs, or when a check fails twice.

Rules that hold in every phase:

- **Standalone.** Import nothing from `model/*.py`, `model/nfl/`, `model/nba/` or `model/nhl/`. Only `model/common/` is shared.
  NHL is the pattern to copy for layout, naming, config and tests (`model/nhl/`).
- **Odds never make a pick.** No price feeds a probability or a pick. Prices confirm a rung is listed, keep a slip in its
  price range and say what a slip pays. Slips are ranked by the model's chance alone.
- **Point-in-time.** Every feature for a match uses only rows with `known_at` before kick-off (`store.before`).
- **Every threshold in `config.yaml`.** Nothing hard-coded.
- **Tests for all maths.** `python3 -m pytest soccer/tests` and `python3 -m pytest nhl/tests` both pass before every commit.
- **Say what is missing.** If a source cannot supply something, record it in the README's "Gaps" list. Never substitute silently.
- **Leagues:** Premier League, La Liga, Bundesliga, Serie A, Ligue 1. Cups and Europe are intel only (fatigue, rotation,
  minutes): no tickets on them (`competitions.ticket_competitions`).

## Owner decisions (1 December 2026)

- Scorer and score-or-assist legs: the algorithm decides. One joins an SGP when it clears the floor and the simulation
  shows it lifts the slip's chance; otherwise it goes on its own slip.
- Pick timing: picks set early, a team-news check 90 minutes before kick-off, and a final automatic pass when the
  official XI publishes (usually 60 to 75 minutes before kick-off).
- Prop format: bet365 milestone rungs (1+, 2+, 3+), same as the NFL ladders. Only rungs the book lists.
- Budget: lean. Free sources first (ESPN, Understat, football-data.co.uk, ClubElo), bet365 prices by hand-entered CSV.
  Show the owner the cost before adding anything paid.
- Offsides: in, as over/under lines and as milestone rungs 1, 2, 3.
- Added markets: double chance, match total goals (and alternate totals).
- Ticket rules from the NFL algorithm carry over unless the owner changes them: SGP legs at 70%+ (floor rungs), edge rungs
  for singles only, at most one leg under 65%, best legs from both teams, 4-leg and 6-leg slips per match (8-leg optional).

---


## Owner request (11 December 2026, relayed by the master session): the five leagues on 12 December

"Let's run the algo for all EPL Bundesliga La Liga Ligue 1 Serie A games tomorrow / SGPs ( shots on goal - team goals -
team shots - team corners - double chance - money line - BTTS - total match goals ) / SGPs across multi matches / Money
line parlays across multi leagues or multi matches / Double chance / Whatever isn't built build it. Optimize soccer
parlays tomorrow. Let's get cooking."

The master session's readings where the owner gave no number (until the owner says otherwise): "optimize" is the highest
chance for each shape, never value against a price; existing bars are reused, never lowered to reach a size.

- [x] **Team goals and team corners as rated markets.** The simulation settles each side's goals and corners.
  - DraftKings lists team goals as two unlabelled ladders per club. They are read only when one ladder lengthens as the
    line rises, the other shortens, and over plus under at every line add up to a book's margin
    (`team_ladder` in `ingest/espn_odds.py`).
  - DraftKings lists one team-corners line a club, so its prices are never tied to a side: those legs read "price in
    app" and their slip shows no price.
  - Checks: `run_daily team-check` (`backtest.team_check`, `backtest_props.team_corner_check`, output
    `output/team_markets_check.json`). Team goals is scored on the stored walk-forward predictions like the Phase 3
    check. Team corners splits the props check's corner test into team lines alone. A market that fails in a league
    says "untested" on every slip that carries it there.
- [x] **Team shots: not built.** The simulation rates them, but no book in the feed lists them; the day says so.
- [x] **Both teams to score on league days.** It goes on these request slips only, labelled untested as on 8 December.
- [x] **One same-game slip per match** (`league_request.match_slip`, kind `req_sgp`). The highest-chance four legs from
  different places in the owner's list, at one book; three where a book lists too few.
  - Each market is one place, except that each club's team goals and team corners are places of their own
    (`club_places`; the master session's reading, 12 December). With one place per market, only 3 of the 21 matches had
    a slip at the 70% floor; with per-club places, 20 do.
  - Every leg clears the 70% leg floor and no weak-marked player is a leg.
  - A leg whose every simulated hit is also a hit of another leg on the slip adds nothing and is barred (`redundant`).
- [x] **Same-game slips across matches** (`league_request.across`, `req_x2` to `req_x4`): the two, three and four best
  match slips at one book, joined, each 5% or better.
- [x] **Moneyline and double chance parlays** (`league_request.side_parlays`, `req_ml2` to `req_ml5`, `req_dc2` to
  `req_dc5`). In each match the side the simulation rates likeliest, at 60% (the Champions League result bar) or 70%
  (the leg floor). Most likely first, one a match, across leagues, at one book; each leg says which bar it clears.
  A size no book reaches is named, not relaxed.
- [x] **Algo Locks on 12 December** (`league_request.locks`): the 8 December rule over the owner's priced markets. The
  board, and a parlay of each match's surest lock at one book (kind `ucl_locks`, shown by `AlgoLocks`).
- [x] **The leg floor stays 70%.** Each build logs, and never issues, how many matches would have a four-leg at 65% and
  at 60% (`probe_floors`): the owner's to decide.
- [x] **Inputs** (owner's second message, 11 December):
  - Line-ups, home v away and recent form (time-weighted ratings) are inputs.
  - Fatigue from cup and European minutes acts on who starts and when he comes off, not on team strength.
  - Weather is not an input. The owner allowed Open-Meteo on 12 December, and the master session asked for a candidate.
  - Nothing goes into a probability unless it is fitted and passes the engine's check.
- [x] **Candidates beside the Phase 3 model** (`candidates.py`, `python3 -m soccer.candidates`, results in
  `output/candidates_check.json`, tests in `tests/test_candidates.py`; master session, 12 December). Each candidate is
  fitted on 2025's walk-forward predictions and judged on 2026, which the fit never saw. Nothing is replaced; the owner
  decides.
  - Rest (short rest, a European previous match, 4+ matches in 14 days, for each club and its opponent): passes the
    check, slightly worse on result log loss and goals loss. Not recommended.
  - Weather at the ground at kick-off (rain, wind, cold, heat; Open-Meteo's archive): passes the check, result log loss
    unchanged, goals loss a little better. Most of the gain comes from a few cold matches. It uses observed weather, so it
    is an upper bound on what a forecast adds. A live input would need the forecast feed and a re-test on more seasons.
- [ ] **Line-up refresh on 12 December:** one scheduled run per kick-off window, after the official XIs are normally
  out. Each run rebuilds the matches still to start; matches that have kicked off and locked slips stay as issued.
- [x] **A minimum price, built and switched off** (master session, 12 December, while the owner is asked whether
  Saturday's slips should pay +100 or longer). Settings: `slips.min_price` (slips across matches) and
  `slips.min_price_same_game`, American odds, `null` (off). Code: `min_price.py`. Tests: `tests/test_min_price.py`.
  - Off, every builder runs exactly as before. The re-exported day is byte-identical, and the old and new builders give
    identical slips on random synthetic days.
  - On, every slip pays the minimum or longer at its listed prices multiplied, at one book. Each slip is still the
    highest-chance set its rules allow among those that reach it: an exact search over the matches, or a filter inside
    the same-game search. A slip or size with none is not issued and says why, with the likeliest one's chance and price.
  - A slip with a leg priced in the app has no joined price, so it is not issued while the minimum is on.
  - Singles and the Algo Locks board are untouched; the Algo Locks parlay is held to the minimum.
  - **On for 12 December** (owner, 12 December: "yes set the +100 minimum"): both settings 100 from line-up run 3, in
    CLAUDE.md under the 12 December bullet. Back to `null` before the next day's slate unless the owner says to keep it.
- Settings: `slips.league_request` in `config.yaml` (built on the dates listed there). Tests:
  `tests/test_league_request.py`. On the page: each match's slip on its tab and the core card; the rest under "Asked for
  on 12 December" on the Parlays view (`AskedSlips` in `src/components/SoccerApp.tsx`). The day's four parlays (req1 to
  req4) and the slate's own slips are still built.

## Owner request (8 December 2026, relayed by the master session): Champions League

"Run all Soccer games for Champions League. Do a an SGP Slip across ALL games. Metrics to consider Shots on Target - ML -
Double Chance - Score or assist - Score - total goals. Then do 1 SGP for each game considering the same." The owner then
chose "Build for the 7 games": only games with both clubs in the five leagues are rated.

- Sets aside "cups and Europe are intel only" for this request. `python3 -m soccer.run_daily slate DATE --europe`.
- `soccer/cross_league.py`: each club's own league rating joined by the league gap from the engine's own Elo, fitted
  (Poisson) on earlier European matches between five-league clubs. Its check, walk-forward by season, must beat base
  rates or nothing is rated (`output/cross_league_report.json`; 8 December: 1X2 log loss 0.960 against 1.027).
- Squads, start chances and minutes from each club's next league match. Volumes are each club's usual volume in its own
  league, scaled by tonight's expected goals against its usual goals there. Rotation for Europe is not modelled.
- Per rated game, one same-game slip at one book: result (the favourite's moneyline at 60%+, else its double chance),
  total goals, shots on target (lowest listed rung, matchup not weak), anytime scorer; highest chance; a place the book
  does not list is empty and said; a place is dropped when needed to clear 5%. Score or assist: no book lists it.
- Across the day: each rated game's most likely leg among those markets at one book, multiplied. Under 5% it is the
  day's longshot, with the most games that clear 5% beside it. It names every unrated game.
- **Fill step (master session, 8 December, on the owner's "1 SGP for each game").** A game the rules above give no
  slip is searched once more with one thing relaxed: at a book that lists no double chance for the favourite, the
  result place takes the favourite's moneyline under the 60% bar. The slip says so and carries `filled`. A game the
  rules above build a slip for is never touched, and a weak-marked player still fills no place.
- All legs may be under the 70% floor; every slip says it was made on request and carries `relaxed`. Test slips.
- **Both teams to score (owner, 8 December 2026: "Consider Both Teams to Score").** One more place on each rated
  game's slip (yes or no, whichever the simulation counts highest with the other legs: `slate.btts_legs`) and one more
  candidate on the slip across the rated games. On these request slips only; `match_markets_on_slips` is unchanged.
  - Untested, and each slip that carries it says so: the market's calls did not pass the Phase 3 check
    (`output/backtest_report.json`, `by_market`), and the cross-league check covers the match result only.
  - Price: DraftKings lists it and the feed gives its two rows with no label, yes first. A match's rows are read in
    that order only when its first-half and second-half rows confirm it (in one half, yes can only be the longer
    price) and the full-time yes comes out likelier than each half's yes (both scoring in one half means both score
    in the match); otherwise the market is stored with no side, the leg reads "price in app" and the slip shows no price
    (`sources.espn_btts_by_order`, `ingest/espn_odds.py` `parse_match_props`). The master session's reading, until the
    owner says otherwise. The feed has no bet365 price for it; the bet365 sheet takes one.
- **Algo Locks and the both-teams-to-score parlay (owner, 8 December 2026: "1. Add a BTTS as a prop to consider for the
  parlay 2. Establish Algo locks 3. Get pricing."; asked which, the owner chose "Surest legs, -300 or longer" and "Its
  own BTTS parlay").** `request_parlays.europe_extras`, settings `slips.europe_request.locks` and `btts_parlay`.
  - A lock is a listed leg the simulation gives 70% or better at a listed price of -300 or longer, among the request's
    markets (a weak-marked player gives none; no listed price, no lock). The price ranks nothing: it only keeps very
    short legs off. The board lists every lock with every book that lists it in the range.
  - The Algo Locks parlay (`ucl_locks`) joins each match's surest lock at one book; fewer than two, none is issued.
  - The both-teams-to-score parlay (`ucl_btts`) takes each rated game's leg, yes or no by the simulation's chance alone;
    nothing under 5%, the least likely game off first. Untested, and it says so.
  - One leg a game on both, so the chances multiply and the listed prices multiplied are the parlay's price.
  - Every run pulls prices again. Champions League days only, until the owner says otherwise.
- **DraftKings double chance and listed prices (master session, 8 December).** For every slate from now on:
  - The feed's DraftKings double chance rows are read by their club tag (home club: home or draw; away club: draw or
    away; no club: home or away), and kept only when they agree with DraftKings' own three-way prices for the match.
  - A DraftKings price is its American price as the feed gives it. The feed's decimal is cut to two places (-235 reads
    1.42, which converts back to -238), and the reader used to convert that.

## Owner request (4 December 2026, relayed by the master session)

"Build out soccer SGPs for tomorrow. Consider double chance + goals or money line factor in goal scorers or targets as
well. Establish 4 slips across all soccer games tomorrow. 4 parlays take your time and build accordingly. Slip 1 combo
with goal scorer + double chance or ML and total match goals. Slip 2 ML only + total match goals. Slip 3 - Double
chance combo with match goals. Slip 4 hybrid between metrics."

- Built by `soccer/request_parlays.py` on every slate (`slips.request_parlays` in config), tests in
  `tests/test_request_parlays.py`. Shown as `parlays` (kinds `req1` to `req4`) and `parlay_notes` in the site files.
- Each match gives its highest-chance set of the slip's shape at one book, its legs counted together from the match's
  simulations. A slip joins the likeliest matches, up to four, dropping the least likely until it clears 5%.
- These slips are made on request: their legs are not held to the 70% leg floor, each slip says so and carries
  `relaxed`. Every leg is still a listed line at its listed price, and a scorer leg is void if he does not start.
- A slip goes down to one match (a same-game slip) before anything else, and says so with the two-match chance.
- Slip 1: only when not even one match clears 5% are its three parts (scorer, result, total) spread over two or three
  matches, and the slip says so. This is the engine's reading, not yet confirmed by the owner.
- Slip 3 needs double chance and a total at one book. bet365's goal lines in the feed are mostly whole or quarter
  lines, which the engine does not rate as a single hit. Until 8 December the feed's double chance was read from
  bet365 only, so the slip was not issued and its note said why; DraftKings' double chance is read since then (see
  the Champions League request above), which lets the slip be built at DraftKings.
- Slip 4 is one match-market leg and one player leg (shots, shots on target, or a scorer) from each match.

## [x] Phase 1: data foundation (built 1 December 2026)

Store, config, ingest from ESPN, Understat, football-data.co.uk, ClubElo and the bet365 sheet, the price archive and the
phase 1 check. See `README.md`.

**Owner's first live run (needs a network):**

    cd model
    python3 -m soccer.run_daily nightly --league epl     # one league first
    python3 -m soccer.run_daily check
    python3 -m soccer.run_daily nightly                  # then all five

Before phase 2 starts, the `check` report must show: fixtures for all five leagues with the right club and match counts;
the bake-off with fewer than 10% of team counts differing per stat (any stat over that is written up in the README with
the reason); no unmatched club names left (add them to `club_aliases`); every ESPN and Understat field that came back
empty listed in the README's Gaps. Fix any wrong ESPN slug, Understat name or football-data code in `config.yaml`.

**First live run: done, 1 December 2026.** All five leagues, four seasons. The check passes (club and match counts right,
every stat under 10% different, no unmatched club names). What is still missing is under Gaps in `README.md`: Understat
is down and ClubElo cannot be reached from a cloud session.

## [x] Phase 2: context (fixture congestion, travel, match importance) (built 1 December 2026)

Build `features/schedule.py`, `features/importance.py`, `features/load.py`.

- Per club per match: days since and until the neighbouring matches in any competition; matches in the last 7, 14, 30 days;
  whether the previous match was a European away trip; travel distance (needs `stadiums` lat/lon: fill from a static
  `data/stadiums.csv`, one row per venue in the five leagues, and list any venue still missing).
- Per player: minutes in the last 7, 14, 30 days, all competitions. International minutes only if a free source has them;
  otherwise add to Gaps.
- Match importance: a season simulation per league per matchday (team strength from Phase 3 once it exists; until then
  points-per-game) giving each club's swing in title, top-four (league's Champions League places), Europe and relegation
  odds from a win against a loss. Cup and European leverage rules from SPEC.md Layer 2 (two-leg ties, league phase,
  dead rubbers).
- Manager profile: changes to the XI per match by rest gap, cup rotation, substitution timing. Needs manager history: ESPN
  if it carries it; otherwise a hand-kept `data/managers.csv` and a Gaps entry.

**Checks:** tests on a made-up league; spot-check five real clubs' rest days against their fixture lists by hand in the
README.

Done: `python3 -m soccer.run_daily context` builds `schedule_spots`, `player_load`, `match_importance` and
`manager_profile`. International minutes come from ESPN. Managers are a Gaps entry (`data/managers.csv` is empty).
Team strength in the run-in simulation is points per game until Phase 3.

## [x] Phase 3: team strength and score matrix (built 1 December 2026)

**Built with two substitutions, on the owner's instruction to continue (1 December 2026), both recorded in the README:**
Understat was down, so xG comes from the engine's own shot model fitted on ESPN's shot positions (`sim/xg.py`); ClubElo
cannot be reached from a cloud session, so cross-league strength is the engine's own Elo (`sim/elo.py`). The check
passed: every league's 70% calls hit within 3 points (table in the README and `output/backtest_report.json`).

Build `sim/ratings.py`, `sim/score_matrix.py`.

- Attack and defence ratings per club per league from Understat xG for and against, recency-weighted (decay in config,
  tuned by backtest), shrunk toward league average early in a season and for promoted clubs (prior from ClubElo).
- Home advantage fitted per league.
- Cross-league and lower-division strength from ClubElo for European and cup matches.
- Score matrix: bivariate Poisson with a Dixon-Coles low-score correction. Prices moneyline, draw, double chance, match total
  goals (and alternates), BTTS. No market blend.
- Walk-forward backtest on three seasons: log loss and calibration of 1X2 and total goals against results. Closing prices
  from football-data.co.uk logged beside as a diagnostic only.

**Checks:** calibration table per league in `output/backtest_report.json`; the model's 70% calls hit within 3 points of 70%.
Stop and report to the owner with the table.

## [x] Phase 4: lineups and minutes (built 1 December 2026)

Done: `python3 -m soccer.backtest_lineups`. The predicted XI calls 74 to 79% of actual starters per league, against 66 to
77% for "same XI as last time"; starter minutes are within about a minute or two of actual on average (table in the README). No
injury source, no verified yellow-card thresholds, no player age: all in Gaps.

Build `lineups.py`, `minutes.py`.

- Start probability per squad player (Stage A, from 48 hours out): recent starts, depth, suspensions (per-league
  yellow-card rules in `config.yaml`, checked against each rulebook), minutes load and rest from Phase 2, manager rotation
  profile, match leverage. Injury news only from official club or league sources; none available means Gaps.
- Stage B: when ESPN posts the confirmed XI, start probability becomes 1 or 0.
- Sub-off time curve for each starter (position, age, manager timing, load, game state, booked or not) and entry curve for
  bench players. Fitted from `player_match_stats` min_on and min_off.
- Role table: position in the day's formation, penalty and set-piece duties (from events and shots), share of team shots,
  key passes and box touches while on the pitch.

**Checks:** backtest predicted XI against actual (share of starters correctly called at 24 hours out) and predicted against
actual minutes, per league.

## [x] Phase 5: market models (built 1 December 2026)

Done: `python3 -m soccer.backtest_props`. Shots, shots on target and corners clear the 70%+ check (within a point of the
call) and are on slips. Scorer, assist, score-or-assist, offsides and cards never reach their floor, so they are off SGPs
(`output/markets_status.json`); cards also lack a referee source. Table in the README.

Build `props/shots.py`, `props/sot.py`, `props/goals.py`, `props/assists.py`, `props/corners.py`, `props/cards.py`,
`props/offsides.py`, in that order.

- Skeleton: team expected volume x player share on the pitch x expected minutes, adjusted for opponent and game state.
- Shots, corners, fouls: negative binomial. Shots on target: thinned shots. Goals and assists from xG and xA share of the
  team's expected goals (never recent goals). Score or assist from the joint draw.
- Cards: referee card rate (no referee assigned, no card leg), fixture heat, team foul rates, player fouls per 90, the
  direct duel. Offsides: attacker runs against the opponent's line height, league-season baseline; higher floor in config.
- Small samples shrunk toward position and role averages; new signings from previous-league rates.

**Checks:** walk-forward calibration per market per league; any market whose 70%+ legs hit more than 4 points under the
call stays off slips (config flag) and is reported.

## [x] Phase 6: match simulator and slips (built 1 December 2026)

**Both checks pass.** Tests for every ticket rule pass, and simulated single-leg rates sit within 1 point of the Phase 5
models (shots 0.76 under, shots on target 0.30 under). The simulator check failed three times before a per-player
scaling for the clock and the score fixed it; the story is in the README's Phase 6 section. **Stopped here, as this
phase says: the owner has not yet seen a full matchday of slips, and nothing is published.** The first slate (2 December,
`output/soccer_slate.json`) made a 4-leg slip in 2 of 10 matches and no 6-leg slip under the rules on DraftKings' ladders.

Build `sim/match_sim.py`, `correlation.py`, `tickets.py`, `explain.py`, `slate.py`, and the timing in `run_daily.py`.

- Time-sliced simulation (5-minute slices, 20,000 runs): rates react to score and players on the pitch, substitutions from
  the curves, red cards. Every player and team stat recorded per run.
- A slip's chance is the share of runs in which every leg hits. Never multiply legs.
- The four-step slip rule from `CLAUDE.md`: matchup marks (strong, neutral, weak) from how far the opponent and script
  move each player's baseline; weak off, neutral floor rung, strong one listed rung up; every leg priced from a listed
  rung (bet365 sheet first; The Odds API or DraftKings via ESPN for main markets where they list it).
- Per match: a 4-leg and a 6-leg SGP (8-leg optional), scorer legs placed by the algorithm (owner decision above).
  Multi-game slips across the day's five-league matches. Every pick carries its breakdown from `explain.py`.
- Timing: early card, team-news run at 90 minutes, final automatic pass when the XI publishes; a leg on a player not in
  the XI is removed.
- Site output `output/soccer_site.json` in the same shape as the NHL engine's `nhl_site.json`. Test slips until validated,
  as NHL.

**Checks:** simulated single-leg rates match the Phase 5 models within 1 point; tests for every ticket rule. Stop and show
the owner one full matchday of slips before anything is published.

## [ ] Phase 7: grading and self-learning

Build `grade.py`, `calibrate.py`: grade every slip from ESPN results, weekly report card (hit rate by market and league,
calibration drift, closing-line value as a diagnostic, misses tagged by cause: early sub, lineup surprise, red card,
variance). Per-market log-odds calibration shrunk by sample and capped, as NHL. Results are not posted on the site; the
Cashed slips tab follows the platform rules in `CLAUDE.md`.

## [ ] Phase 8: Godseye integration

Soccer tab on the site using the shared slip design (`src/components/Slip.tsx`, `src/styles/slip.css`), chat advisor
access to the engine's output, slip audit support, lineup-lock alerts. Publish only by the one-build rule in `CLAUDE.md`,
and only after the owner has seen the Phase 6 slips.
