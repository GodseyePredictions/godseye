# Godseye Predictions

Godseye is a paid sports betting prediction platform. Subscribers log in, see algo picks, get their own bet slips audited, size bets with a bankroll engine, and talk to a 1-to-1 chat advisor. NFL first, NBA next, CFB after.

## One algorithm per sport

Each sport has its own algorithm. NFL has its own, NBA has its own, CFB will have its own. They are separate from one another.

- **Code:** NFL lives in `model/*.py` (plus the imported console in `public/console`). NBA lives in `model/nba/`. NHL lives in `model/nhl/`. Soccer lives in `model/soccer/`. None imports another. Only sport-neutral helpers (HTTP, odds maths, odds feed, ticket search) go in `model/common/`.
- **Rules:** ticket rules, probability floors and book formats are per sport. A rule in one sport's section does not apply to another sport unless that sport's section says so. When the two disagree, the section for the sport being worked on wins.
- **Output:** each algorithm writes its own output. A pick shown under a sport comes only from that sport's algorithm.
- **Changes:** work on one sport must not change or break another sport's code, config or output.

The "Platform rules" below apply to every sport.

## Platform rules (all sports)

### Non-negotiable product rules

- **Algo picks only.** Every pick, leg, swap or add comes from the Godseye algorithm for that sport. No expert, media or consensus picks. Web lookups are for official injuries, inactives and rosters only.
- **The LLM never does the math.** Claude reads screenshots, calls tools and explains results. Probabilities, edges, correlations and stakes come only from the Python algos and the staking engine. If a tool doesn't return a number, the agent doesn't state one.
- **Unrated means unrated.** A leg the algo doesn't cover is labelled "unrated". Never guess.
- **Odds never make a pick (owner, 25 November 2026).** Every probability and every pick comes from the sport's own algorithm and its own inputs: its metrics, game intel, personnel, offensive and defensive matchups, travel, indoor or outdoor, turf or grass, weather, and offensive and defensive play-calling tendencies. Sportsbook odds are never an input to a probability and never a reason to add, drop or change a leg. Odds are used for three things only: to confirm the book lists a rung, to keep a slip inside its price range (so legs are not added to chase a bigger payout), and to tell the user what a slip pays. An algorithm corrects itself from graded results, not from book prices.

### How every slip is made (owner, 25 November 2026)

No slip for NFL, NBA or NHL is generated or published unless it goes through all four steps, in this order:

1. **Matchups first.** Read the game through the sport's own metrics: offence against the defence that faces it (rush offence vs this rush defence, receivers vs the coverage on receivers, tight ends vs the coverage on tight ends; the NBA and NHL equivalents), offensive and defensive play-calling tendencies, personnel, travel, turf or grass, indoor or outdoor, weather.
2. **Find the mismatches.** Mark each player's matchup strong, neutral or weak from those metrics, with the reason.
3. **Set each rung by the mismatch.** A strong mismatch may take a higher rung; a neutral matchup takes a floor rung; a weak one stays conservative or comes off the slip. Not every leg is the lowest rung.
4. **Price from the live feed.** Every leg carries the price a sportsbook lists for that exact rung (The Odds API, key in `ODDS_API_KEY`), and a leg with no listed rung is not used. Nothing public shows a price that did not come from a book. The algorithm's own fair price is never shown as a price.

### Which slips are issued (owner, 1 December 2026)

From the retrospective on every slip graded from 11 to 30 November. These hold in every sport; each sport's section says how it applies them.

- **Core card.** Each game's core slip is its highest-chance 4-leg. It is shown first, in every sport.
- **The long tail stops.** A slip type that grades far under its call is stopped, or shown after the core slips. No slip the algorithm gives under 5% is issued, except one labelled lotto a day in each sport. (The NHL's anytime scorer triples and quadruples are a further exception the owner made on 2 December: see the NHL section.)
- **Self-learning on slip legs.** Each engine corrects its probabilities from graded results, fitted on the legs that made issued slips: those are the legs the builder liked best, which is where over-calling shows. One shift per market, shrunk by sample size and capped. The raw probability is kept beside the corrected one, and every update is logged with a timestamp.
- **Minimum price (owner, 4 December 2026).** "Build out all NBA NHL slips for today with minimum +100 odds". And that evening: "Please make 4 leg 6 leg 8 leg. Money line for nba and nhl. For nhl same builds as yesterday. Sometimes your builds fall -300 and they don't make sense. They are to safe with no value. I want the slips built like we always do just the minimum odds need to be +100 for today across nba and nhl".
  - It is for the NBA and NHL slates of 4 December and the cross-game slips built from them. Every slip type is built as it always is; the price floor is the only change. From the first slate of 5 December each engine's setting is off again, unless the owner says to keep it.
  - Every slip issued pays +100 or longer at its listed price: the legs' listed prices multiplied, one book a slip. Same-game slips too (owner, 4 December, when the master session proposed +150 for them: "+100 for SGPs please."). A single's price, or that of a slip with one leg a game, is exact. An app prices same-game legs together and shows a shorter price than the legs multiplied, and a same-game slip says so.
  - The price picks no leg. A slip is still the highest-chance combination its standing rules allow, among those that reach the minimum; the price only sets the range. A type or size with none is not issued and says why.
  - A single under +100 is not issued, so a moneyline pick is not a single while this is on. Every game's moneyline read stays on the Moneylines view, and the lines that clear the bar are joined into parlays of +100 or longer.
  - Settings: each engine's own (`slip_min_price` and `slip_min_price_same_game` in `model/nba/config.py`; `tickets.min_slip_price` and `tickets.min_slip_price_same_game` in `model/nhl/config.yaml`); for the cross-game slips `MIN_PRICE` in `model/cross/parlays.py` and `min_price` in `model/cross/build.py`. None switches it off.
  - Prices are the engines' free feeds, read at build time (DraftKings through ESPN, the NHL partner feed; The Odds API when it has credits).

### Moneyline picks and cross-sport slips (owner, 1 December 2026)

- **Moneyline picks (NBA and NHL).** A moneyline pick is the side the sport's own game simulation gives the higher win chance, issued as a single when that chance clears the sport's bar (NHL 70%, NBA 75%; each sport's config) and a book lists the moneyline. Odds never choose the side. Every game's moneyline read (side, chance, listed price, and pick or why not) is shown on the sport's "Moneylines" view, whether or not it is a pick. The NFL algorithm issues no moneyline pick.
- **Cross-sport slips** (`model/cross/build.py`; `cd model && python3 -m cross.build`). A cross-sport slip joins slips each sport's own algorithm has already issued. The joiner rates nothing and imports no sport's code.
  - **Multi-SGP:** each sport's highest-chance core slip (its best 4-leg) joined, two sports and then three.
  - **Moneyline:** each sport's highest-chance moneyline pick joined. It needs a pick in at least two sports; otherwise none is issued and the page says why.
  - The chance is the parts' own chances multiplied, because games in different sports do not affect each other. The price is the parts' listed prices multiplied; each sport prices its legs at its own book, and the slip says which.
  - Only games that have not started are used, a slip locks at its first start, and nothing under 5% is issued.
  - A slip a sport built under relaxed rules is never a part (`_filled` in `model/cross/build.py`): the NBA fill ladder of 2 December fills a size its standing rules cannot build and says so on the slip, and that slip stays on its own game's tab. Cross-sport slips, parlays by price and Algo Picks join standing-rule slips only (master session, 2 December, until the owner says otherwise).
  - **Cross-sport lotto (owner, 3 December: "Do a Lotto Parlay - NFL ATDs tonight + NHL goal scorers for tonight")** (`lotto` in `model/cross/build.py`). The NFL game's anytime TD double joined with the NHL's most likely anytime scorer double. It is built on request only: `CROSS_LOTTO=1 python3 -m cross.build` asks for it, and once issued every later run keeps it up to date until it locks. It is labelled a lotto and is the one slip on the page under 5%. It is also the one exception to the rule above: when the NFL double was filled on request, the lotto carries it and repeats that slip's note. With a part missing none is issued and the page says why. NFL legs carry no price while the rungs come from ESPN, so the lotto shows no joined price.
  - They are shown on their own page (`/cross`, `src/components/CrossApp.tsx`), never under a sport. Every slip issued is logged in `model/output/cross_sport_ledger.json`, which is private.

- **Parlays by price, and moneyline & spread parlays (owner, 1 December)** (`model/cross/parlays.py`, built by the same `cross.build`). Parts are each sport's issued slips and its listed moneylines and spreads (alternates included) with the engine's own chance, at most one part per game. Ranges: +100 to +160, +180 to +250, +300 to +500, +600 to +1000, +1200 and longer. Each parlay is the highest-chance set whose listed prices land in the range; the price only sets the range. Moneyline & spread parlays (owner, 2 December: "3 for NBA and 3 for NHL. Then do 2 between NBA and NHL") are built in `model/cross/tiers.py` from lines that clear the sport's bar (NHL 70%, a plus puck line 80%, both goalies confirmed; NBA 75%): each sport's most likely lines, one per game, as its three longest sets of two to five legs, and two across the NBA and NHL (one line from each, then two from each). A sport with fewer than two lines that clear gets none, and the page says why; a line under the bar is never put on the site. They are shown on each sport's "Moneylines" view and on the "Parlays" page (`/cross`).
- **Algo Picks: cross-game picks by tier (owner, 2 December)** (`model/cross/tiers.py`, built by the same `cross.build`). "Issue Algo Picks but only Cross Game picks from the Algo. Make this a tiered approach. Also issue earlier games combined vs the later games combined. +150 +250 +350 +450 +600 +1000."
  - Per sport (NBA, NHL). Parts are the sport's issued slips and its lines that clear the bar, at most one part per game, two games or more. A tier's pick is the highest-chance set that pays at least its label and less than the next (+1000 has no top). The price only names the tier.
  - Three sets: every game, the early games and the later games. Early games start within an hour of the night's first start, and an early pick carries a game that starts before the hour is up; later games start an hour or more after the first. A game on the hour may be on both.
  - Nothing under 5%; a tier with no pick says why. A pick locks at its first start and is logged in the cross-sport ledger.
  - The NBA and NHL consoles open on Algo Picks with every game's tab in view (`AlgoPicks` in `src/components/AlgoPicks.tsx`). The NBA "Betting Strategy" tab lists the night by start window (`WindowStrategy`): each window's core slips, moneyline picks and the cross-game picks still open in it. Stake numbers there come only from the member's settings through the staking module.

### GodsEye Ladder Challenge (owner, 3 December 2026)

Owner, 3 December: "I want you to create the ladder challenge for tonight's NFL games. Have an option for NHL. Option for NBA. Make 2 options per sport. Publish it. Create a tab that says "GodsEye Ladder Challenge"." This replaces the 25 November reads that the ladder was in-house and left the NHL out.

- **The plan** (owner, 25 November; `PLAN` in `model/cross/ladder.py`, drawn by `src/lib/ladder.ts`): $100 to $50,000, one rung at a time. A rung pays +100 to +200. The first rung is split into two $50 slips in different games. The $100 stake comes off after rung 3; from rung 5 on, 20% of every win is banked; banked money never goes back on.
- **Tonight's options** (`model/cross/ladder.py`, built by the same `cross.build`): two for each of NFL, NHL and NBA, the first the algorithm's pick, shown outlined. The builder rates nothing and imports no sport's code: a play is made only of what the sport's own algorithm issued.
  - **Exact prices first.** A straight single, or a parlay of up to four legs from different games at one book. Legs are the legs on the sport's issued standing-rule slips, its lines that clear the bar, and the NFL anytime TD board's singles that are not held. The chance is the legs' chances multiplied; the price is the listed prices multiplied.
  - **Same-game joins only when a sport has too few exact-price plays**, and only when the listed prices multiply to +150 or longer: an app prices a same-game slip shorter than its legs multiplied (owner, 25 November: a ladder slip priced −225 in the app). The slip says it is a rung only if the app shows +100 to +200.
  - **The pick is the highest-chance play in the range.** The price only keeps a play in the range. Option 2 is the next-highest that shares no player with the pick; up to three more are listed as next in line.
  - **No listed price (the NFL while its rungs come from ESPN):** the range is checked by the algorithm's chance (33.3% to 50%) and no price is shown.
  - Only games that have not started. An option locks at its first start and is kept as issued; until then every `cross.build` rebuilds it. NHL options carry the test-slip note. Filled or relaxed slips, fill legs, lotto legs and unverified rungs are never used.
  - **Refills (owner, 3 December evening, after the 7:00 pm ET games had started: "Update cash out ladder challenge").** A locked option can no longer be placed. Once one of a sport's options has locked, the next `cross.build` issues that sport's next two options from its games still to start: only games 15 minutes or more away (`refill_lead_min`). A refill keeps clear of every player on an option already locked that night; when no play in the range does, it may carry them, and the slip says so and that it does not go beside the locked one. The first of the two is the pick. The page leads with the open options and lists the latest two locked ones below them, as issued (`show_locked`). Every option issued is logged.
  - **After midnight ET (master session, 4 December).** Until a sport issues an option for the new day, last night's locked options stay on the page, as issued, for 12 hours after their first start (`show_locked_hours`), and NHL ones keep the test-slip note. The page's day (`date`) is the day of the options shown: it moves to the new day when the first option for it is issued.
- **The page and the tab.** The page is `/ladder` (`src/components/LadderApp.tsx`; `#ladder-challenge` in the single-file build). The tab "GodsEye Ladder Challenge" is in every nav: `SportsNav` in `src/components/InfoPages.tsx` for the landing-style header, `nav.sports` in each console. The page shows tonight's options, the rules, the rung-by-rung plan and the odds of finishing.
- **Never on the page:** how earlier rungs went, the ladder's balance or any other result (chat or a private file only), a stake or a return on an option, or a promise of any kind. Options issued are logged under `ladder` in `model/output/cross_sport_ledger.json`, which is private.
- **The landing-style header has two rows** (`.lp-nav-rows` in `src/app/(site)/globals.css`): the sports and the tab no longer fit beside the logo and the page's own links. The first row scrolls away and the sports row stays pinned.

### Staking

- Users set a bankroll and a risk profile. Stakes are shown in units and dollars, e.g. "1.5u ($15)".
- Sizing is quarter-Kelly using algo probabilities, capped by the profile's max per bet and max nightly exposure.
- Unit size is recalculated weekly, not after every loss.
- One shared staking module is the only source of stake numbers. UI and chat agent both call it.

### Responsible gambling

- Never promise wins or "guaranteed" nights. Copy says "bet smarter, survive the variance".
- Support user-set stop-loss, profit lock, nightly exposure caps and cool-off.

### Publishing the site (owner, 24 November 2026)

The published site is https://claude.ai/artifact/SZGmtu64mAZsvzS7y2Hbxw. Every publish, from any session, for any sport, must be the same site with the same design:

- **Two builds, and only the public one is ever published (owner, 1 December).** The link is shared with people outside. Internal grading and anything else internal never goes to it: records, counts of slips issued or lost, stakes and net, ledgers, notes that quote graded results, decisions still pending, operating notes.
  - `node scripts/build-preview.mjs <file>` makes the **public** build. It strips the data and the NFL console of everything internal and then checks the page; if anything internal is left, no file is written. `src/lib/public-build.ts` is the one place that says what is internal: add to it when something new must stay private.
  - `node scripts/build-preview.mjs --internal <file>` makes the **internal** build: the same site with the grading view and the full records. It is never published to the link, never shared, and never committed. It goes to the owner as a file.
  - `scripts/check-preview.cjs` refuses the internal build and any page that holds internal content. A file it refuses is not published.
  - New internal material belongs in the internal view (`src/components/InternalApp.tsx`), not in a sport's console.
- **One build.** Pull main, then `node scripts/build-preview.mjs <file>` and publish that file to that link. When a sport's slate has changed since the last build, run `cd model && python3 -m cross.build` first and commit its output, so the cross-sport page joins the slips now issued. Never publish an older saved file, a patched copy, or a page built some other way.
- **One home page.** The landing page (`src/app/(site)/page.tsx`) is always the home page, refreshed with the latest algorithm output.
- **One look.** The Godseye branding, the dark ground, and white slips with red titles and black type (`src/styles/slip.css`, `src/components/Slip.tsx`). New screens reuse these; they do not bring their own styles.
- **Tickets are set slips.** Every algorithm ticket is shown as a slip with its legs, its chance to hit and its chance to miss. A button that only loads the bet slip is not a ticket. In the NFL console use `geSlip` (added by `scripts/import-console.py`).
- **Cashed slips look the same in every sport** (owner, 25 November): game and slip type as the title, the date and "n-leg cashed" tags, each leg with a green check mark (no numbers, no stat lines), the model's chance and the price, then "Wager" and "Cashed" (never "Example stake", never "would have returned"). The wager is a random example amount from $53 to $112, fixed per slip (owner, 30 November: `cashedWager` in `src/lib/cashed.ts`; the NFL showcase stores its own). Every Cashed slips tab still says the amounts are examples and no bet was placed. Use `CashedSlip` in `src/components/Slip.tsx`; the NFL console's copy is drawn by `scripts/import-console.py`.
- **A winner with a void leg is left off every Cashed slips tab** (master session, 4 December, until the owner chooses how to show them). A slip with a void leg (a player who did not play, a push) is settled on the legs that stood, at their price. Its issued chance, price and leg count do not describe that: shown as issued, it overstates what it cashed and can put a check mark on a leg that never played. Each engine's showcase export leaves these off (`cashed` in `model/nhl/grade.py`, `cashed_showcase` in `model/nba/run_slate.py`), and the NFL showcase does the same when it is built. If the owner chooses to show them, the chance and price must be the engine's own for the legs that stood, the void leg carries no check mark, and the slip says a leg was void. In the private record such a slip is counted apart: it was not graded on the chance it was issued at.
- **Each game has its own tab, core card first** (owner, 1 December). On the NBA and NHL sides the slips view opens on the core card (one slip per game, its highest-chance 4-leg) and has one tab for every game. A game's tab shows its core slip first, then its other slips. A game's tab has its own address (`#sgp.<game id>`). Use `GameTabs` (`src/components/GameTabs.tsx`) and `tierSlips` (`src/lib/gameTabs.ts`).
- **Check before publishing.** Open the built file, confirm the landing page, both consoles and the slips render with no page errors, then publish. If the build or a check fails, do not publish.
- A change to the design is made in the repository and merged to main first, so the next publish from any session carries it.

### Engineering

- Explore the existing repo and reuse what's there before adding new structure.
- Keep algos (Python) separate from the web app. The web app reads algo output from the database.
- Write tests for all math (staking, grading, slip parsing validation).
- Never commit secrets. Use environment variables.
- Commit after each working feature with a clear message.

## NFL algorithm: standing rules

These rules apply to the NFL algorithm only.

### Ticket rules

- SGP legs default to floor milestone rungs with roughly 70%+ hit probability. Edge rungs are for straight singles only.
- At most one leg under 65% on any ticket.
- Props SGPs (props and INTs only) are kept separate from anytime-TD tickets. Never mix TD legs into a props SGP.
- Analyze the full game script and blowout risk before setting any props.
- SGPs consider player props from both teams and take the best legs regardless of side.
- Always factor defensive personnel availability, OC/DC scheme tendencies, and home/away, turf/grass, dome/open-air and weather splits.
- Anytime-TD picks are driven by defensive matchups and red-zone usage, not recent scoring.

### Cashed slips (owner, 24 and 25 November 2026)

- Winning NFL slips are shown on a "Cashed slips" tab on the NFL side, under the same terms as the NBA one: winning slips only, the page says losing slips are not shown, wagers are examples and not bets placed, and no count of slips issued or lost is shown.
- The showcase is `model/nfl/outputs/cashed_slips.json`; `scripts/import-console.py` adds it to the console data without the issued and lost counts. Only NFL slips appear on the NFL side.
- From Week 13 the showcase is kept up from the graded ledger (4 December): `python3 scripts/nfl-learn.py showcase`, run after `grade` and before `scripts/import-console.py` (`model/nfl/learning/showcase.py`, tests in `model/nfl/tests/test_learning.py`). It adds a ledger winner only when every leg stood (a winner with a void leg is left off, as in every sport), and the anytime-TD board's singles that scored when the board was built before kick-off. The same legs in the same week are listed once. A slip with no listed price carries the fair price of the algorithm's own chance, which the tab labels "Fair price", as it does for Week 12's Sunday and Monday slips. `model/nfl/attd/cashed.py` built Weeks 1 to 11 and is not run again: it rewrites the whole file and would drop the later weeks.

### Slip building and lessons from graded slates (owner, 25 to 29 November 2026)

The day's slips are built by `scripts/nfl-slate.sh` (rungs, TD holds, matchups, each game's tiers, cross-game combos, TD-only slips).

- **Matchup marks:** each player's index (`scripts/nfl-matchups.py`) is stepped toward how the opposing defence plays his position (stingy down, soft up). Strong may step a rung up (66%+), neutral takes a floor rung (75%+), weak stays conservative (80%+).
- **Weather:** outdoors in rain, snow or wind of 15 mph or more, the passing game drops a step. A back rises a step only when his run matchup is not weak, both his own line-vs-front score and the mark after the defence step (DEN @ PIT, 27 November: against a stingy run front a team throws short in the rain; LV @ CLE, 29 November: Jeanty's weak line-vs-front score is not lifted to strong). A touchdown leg's breakdown carries no rung note. When the forecast feed lags the sky, the owner's own read sets a rain or snow game for a run (`NFL_WX=rain`, owner, 30 November: CAR @ TB); the weather note on the slips says so.
- **Red zone (29 November):** each touchdown leg's mark is also stepped by how the opponent gives up that kind of touchdown, ranked league-wide from `attd/defense_report.py`: rushing TDs to backs, TDs to receivers, to tight ends, quarterback rushing TDs. A touchdown leg goes on a parlay only when that mark is not weak; a quarterback also needs a run defence that is not stingy. Several scorers from one game may share a slip.
- **SGP + TD:** one anytime TD, from a scorer who clears. (Two at 6 and 8 legs until 1 December; see below.)
- **Second options:** at every size the next option differs by two legs or more and never carries the pick's weakest leg, so one miss cannot sink both.
- **Combos (29 November):** `scripts/nfl-combos.py` joins the three highest-chance 4-leg SGP picks across the full slate and across the early window (the day's first kick-off), when the joined slip is 5% or better. The chance is the product of the games' slip chances. (Until 1 December it also joined every game's pick.) The TD-only slips run for the full slate and, with `NFL_EARLY`, for the early window (`model/output/nfl_atd_slips_early.json`).
- **Prices:** The Odds API first. When it has no credits, `NFL_RUNGS=espn` reads the DraftKings rungs from ESPN (`scripts/nfl-espn-rungs.py`). ESPN carries no NFL prices, so every leg reads "DraftKings · price in app" and no price is shown (owner, 29 November). Receptions come from DraftKings' receptions milestone ladder when it posts one (owner, 29 November: add receptions); over/under-only markets (pass attempts) are not used then.

### Core card, long tail and self-learning (owner, 1 December 2026)

Set after grading the 339 slips that were live at kick-off in Week 12.

- **Core slip:** each game's 4-leg props SGP pick. The site shows the core card first (`src/components/NflTonight.tsx`).
- **One touchdown leg at most on an SGP.** SGP + 2 anytime TDs is no longer built. (On the owner's request for a game it is built again, labelled: see 3 December below.)
- **Touchdown parlays are doubles only.** Touchdown-only slips of three or more legs are not built, nor the touchdown lottos, nor each game's 3-leg and 4-leg TD slips. When the owner asks for longer ones: `NFL_ATD_SIZES="2,3,4"`. For one game's own triple and quadruple: `NFL_TD_SIZES` (3 December below).
- **Nothing under 5%,** except one labelled lotto a day: of the games' own lotto slips, the one with the highest chance stays (`scripts/nfl-combos.py`).
- **Self-learning** (`model/nfl/learning/`, `scripts/nfl-learn.py`):
  - Every slate run starts by grading the slips whose games are final, from nflverse's official stats. A player with no stat line is a miss if he played and void if he did not. A slip waits when the stats or snap counts are not posted; nothing is guessed.
  - It then refits one log-odds shift per market from the graded slip legs: shrunk by sample (n / (n + 150)), capped at 0.35, and only for a market with 30 or more samples. One player in one game is one sample. The fit uses the raw chance.
  - The slate applies the shifts before rungs are set (`src/lib/nfl-calibration.ts`). A slip leg keeps its raw chance beside the corrected one, and its breakdown says so.
  - The run ends by recording the slips it issued in `model/nfl/outputs/slip_ledger.json`. A game's slips lock at kick-off, so what is graded is what was live.
  - The ledger and `model/nfl/outputs/slip_calibration.json` are private. The ledger is seeded with Week 12's graded slips.
- **The weekly build follows the same rules** (`model/nfl/attd/issue_rules.py`, applied by `run.py site` before the site check; tests in `model/nfl/tests/test_issue_rules.py`): each game's 4-leg script SGP is flagged `core` and the console titles it "Core slip"; `hybrid2` and `h82` are not issued; touchdown-only tickets (slate ATD tickets, ATD styles, combos, the early window's ATD tickets and hedges) are doubles only; no ticket under 5% except each game's labelled lotto. `run.py download` ends with `scripts/nfl-learn.py grade`. The weekly build does not yet apply the per-market shifts to its own tickets: the day's slips apply them in `src/lib/nfl-calibration.ts` from the raw chances in the console data, so applying them in the build as well would count them twice.

### Sizes asked for by name, quarterback props and the week's touchdown read (owner, 3 December 2026)

Owner, 3 December: "clarify who the RB1s and 2s are", "Include QB props", "4 leg 6 leg 8 leg 10 leg SGPs", "4 leg +1 ATD … 10 leg +2 ATD", "ATD singles doubles triples quads for tonight's game", "ATDs for tonight's game that clears and carries over to Sunday Week 13 games".

- **Displaced backs** (`model/nfl/attd/early.py`, tests in `model/nfl/tests/test_parlay_holds.py`). A returning back displaces his team's other backs only when he was the lead back. In his first game back he must have had half the carries (`LEAD_SHARE`) in his last game before the absence; every other back on that team is then held out of parlays, and the hold says so. Once he has a game behind him, the hold compares last game's carries as before. A name in `model/nfl/data/ticket_overrides.txt` (the owner's own read) lifts a hold.
- **"n-leg SGP + anytime TD" is n props legs plus the touchdown leg.** Until 3 December the touchdown counted as one of the n.
- **Quarterback props.** DraftKings' passing-touchdown, pass-attempt and rushing-attempt ladders are read beside the yards ladders (`scripts/nfl-espn-rungs.py`). A rung is used only when the algorithm rates that exact rung. The NFL Today view lists each quarterback's rated, listed rungs with his matchup mark and says which are on today's slips, which clear for slips and which are singles only (`qb` in `model/output/nfl_today.json`).
- **Sizes asked for by name are built on request only**, by flags to `scripts/nfl-slate.sh` (read by `scripts/nfl-today.ts`): `NFL_SGP_SIZES="4,6,8,10"`, `NFL_SGP_TDS=2` (SGP + 2 anytime TDs), `NFL_TD_SIZES="2,3,4"` (the game's touchdown double, triple and quadruple), `NFL_ON_REQUEST=1`. Without them the standing tiers are built: 4, 6 and 8 props legs, one touchdown leg on an SGP, touchdown doubles only, nothing under 5% but the lotto.
- **What `NFL_ON_REQUEST=1` relaxes, and what it never does.**
  - A touchdown place that no scorer who clears can take is filled from scorers whose only bar is a weak touchdown mark. A player held out of parlays, or played as a single only, never fills. The builder relaxes the least: the fewest fill legs first, then the highest chance.
  - The pick of a size asked for is shown under 5% too, labelled "Longshot".
  - Each such slip says in its note what was relaxed, carries `relaxed`, and is never a part of a standing cross-sport slip. A fill leg is graded, but it is not a sample for the self-learning fit (`fill` in the ledger).
  - Every props leg keeps the four steps: its rung floor by matchup mark, a rung DraftKings lists, at most one leg under 65%.
- **The week's touchdown read and carry-over slips** (`scripts/nfl-atd-slips.ts`; flags `NFL_TD_WEEK`, `NFL_TD_WEEK_DATES`, `NFL_TD_WEEK_LABEL`, `NFL_TD_CARRY`, `NFL_TD_CARRY_LABEL`).
  - `model/output/nfl_atd_week.json`: the week's other games read for touchdowns. Each game's read gives the conditions (indoors or outdoors, roof, turf or grass, weather), each defence against the run, against receivers and tight ends and in the red zone, each side's play-calling, and every scorer's mark and whether he clears for parlays. The file also carries the week's touchdown doubles.
  - `model/output/nfl_atd_carry.json`: carry-over slips, each with a scorer who clears in today's game and the rest from the later games. They keep the standing rules and the 5% bar: no fills and no longshots. A size the bar stops is listed with its chance.
  - Every slate run that does not ask for them writes both files empty, so nothing from an earlier day stays on the site or in the ledger. A re-run on the same day must carry the same flags, or the tiers asked for are dropped.
  - Both are shown on the NFL "Anytime TD" tab (`src/components/NflAtd.tsx`).

### The owner's include read, touchdown options and the week's full slate (owner, 3 December 2026, evening)

Owner, 3 December evening: "Include Kyren and Kenneth Walker.", "for ATDs analyze best options doesn't matter if they are air (WRs or TE) or Running Back.", "i also want to do a full Slate NFL week 13 ATDs".

- **The owner's include read** (`NFL_TD_INCLUDE="Name, Name"`, read by `scripts/nfl-today.ts` and `scripts/nfl-atd-slips.ts`). A scorer named there may take a touchdown leg whatever bar the algorithm has on him: single only this week, held out of parlays, or a touchdown mark that does not clear. A missing listing is never lifted.
  - His chance is still the algorithm's. The board keeps the algorithm's own view of him (`clears` false, `asked` true) and its flag says he is on the slips on the owner's read.
  - Every slip that carries him says what the algorithm has on him, carries `relaxed`, and is never a part of a standing cross-sport slip. His leg is recorded as `fill`: graded, but no sample for the self-learning fit.
  - Props slips, the rushing slips and the lotto keep the standing rules.
  - It is for that day. Every re-run that day must carry the flag, like the sizes asked for by name.
- **Touchdown options by chance, air or ground.** A touchdown slip's pick was already the highest chance whatever its mix of backs and pass-catchers. The second option no longer has to mix ground and air: it is the next best that differs by two legs and does not carry the pick's weakest leg.
- **The week's full slate.** With today's games named in `NFL_TD_WEEK` as well, `model/output/nfl_atd_week.json` reads every game of the week and its doubles are the full slate's. Touchdown parlays there stay doubles; longer ones are built only when the owner asks for them by size.

### The algorithm chooses (owner, 3 December 2026, before kick-off)

Owner, 3 December, after the include read took Blake Corum off the touchdown slips: "these are algo picks now YOU choose based on our metrics: snap share, snap targets, targets per game, match ups: O line vs D line, linebackers, WRs vs DBs (safeties, corners), TEs vs DBs (safeties vs corners)."

- **A name the owner mentions is checked against the metrics; it is not put on a slip by name.** The include read was withdrawn the same evening. `NFL_TD_INCLUDE` is used only when the owner says, in those words, to force a named player on.
- **Where each metric acts.** The chance (`model/nfl/attd/model.py`) reads snap share, carry and target shares, targets a game, red-zone and end-zone shares, own line against the opposing front, coverage by position (yards a target and catch rate allowed to receivers, tight ends and backs) and the defender units. The mark (`scripts/nfl-matchups.py`) reads line against front and goal-line share for backs, dropbacks, yards a target allowed and end-zone share for pass-catchers, then the defence step and the red-zone step.
- **A displaced back carries no leg on a slip,** rushing or receiving (`displaced` in `scripts/nfl-today.ts`). His legs are rated on the snaps he had as the starter. He stays on the board as a single.
- **Limits of the read, to say when reporting it:**
  - Defender units go by listed position. A player listed "DB" counts as a corner, so a team's corner and safety split can be wrong (Kansas City, Week 13: two secondary starters are listed "DB" and its safety room read as thin). Report what a defence allows by position, and who played, before the unit split.
  - Nothing held says which defender covers which receiver.
- **ESPN's game-day roster is not an inactive list before kickoff** (`attd/espn_news.py` `gameday`; 3 December, KC @ LA). Until the game starts, its inactive and starter flags are each team's last game carried forward, with this week's designations added: a player back from an absence is still flagged (Week 11: Mike Evans and T.J. Hockenson; Week 13: Kenneth Walker III), and "starter" is last game's starter.
  - A player is ruled out before kickoff only on the final injury report or the team's own announcement. Never on that flag alone, and no build is merged on it.
  - A flagged player whose ladders the book still lists after the inactive deadline (90 minutes before kickoff) is treated as active.
  - When tonight's official list cannot be read from a cloud session, say so to the owner; do not present the sheet as the official list.

### Weather games (owner, 6 December 2026)

Owner, 6 December: "Check weather. Make a slip and larger parlay for "Weather games"".

- **On request only:** `NFL_WX_SLIPS=1` to `scripts/nfl-slate.sh`; every re-run that day carries it. Without it `weather` in `model/output/nfl_today.json` is written empty.
- **Check the weather first.** A weather game is one `scripts/nfl-matchups.py` marks bad: rain, snow or wind of 15 mph or more outdoors. The mark reads the weather the weekly build stored, not the forecast file: after refreshing the kick-off forecasts (`fetch_forecasts` in `model/nfl/attd/context.py`, National Weather Service) the weekly build must run again before the slate sees them. Until then, say which games the newer forecast would change.
- **Each weather game gets the rushing slips** (`scripts/nfl-today.ts`, as `NFL_RUSH_SGP` builds them): backs' listed rushing rungs, labelled made on request for the weather.
- **The slip and the larger parlay** (`weather_combos` in `scripts/nfl-combos.py`, tests in `model/nfl/tests/test_weather_combos.py`). The slip joins the 2-leg rushing picks of the two weather games rated highest. The larger parlay joins every weather game's, dropping the least likely until it clears 5%, and names the games left off. The chance is the games' slip chances multiplied; the joiner rates nothing. Nothing under 5%; a slip not issued says why (`weather_notes`).
- Shown on the NFL Today view under "Weather games" (`src/components/NflTonight.tsx`), with each game's forecast. They are not parts of a cross-sport slip.

### Game tabs, weather flags and cross-game SGP parlays (owner, 6 December 2026)

Owner, 6 December: "Can you separate each game and make it clickable for SGPs and game slips. Don't put "today's slips" "Game Slips". Flag the bad weather games. Do cross game parlays for SGPs as well".

- **The NFL view is "Game Slips"** (was "Today's slips"; `src/components/NflTonight.tsx`). It opens on the core card with the weather games and the cross-game parlays, and every game has its own tab (`GameTabs`), with its own address (`#tonight.<game id>`; the console's `route` reads the view before the dot, patched in `scripts/import-console.py`).
- **Bad-weather games are flagged** on their tab, in a line under the tabs and on the game's own header. `scripts/nfl-combos.py` writes each game's `weather` from its matchups file on every run.
- **Cross-game SGP parlays** (`scripts/nfl-combos.py`): the two, three and four highest-chance 4-leg SGP picks of the full slate, of the early window and of the later games, and the full slate's two best 6-leg picks. Chance is the games' slip chances multiplied; nothing under 5%; a parlay whose legs repeat one already made is left out. This widens the 29 November combos rule (three best only).

### Sizes for Sunday, Cross Game Parlays and longer touchdown slips (owner, 6 December 2026, late)

Owner, 6 December: "We lost the function of buildinng your own SGP with intel on what to swap or remove while auditing your slip", "for SGPS - 4 leg 6 leg 8 leg 10 leg / 4 leg + 1 ATD … 10 Leg + 1 ATD / 4 leg + 2 ATD … 10 Leg + 2 ATD", "Create a tab for Cross Game Parlays - SGPS with only player props in the same sequence", "Anytime Touchdowns also need to consider best match ups for WRS and TES … make a 6 leg ATD Slip 8 Leg Atd Slip 10 Leg Atd Slip 12 Leg ATD Slip 2 variations of each. Keep the doubles triples quadruples 5 andd 6 leg ATds".

- **The slate flags for this request:** `NFL_SGP_SIZES="4,6,8,10" NFL_SGP_TDS=2 NFL_ON_REQUEST=1 NFL_ATD_SIZES="2,3,4,5,6,8,10,12" NFL_WX_SLIPS=1`. Every re-run that day carries them. Whether they become the standing Sunday build is the owner's to say.
- **Builder and audit stay one click from every game.** Each game's tab on Game Slips links to "Build Your Slip" (the milestone builder, `#mysgp.<game id>`, which opens on that game with every player's props and milestone rungs; the core page links to it too), "Audit a slip" (which legs to swap or remove) and the console's milestone SGPs. The console's own views are not removed by the Game Slips view.
- **Cross Game Parlays tab** (`#xgame`, `NflCross` in `src/components/NflTonight.tsx`; `cross_parlays` in `scripts/nfl-combos.py`, tests in `model/nfl/tests/test_weather_combos.py`). For each slip type, in the owner's order (4-, 6-, 8-, 10-leg SGP; each + 1 anytime TD; each + 2), the two games whose pick of that type is rated highest are joined, then the three. Only standing-rule picks are parts (never a relaxed slip or a longshot). Chance is the games' slip chances multiplied; nothing under 5%, and a join not issued says its chance (`cross_notes`). The window combos of the three best core slips are shown on the same tab. Recorded and graded like a combo.
- **Longer touchdown slips** (`scripts/nfl-atd-slips.ts`). A size of 5 legs or more asked for by name is shown under 5% too, labelled Longshot (`LONG`). From 6 legs the second variation is air-led (`AIR_FROM`): at least half its scorers are receivers and tight ends whose matchup clears, the highest chance among those. The first variation is still the highest chance whatever the mix. Every scorer must clear his matchup and touchdown mark, as on every touchdown parlay.

### Algo Picks parlays for the early window (owner, 6 December 2026, morning)

Owner, 6 December: "For NFL - under algo picks do 6 leg 8 leg 10 leg parlay slips for 11am PST games only / for those legs addd 1 ATD to all slips". The owner's 11:00 am is the 1:00 pm ET window.

- **On request:** `NFL_ALGO_PARLAYS=1`, with 2 added to the sizes (`NFL_SGP_SIZES="2,4,6,8,10"`) so every game has a 2-leg SGP and a 2-leg SGP + anytime TD from the correlation engine.
- **How a parlay is made** (`algo_parlays` in `scripts/nfl-combos.py`, tests in `model/nfl/tests/test_weather_combos.py`): n props legs over n / 2 early-window games, two a game, plus one anytime TD. One game gives its 2-leg SGP + anytime TD pick, so the touchdown is counted with that game's legs; the others give their 2-leg SGP picks. Of every choice of touchdown game the highest chance is kept. Standing-rule picks only; chance is the parts multiplied; nothing under 5%, and one not issued says why.
- **Shown** above the console's "Algorithm picks" view and on the Game Slips core page (`NflAlgoParlays`). Recorded and graded like a combo.
- **NFL prices (6 December):** ESPN's NFL prop rows still carry lines and rungs but no prices, and The Odds API key has no credits, so NFL slips show no price. A price from a chatbot or a web search is never shown: it cannot be checked against a book's listing for the exact rung.

### Relaxed props sizes for one game (owner, 6 December 2026, evening)

Owner, 6 December, before HOU @ PIT, after the inactives left the game three props legs that clear: "generate 4 leg 6 leg 8 leg parlays - Consider the Rbs and Qbs ( Qb Pass Qb Int Qb Ptd)", and the same with one and two anytime TDs.

- **On request only:** `NFL_PROPS_RELAX=1` to `scripts/nfl-slate.sh` (read by `scripts/nfl-today.ts`). A props size, or a size + one anytime TD, that the standing rules cannot build is built from each player's floor rung where he has one and otherwise his most likely listed rung at 55% or better; more than one leg may be under 65%. The slip says so and carries `relaxed`, so it is never a part of a cross-game or cross-sport slip. A size the standing rules can build is not touched.
- **What it never relaxes:** a listed rung, a displaced back, a single-only player, the touchdown rules (a held player never fills a touchdown place, so SGP + 2 anytime TDs is not built when the game has one scorer who may fill).
- **Interceptions are unrated:** the algorithm has no interception market, so no interception leg is offered.

### bet365 milestone format

- Player props are one-sided milestone ladders (e.g. 150+/175+/200+ pass yds), not over/unders.
- Rungs come in steps of 5. Rushing and receiving yards ladders start at 20+.
- Only suggest rungs the book actually offers.

## CFB algorithm: standing rules

Not built yet. It will be its own algorithm with its own rules. Until the owner sets them, it starts from the NFL ticket rules and bet365 milestone format, with these differences:

- CFB ladders have no receptions markets and no low rushing rungs.
- Only suggest rungs the book actually offers.

## NHL engine: standing rules

NHL engine spec lives in `model/nhl/SPEC.md` (the spec calls this `godseye/nhl/`). Always read and follow it for any NHL work. The NHL engine is standalone: never import from NFL or NBA model code (`model/*.py`, `model/nfl/`, `model/nba/`); reuse only `model/common/` (the spec's `godseye/shared/`).

- All five phases are built as a test build (owner, 24 November 2026: build it out, publish, test and grade). What is built and how it runs is in `model/nhl/README.md`.
- **Test slips until validated.** No NHL market has been tested against closing lines (no historical prices are held), so the site labels NHL slips as test slips and suggests no stake on props.
- **Paper mode.** With no prop ladder connected, legs use the spec's standard milestone rungs and are marked "rung not verified". Never present such a rung as one the book offers.
- **Results are not posted on the site**, with one exception below. Grading is logged in `model/nhl/output/` and reported to the owner in chat.

### Amendments (24 November 2026, from the owner)

- **Slips per game: a 4-leg, a 6-leg and an 8-leg**, with props and game lines combined on one slip. Markets considered: shots, goals, points, assists, hits, blocks, saves, moneyline, puck line, total. (The spec kept props SGPs and game lines apart and had no 8-leg.) Every leg is still a floor rung; the anytime-scorer slip stays.
- **Multi-game slips:** one 2-game slip and one 3-game slip from the games the model reads best, and one **lotto ticket** at +5000 or longer on the model's fair price, built from longshot rungs. The lotto is the only slip that uses legs under the floor.
- **Every pick carries its breakdown:** the numbers behind it, written by `model/nhl/explain.py` from the engine's own output. Never write a reason by hand.
- **Prices come from The Odds API, FanDuel first, then BetMGM** (not DraftKings; bet365 is not in its NHL feed), through the session's saved credential. Every leg is a rung one of those books lists, with its price (`gates.require_book_rung` true). No book lists hits, so there are no hits legs; blocked shots are listed only by books not used. Slip price = the book's leg prices multiplied (its same-game price will differ). The algorithm's fair price is not shown on slips.
- **The four steps in the NHL engine (owner, 25 November):** each prop is marked strong, neutral or weak from how far tonight's opponent, rink and game script move the player's own baseline (`tickets.matchup` in config); weak stays off, neutral takes the floor rung, strong may take one listed rung above it. The breakdown of every pick states the mark. Closers and anytime scorers are ordered by the model's chance alone.
- **Cashed slips tab.** Winning NHL slips are shown on a "Cashed slips" tab, under the same terms as the NBA one: winning slips only, the page says losing slips are not shown, no count of slips issued or lost. A slip made after puck drop is never shown. The full record stays private.
- **Cashed slips wager (owner, 25 and 30 November).** Every NHL cashed slip is shown with a "Wager", a random example amount from $53 to $112 (was a flat $125 until 30 November), and what it cashed at the slip's fair price (`cashedWager` and `cashedReturn` in `src/lib/cashed.ts`). The page says no bet was placed and that a book's price would differ.
- **Preview runs.** Before goalies and lines are confirmed, `slate --preview` shows the board with the goalie and lines gates noted but not enforced. A preview is labelled as one and is never logged or graded.
- **Early card (owner, 24 November).** `slate --early` issues the card before confirmations when the owner asks for picks ahead of time: gates noted, slips logged and graded, labelled "early". Each later gated run re-issues every game not yet started: gated slips once its goalies and lines are confirmed, otherwise early slips again on the latest personnel (owner, 25 November: update personnel). The 2-game and 3-game slips use confirmed games only; the lotto may add early games when there are too few, and says which.
- **Lessons from graded slates (owner, 28 November).**
  - **Puck lines:** a +1.5 leg needs 80% (`tickets.plus_spread_min_prob`); graded +1.5 legs hit 64% against a 77% call. The sim's goalie-pull settings are refitted to real final margins by `model/nhl/sim/margin_fit.py` (writes `output/margin_fit.json`).
  - **Totals:** total legs stay off every slip (`tickets.totals_on_slips` false) until a backtest shows they beat the base rate.
  - **Early cards:** a player the projected lines move up keeps his usual minutes until the lines are confirmed (`toi.hold_promotions_until_confirmed`); a move down still takes minutes off.
  - **Slips are chosen by the model's chance alone** (`tickets.ticket_rank: joint`), never by value against a price.
- **Self-learning (owner, 28 November).** After every grade, `model/nhl/calibrate.py` refits each market's probabilities from all graded legs (puck lines split into plus and minus). It uses one log-odds shift per market, shrunk by sample size and capped, and needs a minimum sample before a market moves. Settings are under `calibration` in config. Each update is logged with its timestamp in `output/nhl_calibration.json`. The ledger keeps `prob_raw` beside the calibrated `prob`, and every calibrated leg's breakdown says so. A slip's chance is still counted from the simulated games.
- **DraftKings via ESPN (owner, 28 November).** While The Odds API key has no credits, NHL prop prices come from DraftKings through ESPN's odds API (`model/nhl/ingest/espn_odds.py`, `sources.espn_props`). Only milestone ladders and anytime scorer are read; ESPN's over/under rows are not used, because they don't say which price is the over. Every leg is still a rung DraftKings lists, at its price. FanDuel and BetMGM come first when they are priced (`sources.odds_books`). DraftKings lists no hits or blocks, so shots are the market that clears the floor. The shots cap is 6 a slip (4 on a 4-leg), with at most 3 on one team's shot script.
- **Hand-entered bet365 board (owner, 30 November).** When the owner supplies a game's bet365 ladders (screenshots entered in `data/manual/bet365/`), that game is built on that board alone (`sources.hand_board_only`): every leg is a rung bet365 lists, at its bet365 price, and one slip is one book. Other games keep the feed's books.
- **Goalie check (owner, 28 November).** After each grade, `grade.goalie_check` compares, per team, the goalie the slips were built on and the last confirmed goalie with the real starter. It is logged in `output/nhl_goalie_check.json` and carried on each graded ticket.
- **Core card and the 5% bar (owner, 1 December).** Each game's 4-leg is its core slip and is shown first: the site's NHL slips view opens on the core card (one 4-leg per game) and gives every game its own tab. No slip the model gives under 5% is issued (`tickets.min_chance`), except the day's one lotto ticket, which is labelled as a longshot. The self-learning fit uses only legs that made issued slips: the ledger it reads holds nothing else.
- **bet365 ladders first (owner, 1 December).** Blocks and hits are the engine's best legs and the feed's books list few of them, so before a slate the owner is asked for bet365 ladder screenshots. A game they are sent for is built on that board alone (the 30 November rule above).
- **Moneyline pick (owner, 1 December).** The side the simulation gives the higher win chance is issued as a single (`ml`) when that chance is 70% or better (`tickets.moneyline_min_prob`), a book lists it and both starting goalies are confirmed. It is logged, graded and calibrated like any slip. Every game's read is exported as `moneyline` for the site's Moneylines view; a pick held back for an unconfirmed goalie says so there and in the game's notes.
- **Scorer and points parlays (owner, 1 December).** Each slate also issues a single, double, triple and quadruple from 1+ point and 1+ assist legs (`tickets.player_parlays`; kinds `ptsx1`-`ptsx4`). One player per game, ordered by the model's chance alone: a game's most likely 1+ point or assist leg at `multi.points_min_prob` (60%). Weak matchups stay off. Confirmed games first; early games may join, labelled. Nothing under 5%. The anytime-scorer single to quadruple asked for the same day (`atgx1`-`atgx4`, one scorer a game) became the anytime goal scorer props of 2 December, below.
- **The Odds API is metered (1 December).** One pull of a nine-game night costs about a quarter of the month's credits, and every refresh used to pull again. A pull is now reused for 12 hours (`sources.odds_api_reuse_sec`): later refreshes re-read goalies, lines, ESPN and the partner feed and keep the stored prices. `NHL_ODDS_API_FORCE=1` asks again.
- **Anytime Props (owner, 2 December).** "A 2 leg 3leg 4 leg 5 leg 6 leg considering Anytime Goal Scorer consider points or assists", on its own "Anytime Props" tab. Two ladders of 2 to 6 legs (`tickets.anytime_props`; kinds `anyx2`-`anyx6`, `pax2`-`pax6`): anytime props, where every slip carries at least one anytime goal scorer and the other legs are the scorer, 1+ point or 1+ assist legs the model rates highest; and points & assists only. Different players; several may come from one game, and a game's legs are counted together from its simulations. The bars are the single-to-quadruple's: a scorer `atg_min_prob`, a point or assist leg `multi.points_min_prob`, weak matchups off, a listed price. Nothing under 5%, except the first anytime props size under it as the day's one labelled longshot when no lotto ticket took that place. A size not issued says why (`multi_notes`). The points & assists single-to-quadruple is shown on the same tab.
- **Anytime goal scorer props (owner, 2 December).** "Lets also build Any Time Goal Scorer Props for NHL singles doubles triples Quadruples." The Anytime Props tab opens with them (`tickets.scorer_props`, settings `tickets.scorer_props`; kinds `sc1-…` to `sc4-…`, named by their players so a slip keeps its name between runs): up to 6 singles, 4 doubles, 3 triples and 2 quadruples of the most likely listed anytime goal scorers, most likely first, by the model's chance alone. A scorer needs `atg_min_prob` and a listed price, and a weak matchup stays off. Players differ; at most 3 share a game, and those are counted together from its simulations. Confirmed games first; early games fill what is left of a size, labelled. **Triples and quadruples are shown under 5% too, each labelled a longshot** (owner, 2 December: "yes show the triples and quadruples as longshots"; `scorer_props.shown_under_bar`). This is an exception to the 5% rule for these two sizes only, beside the day's one labelled longshot, which stays the lotto ticket or else the first anytime props size under the bar. A single or double under 5% is not issued, and the tab says its chance. **One from every game** (owner, 2 December: "between all NHL games do a multi game Anytime Goal Scorer"; `tickets.scorer_every_game`, kind `scall`, setting `scorer_props.every_game`): one slip with each open game's most likely listed anytime scorer, one a game. A game with no listed scorer at `atg_min_prob` still gives its most likely listed scorer, as the game's own scorer slip does, and the tab says so. Under 5% it is shown, labelled a longshot, only when it is a triple or quadruple; with more games than that it is not issued and the tab says its chance.
- **DraftKings game lines via ESPN (2 December).** The moneyline and the main puck line are read from ESPN's odds API (`sources.espn_game_lines`, `ingest/espn_odds.py` `game_line_rows`), beside the NHL partner feed. ESPN carries no alternate puck lines.
- **What each slip type carries (owner, 4 December 2026).** "NHL: Anytime goal scorers - singles doubles triples quadrupes. NHL: Anytime props : Goal Points or Assists or Shots on goals. NHL SGP: metrics here are goalscorer assists points shots on goal hits blocked shots".
  - Anytime goal scorer singles to quadruples: as built since 2 December.
  - Anytime props (`tickets.anytime_props`, `shots_legs`): a leg may also be a player's shots-on-goal floor rung (the highest listed rung at the SGP leg floor, no weak matchup). Every slip still carries an anytime goal scorer. The points & assists ladders stay points and assists.
  - The game's 4-, 6- and 8-leg SGPs (`tickets.sgp_markets`): goal scorer, assists, points, shots on goal, hits and blocked shots only. Saves, moneyline and puck line come off the SGPs; totals were already off. An anytime scorer may be one leg of an SGP (`sgp_max_scorers` 1), from the game's most likely listed scorers at `atg_min_prob` with no weak matchup (`sgp_scorer_candidates`), counted with the game's simulations. The moneyline stays its own pick and read.
  - Hits and blocked shots go on a slip only at a rung a book lists. The feed's books list none, so each game's notes say so; a bet365 board sent by the owner adds them (1 December rule).
- **Deeper scorers, combos, moneyline parlays and the game-lines Algo Pick (owner, 5 December 2026).** "go deeper lfor NHL Scorers / you essentially chose the same players for NHL Goal Scorers / Keep some of those slips but there must be other goal scorers today that clear the Algorithim for NHL / Create an Anytime Props combos ( Points - Goals - Assists ) double triple Qua dand 5 legs / For Money Line tab add slips - 3 game ML 4 game ML - 5 game Ml - 6 leg ML / I want to see slips for Spreads ML or Total Goals for NHL under Algo Picks for Core Card - make this an Algo Pick".
  - **Scorers, deeper** (`tickets.scorer_props`, settings `scorer_props.pool`, `counts`, `max_shared`). Every listed scorer at `atg_min_prob` with no weak matchup is searched (was the top eight), and up to 10 singles are issued. Each size's most likely slip is kept; each later slip of that size shares no player with the ones before it while scorers allow, then at most `max_shared`. Still by the model's chance alone, confirmed games first. The Anytime Props tab lists every scorer who clears, with his chance and listed price (`scorer_board`).
  - **Points, goals & assists combos** (`tickets.combo_props`, kinds `pgax2`-`pgax5`, settings `tickets.combo_props`): a double to a 5-leg of anytime scorer, 1+ point and 1+ assist legs (no shots legs), at least two of the three kinds a slip, different players, the anytime props' bars, nothing under 5%. They are standing-rule slips and sit in `multi`.
  - **Moneyline parlays** (`tickets.moneyline_parlays`, kinds `mlp3`-`mlp6`, on the Moneylines view): one side a game, the side the simulation favours, the most likely sides first. Too few sides clear the 70% bar for these sizes, so a slip carrying a side under it names that side, says it was built on the owner's request and is `relaxed`; an unconfirmed goalie is named and the gated refresh rebuilds it. Nothing under 5%.
  - **Game-lines Algo Pick** (`tickets.line_pick`, `tickets.game_line_slips`, kinds `gl3`-`gl5`, settings `tickets.game_line_picks`; shown under Algo Picks and the core card): each game's most likely listed moneyline, puck line or total that clears its bar (moneyline 70%, -1.5 70%, +1.5 80%, total 70%), else its most likely listed line, named as under its bar; then the likeliest games joined, one line a game, at 3, 4 and 5 legs. A slip with a line under its bar is `relaxed` and says so. Totals are shown here on the owner's request, labelled not yet backtested; they stay off the SGPs (`totals_on_slips` false). DraftKings' main total is read from ESPN beside its moneyline and puck line (`ingest/espn_odds.py`).
  - The moneyline parlays and game-lines slips are exported apart from `multi` (`moneyline_parlays`, `game_line_slips` in `nhl_site.json`), so no cross-game builder joins them. All are test slips with no stake suggested, logged and graded.
- **Points and goals for one game (owner, 7 December 2026, COL @ NYI: "For this game add hits blocked shots points goals").** On request only (`tickets.request_mix`, by date and game; `request_mix` in `model/nhl/tickets.py`, kinds `mix4`, `mix6`, `mix8`): each size is the most likely set of the game's listed legs that carries a 1+ point leg and an anytime goal scorer, the rest from the standing SGP pool. A points or goal leg may be under the leg floor and the slip may carry two legs under 65%; the note names each relaxed leg, and the slip carries `relaxed` and `filled`, so no cross-game or cross-sport builder joins it. Weak matchups stay off. The game's standing slips are unchanged. Hits and blocked shots still go on only at a listed rung: with none listed, the engine's own reads (`unlisted_reads` in `nhl_slate.json`, never on the site) go to the owner in chat as unlisted reads.
- All thresholds live in `model/nhl/config.yaml`.
- If a data source cannot supply something the spec asks for, say so. Do not substitute silently.

## Soccer engine: standing rules

The soccer engine covers the Premier League, La Liga, Bundesliga, Serie A and Ligue 1. Its design is `model/soccer/SPEC.md` and its order of work is `model/soccer/BUILD_PLAN.md`: always read both, and the build plan's owner decisions, before any soccer work. Work one phase at a time and tick it in the build plan when its checks pass. The engine is standalone: never import from NFL, NBA or NHL model code; reuse only `model/common/`.

- **Owner decisions (1 December 2026):** scorer and score-or-assist legs go on an SGP or their own slip as the algorithm decides; picks are set early, checked 90 minutes before kick-off, and finalised automatically when the official XI publishes; bet365 milestone rungs; lean budget (free sources, bet365 by hand-entered CSV, cost shown to the owner before anything paid); offsides as over/unders and milestone rungs 1, 2, 3; double chance and match total goals added; cups and Europe are intel only, no tickets on them.
- Phases 1 to 5 are built and run on live data (data foundation, context, team strength and score matrix, lineups and minutes, market models). Only shots, shots on target and corners clear the 70% floor check; scorer, assist, offsides and card legs never reach it (`model/soccer/output/markets_status.json`). Phase 6 (simulator and slips) is built and its checks pass, but the build is stopped there: the owner must see a full matchday of slips before Phase 7 or 8, and the first slate (2 December) made a 4-leg slip in only 2 of 10 matches and no 6-leg under the rules. Read the Phase 6 section of `model/soccer/README.md` first. Soccer prop prices come from DraftKings via ESPN until a bet365 sheet is entered, and every leg says which book lists it. xG is the engine's own model on ESPN's shot positions and cross-league strength is the engine's own Elo, because Understat was down and ClubElo cannot be reached from a cloud session (owner, 1 December 2026: continue the build); see `model/soccer/README.md`. The owner saw the first slate's slips in chat and said to publish them (owner, 2 December 2026: "publish these under Godseye"): soccer is on the site at `/soccer` (`src/components/SoccerApp.tsx`, reading `model/soccer/output/soccer_site.json`), every slip labelled a test slip with no stake suggested. The master session merges `soccer-phase1` into main and publishes; Phases 7 and 8 still wait for the owner.
- **The round by day (master session, 4 December 2026).** A league round runs over several days, so the engine writes one slate for each day of it in `model/soccer/output/soccer_round.json` (`days`: each entry is that day's slate in the shape of `soccer_site.json`, dates ascending; a re-run for one date replaces that date's entry). The soccer page shows one day at a time, with a tab for each day (`src/lib/soccerDays.ts`, tests beside it). A day has its own address (`#<view>.<YYYY-MM-DD>`), a match is shown on its own day, and the page opens on the first day with a match still to kick off. With no round written the page shows `soccer_site.json` as before. The site reads fixed file names only: a file named by its date is not read. A match whose start has passed reads as kicked off, and a slip with a leg in it as locked and shown as issued, by the reader's own clock even when the slate was last built before that kick-off (`kickedOff` in `src/lib/soccerDays.ts`); the engine's own `started` and `locked` flags count as well.
- **The day's four parlays (owner, 4 December 2026).** "Establish 4 slips across all soccer games tomorrow. Slip 1 combo with goal scorer + double chance or ML and total match goals. Slip 2 ML only + total match goals. Slip 3 - Double chance combo with match goals. Slip 4 hybrid between metrics." (`model/soccer/request_parlays.py`, settings `slips.request_parlays` in `model/soccer/config.yaml`, tests in `model/soccer/tests/test_request_parlays.py`; the request is also recorded in `model/soccer/BUILD_PLAN.md`.)
  - Built on every day's slate until the owner says otherwise. Slip 4 is a match-market leg with a player leg (shots, shots on target or a scorer) from each match.
  - Each match gives, at one book, the set of the slip's shape the simulation rates highest, its legs counted together from that match's simulations. A slip joins the likeliest matches (up to four), dropping the least likely until it clears 5%, down to one match (a same-game slip, which says so and gives the two-match chance). Matches multiply. Only when that leaves slip 1 with nothing does it spread its three parts over three matches, then two. No price chooses a leg.
  - Every leg is a line one book lists, at its price, and a slip is one book. The price shown is the listed prices multiplied; a slip with two legs in one match says a book prices those together.
  - What the request relaxes: legs are not held to the 70% leg floor, and a leg marked weak may be carried, in which case the slip names it. Each slip says it was made on the owner's request and carries `relaxed`. The match slips keep the standing rules.
  - Nothing under 5%. A slip not issued says why (`parlay_notes`). Slip 3 needs double chance and a total-goals line at one book: the feed has double chance from bet365 only, and bet365's goal lines there are whole or quarter lines the engine does not rate as a single hit. bet365's standard total-goals lines (1.5, 2.5, 3.5) entered on the bet365 sheet unblock it.
  - Each day's slate carries them as `parlays` (kinds `req1` to `req4`) and `parlay_notes`. The soccer page shows them on its "Parlays" view (`ParlaysTab` in `src/components/SoccerApp.tsx`), above the multi-match slips, as test slips with no stake, early until the line-ups are in. The cross-sport builder does not read soccer.
- **The published round stays as issued (owner, 4 December 2026).** To the soccer session, which was scheduling line-up runs for the weekend: "Your using to much of our usage on a simple task.", "Don't delete anything", "Publish what you have". To the master session: "Keep the soccer parlays you have published."
  - The slips and parlays published for 4 to 7 December stay on the page as issued. Nothing is taken off the page or deleted without the owner's say.
  - A re-run of a day rebuilds its parlays, so a published day is re-run only when the owner asks. This is the master session's reading of "keep"; for this round it sets aside the 1 December decision that picks are finalised when the official XI publishes. The weekend's line-up runs were cancelled and Friday's switched off; none is scheduled for soccer unless the owner asks. The slips stay early and say so, and the page does not say a slip will be re-run.
  - A line-up check is a chat note: the master session reads the official line-ups for the players on a day's parlays and tells the owner. It changes nothing on the page.
- If a data source cannot supply something the spec asks for, say so and list it in the README's Gaps. Do not substitute silently.

## NBA module: standing rules

These rules apply to every session that touches the NBA player-prop module. The module is being built separately first and will be added to Godseye alongside the existing NFL algo.

### Goal

Project full probability distributions for NBA player props and build bet365 same-game parlays (SGPs) from them.

### Markets

- **Player:** points, rebounds, assists, 3-pointers made, steals, blocks, Points+Rebounds+Assists, Points+Rebounds, Points+Assists, double-double, triple-double.
- **Game:** moneyline, spread, alternative spread, game total, alternative total.

### Standing rules (carried over from the NFL algo)

1. **Algo only.** Picks come from this system's own output. No expert, media or consensus picks. Web lookups are allowed only for official injury reports, confirmed starters and rosters.
2. **No verified availability, no leg.** A player without a confirmed status for tonight cannot appear on a ticket.
3. **Floor rungs for SGPs.** Every SGP leg must have model probability of 70% or higher. Edge rungs (lower probability, positive expected value) are for straight singles only.
4. **Ticket structure per game:** one 4-leg and one 6-leg props-only SGP. Players from both teams are eligible; take the best legs regardless of side. Double-double and triple-double legs go on their own ticket and are never mixed into the props SGPs.
5. **Book format.** Support both bet365 over/under lines and bet365 milestone ladders (for example 20+, 25+, 30+ points). Only use rungs the book actually offers, read from the odds feed or a pasted CSV. Never assume a rung exists.
6. **Game script first.** No player prop is projected until the game-level simulation has run for that game. Blowout risk is assessed before any leg is considered.
7. **Point-in-time discipline.** Every feature uses only information available before tip-off. No leakage from the game being predicted.
8. **Shrink small samples.** Any split (home/away, versus a defender, last 5 games) is blended toward the player's baseline in proportion to sample size, and the sample size is shown next to the number.
9. **Log everything with a timestamp:** projection, probability, price taken, closing line, result.
10. **Explain every number.** Each projection carries an itemised list of the adjustments that moved it from baseline.

### Engineering rules

- Mirror the folder layout, naming and test style of the existing NFL module.
- Python for all modelling code.
- All thresholds (70% floor, blowout cutoffs, shrinkage strengths, caps) live in one config file. Nothing hard-coded.
- Write tests for every module. Do not change or break NFL code.
- If a data source cannot supply something a prompt asks for, stop and tell the user. Do not invent a substitute silently.

### Amendments (11 November 2026, from the owner)

- **Ticket sizes:** 4-leg, 6-leg and 8-leg props SGPs per game (rule 4 said 4 and 6).
- **Props tickets use four markets:** points, rebounds, assists, 3-pointers made. The other markets stay modelled but are not used on props tickets.
- **Multi-game slips:** 4 or 5 legs from each of 3 games (12 or 15 props), chosen by the algorithm's own joint probabilities. Every leg still needs 70%.
- **Book:** bet365 or DraftKings. DraftKings milestone ladders are read from ESPN's odds API. Rule 5 still holds: only rungs the book lists, and a rung is used only when it fits the player's over/under line.
- **Site:** landing page at `/`, NFL at `/nfl`, NBA at `/nba`.

### Amendments (19 November 2026)

- **4-leg slips use four different players.** 6-leg and 8-leg slips may still carry two legs on one player.
- **Rebound legs need 75%.** Every other market keeps the 70% floor.
- **Calibration from graded slates.** Each market's probabilities are shifted by what graded legs show, shrunk by sample size and capped (`model/nba/calibrate.py`). The ledger keeps the raw probability beside the calibrated one. All three settings live in `model/nba/config.py`.

### Amendments (20 November 2026, from the owner)

- **Never post results on the site.** No graded slips, records, units or "what cashed" on GodsEye (site or artifact). Grading still runs and is logged; results are reported to the owner in chat or as a private file only. Config: `site_show_results` stays False.
- **The all-games slip is made on request only**, delivered as a PDF, and is not shown on the site.
- **Leg floor is 75% in every market** (rule 3 said 70%). Slip legs the model called 70 to 74% hit 71% over six graded nights.
- **Rebound legs:** at most one per slip, and none on a 4-leg slip.
- **Slips per game:** a 4-leg, a second 4-leg on four different players, and a 6-leg. The 8-leg is dropped.

### Amendments (24 November 2026, from the owner)

- **Cashed slips showcase.** Winning algorithm slips are listed on a "Cashed slips" tab (site and artifact), each with a "Wager" (a random example amount from $53 to $112 since 30 November, set by the site; the engine's `cashed_stake_long` and `cashed_stake_short` now feed only the private record) and what it cashed. This is the one exception to "never post results": the full tracker stays private (`site_show_results` False). The page does not show the count of slips issued or lost (owner, 24 November); it states that it lists winning slips only, that losing slips are not shown, and that wagers are examples and not bets placed. Config: `site_show_cashed`, `cashed_long_price`, `cashed_stake_long`, `cashed_stake_short`.
- **Price-band slips, locks and lotto (owner, 24 November).** Each game also gets three 6-leg slips chosen by listed price: safe (+100 to +200), realistic (+201 to +300) and upside (+301 to +400), each the highest-chance combination in its band, every leg still at 75% or better. A band no combination can reach is left empty and said so. The game's highest-chance 4-leg slip is marked "Lock". The NBA home page lists the "locks of the evening" (slip-eligible legs priced −300 to +100) and a parlay built from them; the Multi-game tab also carries one lotto slip (the longest band slips of the three best-rated games, joined; `lotto_games`). The lotto slip is shown on the site, which replaces the 20 November "all-games slip is PDF only" rule for this slip. Code: `model/nba/bands.py`; settings in `model/nba/config.py` (`price_band_slips`, `value_lock_price_range`, `value_parlay_legs`, `lotto_slip`).

### Amendments (27 November 2026): the four steps and "odds never make a pick" in the NBA engine

- **No odds in a probability.** The game script uses the model's own margin and total; the book's spread and total are not blended in (`market_weight_early` and `market_weight_late` are 0). The book-gap guard is off (`max_model_edge_vs_book` None).
- **Slips are chosen by the model's chance**, never by value against a price (`ticket_rank: "joint"`). Edge singles and the game-script ticket are off (`singles_enabled`, `game_script_ticket` False), because both were picked by price. Prices still set the price-band slips and the value-locks range, confirm a rung is listed, and say what a slip pays.
- **Matchup mark (steps 1 and 2).** Each leg is marked strong, neutral or weak from how far tonight's opponent moves the player's projection for that stat: the opponent-vs-position, opponent shot profile and rim-protection adjustments (`matchup_groups`), times tonight's projected pace against his own team's season pace (`matchup_pace`). Strong at +3% or more, weak at −3% or less (`matchup_strong`, `matchup_weak`; owner, 28 November, was ±5%). The mark and its reason lead each leg's breakdown. No primary-defender data is held, so defender matchups are not in the mark.
- **Rung by the mark (step 3).** Weak legs come off every slip. Neutral legs take the floor rung (the highest listed rung at the 75% floor). A strong leg may take the next listed rung above that if the model still gives it `strong_rung_prob`, which stays at 75% until the owner sets a lower bar.
- **Prices (step 4)** come from DraftKings via ESPN while The Odds API key has no credits (owner's master session, 27 November). A game with no prices loaded gets no slips: model-only preview slips are off (`preview_tickets_without_prices` False, 30 November), because step 4 allows no leg without a listed price.

### Amendments (28 November 2026, from the owner, after grading 27 November)

- **Big-slip guards** (`model/nba/sgp.py` `big_slip_ok`, config `big_slip_*`). On 6-leg and price-band slips: at most 3 legs from one team (`max_legs_per_team_by_size`); in a game with 40%+ blowout probability, only legs that still clear their floor inside the blowout simulations; no points leg on a player projected under 26 minutes. The 4-legs and Locks are unchanged.
- **The engine learns from every graded night, automatically.** Grading (`run_slate grade`) ends with `calibrate.log_update`: it refits each market's probability shift from all graded legs (shrunk by sample, capped) and the game-script check (`calibrate.script_bias`): how far the model's own totals and home margins missed over the last 80 graded games, shrunk (n / (n + 40)) and capped (6 points of total, 2 of margin). Each update is logged with a timestamp in the `nba_learning` table. Every slate applies both: the market shifts to leg probabilities, the script check to the game's total and margin before it is simulated. Both are fitted only from games graded before the run starts. The slate notes state both.
- **Star slips (owner, 28 November).** Each game also gets a Star 6-leg and a Star 8-leg (the 8-leg returns for this tier only). Each carries at least one leg on each team's star, the team's top player by the engine's own projected points (`star_rank_by`), when a star leg clears every rule; a star with no qualifying leg is left off and the slip notes say why. Every leg keeps the four steps, the 75% floor, the rebound rules and the big-slip guards; at most 3 legs per team on the 6-leg and 4 on the 8-leg. The highest-chance combination wins. Code: `bands.star_tickets`; settings `star_slip_sizes`, `star_rank_by`, `star_pool`, `max_legs_per_team_by_size`.

### Amendments (1 December 2026, from the owner, after the 11-30 November retrospective)

- **Leg floor 80% in every market** (was 75%), rebounds included, and the rung a strong leg steps up to needs 80% too (`sgp_leg_floor`, `sgp_leg_floor_by_market`, `strong_rung_prob`). Over 11-30 November, slip legs called 75-80% hit 74.6%. Rebound rules, the big-slip guards and four different players on a 4-leg stay.
- **Core card first.** The Lock (best 4-leg), the second 4-leg, Star 6 and Star 8 are the core. The 6-leg and the Upside band stay as a lower tier. The locks of the evening and its parlay stay. **Stopped:** the Safe and Realistic bands, the 12-prop and 15-prop multi-game slips and the lotto (`price_band_slips` holds only `band_up6`, `multi_legs_per_game` [], `lotto_slip` False). Those tiers cashed 15 of 89 against 28.8 expected.
- **Calibration is fitted on the legs that made issued slips** (`cal_fit_on: "slip_legs"`), not on every graded leg: choosing the highest-rated legs chooses the over-rated ones (20-30 November slip legs were called 82% and hit 77%; points 81% and 74%). Still one shift per market, shrunk by sample and capped; the ledger keeps the raw probability beside the calibrated one; each refit is logged in `nba_learning` with a timestamp; the slate notes say the fit is on slip legs.
- **Moneyline pick (owner, 1 December).** The side is the team the engine's own game simulation gives the higher win chance; odds never choose it, the listed price only confirms the line is listed and says what it pays. It is issued as a single (ticket type `moneyline`) only when that chance clears `moneyline_min_prob` (75%) and DraftKings lists the moneyline; otherwise there is no pick. Every game carries `moneyline` in `nba_site.json` (`side`, `p`, `p_raw`, `price`, `book`, `pick`, `why`). Picks are logged and graded like any ticket, and the moneyline has its own calibration market (`ml`) once it has graded samples. Code: `model/nba/moneyline.py`.

### Amendments (2 December 2026, from the owner)

- **The 8-leg returns for every game:** each game gets a 4-leg (the Lock), a 6-leg and an 8-leg props SGP (`sgp_sizes` [4, 6, 8]), built under every standing rule first (80% floor, the four steps, rebound rules, big-slip guards with at most 4 legs from one team on an 8-leg, highest chance wins).
- **Every game carries all three sizes (owner, 2 December: "For NBA each game needs a 4 leg 6 leg 8 leg SGP").** When the standing rules build no slip of a size, the engine walks the fill ladder (`sgp_fill_ladder` in `model/nba/config.py`, code `sgp.fill_ticket`) and takes the first step that builds one: leg floor 75%; then floor 70% with no cap on legs from one team; then floor 65%; then weak-matchup legs at 85% or better with the floor at 70%; last, weak legs at 75% or better with the floor at 65% (the order since 4 December, below; until then weak-matchup legs came second). Kept on every step: confirmed players only, listed rungs and prices only, the shooting gate, the rebound rules, the big-slip guards, highest chance wins, and nothing under 5% (`sgp_fill_min_joint`). A filled slip carries a `note` saying it was filled on the owner's request and exactly what was relaxed, and `filled: true`; the site shows that note on the slip and does not title a filled 4-leg "Lock" (`TicketCard` in `src/components/NbaApp.tsx`, the landing page, and the advisor's pick list; until 4 December the page did not show it). A standing-rule slip is never replaced by a filled one. The second 4-leg, the Upside band and the star slips are not filled. If no step builds a size, the game's notes say so.
- **Minimum price (owner, 4 December, through the master session: "minimum +100 odds").** While `slip_min_price` is set in `model/nba/config.py` (100, and `slip_min_price_same_game` 100), every slip issued pays at least +100 at its listed price (leg prices multiplied, one book), same-game slips included (owner, 4 December: "+100 for SGPs please"; it was +150 for an hour). The slate notes say that an app prices same-game legs together and shows a shorter price than the legs multiplied. The price only limits the range: each slip is still the highest-chance combination its rules allow among those that reach the minimum (the search widens to `sgp_candidate_pool_min_price` legs by chance). A size the standing rules cannot build at the minimum goes to the fill ladder under the same minimum. A type with none is not issued, and its note gives the chance and price of the best one that fell short. A moneyline single under +100 is not issued; every game's `moneyline` read stays with `pick` false and the reason. The slate notes say when prices were pulled. `None` turns the limit off. The owner asked for it for the 4 December slate; whether it stays on after that is the owner's to say (Platform rules, "Minimum price").
- **Higher milestones on strong matchups (owner, 4 December):** "You can add higher milestones when the algorithim clears the props for the player example you sometimes issue 3 rebounds maybe 5 7 or 10 are safer based on match ups etc or more than 1 three made or higher points. ONLY when they apply." Step 3 works again: a strong-matchup leg may take any higher listed rung, not only the next one, while the model still gives it `strong_rung_prob` (75%, was 80%, which let no leg step). The owner gave no number: 75% is the master session's reading, the bar this step had until 1 December, until the owner sets one. Neutral legs keep the floor rung; weak legs stay off. With no price minimum the strong leg takes its highest such rung; with a minimum on, its floor rung and each stepped rung are offered and the search takes the highest-chance set that reaches it, never two rungs of one player's market. A stepped leg's reason says how many rungs above its floor rung it is. A slip built this way with no fill step is a standing-rule slip.
- **Fill ladder order (master session, 4 December, reading the owner's words above, after weak-matchup legs at the lowest rungs filled the +100 slips; until the owner says otherwise):** the floor is relaxed first (75%, 70% with no team cap, 65%), and only then are weak-matchup legs let in (85%+ at a 70% floor, then 75%+ at 65%). On the first night no leg stepped up: one game had nine strong legs, of which one cleared 75% and it had no floor rung to step from, and in the other the slow projected pace marked nearly every leg weak. Whether the pace term should mark a whole game weak is open with the owner.
