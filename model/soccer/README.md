# godseye soccer engine

One engine with five league configurations (Premier League, La Liga, Bundesliga, Serie A, Ligue 1). The spec is
`docs/soccer-engine-spec.md`. The engine is standalone: it imports nothing from the NFL, NBA or NHL code; only
`model/common/` is shared.

**Built so far: phase 1 of 8 (data bake-off, schema, price log).** There is no model yet and the engine makes no picks.

Run everything from `model/`.

    pip install pandas pyyaml pytest
    python3 -m soccer.run_daily fixtures [FROM TO]     # fixtures of the five leagues (default 7 days back, 14 ahead)
    python3 -m soccer.run_daily results [DAYS]         # lineups, events and stats of matches finished in the last DAYS
    python3 -m soccer.run_daily pricelog [--odds-api]  # the daily price log: every listed price for the next 3 days' matches
    python3 -m soccer.run_daily sheets                 # hand-entered bet365 prop prices into the price log
    python3 -m soccer.run_daily bakeoff                # the feed bake-off; writes docs/soccer_bakeoff.md
    python3 -m soccer.run_daily rebuild-prices         # reload the odds table from the committed archive
    python3 -m soccer.run_daily status
    python3 -m pytest soccer/tests

`data/soccer.sqlite` and `data/raw/` (every raw response, with the time it was fetched) are not committed. The price
archive in `data/prices/` is committed: it is the one thing that cannot be fetched again later.

## Sources

| Need | Source | State |
| --- | --- | --- |
| Fixtures, lineups, substitutions, events, player and team match stats | ESPN's public API (`ingest/espn.py`) | Working for all five leagues. Also covers the cups and Europe. |
| Shot-level xG; second feed in the bake-off | Understat (`ingest/understat.py`) | **Not working on 1 December 2026**: every page answers "We will come back soon". The reader is written to the site's published format and tested on a made-up page in that format only. |
| bet365 match result, double chance and goal line | ESPN's odds API, provider "Bet 365" (`ingest/espn_odds.py`) | Working. No credits used. |
| bet365 player props | Hand-entered sheet (`data/manual/bet365/`, `ingest/sheets.py`) | No feed in use carries them. |
| DraftKings match prices and prop ladders (shots, shots on target, assists, offsides, fouls, tackles, saves, scorer, cards, corners) | ESPN's odds API, provider DraftKings | Working. No credits used. These are DraftKings prices, never shown as bet365's. |
| Match result and totals from about 45 books, Pinnacle included | The Odds API (`pricelog --odds-api`) | Works, costs 2 credits a league a run. Off by default and stops at 300 credits left, because the NBA and NHL slates share the key. It also sells soccer props (FanDuel, William Hill and others, not bet365) at about 20 credits a match. |
| Referee | none | **Neither feed names the referee.** The spec allows no card leg without one, so a source is still owed. |

## Schema (`store.py`)

SQLite. Matches, teams and players are known by ESPN's ids. Every row a stats feed supplies is keyed by `source`, so two
feeds sit side by side; the engine reads the one named in `sources.stats_feed`. Every per-match row carries `known_at`
(UTC), and `store.before()` returns only rows known strictly before a time.

| Table | Holds |
| --- | --- |
| `competitions` | The five leagues (tickets on) and the eleven cups and European competitions (intel only, tickets off) |
| `teams`, `players`, `venues` | Clubs, players and stadiums. Stadium coordinates are empty until the travel table is built in phase 2. |
| `source_ids` | Another feed's match, team and player ids mapped onto the engine's |
| `fixtures` | Every match: competition, season, kick-off, sides, venue, state, score |
| `lineups` | Starters and bench with formation and position, per feed; `status` is `predicted` or `confirmed` |
| `events` | Every shot, goal, card, foul, corner, offside and substitution with its minute, per feed; xG where the feed has it |
| `player_match` | One row per player per match per feed: minutes on and off, shots, shots on target, goals, assists, fouls, offsides, cards, saves, xG, xA |
| `team_match` | One row per team per match per feed: adds corners, blocks and possession |
| `referees`, `referee_assignments` | Referees and their matches. Empty until a source is found. |
| `odds` | Every price seen, with the time it was seen. Decimal odds. A rung "2+" is stored as over 1.5. |
| `settlements` | How bet365 settled a leg, entered by hand, for the bake-off |

## The bake-off (`bakeoff.py`, report in `docs/soccer_bakeoff.md`)

Twenty matches, the last four finished in each league. Three checks: a feed's box score against its own events; feed
against feed, with the share of milestone legs that would settle differently; and each feed against bet365's own
settlements. A check that cannot run is reported as not run.

First run, 1 December 2026: ESPN read for all 20. Its shots number counts blocked shots (851 of 851 player lines equal the
event count with blocked shots in; 126 differ with them out). The feed-against-feed check did not run (Understat down) and
the bet365 check did not run (no settlements entered). **ESPN is the feed in use provisionally**; the choice is not made
until both have run. Rerun `bakeoff` when Understat answers and settled legs are in `data/manual/bet365_settled/`.

## The price log

`pricelog` reads every price listed for matches kicking off in the next three days and writes one snapshot file to
`data/prices/` (gzip CSV, the `odds` table's columns). It is not scheduled yet: it runs when the command is run.
Prices are logged for grading and for testing against the close later. They are never an input to a probability.

## Open before phase 3

The spec's team-strength layer anchors on the betting market, its price gate needs a leg to beat the book's implied
chance, and its builder ranks tickets against the book's price. The platform rule "Odds never make a pick" (owner,
25 November 2026) forbids all three. The owner has to say which holds for soccer before phase 3 is built.
