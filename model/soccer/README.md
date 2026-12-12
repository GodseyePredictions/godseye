# godseye soccer engine

A standalone engine for the Premier League, La Liga, Bundesliga, Serie A and Ligue 1. It imports nothing from the NFL,
NBA or NHL code; only `model/common/` is shared. Design: `SPEC.md`. Order of work and owner decisions: `BUILD_PLAN.md`.

**Built so far: Phases 1 to 6 (1 December 2026):** the data foundation, context, team strength with the score matrix,
lineups and minutes, the market models, and the match simulator with slips. Slips are test slips and nothing is
published: the owner has to see a full matchday of them first. Grading (Phase 7) and the site (Phase 8) are not built.

Run everything from `model/`.

    pip install pandas numpy pyyaml pytest
    python3 -m soccer.run_daily nightly                 # fixtures in every competition, finished matches, Understat xG,
                                                        # football-data.co.uk team stats, ClubElo
    python3 -m soccer.run_daily nightly --league epl    # one league, with its cups and Europe
    python3 -m soccer.run_daily sheet [DATE]            # import data/manual/bet365/DATE*.csv into the price archive
    python3 -m soccer.run_daily check                   # phase 1 report, also written to output/phase1_check.json
    python3 -m soccer.run_daily stadiums                # coordinates for venues that have none (writes data/stadiums.csv)
    python3 -m soccer.run_daily context                 # phase 2: rest and travel, player load, match importance, manager profiles
    python3 -m soccer.run_daily plays                   # shots (with pitch position), fouls, corners, offsides from ESPN's commentary
    python3 -m soccer.backtest [--no-tune]              # phase 3: fit xG, tune the ratings, score them; writes output/backtest_report.json
    python3 -m soccer.backtest_lineups                  # phase 4: start chances, substitution curves, roles; writes output/lineups_report.json
    python3 -m soccer.backtest_props                    # phase 5: every market model, walk-forward; writes output/props_report.json
    python3 -m soccer.run_daily effects                 # phase 6: how the score and the clock change rates, measured from the store
    python3 -m soccer.run_daily prices                  # listed prices for the coming matches (bet365 match markets, DraftKings ladders, via ESPN)
    python3 -m soccer.run_daily slate [DATE]            # the day's slips; writes output/soccer_slate.json and output/soccer_site.json
    python3 -m soccer.run_daily status
    python3 -m pytest soccer/tests

`data/soccer.sqlite` and `data/raw/` are not committed.

## Sources (lean build: all free)

| Source | What it gives | Module |
| --- | --- | --- |
| ESPN soccer API | Fixtures for every competition (and national-team matches), lineups, substitutions, minutes, goals, cards, the referee some weeks after a match, player shots, shots on target, offsides, fouls, cards, saves; team corners, possession | `ingest/espn.py` |
| Understat | Shot-level xG, player xG, xA and key passes (five leagues only) | `ingest/understat.py` |
| football-data.co.uk | A second count of team shots, shots on target, corners, fouls, cards; referee (Premier League file); closing prices as a diagnostic | `ingest/football_data.py` |
| ClubElo | Cross-league club ratings for Europe and cup ties. **Off**: see Gaps | `ingest/clubelo.py` |
| OpenStreetMap Nominatim | Stadium latitude and longitude, looked up once into `data/stadiums.csv` | `ingest/geocode.py` |
| bet365, hand-entered | Milestone ladders and match markets, into the insert-only price archive | `ingest/bet365_sheet.py` |

Prices are never a model input (platform rule). They confirm a rung is listed, keep a slip in its price range and say
what a slip pays.

## Tables (`store.py`)

competitions, seasons, clubs, club_aliases, stadiums, managers, players, referees, fixtures, lineups, substitutions,
match_events, player_match_stats, team_match_stats, officials, shots, suspensions, elo, odds_main, odds_props,
settlement, league_config. Every per-match table carries `known_at`; `store.before(con, table, as_of)` returns only rows
known before a time. `odds_main` and `odds_props` are the price archive: insert-only, keyed by the time a price was read.

## Hand-entered files (`data/manual/`, not committed)

- `bet365/YYYY-MM-DD*.csv`: columns `game` (`Home v Away` or `Away@Home`), `player` (blank for match markets), `market`,
  `rung or line` (`2+`, `o2.5`, `u1.5`), `price`, optional `side`. Markets: shots, sot, goals, assists, score_or_assist,
  offsides, cards, ml (side home/draw/away), double_chance (1X/X2/12), total_goals, btts (yes/no), corners. Rows that do
  not validate are listed and rejected, never repaired.
- `settlement/*.csv`: how bet365 settled player stats for the bake-off. Columns `date, home, away, player, stat, value`
  (stat is a `player_match_stats` column: shots, sot, offsides, fouls, yellow).

## Phase 2: context (`features/`, `python3 -m soccer.run_daily context`)

Four tables, rebuilt in about two minutes from the store. `output/context_report.json` records each build.

| Table | One row per | What it holds |
| --- | --- | --- |
| `schedule_spots` | match and club | Days since the last match and until the next, in any competition; matches in the last 7, 14 and 30 days; one-way distance to this match and round-trip distance covered in each window; whether the last match was a European away trip; this match's importance beside the previous and the next match's (the sandwich) |
| `player_load` | match and squad player | Minutes and starts in the last 7, 14 and 30 days in every competition, national-team matches included; days since he last played |
| `match_importance` | match and club | League and European table matches: how far a win instead of a loss moves the club's chance of the title, a Champions League place, Europe and relegation (or, in Europe, going straight through and reaching the play-off), from 2,000 simulated run-ins from the table before kick-off; dead rubbers flagged. Knockout matches: by rule (round, first-leg lead, lower-division opponent). `importance` puts both on a 0 to 1 scale. |
| `manager_profile` | club, season and manager | Changes to the XI from the previous match after a normal rest, after a short rest (under four days) and in cups; first and average substitution minute; substitutions per match |

Team strength in the run-in simulation is points per game, shrunk toward the average, until the Phase 3 ratings exist.
The three settings that turn two strengths into win, draw and loss chances are fitted on the finished league matches
in the store (5,851 matches: slope 1.8, home edge 1.5, draw rate 0.8). The scales that turn a swing or a cup round
into `importance` (`context.importance` in config) are starting values: Phase 4 tunes them against who actually started.

What the data shows across the five leagues, 2023-24 to now: a club changes 2.5 to 2.7 of its XI after a normal rest,
4.2 to 4.9 after a short rest and 5.2 to 6.6 for a cup match. That is the pattern the spec's research describes.

**Rest days checked by hand** against each club's kick-off times (UTC):

| Club | Previous match | This match | By hand | `rest_days` |
| --- | --- | --- | --- | --- |
| Arsenal | 1 Nov 16:30, at Liverpool | 4 Nov 20:00, at Slavia Prague | 3 days 3.5 hours = 3.15 | 3.15 |
| Arsenal | 7 Nov 15:00, Hull City | 21 Nov 17:30, at Newcastle (after the international break) | 14 days 2.5 hours = 14.10 | 14.10 |
| Barcelona | 8 Nov 20:00, at Atletico Madrid | 22 Nov 13:00, Villarreal | 13 days 17 hours = 13.71 | 13.71 |
| Bayern Munich | 3 Nov 20:00, at Atletico Madrid | 7 Nov 14:30, at Mainz | 3 days 18.5 hours = 3.77 | 3.77 |
| Internazionale | 3 Nov 20:00, at Feyenoord | 8 Nov 17:00, Como | 4 days 21 hours = 4.88 | 4.88 |
| Marseille | 5 Nov 20:00, at Bayer Leverkusen | 8 Nov 19:45, at Lens | 2 days 23.75 hours = 2.99 | 2.99 |

Travel was checked the same way: all 384 club-season home grounds fall inside their own country, and the longest league
trip is Girona to Las Palmas, 2,259 km.

## Phase 3: team strength and the score matrix (`sim/`, `python3 -m soccer.backtest`)

**Two changes from the build plan, made because the planned sources could not supply the data (owner: continue, 1 December):**

- **xG is the engine's own**, not Understat's. Understat was down all day. ESPN's commentary lists every shot with its
  position on the pitch, so `sim/xg.py` fits a shot model on them: distance and angle to goal, header or foot, the kind
  of move, how it was set up; a penalty is the share of penalties scored. 259,201 shots over four seasons, cups and
  Europe included. Each season's shots are scored by a model fitted on earlier seasons only.
- **Cross-league strength is the engine's own Elo** (`sim/elo.py`), not ClubElo, which cannot be reached from a cloud
  session. It runs over every club match on file. It is used for context only; cups and Europe carry no tickets.

ESPN changed how it writes shot positions in late May 2026 (before: a share of half the pitch measured out from the goal
line; since: 0 to 100 toward the goal). Both are converted to metres, each scaled so the penalty spot sits 11 metres out.

| Season | Shots | Goals | xG | Model fitted on |
| --- | --- | --- | --- | --- |
| 2023-24 | 72745 | 9481 | 9150.6 | its own shots (no earlier season on file) |
| 2024-25 | 75410 | 9837 | 9803.8 | earlier seasons |
| 2025-26 | 76274 | 10258 | 10112.2 | earlier seasons |
| 2026-27 | 34772 | 4571 | 4406.7 | earlier seasons |

**Ratings** (`sim/ratings.py`): an attack and a defence rating per club per league from xG for and against, set against
the opponents faced, recent matches weighing more, shrunk toward the league average (a promoted club toward what promoted
clubs have shown before), with the league's own home advantage. **Score matrix** (`sim/score_matrix.py`): two Poisson
goal counts with the Dixon-Coles low-score correction, fitted per league. It prices the match result, the draw, double
chance, total goals at any line and both teams to score. **No price is an input anywhere.**

**Walk-forward backtest.** Every match is priced from ratings fitted on matches before its day. Settings were chosen on
2023-24 and 2024-25 (half-life 540 days, 3 prior matches, 40% real goals mixed into xG) and judged on 2025-26 and
2026-27 to date, which they never saw. "70% calls" are every priced selection the model put between 65% and 75%.

| League | Matches | Result log loss | Closing prices* | 70% calls | Model said | Hit | Gap (points) | Within 3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Premier League | 488 | 1.028 | 1.0177 | 879 | 70.9% | 70.1% | -0.8 | yes |
| La Liga | 503 | 0.979 | 0.9458 | 1076 | 70.7% | 73.5% | +2.8 | yes |
| Bundesliga | 393 | 0.974 | 0.9544 | 794 | 70.3% | 68.4% | -1.9 | yes |
| Serie A | 504 | 0.972 | 0.9495 | 1194 | 70.9% | 73.1% | +2.3 | yes |
| Ligue 1 | 404 | 0.988 | 0.9649 | 816 | 70.9% | 72.5% | +1.7 | yes |

\* Closing match-result prices from football-data.co.uk on the same matches: a diagnostic only, never an input. The market
is sharper than the ratings alone, as expected before lineups and minutes are modelled.

All five leagues, every priced selection (result, double chance, totals 0.5 to 4.5 both sides, BTTS both sides):

| Model's chance | Selections | Model said | Hit |
| --- | --- | --- | --- |
| 0% to 10% | 2463 | 6.8% | 6.7% |
| 10% to 20% | 3343 | 15.3% | 13.8% |
| 20% to 30% | 5678 | 25.1% | 24.9% |
| 30% to 40% | 3921 | 35.2% | 33.7% |
| 40% to 50% | 5223 | 45.2% | 46.1% |
| 50% to 60% | 5223 | 54.8% | 53.9% |
| 60% to 70% | 3921 | 64.8% | 66.3% |
| 70% to 80% | 5678 | 74.9% | 75.1% |
| 80% to 90% | 3343 | 84.7% | 86.2% |
| 90% to 100% | 2463 | 93.2% | 93.3% |

Notes: each chosen setting sits at the end of its search grid, so the grid should be widened next time; La Liga's 70%
calls hit 2.8 points over the call, inside the 3-point limit but the closest to it.

## Phase 4: lineups and minutes (`lineups.py`, `minutes.py`, `roles.py`, `python3 -m soccer.backtest_lineups`)

- **Start chance (Stage A).** A club's pool is everyone in its last five match-day squads. A model fitted on past matches
  gives each the chance he starts, from his recent starts and minutes, whether he was in the last squad, the minutes in
  his legs, a short rest, whether the next match matters more than this one, a sending-off last time. Each side's chances
  add up to one goalkeeper and ten others.
- **Confirmed XI (Stage B).** `lineups.confirmed_xi` reads the official XI from ESPN's match summary once it is posted
  (the squads are empty until then) and `lineups.apply_confirmed` sets every chance to 1 or 0.
- **Substitution curves.** For each stretch of the match (the first half, then every five minutes) the chance a starter
  is taken off, from his position, the score at that moment, a booking, his load, a long layoff and how early his club
  has been changing things; the same for a bench player coming on. A sending-off is not a substitution.
- **Roles** (`roles` table): usual position group, share of the team's shots, shots on target, xG, key passes, fouls and
  offsides while on the pitch, rank among the club's penalty and direct free-kick takers, share of the club's corner
  deliveries that led to a shot.

**Walk-forward check.** Each of 2024-25, 2025-26 and 2026-27 to date is predicted by models fitted on the seasons before
it, from what was known before each match.

| League | Sides | Starters the predicted XI called | "Same XI as last time" called | Starter minutes predicted | Actual | Average miss | Bench: chance to come on | Came on |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Premier League | 1760 | 79.0% | 72.1% | 82.9 | 83.0 | 8.3 | 43.9% | 46.8% |
| La Liga | 1798 | 73.5% | 66.2% | 82.7 | 81.1 | 9.1 | 44.3% | 41.5% |
| Bundesliga | 1422 | 78.9% | 77.1% | 82.5 | 82.1 | 8.8 | 45.1% | 51.3% |
| Serie A | 1779 | 76.4% | 73.0% | 82.3 | 81.1 | 9.3 | 43.3% | 37.8% |
| Ligue 1 | 1437 | 75.7% | 73.1% | 82.6 | 82.5 | 8.4 | 45.0% | 49.4% |

Starter minutes by position, Premier League: keepers 90 predicted against 90, defenders 86 predicted against 86, midfielders 80 predicted against 81, forwards 78 predicted against 79. Start chances, Premier League:

| Chance given | Players | Model said | Started |
| --- | --- | --- | --- |
| 0% to 10% | 11738 | 4.3% | 2.9% |
| 10% to 20% | 5598 | 14.8% | 12.1% |
| 20% to 30% | 3956 | 24.5% | 20.7% |
| 30% to 40% | 2833 | 34.8% | 32.9% |
| 40% to 50% | 2486 | 45.0% | 45.7% |
| 50% to 60% | 2444 | 55.0% | 58.1% |
| 60% to 70% | 2672 | 65.1% | 67.7% |
| 70% to 80% | 3784 | 75.4% | 77.0% |
| 80% to 90% | 6418 | 85.5% | 86.7% |
| 90% to 100% | 3812 | 92.4% | 92.4% |

What this says: the model beats "same XI as last time" in every league, by 2 to 7 points. It still misses about a
quarter of starters, because it knows nothing about injuries or team news. Start chances under 40% run a few points
high, and the bench model is off by about 5 points in Serie A (high) and the Bundesliga (low). This is why no slip leg
is final until the official XI is in (Stage B).

## Phase 5: market models (`props/`, `python3 -m soccer.backtest_props`)

Every player market is the team's expected volume tonight, times the player's share of it while he is on the pitch, times
how long he is expected to be on (his substitution curve). Team volumes come from the rating machinery run on counts
(shots, corners, fouls, offsides) instead of xG. A player's share is shrunk toward his position's until he has played
enough, and recent matches weigh more. Shots, shots on target, corners and offsides are negative binomial with a spread
fitted per market; goals, assists and cards are Poisson. Scorer and assist come from xG and xA shares of the team's
expected goals, never from recent goals.

**Walk-forward check.** Spreads fitted on 2023-24 and 2024-25; every market judged on every league starter of 2025-26
and 2026-27 to date. A starter is taken as known (the confirmed-XI gate); how long he plays is not.

| Market | Legs priced | Floor | Legs at or above the floor | Model said | Hit | Gap (points) | On slips |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Player shots | 206668 | 70% | 17916 | 81.2% | 80.3% | -0.9 | yes |
| Shots on target | 155001 | 70% | 703 | 75.1% | 74.4% | -0.7 | yes |
| Offsides | 140913 | 75% | 0 | - | - | - | no |
| Anytime scorer | 50455 | 70% | 0 | - | - | - | no |
| Assist | 50455 | 70% | 0 | - | - | - | no |
| To be carded | 44055 | 70% | 0 | - | - | - | no |
| Score or assist | 50455 | 70% | 1 | 70.2% | 0.0% | - | no |
| Corners (team and match lines) | 42246 | 70% | 4885 | 76.8% | 76.0% | -0.8 | yes |

- **Shots, shots on target and corners clear the check** and may be SGP legs.
- **Scorer, assist, score-or-assist, offsides and cards never reach their floor**: the model does not give any player a
  70% chance to score. So they are never SGP legs; per the owner's decision a scorer leg that does not clear the floor
  goes on its own slip. Across their whole range they are honest: scorer 0% to 10%: said 5%, hit 4% (32085); 10% to 20%: said 14%, hit 14% (11250); 20% to 30%: said 24%, hit 24% (5176); 30% to 40%: said 34%, hit 33% (1520); 40% to 50%: said 44%, hit 44% (356).
- **Cards** also need a referee assigned before kick-off, which no source supplies, so no card leg can be built.
  Their backtest uses the referee ESPN named after the fact (7,612 starters had none on file).
- **Offsides** are held to a 75% floor (spec) and stay off slips.
- Which markets may go on slips is written to `output/markets_status.json` by this run and read by the slip builder.

## Phase 6: match simulator and slips (`sim/match_sim.py`, `correlation.py`, `tickets.py`, `explain.py`, `slate.py`)

**Status: both checks pass (1 December 2026). Nothing is published; the owner sees the slips first.**

| Check | Result |
| --- | --- |
| Tests for every ticket rule | Pass (`tests/test_slips.py`) |
| Simulated shots legs against the Phase 5 model (213 legs, 2 December slate) | Simulated 31.8%, model 32.6%: -0.76 points. Inside 1 point. |
| Simulated shots-on-target legs (159 legs) | Simulated 17.6%, model 17.9%: -0.30 points. Inside. |

**How the check came to pass.** It failed three times first (1.41, 1.06 and 1.44 points under on shots), and the build
stopped after the second, as the plan requires; the owner then asked for the fix. Two things were marking players down
twice. The larger was the clock: shot rates rise late in a match (added time is folded into the last slice of each
half) and a starter is often off by then, so his simulated rate ran about 5% under his own per-90 rate, which was
measured over the minutes he really plays. The smaller was the score: a favourite spends most of a match ahead, where
rates are lower, though its pre-match volume was earned in matches it mostly led. The fix (`match_sim.scale_from`): a
pilot of 4,000 runs measures the average multiplier each player's rate met while he was on the pitch, and the main run
divides by it; each side's goals and corners are set to their expected totals the same way. The score and the clock
still move rates within a run; they no longer move the average over runs. A first version that scaled whole sides
rather than players did not pass, because it missed the clock effect. What is left (0.76 of a point) is mostly minutes:
the simulator takes a booked player off sooner, which the Phase 5 minutes curve does not know about.

**What the simulator does.** 20,000 runs of 18 five-minute slices. Each run draws the XI (or uses the confirmed one);
every player on the pitch shoots, is caught offside or is booked at rates that follow the score and the clock; a shot
becomes a goal at his own rate, else may be on target; a goal may carry one assist; from half-time starters come off
on their Phase 4 curves (reacting to the score and a booking) and bench players come on, five changes a side; a second
booking or straight red leaves a side a man down. A slip's chance is the share of runs in which every leg hits.
Measured from 5,842 league matches: a side one goal down shoots about 15% more than average and one goal up about 15%
less; blowouts cool cards (two up: about a quarter fewer); corners barely move with the score.

**Algo Locks** (owner, 8 December 2026; Champions League days). `request_parlays.europe_extras` writes the day's
board of locks (a listed leg the simulation gives 70% or better at a listed price of -300 or longer, among the
request's markets), the parlay that joins each match's surest lock at one book, and a both-teams-to-score parlay
across the rated games (each game's leg, yes or no by the simulation's chance). The price range only keeps very short
legs off the board; no price ranks a leg. Settings: `slips.europe_request.locks`, `btts_parlay`.

**One sample per set of inputs** (8 December 2026). Every match is simulated from the same seed (`sim.seed`), so a
re-run on the same prices, squads and line-ups should give the same chances. Two things used to move them, and two
legs within a point of each other could change places with nothing new behind it:

- The squad came in the order of a Python set, which changes from run to run, so each re-run was a different random
  sample (about a third of a point either way on a 45% leg). Each side's squad now goes in ordered by player id
  (`squad_order` in `slate.py`).
- Each player's form weights were counted back from the second the run started, which moved his rates in about the
  ninth figure: now and then enough to send the draws another way. They are now counted back from the end of the
  slate's match day (`form_clock` in `slate.py`, `decay_to` in `props/base.py`), as the training rows count back from
  the match being priced. Which matches are counted still follows the run's clock.

A slip's chance still carries its sampling error; it just no longer moves by itself.

**The four steps and the ticket rules** (`tickets.py`): matchup mark from tonight's team volume against its usual (7%
either way); weak off, neutral the highest listed rung at or above the floor, strong one listed rung higher if the model
still gives it 66%; every leg a rung a book lists at its price; one slip is one book; at most one leg under 65%; a 4-leg
and a 6-leg per match; the scorer on his own slip unless he clears the floor and lifts the slip; slips across matches.
Slips are ranked by simulated chance alone. Every leg carries its breakdown from `explain.py`.

**Prices** (`ingest/espn_odds.py`): bet365's match result, double chance and goal line, and DraftKings' match result,
total and prop ladders, both through ESPN at no cost. bet365 props still need the hand-entered sheet; none is entered,
so every prop leg below is a DraftKings rung and says so. Since 8 December 2026 the reader also takes DraftKings'
double chance (rows read by their club tag, kept only when they agree with DraftKings' own three-way prices) and its
both teams to score (two unlabelled rows, yes first; a side is given only when the match's half-time rows confirm
that order and the full-time yes is likelier than each half's yes, otherwise the market is stored as listed with no
side), and every DraftKings price is its American price
as the feed gives it, not the feed's two-place decimal converted.

**First slate, 2 December 2026 (10 matches, all provisional: no XI is confirmed until about an hour before kick-off).**
Made 2026-12-01 20:18 UTC; full detail in `output/soccer_slate.json`.

- **2 of 10 matches produced a 4-leg same-game slip; none produced a 6-leg.**
  - Liverpool v Sunderland: 47% to hit, 53% to miss, legs' prices multiplied 1.469: Dominik Szoboszlai 1+ shots (87%, DraftKings -2500); Alexis Mac Allister 1+ shots (83%, DraftKings -1000); Alexander Isak 2+ shots (79%, DraftKings -1429); Alexander Isak 1+ shots on target (71%, DraftKings -500)
  - Barcelona v Atlético Madrid: 43% to hit, 57% to miss, legs' prices multiplied 1.457: Lamine Yamal 2+ shots (85%, DraftKings -2500); Raphinha 2+ shots (77%, DraftKings -2000); Raphinha 1+ shots on target (72%, DraftKings -625); Lamine Yamal 1+ shots on target (70%, DraftKings -667)
- **8 scorer slips**, each the likeliest listed scorer among likely starters (21% to 39%). Two matches had no likely starter with a 20% chance and a listed price.
- **2-match slip** (4 legs): 48% to hit, legs' prices multiplied 1.368. Dominik Szoboszlai 1+ shots (87%, -2500); Alexis Mac Allister 1+ shots (83%, -1000); Lamine Yamal 2+ shots (85%, -2500); Lamine Yamal 1+ shots on target (70%, -667)
- **3-match slip** (6 legs): 30% to hit, legs' prices multiplied 1.566. Dominik Szoboszlai 1+ shots (87%, -2500); Alexis Mac Allister 1+ shots (83%, -1000); Lamine Yamal 2+ shots (85%, -2500); Lamine Yamal 1+ shots on target (70%, -667); Morgan Gibbs-White 1+ shots (82%, -2000); Oliver McBurnie 1+ shots (75%, -1111)
- **Why so few same-game slips.** Between 0 and 6 legs per match cleared every rule at one book. Before the XI is
  confirmed only players with an 80% chance to start are used (about 8 a side); DraftKings' ladders start at 2+ for the
  players who shoot most, and 2+ rarely reaches 70%; and a whole side is marked weak when it visits a much stronger team.
- **The prices on floor legs are very short** (-600 to -2500). The 2-match slip pays about 1.37 for a 48% chance. The
  rules pick legs by chance alone, as they must; the owner should see that floor rungs at these prices do not pay for
  the risk.

Not done in Phase 6: the corner, BTTS and card legs (no listed price whose side can be read, or no referee; BTTS went
on the Champions League request slips on 8 December, labelled untested, see `BUILD_PLAN.md`); an 8-leg
slip; grading (Phase 7); anything on the site (Phase 8).

## Gaps

From the first live run of every source, 1 December 2026. The Phase 1 check passes: 96 clubs with the right league
fixture counts, 3,152 fixtures this season in 23 competitions, and ESPN against football-data.co.uk on 20 matches
differs in at most 2 of 40 team counts per stat (shots 1, shots on target 0, corners 1, fouls 0, yellows 1 or 2, reds 0).

- **Understat is down.** Every page answers "We will come back soon". Its `shots` table is empty and its reader has
  still never run against the live site. xG, xA and key passes in `player_match_stats` and `team_match_stats` are the
  engine's own, from ESPN's shot positions (Phase 3). When Understat returns, compare the two before relying on either.
- **ClubElo is unreachable from a cloud session.** It serves plain http only, which the session's network cannot carry.
  `elo` is empty and `sources.clubelo_enabled` is false. The engine keeps its own Elo instead (`elo_own`). ClubElo
  should work from a machine with an ordinary connection.
- **bet365 settlement has not been compared.** No settled bet365 results are entered (`data/manual/settlement/`), so the
  only check on ESPN's counts is football-data.co.uk, which has team totals, not player stats.
- **The referee is not known before kick-off.** ESPN names one official per match (taken as the referee) but only some
  weeks afterwards: this season it has August and September and nothing since. football-data.co.uk names the Premier
  League referee after the match. That gives referee history (901 names on file), not tonight's assignment. No card
  leg is possible until a source for assignments is found.
- **Managers: no free source.** ESPN lists no coaches for soccer. `data/managers.csv` is there to be kept by hand (club,
  name, from_date, to_date) and is empty, so each club-season is profiled as one spell with the manager left blank.
- **ESPN fields that came back empty or thin:** `clubs.short`; `player_match_stats.saves` (goalkeepers only);
  `team_match_stats` offsides, saves and possession on football-data rows (it does not carry them); `min_off` for anyone
  who played to the end. Shots, fouls, corners and offsides are read from ESPN's commentary into `plays`;
  2,059 offside plays do not name the player caught, and about 400 matches have no commentary at all.
- **No lineups on some matches:** 374 international friendlies and about 200 early-round cup ties in France, Spain and
  Italy have a result but no squads on ESPN. Minutes in those matches are not counted in player load.
- **Stadium coordinates:** 615 venues placed; 140 are marked `check:` in `data/stadiums.csv` (most are small cup grounds
  placed at their town); 5 were not found; venues used only by clubs outside the five leagues are not looked up. A
  missing venue gives no distance, never a guess: 2 league rows and 129 cup rows have none.
- **Injuries: no source.** The start model sees an injured player only as "not in the last squad". **Suspensions:** a
  sending-off last time out is in the model; yellow-card bans are not, because each league's thresholds have not been
  checked against its rulebook. `suspensions` is empty.
- **Cards: the direct duel is not modelled** (a full-back against an elite dribbler): the feed does not say who marks whom.
  The derby flag is replaced by match importance and how close the two sides are.
- **Not in the minutes or role models, because the feed does not carry them:** player age, touches in the box, and who
  actually takes corners (the role table uses corner deliveries that led to a shot). Role shares count every match a
  player appeared in over the last year, including for a previous club or his country.
- **Places that reach Europe** (`cl_places`, `europe_places`, `relegation_places` in config) were set from memory and
  do not move when a cup winner or a coefficient place changes them. Check each season.
- **No soccer prop odds feed:** bet365 prices come only from hand-entered sheets.
- **Team shots: no listed line** (owner's request of 11 December 2026). The simulation rates each side's shots, but
  neither DraftKings' board nor bet365's match markets in the ESPN feed list team shots, so no slip carries them.
- **Team corners: no price tied to a side.** DraftKings lists one team-corners line a club as two rows that both say
  "over". With one line there is no ladder to tell them apart, so a team-corners leg reads "price in app" and its slip
  shows no price. Team goals come as a ladder and are read (`team_ladder` in `ingest/espn_odds.py`).
- Understat and football-data rows are kept under their own ids and joined to ESPN's matches by date and club name
  (`names.py`); six names needed an alias (`club_aliases` in config) and none is unmatched now.
