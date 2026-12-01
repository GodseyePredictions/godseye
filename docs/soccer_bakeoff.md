# Soccer feed bake-off

Run 2026-12-01T17:13:12+00:00 UTC by `python3 -m soccer.run_daily bakeoff`. This page is written by the run; do not edit it by hand.

## Result

- **ESPN** was read for 20 matches.
- **Understat was not read**: understat page has no datesData: site says 'We will come back soon'. The feed-against-feed check did not run.
- **No bet365 settlements are entered** (`model/soccer/data/manual/bet365_settled/`), so no feed has been checked against how bet365 settles.

**Feed in use: espn, provisionally. The bake-off is not complete until both checks above have run.**

## The matches

| League | Kick-off (UTC) | Match | Score | ESPN id | Understat id |
| --- | --- | --- | --- | --- | --- |
| Premier League | 2026-11-29 14:05 | Fulham v AFC Bournemouth | 1-2 | 401879228 | not read |
| Premier League | 2026-11-29 14:05 | Crystal Palace v Hull City | 2-3 | 401879230 | not read |
| Premier League | 2026-11-29 14:05 | Brighton & Hove Albion v Newcastle United | 0-1 | 401879231 | not read |
| Premier League | 2026-11-29 16:30 | Arsenal v Manchester City | 2-2 | 401878753 | not read |
| La Liga | 2026-11-29 15:15 | Deportivo v Barcelona | 1-5 | 401882794 | not read |
| La Liga | 2026-11-29 17:30 | Celta Vigo v Villarreal | 1-2 | 401882795 | not read |
| La Liga | 2026-11-29 20:00 | Real Sociedad v Sevilla | 2-4 | 401882788 | not read |
| La Liga | 2026-11-30 20:00 | Espanyol v Getafe | 0-0 | 401882792 | not read |
| Ligue 1 | 2026-11-28 19:45 | Le Havre AC v Strasbourg | 1-3 | 401876391 | not read |
| Ligue 1 | 2026-11-29 14:00 | AJ Auxerre v Marseille | 0-2 | 401876393 | not read |
| Ligue 1 | 2026-11-29 16:15 | Toulouse v Stade Rennais | 3-2 | 401876386 | not read |
| Ligue 1 | 2026-11-29 19:45 | Lyon v AS Monaco | 1-3 | 401876389 | not read |
| Bundesliga | 2026-11-28 17:30 | VfB Stuttgart v Eintracht Frankfurt | 2-2 | 401884726 | not read |
| Bundesliga | 2026-11-29 14:30 | SC Freiburg v RB Leipzig | 2-2 | 401884724 | not read |
| Bundesliga | 2026-11-29 16:30 | TSG Hoffenheim v FC Augsburg | 0-4 | 401884725 | not read |
| Bundesliga | 2026-11-29 18:30 | Borussia Dortmund v Bayer Leverkusen | 1-2 | 401884727 | not read |
| Serie A | 2026-11-29 17:00 | AS Roma v Monza | 4-0 | 401874769 | not read |
| Serie A | 2026-11-29 19:45 | Como v Juventus | 3-0 | 401874994 | not read |
| Serie A | 2026-11-30 17:30 | Lecce v Atalanta | 1-2 | 401875095 | not read |
| Serie A | 2026-11-30 19:45 | Cagliari v AC Milan | 0-1 | 401875019 | not read |

## What each feed supplies

| Needed | espn | understat |
| --- | --- | --- |
| shots | yes | yes |
| shots on target | yes | yes, from shot outcomes |
| goals and assists | yes | yes |
| fouls | yes | no |
| offsides | yes | no |
| cards | yes | yes |
| corners (team) | yes | no |
| minutes | worked out from substitutions, added time not counted | yes |
| lineups and formation | yes | positions only |
| substitutions with time | yes | who replaced whom, no minute |
| referee | only weeks after the match, never before kick-off | no |
| shot-level xG | no | yes |
| cups and Europe | yes | no, five leagues only |

The Understat column is from its published format; it has not been confirmed on these matches.

## Check 1: ESPN's box score against its own events

A player's box-score number against the count of his plays in ESPN's event stream.

| Stat | Players checked | Players that differ | Agreement |
| --- | --- | --- | --- |
| Shots, counting blocked shots | 851 | 0 | 100.0% |
| Shots, not counting blocked shots | 851 | 126 | 85.2% |
| Shots on target | 851 | 3 | 99.6% |
| Goals | 851 | 0 | 100.0% |
| Fouls | 851 | 22 | 97.4% |
| Offsides | 761 | 2 | 99.7% |
| Yellow cards | 851 | 1 | 99.9% |

ESPN's shots number counts blocked shots: it equals the events with blocked shots included far more often than without.

## Check 2: feed against feed

Not run: the second feed was not available.

## Check 3: against bet365's settlements

Not run: no settled legs are entered.

## Notes from the run

- offside: the player caught could not be read from the text (2 times)
