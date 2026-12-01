# godseye soccer engine

One engine for five leagues (Premier League, La Liga, Bundesliga, Serie A, Ligue 1). The spec is
`docs/soccer-engine-spec.md`. The engine is standalone: it imports nothing from the NFL, NBA or NHL code; only
`model/common/` is shared.

**Built so far: phase 1 of 8, the data foundation.** There is no model yet and the engine makes no picks.

Run everything from `model/`.

    pip install pandas pyyaml pytest
    python3 -m soccer.run_daily season            # every fixture of the season in every competition; clubs, stadiums, seasons
    python3 -m soccer.run_daily results [DAYS|all]  # lineups, subs, events and stats of finished league matches
    python3 -m soccer.run_daily stadiums          # coordinates for stadiums that have none; writes data/stadiums.csv
    python3 -m soccer.run_daily suspensions       # bans worked out from cards and each league's rules
    python3 -m soccer.run_daily check             # is every club's fixture list complete in every competition?
    python3 -m soccer.run_daily pricelog          # the daily price log
    python3 -m soccer.run_daily sheets            # hand-entered bet365 prop prices into the price log
    python3 -m soccer.run_daily bakeoff           # the feed bake-off; writes docs/soccer_bakeoff.md
    python3 -m soccer.run_daily rebuild-prices    # reload the odds tables from the committed archive
    python3 -m soccer.run_daily site              # output/soccer_site.json
    python3 -m soccer.run_daily status            # row counts and null rates per table
    python3 -m pytest soccer/tests

A first build is `season`, `results all`, `stadiums`, `suspensions`, `rebuild-prices`: about 700 requests and ten minutes.
`data/soccer.sqlite` and `data/raw/` (every raw response, with the time it was fetched) are not committed.

## Layout

The same shape as the NHL engine, so soccer plugs into Godseye the same way.

| Path | What it is |
| --- | --- |
| `config.yaml` | Engine-wide settings: season, shared competitions, sources, bake-off, pipeline timing, price log |
| `leagues/<league>_<season>.yaml` | One file per league and season: size, cups, calendar notes, suspension rules, fitted baselines (later phases). Keys under `unverified` were written from memory and may not be relied on until checked. |
| `store.py` | The SQLite schema, point-in-time reads, row counts and null rates |
| `ingest/` | One reader per source: `espn.py`, `espn_odds.py`, `understat.py`, `sheets.py`, `geocode.py` |
| `suspensions.py`, `bakeoff.py` | Bans from cards; the feed bake-off |
| `run_daily.py` | Every command |
| `data/prices/` | The price archive (committed). `data/stadiums.csv`: stadium coordinates (committed). `data/manual/`: hand-entered sheets (not committed). |
| `output/` | `soccer_site.json`, `data_health.json`, `fixture_check.json`, `bakeoff.json` |
| `tests/` | Parsers on saved responses, and the maths |

Later phases add `features/`, `sim/` and `props/`, as in `model/nhl/`.

**Output contract.** `output/soccer_site.json` has the shape of `model/nhl/output/nhl_site.json`: `date`, `made_at`,
`status`, `games`, `multi`, `cashed`, `skipped`. Until there is a model it lists the coming matches with no slips and
status "data only". The site does not read it yet; that is phase 8.

## Sources and what each costs

| Need | Source | Cost | State |
| --- | --- | --- | --- |
| Fixtures in every competition, lineups, substitutions, events, player and team match stats (shots, shots on target, offsides, cards, fouls, team corners, minutes) | ESPN's public API | Free | Working. The feed in use, provisionally (see the bake-off). Minutes are worked out from substitutions and do not count added time. |
| xG | Understat | Free | **Down on 1 December 2026** ("We will come back soon"). The reader is written to the site's published format and tested on a made-up page only. No xG is loaded. |
| Main-market odds: match result and totals, about 20 UK books | The Odds API | 2 credits a league a run, about 10 a matchday, from the 500 free credits a month | Working, on. Stops at 200 credits left because the NBA and NHL slates share the key. Alternate totals, BTTS and double chance cost per match (1 credit a market a match) and are not requested. |
| bet365 match result, double chance, goal line | ESPN's odds API | Free | Working |
| bet365 prop prices | Hand-entered sheet (`data/manual/bet365/`) | Free | No sheet entered yet |
| DraftKings prop ladders (shots, shots on target, assists, offsides, fouls, tackles, saves, scorer, cards) | ESPN's odds API | Free | Working. Never shown as bet365's. |
| Stadium coordinates | OpenStreetMap Nominatim | Free | Looked up once, saved in `data/stadiums.csv` |
| Referee | ESPN, after the fact only | Free | **No source before kick-off.** ESPN names the referee for every August and September match (249 of the 596 played) and for none since: it is filled in weeks later. That builds referee history but cannot tell us who has tonight's match. |
| Manager | none | | **No free source.** ESPN lists no coaches for soccer. The `managers` table is empty. |

Not read from ESPN's odds: corners, team goals and both teams to score. It lists the over and the under (or the yes and
the no) as two rows that both say "over", so a price cannot be tied to its side.

Paid options, none bought. Prices are from search results on 1 December 2026, not from the providers' own pages; confirm
before buying.

| Provider | What it would add | Price found |
| --- | --- | --- |
| API-Football | Referee per fixture, coaches, a second stats feed for the bake-off | Free plan 100 requests a day (whether it covers the current season was not confirmed); paid from about $19 a month, 7,500 requests a day |
| Sportmonks | Referee, coaches, player stats, its own xG | 14-day free trial; entry price about EUR 29 a month, priced by league |
| The Odds API, paid | Soccer props from FanDuel, William Hill and others (not bet365), about 20 credits a match | $30 a month for 20,000 credits |

## Schema (`store.py`)

SQLite. Matches, clubs and players are known by ESPN's ids. Every row a stats feed supplies is keyed by `source`, so two
feeds sit side by side; the engine reads the one named in `sources.stats_feed`. Every per-match row carries `known_at`
(UTC), and `store.before()` returns only rows known strictly before a time.

| Table | Holds |
| --- | --- |
| `competitions` | The five leagues (tickets on) and their cups, super cups, Europe with its qualifying rounds, and internationals (intel only, tickets off) |
| `seasons` | Each competition's season and its dates |
| `league_config` | Each league-season file, key by key, with `verified` |
| `clubs` | Clubs and national teams. The 96 league clubs carry their league and home stadium. |
| `stadiums` | Name, city, country, latitude, longitude, and what the geocoder matched |
| `managers` | Empty: no source |
| `players` | Every player in a match-day squad this season |
| `referees` | Referees ESPN has named after the fact (108). `fixtures.referee_id` holds the match's referee where known. |
| `fixtures` | Every match in every competition: kick-off, sides, stadium, state, score |
| `lineups` | Starters and bench with formation and position, per feed; `status` is `predicted` or `confirmed` |
| `substitutions` | Minute, player on, player off |
| `match_events` | Every shot, goal, card, foul, corner, offside and substitution with its minute, per feed |
| `player_match_stats` | Per player per match per feed: minutes on and off, shots, shots on target, goals, assists, fouls, offsides, cards, saves; xG and xA when a feed has them |
| `team_match_stats` | Per team per match per feed: adds corners, blocks, possession |
| `suspensions` | Bans from red cards and yellow-card totals; `verified` 0 until the league's thresholds are checked |
| `odds_main` | Match result (home, draw, away), double chance, total goals at any line, BTTS, corners, cards. Decimal odds, with the time seen. |
| `odds_props` | Player markets. `format` is `milestone` (rung N+, line N-0.5), `ou` (an over/under line, either side) or `yes` (scorer, carded). Offsides can be stored both ways. Assist and score-or-assist are markets like any other. |
| `settlements`, `source_ids` | bet365 settlements for the bake-off; another feed's ids mapped to the engine's |

## Fixture graph

`season` loads every match of 2026-27 for 27 competitions: the five leagues, each one's cups and super cup, the Champions
League, Europa League and Conference League with their qualifying rounds, the UEFA Super Cup and Intercontinental Cup,
and three international competitions (UEFA Nations League, Africa Cup of Nations qualifying, friendlies), whose dates are
the international windows. `check` confirms each of the 96 clubs has all its league matches, home and away, and that
every match ESPN lists on the club's own schedule, in any competition, is in the table. Pre-season friendlies are left out
on purpose (`ignored_competitions`). Cup rounds not yet drawn do not exist anywhere yet, so `season` has to be rerun as
draws are made. Internationals outside those three competitions (Asia and the Americas) are not loaded.

## The price log

`pricelog` reads every price listed for matches kicking off in the next three days and writes one timestamped file to
`data/prices/` (gzip CSV). A file is never overwritten. `sheets` does the same for each hand-entered bet365 sheet.
Scheduled daily at 08:45 UTC. Prices are logged for grading and for testing against the close later; they are never an
input to a probability.

## The bake-off (`bakeoff.py`, report in `docs/soccer_bakeoff.md`)

Twenty matches, the last four finished in each league. Three checks: a feed's box score against its own events; feed
against feed, with the share of milestone legs that would settle differently; and each feed against bet365's own
settlements. A check that cannot run is reported as not run.

1 December 2026: only the first check ran. ESPN's shots number counts blocked shots (851 of 851 player lines equal the
event count with blocked shots in; 126 differ with them out). **The comparison against bet365 settlement has not been
done**: no settled legs are entered (`data/manual/bet365_settled/`), and Understat was down. ESPN is the feed in use
provisionally.

## Pipeline timing (designed for, built in phase 6)

Settings are under `pipeline` in `config.yaml`.

1. **Picks set early**, about 48 hours out, on predicted lineups (`lineups.status = 'predicted'`). Tickets are provisional.
2. **Team-news check 90 minutes before kick-off**: injuries, suspensions, late news. Official lineups are not out yet.
3. **Final automatic pass the moment the official lineups publish** (about 60 to 75 minutes out). The feed is polled from
   80 minutes out; when a confirmed XI appears (`lineups.status = 'confirmed'`, with its `known_at`), the engine reruns,
   legs on players not starting come off, and tickets lock.

Every table keeps `known_at`, so each of the three runs can be replayed later with only what it could have known.

## Open before phase 3

The spec's team-strength layer anchors on the betting market, its price gate needs a leg to beat the book's implied
chance, and its builder ranks tickets against the book's price. The platform rule "Odds never make a pick" (owner,
25 November 2026) forbids all three. The owner has to say which holds for soccer before phase 3 is built.
