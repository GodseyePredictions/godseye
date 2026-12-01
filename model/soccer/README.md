# godseye soccer engine

A standalone engine for the Premier League, La Liga, Bundesliga, Serie A and Ligue 1. It imports nothing from the NFL,
NBA or NHL code; only `model/common/` is shared. Design: `SPEC.md`. Order of work and owner decisions: `BUILD_PLAN.md`.

**Built so far: Phase 1, the data foundation (1 December 2026).** No models, no slips yet.

Run everything from `model/`.

    pip install pandas numpy pyyaml pytest
    python3 -m soccer.run_daily nightly                 # fixtures in every competition, finished matches, Understat xG,
                                                        # football-data.co.uk team stats, ClubElo
    python3 -m soccer.run_daily nightly --league epl    # one league, with its cups and Europe
    python3 -m soccer.run_daily sheet [DATE]            # import data/manual/bet365/DATE*.csv into the price archive
    python3 -m soccer.run_daily check                   # phase 1 report, also written to output/phase1_check.json
    python3 -m soccer.run_daily status
    python3 -m pytest soccer/tests

`data/soccer.sqlite` and `data/raw/` are not committed.

## Sources (lean build: all free)

| Source | What it gives | Module |
| --- | --- | --- |
| ESPN soccer API | Fixtures for every competition, lineups, substitutions, minutes, events, referee, player shots, shots on target, offsides, fouls, cards, saves; team corners, possession | `ingest/espn.py` |
| Understat | Shot-level xG, player xG, xA and key passes (five leagues only) | `ingest/understat.py` |
| football-data.co.uk | A second count of team shots, shots on target, corners, fouls, cards; referee (Premier League file); closing prices as a diagnostic | `ingest/football_data.py` |
| ClubElo | Cross-league club ratings for Europe and cup ties | `ingest/clubelo.py` |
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

## Gaps (Phase 1)

- **Not yet run against the live sources.** The build session had no network route to ESPN, Understat,
  football-data.co.uk or ClubElo, so every reader was written from the sources' published formats and tested on
  hand-made samples. The first `nightly` and `check` on a machine with a network are the real test. ESPN slugs,
  Understat league names and football-data codes in `config.yaml` were set from memory and are confirmed by that run.
- Understat and football-data rows are kept under their own ids. They are joined to ESPN's matches by date and club
  name (`names.py`, with `club_aliases` overriding); `check` lists every club it could not join.
- Stadium coordinates, managers, injuries, suspensions and international minutes have tables but no source yet
  (Phase 2 and 4 in `BUILD_PLAN.md`).
- No soccer prop odds feed: bet365 prices come only from hand-entered sheets.
