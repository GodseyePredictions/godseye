# godseye soccer engine

A standalone engine for the Premier League, La Liga, Bundesliga, Serie A and Ligue 1. It imports nothing from the NFL,
NBA or NHL code; only `model/common/` is shared. Design: `SPEC.md`. Order of work and owner decisions: `BUILD_PLAN.md`.

**Built so far: Phase 1, the data foundation, and Phase 2, context (1 December 2026).** No models, no slips yet.
Phase 3 is waiting on Understat (see Gaps).

Run everything from `model/`.

    pip install pandas numpy pyyaml pytest
    python3 -m soccer.run_daily nightly                 # fixtures in every competition, finished matches, Understat xG,
                                                        # football-data.co.uk team stats, ClubElo
    python3 -m soccer.run_daily nightly --league epl    # one league, with its cups and Europe
    python3 -m soccer.run_daily sheet [DATE]            # import data/manual/bet365/DATE*.csv into the price archive
    python3 -m soccer.run_daily check                   # phase 1 report, also written to output/phase1_check.json
    python3 -m soccer.run_daily stadiums                # coordinates for venues that have none (writes data/stadiums.csv)
    python3 -m soccer.run_daily context                 # phase 2: rest and travel, player load, match importance, manager profiles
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

## Gaps

From the first live run of every source, 1 December 2026. The Phase 1 check passes: 96 clubs with the right league
fixture counts, 3,152 fixtures this season in 23 competitions, and ESPN against football-data.co.uk on 20 matches
differs in at most 2 of 40 team counts per stat (shots 1, shots on target 0, corners 1, fouls 0, yellows 1 or 2, reds 0).

- **Understat is down.** Every page answers "We will come back soon". No xG, xA, key passes or shot detail is loaded:
  `shots` is empty and `xg`, `xa`, `key_passes` are empty in `player_match_stats` and `team_match_stats`. The reader has
  still never run against the live site. **Phase 3 (team strength from xG) cannot start until it is back.**
- **ClubElo is unreachable from a cloud session.** It serves plain http only, which the session's network cannot carry.
  `elo` is empty and `sources.clubelo_enabled` is false. Phase 3 needs it for promoted clubs and for European and cup
  opponents. It should work from a machine with an ordinary connection.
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
  who played to the end. Shots, fouls and corners are not in ESPN's key events (goals, cards and substitutions are), so
  shot-level detail waits on Understat.
- **No lineups on some matches:** 374 international friendlies and about 200 early-round cup ties in France, Spain and
  Italy have a result but no squads on ESPN. Minutes in those matches are not counted in player load.
- **Stadium coordinates:** 615 venues placed; 140 are marked `check:` in `data/stadiums.csv` (most are small cup grounds
  placed at their town); 5 were not found; venues used only by clubs outside the five leagues are not looked up. A
  missing venue gives no distance, never a guess: 2 league rows and 129 cup rows have none.
- **Injuries and suspensions** have tables but no source yet (Phase 4).
- **Places that reach Europe** (`cl_places`, `europe_places`, `relegation_places` in config) were set from memory and
  do not move when a cup winner or a coefficient place changes them. Check each season.
- **No soccer prop odds feed:** bet365 prices come only from hand-entered sheets.
- Understat and football-data rows are kept under their own ids and joined to ESPN's matches by date and club name
  (`names.py`); six names needed an alias (`club_aliases` in config) and none is unmatched now.
