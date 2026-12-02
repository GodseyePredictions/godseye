# Godseye Soccer Engine: Build Spec

Dec 1, 2026 · Gurtaj Sandher

In this repository the engine lives in `model/soccer/`. It is standalone: it imports nothing from the NFL, NBA or NHL code and reuses only `model/common/`. The platform rules in `CLAUDE.md` apply, in particular "odds never make a pick" and the four-step slip rule; this copy of the spec has been amended to follow them (1 December 2026).

## The short version

Build one soccer engine with five league configurations, not five algorithms. The edge comes from knowing who plays and for how long, then simulating the whole match so every leg on a ticket is priced together.

The engine is five layers, each feeding the next:

1. **Team strength.** Expected goals for each side, per league, from the engine's own ratings.
2. **Context.** Every fixture in every competition for every club: rest days, travel, and how much this match matters compared with the next one.
3. **Lineups and minutes.** Probability each player starts, and how long he stays on.
4. **Market models.** Shots, shots on target, goals, assists, corners, offsides, cards, each with its own drivers.
5. **Match simulator.** Tens of thousands of simulated matches that produce the true joint probability of any SGP.

The calls I would make:

- **Team strength comes from the engine's own data.** Expected goals, lineups, schedule and matchups only. Odds are never an input (platform rule, 25 November 2026). Spend the modelling effort on lineups, minutes and props.
- **Treat congestion and travel as a lineup problem.** A tired schedule mostly shows up as rotation and early substitutions, not as a flat team penalty.
- **No confirmed start, no leg.** Same gate as your CFB availability rule. Tickets stay provisional until lineups drop about an hour before kickoff.
- **Simulate, never multiply.** Soccer legs are heavily correlated through game state. Multiplying leg probabilities misprices almost every SGP.
- **Release league by league.** All five run on the same code. Each goes live only after its own calibration passes.

## Why soccer needs its own engine

The NFL, NBA and NHL engines share a shape, but soccer breaks six of their assumptions. It runs as its own engine with the same ticket rules and output format.

| Factor | NFL / NBA / NHL engines | Soccer | What it forces |
| --- | --- | --- | --- |
| Scoring | Many scoring events | About 2 to 3 goals a match | Model chances (xG), not goals. Results are noisy. |
| Draws | Rare or impossible | Roughly a quarter of matches | Three-way pricing and a low-score correction |
| Substitutions | Players rotate in and out | Five subs, and a player who comes off never returns | A sub-off time model for every starter |
| Schedule | One competition | League, domestic cups, Europe and internationals overlap | A fixture graph across all competitions |
| Availability | Inactives and injury reports | Starting XI confirmed about an hour before kickoff | A two-stage pipeline: predicted, then confirmed |
| Officials | Minor effect on props | The referee is the largest single driver of cards | A referee model |

Prop counts are also small. A shots-on-target line sits at 1 or 2, so one blocked shot or a 60th-minute substitution decides the leg. That is why minutes matter more here than in any of your other engines.

## Data stack

Soccer needs one paid stats feed, one prop-odds source, and a price archive you start building on day one. Your current setup does not cover soccer props.

| Need | Options | Note |
| --- | --- | --- |
| Player and team match stats: shots, shots on target, corners, offsides, cards, fouls, minutes, lineups, substitutions | Lean build: ESPN's free soccer API first. Paid options: [Sportmonks](https://www.sportmonks.com/football-api/premier-league-api/), [Goalserve](https://www.goalserve.com/sport-data-feeds/soccer-api/description/5), [StrikerAPI](https://sportsapis.dev/apis/strikerapi), API-Football | All list these fields. Pick one after a bake-off (see below). |
| Shot-level xG | Understat for the five leagues, or the stats feed's own xG | FBref [lost its advanced stats in January 2026](https://www.thestatsapi.com/blog/best-football-statistics-websites), so the old free route is gone. |
| Prop odds | [SportsGameOdds](https://sportsgameodds.com/sports/soccer-odds-api), [TheStatsAPI](https://www.thestatsapi.com/docs/api-reference/matches/player-odds-v1), or manual bet365 CSV as in the CFB algo | The Odds API says its player props are [mainly US sports and US books](https://the-odds-api.com/sports-odds-data/betting-markets.html). |
| Moneyline, totals, handicaps | The Odds API (already in use), or DraftKings via ESPN while it has no credits | For listing and pricing rungs only. Never a model input. |
| Cross-league strength | ClubElo ratings (from memory, verify access) | Needed for European and cup matches. |
| Referee assignments, suspensions, injuries | Stats feed plus league sites | Referee is required for any card leg. |
| Stadium coordinates | Static table, built once | Drives travel distance. |
| Historical results, team stats, referee, closing odds | football-data.co.uk archive | Team shots, shots on target, corners, fouls, cards and (Premier League) referee per match. Odds kept as a diagnostic only. |

Three things to settle before writing model code:

- **Run a bake-off.** Pull the same 20 matches from two feeds and compare shots, shots on target and cards against how bet365 settled them. Definitions differ between data companies, and a blocked shot counted differently flips legs.
- **Start logging prices now.** Historical prop odds are hard to buy. Without your own archive you can test whether probabilities are accurate, but not whether they beat the price.
- **Confirm cost on each provider's pricing page.** I have not quoted prices because the plans that include player stats and odds vary and change.

## Layer 1: Team strength

The output of this layer is two numbers per match: expected goals for the home side and for the away side. Everything downstream scales off them.

**How it is built**

- **Attack and defence ratings from xG, not goals.** Each team gets an attacking and a defensive rating per league, fit on chance quality created and conceded. Recent matches weigh more. The decay rate is tuned by backtest, not guessed.
- **Home advantage per league.** It differs by league and by club, so it is a fitted parameter.
- **A score matrix with a low-score correction.** A Dixon-Coles style adjustment fixes the 0-0, 1-0, 0-1 and 1-1 cells, which plain Poisson gets wrong. This matrix prices moneyline, draw, totals and both-teams-to-score.
- **No market blend.** The platform rule "odds never make a pick" (25 November 2026) applies: the score matrix comes only from the engine's own ratings and context. Book prices confirm a rung is listed, keep a slip in its price range, and say what it pays. Nothing more.

This mirrors your anytime-TD rebuild: team expected goals first, player share of them second.

**The cases that break a simple model**

- **Europe and cups.** A Bundesliga side against a Serie A side has no shared league table. Cross-league Elo ratings translate strength between leagues.
- **Lower-division cup opponents.** Data is thin. At launch, ingest these matches for minutes and fatigue but issue no tickets on them.
- **Promoted teams.** Start them on a prior built from second-division results and squad value, then let top-flight matches take over.
- **Manager changes.** Apply a regime filter like the CFB starter-regime rule. Squad quality carries over. Style parameters such as pressing, line height and corner rate reset and relearn.

## Layer 2: Context (congestion, travel, match importance)

This is the layer you described, and the research says to build it differently than instinct suggests. Short rest barely moves team results on average, but it clearly changes who plays.

An 11-year UEFA study found [no link between recovery days and team results](https://pubmed.ncbi.nlm.nih.gov/23851296/), apart from Europa League weeks. The same study found muscle injury rates about 32% higher with four or fewer days of rest than with six or more. A separate review found fewer players complete 75 to 90 minutes when a European match sits midweek, with [wide midfielders and strikers rotated most](https://www.hud.ac.uk/news/2020/november/football-fixture-congestion-new-study/).

So context features feed the lineup and minutes layer first. A small direct team adjustment is allowed only if the backtest earns it.

**The fixture graph**

One table holds every match for every club across league, domestic cups, Super Cups, Champions League, Europa League, Conference League and international windows. From it, each match gets:

| Feature group | Features |
| --- | --- |
| Rest | Days since last match, days until next match, matches in the last 7, 14 and 30 days |
| Player load | Minutes per player in the last 7, 14 and 30 days, including national-team minutes |
| Travel | Distance since last match, whether the last match was a European away trip, return time before kickoff |
| International duty | Players back from long-haul national-team travel within 72 hours |
| Sandwich | Importance of the previous match and of the next match, relative to this one |

**Match importance**

Importance is computed, not hand-labelled. A season simulation runs for each league every matchday. For each club it measures how much a win in this match shifts its odds of the title, a Champions League place, Europe, or relegation. That swing is the leverage score.

Cups and Europe get their own leverage rules:

- **Two-leg ties.** A second leg with a three-goal lead is a rotation match. A second leg at level is not.
- **European league phase.** A club already through or already out rotates in the final rounds.
- **Domestic cups by round.** Early rounds against lower-division sides draw the heaviest rotation.
- **Dead rubbers.** Late-season matches for clubs with nothing left to gain or lose.

**Manager profile**

Rotation is a manager habit more than a league habit. Each manager gets fitted parameters: changes made per match at a given rest gap, how much he rotates in cups, and when he makes substitutions. A new manager starts on the league average.

**Travel**

Domestic travel inside these five leagues is short, with island and cross-country trips as the exceptions. The larger effect is a long European away trip followed by a weekend league match. Travel goes in as a measured feature and the backtest sets its weight.

## Layer 3: Lineups and minutes

This layer carries most of the edge. A prop is a rate multiplied by minutes, and books are slowest to adjust for minutes.

**Stage A: predicted lineup (from 48 hours out)**

Each squad player gets a probability of starting, built from:

- Starts in the last five matches and his place in the depth order
- Injury and suspension status. Suspensions are rule-based and known in advance.
- Minutes load and rest gap from Layer 2
- The manager's rotation profile
- Leverage of this match against the next one
- Press-conference and team-news updates, scanned the day before

Yellow-card suspension thresholds differ by league and by competition, and cards do not carry between them. They live in a per-season config file checked against each rulebook.

**Stage B: confirmed lineup (about one hour before kickoff)**

When the official XI drops, the whole engine reruns with start probability set to 1 or 0. Tickets move from provisional to final. Any leg on a player who is not starting is removed.

**Minutes given a start**

Each starter gets a sub-off time curve, not a single number. The inputs:

- Position and age. Centre-backs and keepers usually finish. Wingers and strikers come off most.
- The manager's substitution timing
- Minutes load, and any return-from-injury cap
- Game state. Leading sides withdraw attackers. Trailing sides add them.
- A yellow card. Booked players get hooked earlier.

Bench players get a probability of coming on and an entry-time curve.

**Role**

Two players with identical minutes can have very different prop profiles. The role table tracks, per player:

- Position within the formation used that day, for example winger or wing-back
- Penalty, free-kick and corner duties, with the next taker in line when the first choice is off
- Share of team shots, key passes and touches in the box while on the pitch

A change of set-piece taker is one of the fastest ways a shots or assist line goes stale.

## Layer 4: Market models

Every player market uses the same skeleton: the team's expected volume, times the player's share while on the pitch, times his expected minutes, adjusted for opponent and game state.

| Market | Core driver | Biggest adjustments |
| --- | --- | --- |
| Moneyline, draw, double chance, match total goals, BTTS | Score matrix from Layer 1 | Confirmed lineups, leverage |
| Team and player shots | Team shot volume and the player's shot share | Opponent shots allowed by zone, game state, set-piece duty |
| Shots on target | Shots times on-target rate | Shot location mix, rate shrunk toward the position average |
| Anytime scorer | Player xG share of team expected goals | Penalty duty, minutes, opponent keeper |
| Assist | Expected assists and key-pass share | Corner and free-kick duty, who the finisher is |
| Score or assist | Combined from the simulation | The two are linked through team goals, so never added by hand |
| Corners | Team crossing and blocked-shot volume | Game state. A favourite chasing a goal piles up corners. |
| Offsides | Attacker runs in behind against the opponent's line height | Opponent's defensive style, league-season baseline |
| Cards | Referee card rate | Derby or high-stakes flag, team foul rates, player fouls per 90, direct matchup |

**Notes by market**

- **Shots and shots on target are the workhorse legs.** They have the highest volume, the most stable player rates and the clearest link to minutes. Launch with these.
- **Scorer and assist use xG and expected assists, never recent goals.** Same principle as your anytime-TD rule: matchup and opportunity share, not who scored last week.
- **Cards need three inputs together.** The referee, the fixture's temperature and the individual duel, such as a full-back facing an elite dribbler. No referee assignment, no card leg.
- **Corners and offsides are style matchups.** A team that attacks wide against a low block produces corners. A striker running behind a high line produces offsides.
- **Offsides are the noisiest market.** Counts are low and detection rules shift baselines between leagues and seasons. It launches on over/unders and milestone rungs, held to a higher probability floor than the other markets.

**Distributions**

Shots, corners and fouls are overdispersed, so they use a negative binomial rather than Poisson. Shots on target are a thinned version of shots. Cards and goals per player are near-binary. Getting the distribution right matters most on the 70% floor rungs, where the tail decides the leg.

**Sample rules**

Player rates are shrunk toward a position and role average until the sample is large enough. A new signing starts from his previous-league rates, translated by league strength.

## Layer 5: Match simulator and SGP builder

The simulator plays each match tens of thousands of times in short time slices, and the SGP probability is the share of runs where every leg hits. This replaces any hand-set correlation table.

**How one simulated match runs**

1. Draw the lineup. Before confirmation this samples from start probabilities. After, it is fixed.
2. Step through the match in five-minute slices.
3. In each slice, draw goals, shots, corners, fouls and cards from rates that depend on the current score and the players on the pitch.
4. Assign each event to a player by his share.
5. Apply substitutions from the sub-off curves, reacting to score and cards.
6. Record every stat for every player and team.

Because rates react to the score inside the run, correlation appears on its own. If the underdog scores first, the favourite's shots and corners rise for the rest of that run.

**Correlations the simulator captures**

| Pair | Direction | Why |
| --- | --- | --- |
| Team to win and its striker to score | Positive | Same goals |
| Striker 2+ shots on target and striker to score | Positive | Same shots |
| Favourite trailing and favourite corners over | Positive | Chasing the game |
| Tight match and cards over | Positive | Stakes stay high late |
| Favourite winning big and cards over | Negative | Blowouts cool down |
| Match under and shots-on-target overs | Negative | Fewer chances overall |
| Attacker props and his early substitution | Negative | Leading sides rest attackers |

The last row is your blowout risk in soccer form. A star in a comfortable win often leaves on 60 minutes.

**Building tickets**

Your standing rules carry over as written:

- Legs default to floor rungs at 70% or better. Edge rungs are singles only.
- At most one leg below 65%.
- Best legs from either team, no forced one-sided story.
- Six to eight legs as the preferred size, with a four-leg option.

The builder searches leg combinations and ranks tickets by the model's simulated chance alone, never by value against a price. Prices only keep a slip inside its price range and say what it pays. Positively correlated legs hold more of their probability when combined, so they rise naturally.

**The math to keep in view**

Six independent 70% legs hit about 12% of the time. Eight hit about 6%. At 80% per leg those become 26% and 17%. Correlation lifts these, but book margin compounds on every leg added. The simulator's job is to show the true number beside the payout so the ticket is a choice, not a hope.

## League profiles

The five leagues differ in calendar, cup load and style, and each difference lands in a config file rather than in separate code. Structural details below are from memory and get verified when the season calendar file is built.

| League | Size | Cup and calendar load | What the config must handle |
| --- | --- | --- | --- |
| Premier League | 20 clubs, 38 matches | Two domestic cups. No real winter break. Heavy festive run. | The densest schedule of the five. Deepest squads, so rotation is common even at mid-table clubs. |
| La Liga | 20 clubs, 38 matches | One cup with two-leg semi-finals. A mid-season Super Cup played abroad in recent years. | Historically the most cards. Referee model matters most here. Island away trips. |
| Bundesliga | 18 clubs, 34 matches | One single-leg cup. A proper winter break. | Historically the most goals per match. Form resets after the break. A relegation play-off raises late-season stakes. |
| Serie A | 20 clubs, 38 matches | One cup that top seeds enter late. A mid-season Super Cup played abroad in recent years. | Tactical variety in formations, so role tracking for wing-backs matters. Long north to south trips. |
| Ligue 1 | 18 clubs, 34 matches | One single-leg cup. | One dominant club skews totals and handicaps. Longest domestic distances. A relegation play-off. |

**What is fit separately for each league and season**

- Goals, shots, corners, offsides and cards baselines
- Home advantage
- Referee pool and each referee's card rate
- Suspension rules
- Substitution timing norms

**Europe changes the calendar for the top clubs**

Since 2024-25 the Champions League and Europa League run an eight-match league phase into January, then a play-off round in February. Clubs in Europe now carry midweek matches through the winter. The fixture graph has to include all three European competitions from day one, even if no tickets are issued on them.

## Backtesting, grading and leg gates

A league goes live only when its probabilities are proven honest on matches the model never saw. Calibration is the test, not win rate over a few weekends.

**Backtest design**

- **Walk forward.** Train on past seasons, predict the next matchday, roll on. No future data leaks in.
- **Calibration by market and league.** Legs the model calls 70% must hit close to 70%. Check every market in every league separately.
- **Against the closing line, as a diagnostic only.** Closing odds are logged and compared after the fact. They never feed back into a probability; the engine corrects itself from graded results.
- **Lineup realism.** Stage A is tested using only what was known 24 hours out. Stage B uses confirmed lineups.
- **Ticket level.** Simulated SGP hit rates are compared with actual hit rates across thousands of historical ticket builds.

Prop prices cannot be backtested until the price archive exists. Until then the honest claim is accurate probabilities, not proven profit.

**Gates a leg must pass**

| Gate | Rule |
| --- | --- |
| Start | Player is in the confirmed XI |
| Availability | No unresolved injury doubt or minutes cap |
| Sample | Enough minutes in the current role and under the current manager |
| Referee | Assigned and in the database, for any card leg |
| Floor | Simulated probability of 70% or better for SGP legs |
| Listed | The book lists the exact rung, with its price (step 4 of the four-step slip rule) |
| Settlement | The market's stat definition matches the data feed |

**Weekly grading**

Same report-card workflow as the NFL algo: every leg and ticket graded, hit rate by market and league, calibration drift, and closing line value as a diagnostic. Misses are tagged by cause, such as early sub, lineup surprise, red card or plain variance. The tags show which layer needs work.

## Build sequence

Eight phases, issued to Claude Code in this order. Each one ends with something testable before the next begins.

1. **Data bake-off and schema.** Compare two stats feeds on 20 matches. Choose one. Define tables for competitions, fixtures, lineups, events, player-match stats, referees and odds. Start the daily bet365 price log.
2. **Fixture graph and context engine.** Load every competition for every club in the five leagues. Compute rest, load, travel and sandwich features. Build the season simulation for leverage.
3. **Team strength and score matrix.** Fit ratings per league, add cross-league Elo. Backtest moneyline and totals against results, with closing odds logged as a diagnostic.
4. **Lineup and minutes model.** Start probabilities, sub-off curves, manager profiles, role and set-piece tables. Backtest predicted against actual lineups and minutes.
5. **Market models.** Shots and shots on target first, then scorer and assist, then corners, then cards with the referee model, then offsides.
6. **Simulator and SGP builder.** Time-sliced simulation, ticket search, your ticket rules, provisional and final states.
7. **Backtest harness and grading.** Walk-forward runs, calibration reports per market and league, weekly report cards.
8. **Godseye integration.** Soccer as its own engine with the same output contract as NFL, NBA and NHL. Lineup-lock alerts, chat advisor access to simulated probabilities, slip audit support.

**Rollout**

All five leagues load data from phase 1. Picks go live one league at a time as each clears calibration, most likely Premier League first because its data and prop menus are deepest. Cup and European matches feed context from the start and get their own tickets later.

One timing note: the fixture graph, suspension rules and referee pools are rebuilt each July when new season calendars publish.

## Decisions made (Dec 1)

All six calls are settled, plus two added markets. One timing point is still open.

- **Scorer legs: the algo decides.** A scorer or score-or-assist leg joins an SGP when it clears the 70% floor and the simulation shows it lifts the ticket. Otherwise it goes on its own ticket.
- **Pick timing: set early, verify before kickoff.** Picks are set ahead of time and rechecked at 90 minutes out.
- **Prop format: milestones.** bet365 soccer props are built as milestone rungs, same as the NFL ladders.
- **Cups and Europe: intel only at launch.** They feed fatigue, rotation and minutes. No tickets on them yet.
- **Budget: lean.** Free and low-cost sources first, manual bet365 CSV for prop prices, revisit once Godseye earns.
- **Offsides: in.** Covered as over/unders and as milestone rungs at 1, 2 and 3.
- **Added: double chance.** Win-or-draw for either side, priced straight from the score matrix.
- **Added: match total goals.** Over/under and alternate totals, also from the score matrix.

**Still open: the 90-minute check.** Official lineups usually publish 60 to 75 minutes before kickoff, so a check at 90 minutes runs before they exist. The recommended flow is a team-news check at 90 minutes, then an automatic final pass the moment lineups publish.
