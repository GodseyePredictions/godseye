#!/usr/bin/env bash
# A day's NFL slips in the four steps (CLAUDE.md, "How every slip is made").
#
#   bash scripts/nfl-slate.sh 2026_12_CHI_DET 2026_12_PHI_DAL 2026_12_KC_BUF
#   NFL_RUNGS=espn NFL_DATES="20261129" NFL_EARLY="g1 g2" bash scripts/nfl-slate.sh <game ids...>
#
# 1. rungs: each game's listed rungs and prices from The Odds API (npm run nfl:listings), or with NFL_RUNGS=espn the
#    DraftKings rungs from ESPN with no price (scripts/nfl-espn-rungs.py, owner 29 November: price checked in the app)
# 2. touchdowns: the parlay holds and board across the day's games (scripts/nfl-atd-versions.py --holds-only)
# 3. matchups: strong / neutral / weak for every player, red-zone TD profile and weather (scripts/nfl-matchups.py)
# 4. slips: each game's tiers (scripts/nfl-today.ts), joined into model/output/nfl_today.json, then the cross-game SGP
#    combos (scripts/nfl-combos.py)
# 5. anytime-TD-only slips across the day's games (scripts/nfl-atd-slips.ts): model/output/nfl_atd_slips.json, and with
#    NFL_EARLY set, the same for the early-window games: model/output/nfl_atd_slips_early.json
#
# Sizes asked for by name (owner, 3 December 2026; the flags are read by scripts/nfl-today.ts): NFL_SGP_SIZES="4,6,8,10",
# NFL_SGP_TDS=2, NFL_TD_SIZES="2,3,4", NFL_ON_REQUEST=1. Without them the standing tiers are built.
# NFL_TD_LEAD_FIT=1 (owner, 13 December 2026, BUF @ GB: "Don't forget the SGPs with double tds"): an SGP + 2 or + 3 anytime TDs
# that the strong-leg minimum stops is built counting only the strong legs it can carry, and says so. On request only.
#
# The rest of the week (owner, 3 December 2026): on a Thursday or Monday the week's other games can be read for touchdowns.
#   NFL_TD_WEEK="<game ids>" NFL_TD_WEEK_DATES="20261206 20261207"   their listed TD rungs, holds and matchups, then
#       model/output/nfl_atd_week.json: each game's touchdown read (conditions, defences, play-callers, every scorer's
#       mark) and the week's touchdown doubles
#   NFL_TD_CARRY="<game ids>" (some or all of NFL_TD_WEEK)   model/output/nfl_atd_carry.json: carry-over slips, each with a
#       scorer who clears in today's games and the rest from these games (sizes: NFL_TD_CARRY_SIZES, default "2,3,4")
# Without them both files are written empty, so nothing from an earlier day stays on the site or in the ledger.
# For the week's full slate (owner, 3 December evening: "a full Slate NFL week 13 ATDs"), name today's games in NFL_TD_WEEK too.
#
# The owner's own read (3 December evening: "Include Kyren and Kenneth Walker"): NFL_TD_INCLUDE="Name, Name" lets the named
# scorers take a touchdown leg whatever bar the algorithm has on them; scripts/nfl-today.ts and scripts/nfl-atd-slips.ts read
# it, and every slip that carries one says so. It must be passed on every re-run that day, like the other flags.
#
# Self-learning (owner, 1 December 2026; scripts/nfl-learn.py): before anything is built, every slip whose games are final
# is graded and each market's correction refitted, so the slate is built on what the graded slips have shown. After the
# build, the slips issued are recorded in the private ledger (model/nfl/outputs/slip_ledger.json).
set -euo pipefail
# Weather games (owner, 6 December 2026): NFL_WX_SLIPS=1 builds the rushing slips in each bad-weather game and joins them
# into the "Weather games" slip and larger parlay (scripts/nfl-combos.py). On request only; every re-run that day carries it.
# A later run the same day (master session, 13 December 2026; owner: "Run the afternoon games"): pass only the games still to
# start and name the ones that have kicked off in NFL_STARTED="<game ids>". A started game is not rebuilt: its slips stay in
# model/output/nfl_today.json as issued, marked started, and its listed-rungs file is left as it was at kick-off. The
# cross-game parlays and the touchdown slips are built from the games passed. The day's lotto stays where it locked.
cd "$(dirname "$0")/.."
python3 scripts/nfl-learn.py grade
if [ "${NFL_RUNGS:-}" = espn ]; then
  python3 scripts/nfl-espn-rungs.py ${NFL_DATES:?set NFL_DATES with NFL_RUNGS=espn}
  for g in ${NFL_STARTED:-}; do git checkout -q -- "model/output/nfl_listed_rungs_$g.json"; done
elif [ "${SKIP_LISTINGS:-}" != 1 ]; then
  for g in "$@"; do npm run -s nfl:listings -- "$g" "model/output/nfl_listed_rungs_$g.json"; done
fi
python3 scripts/nfl-atd-versions.py --holds-only "$@"
for g in "$@"; do python3 scripts/nfl-matchups.py "$g" > /dev/null; done
# each game's slips, three at a time
printf '%s\n' "$@" | xargs -P 3 -I{} node scripts/nfl-today.ts {}
python3 - "$@" <<'PY'
import json, os, sys
games = [json.load(open(f"model/output/nfl_today_{g}.json")) for g in sys.argv[1:]]
# games that have kicked off stay as issued (NFL_STARTED): carried from the file as it stands, never rebuilt
started = os.environ.get("NFL_STARTED", "").split()
kept = [dict(g, started=True) for g in json.load(open("model/output/nfl_today.json"))["games"] if g["game_id"] in started] if started else []
out = {"made_at": max(g["made_at"] for g in games), "built_from": games[0]["built_from"], "rules": games[0]["rules"],
       "listings": games[0]["listings"], "games": kept + [{k: v for k, v in g.items() if k != "rules"} for g in games]}
json.dump(out, open("model/output/nfl_today.json", "w"))
print(f"model/output/nfl_today.json: {len(games)} games built, {len(kept)} started games kept as issued")
PY
python3 scripts/nfl-combos.py "$@"
node scripts/nfl-atd-slips.ts
EMPTY='{"made_at":"","label":"","games":[],"listings":{"source":"","pulled_at":""},"anchor":[],"stopped":[],"reads":[],"rules":[],"perGame":[],"lotto":[],"pool":[],"left":[],"slips":[]}'
[ -n "${NFL_EARLY:-}" ] || echo "$EMPTY" > model/output/nfl_atd_slips_early.json
if [ -n "${NFL_EARLY:-}" ]; then
  python3 scripts/nfl-atd-versions.py --holds-only $NFL_EARLY > /dev/null
  # the early window's touchdown slips may be asked for at their own sizes (NFL_EARLY_ATD_SIZES; owner, 13 December 2026)
  NFL_ATD_SIZES="${NFL_EARLY_ATD_SIZES:-${NFL_ATD_SIZES:-}}" NFL_ATD_OUT=model/output/nfl_atd_slips_early.json NFL_ATD_LABEL="${NFL_EARLY_LABEL:-Early window}" node scripts/nfl-atd-slips.ts
  python3 scripts/nfl-atd-versions.py --holds-only "$@" > /dev/null
fi
# the rest of the week: touchdown read and doubles, and carry-over slips that start with today's games
echo "$EMPTY" > model/output/nfl_atd_week.json
echo "$EMPTY" > model/output/nfl_atd_carry.json
if [ -n "${NFL_TD_WEEK:-}" ]; then
  python3 scripts/nfl-espn-rungs.py ${NFL_TD_WEEK_DATES:?set NFL_TD_WEEK_DATES with NFL_TD_WEEK}
  printf '%s\n' $NFL_TD_WEEK | xargs -P 3 -I{} sh -c 'python3 scripts/nfl-matchups.py {} > /dev/null'
  python3 scripts/nfl-atd-versions.py --holds-only $NFL_TD_WEEK > /dev/null
  NFL_ATD_SIZES="" NFL_ATD_OUT=model/output/nfl_atd_week.json NFL_ATD_LABEL="${NFL_TD_WEEK_LABEL:-The rest of the week}" node scripts/nfl-atd-slips.ts
  if [ -n "${NFL_TD_CARRY:-}" ]; then
    python3 scripts/nfl-atd-versions.py --holds-only "$@" $NFL_TD_CARRY > /dev/null
    NFL_ATD_ANCHOR="$*" NFL_ATD_SIZES="${NFL_TD_CARRY_SIZES:-2,3,4}" NFL_ATD_OUT=model/output/nfl_atd_carry.json NFL_ATD_LABEL="${NFL_TD_CARRY_LABEL:-Carry-over}" node scripts/nfl-atd-slips.ts
  fi
  python3 scripts/nfl-atd-versions.py --holds-only "$@" > /dev/null
fi
python3 scripts/nfl-learn.py record
