/**
 * Tonight's NFL slips for one game, built so every one can actually be placed.
 *
 *   node scripts/nfl-today.ts <game_id>      writes model/output/nfl_today_<game_id>.json
 *   (scripts/nfl-slate.sh runs it for a day's games and joins them into model/output/nfl_today.json)
 *
 * Every probability is the NFL algorithm's (public/console/data.js) and every combined chance comes from its
 * correlation engine (src/lib/advisor/joint.ts). This script only chooses among the algorithm's legs:
 *   - a props leg is used only if a sportsbook lists that exact rung (model/output/nfl_listed_rungs.json),
 *     and receptions start at 2+, which is where bet365's ladders start;
 *   - floor legs are 70% or better, at most two legs per player, and a props slip carries no touchdown leg;
 *   - a touchdown leg on a parlay comes only from players the algorithm clears for touchdown parlays
 *     (model/output/nfl_atd_versions.json, written by attd/atd_versions.py);
 *   - within those rules, each slip is the combination with the highest chance of hitting.
 * Prices are never an input to a probability. They confirm a rung exists and show what a play pays.
 *
 * Owner, 1 December 2026 (after grading Week 12):
 *   - the 4-leg SGP pick is the game's core slip (the site shows it first);
 *   - an SGP carries at most one anytime TD (slips with two went 0 of 29);
 *   - no slip the algorithm gives under 5% is issued, except the lotto (scripts/nfl-combos.py keeps one lotto a day);
 *   - self-learning: each market's chances are corrected by what graded slip legs have shown
 *     (model/nfl/learning, applied through src/lib/nfl-calibration.ts); a leg keeps its raw chance beside it.
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { nflCatalog, parseConsoleData, type RatedLeg } from "../src/lib/advisor/legs.ts";
import { fairAmerican, jointProbability } from "../src/lib/advisor/joint.ts";
import { validRung } from "../src/lib/slip/suggest.ts";
import { toDecimal } from "../src/lib/odds.ts";
import { calibrateLegs, legNote, slateNote, type Shifts } from "../src/lib/nfl-calibration.ts";

export const NFL_TODAY = {
  floor: 0.7,
  minChance: 0.05,
  aggressive: [0.55, 0.68] as [number, number],
  receptionsFrom: 2,
  maxLegsPerPlayer: 2,
  sizes: [4, 6, 8],
  lottoFairFrom: 1500,
  ladderBand: [100, 200] as [number, number],
  searchKeep: 600,
  searchSims: 20_000,
  finalSims: 200_000,
};

const root = new URL("..", import.meta.url).pathname;
const read = (f: string) => JSON.parse(readFileSync(root + f, "utf8"));
const src = readFileSync(root + "public/console/data.js", "utf8");
const D = JSON.parse(src.slice(src.indexOf("{"), src.lastIndexOf("}") + 1));
const cat = nflCatalog(parseConsoleData(src));
// self-learning: the correction fitted from graded slip legs replaces each leg's raw chance (kept in probRaw)
const CAL_FILE = root + "model/nfl/outputs/slip_calibration.json";
const SHIFTS: Shifts = existsSync(CAL_FILE) ? JSON.parse(readFileSync(CAL_FILE, "utf8")).current ?? {} : {};
calibrateLegs(cat.legs, SHIFTS);
const GID_ARG = process.argv[2];
if (!GID_ARG) throw new Error("Usage: node scripts/nfl-today.ts <game_id>");
const listed = read(`model/output/nfl_listed_rungs_${GID_ARG}.json`) as { game: string; game_id: string; pulled_at: string; source: string; priced?: boolean; rungs: { player: string; market: string; k: number | null; prices: Record<string, number> }[] };
const atd = read("model/output/nfl_atd_versions.json") as { games: string[]; held: string[][]; versions: Record<string, { name: string; note: string; tickets: { n: number; p: number; mix: string; legs: { name: string; team: string; pos: string; game: string; p: number; id: string }[] }[] }>; board: { name: string; team: string; pos: string; game: string; p: number; singles: boolean; id?: string }[] };
const GAME = listed.game, GID = listed.game_id;
// ---- matchups (scripts/nfl-matchups.py): strong, neutral or weak for each player, from the algorithm's matchup index.
// A defence that is stingy against a player's position caps him at neutral; a soft one lifts a weak tag to neutral.
const MATCH = read(`model/output/nfl_matchups_${GID}.json`) as { players: Record<string, { team: string; opp: string; pos: string; index: number; tag: string; defence: string; weather_step?: number; td_tag?: string; td_defence?: string }>; weather?: { bad: boolean; note: string }; defences: Record<string, { run: string }> };
const tagOf = (player: string): "strong" | "neutral" | "weak" => {
  const m = MATCH.players[player]; if (!m) return "neutral";
  // the index, moved one step toward how this defence plays the position: stingy pulls it down, soft lifts it
  const order = ["weak", "neutral", "strong"] as const;
  let i = order.indexOf(m.tag as "weak" | "neutral" | "strong");
  if (m.defence.startsWith("stingy")) i = Math.max(0, i - 1);
  if (m.defence.startsWith("soft")) i = Math.min(2, i + 1);
  // weather (scripts/nfl-matchups.py): rain, snow or strong wind outdoors drops the passing game a step and lifts a back a
  // step, but only when his run matchup is not weak, before or after the defence step (DEN @ PIT, 27 November: a stingy run
  // front made Denver throw short; LV @ CLE, 29 November: the owner had the lift check the back's own line-vs-front score too)
  const step = m.weather_step ?? 0;
  if (!(step > 0 && (i === 0 || m.tag === "weak"))) i = Math.max(0, Math.min(2, i + step));
  return order[i];
};
// the touchdown mark: the matchup mark stepped by how this defence gives up touchdowns of the player's kind in the red zone
// (scripts/nfl-matchups.py, owner 29 November): stingy against rushing TDs to backs pulls a back down a step, soft lifts him;
// the same for receivers, tight ends and quarterback runs
const tdTagOf = (player: string): "strong" | "neutral" | "weak" => {
  const order = ["weak", "neutral", "strong"] as const;
  let i = order.indexOf(tagOf(player));
  const t = MATCH.players[player]?.td_tag;
  if (t === "stingy") i = Math.max(0, i - 1);
  if (t === "soft") i = Math.min(2, i + 1);
  return order[i];
};
// the rung each matchup earns: a strong mismatch may step up, a neutral one takes a floor rung, a weak one stays safe
export const RUNG_BY_MATCHUP = { strong: 0.66, neutral: 0.75, weak: 0.8 };
const UNDER = 0.65; // NFL rule: at most one leg under 65% on a ticket
const game = D.games.find((g: { id: string }) => g.id === GID);

const key = (player: string, market: string, k: number | null) => `${player.toLowerCase()}|${market}|${k ?? ""}`;
const prices = new Map(listed.rungs.map((r) => [key(r.player, r.market, r.k), r.prices]));
const priceOf = (l: RatedLeg) => prices.get(key(l.player, l.market, l.market === "atd" ? null : l.threshold));
const best = (p: Record<string, number> | undefined) => (p ? Object.entries(p).sort((a, b) => toDecimal(b[1]) - toDecimal(a[1]))[0] : null);
// a rung read from ESPN (scripts/nfl-espn-rungs.py) is confirmed as listed at DraftKings but carries no price (owner, 29 November)
const UNPRICED = listed.priced === false;
const listedText = (l: RatedLeg) => { const bp = best(priceOf(l)); return bp ? `${bp[0] === "draftkings" ? "DraftKings" : "FanDuel"} ${bp[1] > 0 ? "+" : ""}${bp[1]}` : priceOf(l) ? "DraftKings · price in app" : ""; };
const LABEL: Record<string, string> = { rec: "receptions", rec_yds: "rec yds", rush_yds: "rush yds", pass_yds: "pass yds", pass_att: "pass attempts", carries: "carries", pass_td: "pass TD" };
const text = (l: RatedLeg) => (l.market === "atd" ? `${l.player} anytime TD` : `${l.player} ${l.threshold}+ ${LABEL[l.market] ?? l.market}`);

// ---- the legs that may go on a props slip
// a back the algorithm flags as displaced (a teammate is back and out-carried him) keeps no rushing leg on a slip
const displaced = new Set(atd.held.filter((h) => /^displaced/.test(h[2])).map((h) => h[0]));
const propsOk = (l: RatedLeg, lo: number, hi: number) =>
  !(displaced.has(l.player) && (l.market === "rush_yds" || l.market === "carries")) &&
  l.game === GAME && l.market !== "atd" && l.side === "over" && !l.singlesOnly && l.prob >= lo && l.prob <= hi && validRung(l.market, l.threshold) &&
  !!priceOf(l) && (l.market !== "rec" || (l.threshold as number) >= NFL_TODAY.receptionsFrom);
const listedOk = cat.legs.filter((l) => propsOk(l, RUNG_BY_MATCHUP.strong, 1));
const floorPool: RatedLeg[] = [];
for (const k of new Set(listedOk.map((l) => `${l.player}|${l.market}`))) {
  const [player] = k.split("|");
  const need = RUNG_BY_MATCHUP[tagOf(player)];
  const rung = listedOk.filter((l) => `${l.player}|${l.market}` === k && l.prob >= need).sort((a, b) => (b.threshold as number) - (a.threshold as number))[0];
  if (rung) floorPool.push(rung);
}
const aggressivePool = cat.legs.filter((l) => propsOk(l, NFL_TODAY.aggressive[0], NFL_TODAY.aggressive[1]));
// ---- touchdown scorers the algorithm clears for parlays, this game
const held = new Map(atd.held.map((h) => [h[0], h[2]]));
const tdLeg = (name: string) => cat.legs.find((l) => l.player === name && l.market === "atd" && l.game !== undefined) as RatedLeg | undefined;
// a touchdown leg goes on only when its matchup clears (scripts/nfl-atd-slips.ts) once the
// defence is checked: a back or pass-catcher whose matchup is not weak, a quarterback facing a run defence that is not stingy
const tdClears = (name: string, pos: string) =>
  pos === "QB" ? !(MATCH.defences[MATCH.players[name]?.opp]?.run ?? "").startsWith("stingy") && MATCH.players[name]?.td_tag !== "stingy" : tdTagOf(name) !== "weak";
const tdEligible = atd.board.filter((b) => b.game === GID && !b.singles && !held.has(b.name) && tdClears(b.name, b.pos)).map((b) => tdLeg(b.name)).filter((l): l is RatedLeg => !!l && l.prob >= 0.2);

type Built = { legs: RatedLeg[]; p: number };
const allowed = (legs: RatedLeg[], c: RatedLeg) =>
  !(c.prob < UNDER && c.market !== "atd" && legs.some((l) => l.prob < UNDER && l.market !== "atd")) &&
  !legs.some((l) => l.player === c.player && l.market === c.market) && legs.filter((l) => l.player === c.player).length < NFL_TODAY.maxLegsPerPlayer;

/** The `count` highest-chance slips of `n` legs from `pool` (plus `fixed` legs), each differing from the ones before it by at least two legs. */
const strongLeg = (l: RatedLeg) => l.market !== "atd" && tagOf(l.player) === "strong";
function topSlips(pool: RatedLeg[], n: number, fixed: RatedLeg[] = [], count = 2, accept: (p: number) => boolean = () => true, lead = true, naiveMax = 1): Built[] {
  const need = n - fixed.length;
  const minStrong = lead ? Math.min(Math.ceil(n / 2), pool.filter(strongLeg).length) : 0;
  const sorted = [...pool].sort((a, b) => b.prob - a.prob);
  const cands: { legs: RatedLeg[]; naive: number }[] = [];
  const base = fixed.reduce((a, l) => a * l.prob, 1);
  const walk = (start: number, legs: RatedLeg[], naive: number) => {
    if (legs.length === need) {
      if (naive <= naiveMax && [...fixed, ...legs].filter(strongLeg).length >= minStrong) cands.push({ legs: [...fixed, ...legs], naive });
      // keep only the best candidates as the search goes, so a big pool cannot run out of memory
      if (cands.length > 50_000) { cands.sort((a, b) => b.naive - a.naive); cands.length = NFL_TODAY.searchKeep; }
      return;
    }
    for (let i = start; i < sorted.length; i++) {
      if (sorted.length - i < need - legs.length) break;
      const c = sorted[i];
      if (!allowed([...fixed, ...legs], c)) continue;
      legs.push(c); walk(i + 1, legs, naive * c.prob); legs.pop();
    }
  };
  walk(0, [], base);
  const rated = cands.sort((a, b) => b.naive - a.naive).slice(0, NFL_TODAY.searchKeep)
    .map((c) => ({ legs: c.legs, p: jointProbability(c.legs, cat.corr, NFL_TODAY.searchSims) as number }))
    .filter((c) => accept(c.p)).sort((a, b) => b.p - a.p);
  const out: Built[] = [];
  // the next option differs by two legs or more and does not carry the first slip's weakest leg, so one miss cannot sink both
  // (DEN @ PIT, 27 November: every slip shared Coleman 40+ rush yds)
  const weakest = (b: { legs: RatedLeg[] }) => [...b.legs].filter((l) => !fixed.includes(l)).sort((a, z) => a.prob - z.prob)[0];
  for (const c of rated) {
    if (out.every((o) => c.legs.filter((l) => !o.legs.includes(l)).length >= 2) && (!out.length || !c.legs.includes(weakest(out[0])))) out.push({ legs: c.legs, p: jointProbability(c.legs, cat.corr, NFL_TODAY.finalSims) as number });
    if (out.length === count) break;
  }
  return out.sort((a, b) => b.p - a.p);
}

type Slip = { title: string; kind: string; pick: boolean; p: number; fair: number; listedMultiplied: number | null; legs: { text: string; p: number; raw: number; record: string; listed: string; why: string[] }[]; note?: string };
const players = Object.fromEntries((D.players as { name: string; why?: string[]; risk?: string | null; team: string; pos: string }[]).map((p) => [p.name, p]));
const strip = (t: string) => t.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&#39;|&apos;/g, "'");
const whyOf = (l: RatedLeg) => {
  const w = (players[l.player]?.why ?? []).map(strip);
  const role = w.find((x) => /^(Volume|Red-zone role|Goal-line role)/.test(x)), matchup = w.find((x) => /^(vs |[A-Z]{2,3} O-line)/.test(x));
  const m = MATCH.players[l.player];
  // the rung note says how this rung sits against the mark; an anytime TD has no rung, so it carries none
  const tg = tagOf(l.player);
  const rung = l.market === "atd" ? "" : l.prob < RUNG_BY_MATCHUP[tg] ? "below its matchup rung (rushing and lotto slips only)" : tg === "strong" && l.prob < RUNG_BY_MATCHUP.neutral ? "stepped up a rung on the mismatch" : tg === "strong" ? "the algorithm still rates this rung high" : tg === "weak" ? "conservative rung" : "floor rung";
  const head = m ? `${tg[0].toUpperCase()}${tg.slice(1)} matchup: ${m.defence}${rung ? `; ${rung}` : ""}.` : "";
  const wx = MATCH.weather?.bad && m?.weather_step ? `Weather: ${MATCH.weather.note}.` : "";
  const rz = l.market === "atd" && m?.td_defence ? `Touchdown mark ${tdTagOf(l.player)}: the defence is ${m.td_defence}.` : "";
  return [head, rz, wx, role, matchup, l.risk ? `Risk: ${l.risk}` : "", legNote(l.market, l.probRaw ?? l.prob, SHIFTS)].filter((x): x is string => !!x).map((x) => (x.length > 220 ? x.slice(0, 220).replace(/\s+\S*$/, "") + "…" : x));
};
const toSlip = (title: string, kind: string, b: Built, pick: boolean, note?: string): Slip => ({
  title, kind, pick, p: b.p, fair: fairAmerican(b.p) as number, note,
  // the listed prices of the legs multiplied together: what the books charge leg by leg. A book prices a same-game
  // parlay lower than this. Shown so the slip's price is never mistaken for the algorithm's fair price.
  listedMultiplied: (() => { const d = b.legs.reduce((a, l) => { const bp = best(priceOf(l)); return a * (bp ? toDecimal(bp[1]) : NaN); }, 1); return Number.isFinite(d) ? (d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1))) : null; })(),
  legs: b.legs.map((l) => { const bp = best(priceOf(l)); return { text: text(l), p: l.prob, raw: l.probRaw ?? l.prob, record: l.hits != null && l.games ? `cleared in ${l.hits} of ${l.games} games` : "", listed: listedText(l), why: whyOf(l) }; }),
});

// ---- 1. props SGPs and 2. SGP + one anytime TD, at each size: the algorithm's pick and the next best.
// Nothing under the chance bar is issued (owner, 1 December); the lotto further down is the one exception.
const issue = (bs: Built[]) => bs.filter((b) => b.p >= NFL_TODAY.minChance);
const sgps: Slip[] = [], hybrids: Slip[] = [];
for (const n of NFL_TODAY.sizes) {
  issue(topSlips(floorPool, n)).forEach((b, i) => sgps.push(toSlip(`${n}-leg SGP`, "sgp", b, i === 0)));
  // one anytime TD at most: slips with two went 0 of 29 in Week 12, so they are no longer built (owner, 1 December)
  const options = issue(tdEligible.flatMap((td) => topSlips(floorPool, n, [td], 1)).sort((a, b) => b.p - a.p).slice(0, 2));
  options.forEach((b, i) => hybrids.push(toSlip(`${n}-leg SGP + anytime TD`, "sgp_atd", b, i === 0)));
}
// ---- rushing-only SGPs (on request, e.g. a rain game; NFL_RUSH_SGP=1): backs' listed rush-yards rungs the algorithm rates
// 55% or better, one rung per player, at most one leg under 65%; the highest-chance slip at each size and the next best
const rush: Slip[] = [];
if (process.env.NFL_RUSH_SGP) {
  const rushPool = cat.legs.filter((l) => propsOk(l, NFL_TODAY.aggressive[0], 1) && l.market === "rush_yds");
  for (const n of [2, 3]) issue(topSlips(rushPool, n, [], 2, () => true, false)).forEach((b, i) =>
    rush.push(toSlip(`${n}-leg rushing SGP`, "rush", b, i === 0, "Rushing legs only, made on request for the weather. A leg may sit below its matchup rung; at most one is under 65%.")));
  // and with one anytime TD from a scorer whose matchup clears (the TD legs of the SGP + TD tiers)
  for (const n of [3, 4]) issue(tdEligible.flatMap((td) => topSlips(rushPool, n, [td], 1, () => true, false)).sort((a, b) => b.p - a.p).slice(0, 2)).forEach((b, i) =>
    rush.push(toSlip(`${n}-leg rushing SGP + anytime TD`, "rush_td", b, i === 0, "Rushing legs plus one anytime TD from a scorer whose matchup clears. A leg may sit below its matchup rung; at most one props leg is under 65%.")));
}
// ---- 3. lotto: the highest-chance slip of aggressive legs whose fair price is +1500 or longer
// lotto pool: listed props legs from 55% up (still at most one under 65%) plus the touchdown scorers cleared for parlays
const lottoProps = new Map<string, RatedLeg>();
// per player and market: the highest listed rung at 65%+ and the highest at 55%+ (a slip may carry one of the latter)
for (const l of cat.legs.filter((x) => propsOk(x, NFL_TODAY.aggressive[0], 1))) for (const tier of [UNDER, NFL_TODAY.aggressive[0]]) {
  if (l.prob < tier) continue;
  const k = `${l.player}|${l.market}|${tier}`; const o = lottoProps.get(k); if (!o || (l.threshold as number) > (o.threshold as number)) lottoProps.set(k, l);
}
const lottoPool = [...new Set([...lottoProps.values()].sort((a, b) => b.prob - a.prob))].slice(0, 22).concat(tdEligible.slice(0, 4));
const lottoCands = [6, 7, 8].flatMap((n) => topSlips(lottoPool, n, [], 10, (p) => (fairAmerican(p) as number) >= NFL_TODAY.lottoFairFrom, false, 1 / 22)).filter((b) => (fairAmerican(b.p) as number) >= NFL_TODAY.lottoFairFrom && (UNPRICED || (toSlip("", "", b, false).listedMultiplied ?? 0) >= NFL_TODAY.lottoFairFrom)).sort((a, b) => b.p - a.p);
const lotto = lottoCands[0] ? toSlip(`Lotto · ${lottoCands[0].legs.length}-leg`, "lotto", lottoCands[0], true, `Higher rungs and touchdown scorers the algorithm rates ${Math.round(NFL_TODAY.aggressive[0] * 100)}% or better, at most one props leg under 65%. A lotto is 1 in 16 or longer.`) : null;

// ---- 4. anytime TD, tonight: singles, and the double the one-player-per-team rule allows
const board = atd.board.filter((b) => b.game === GID).slice(0, 6).map((b) => { const l = tdLeg(b.name); const bp = l ? best(priceOf(l)) : null; const p = l ? l.prob : b.p; return { name: b.name, team: b.team, pos: b.pos, p, raw: b.p, fair: fairAmerican(p) as number, flag: b.singles ? "single only this week" : held.has(b.name) ? `held out of parlays: ${held.get(b.name)}` : !tdClears(b.name, b.pos) ? "matchup does not clear: single only" : "", listed: bp ? `${bp[0] === "draftkings" ? "DraftKings" : "FanDuel"} ${bp[1] > 0 ? "+" : ""}${bp[1]}` : "", price: bp ? bp[1] : null, why: l ? whyOf(l) : [] }; });
const byTeam = new Map<string, RatedLeg[]>();
for (const l of tdEligible) byTeam.set(l.team as string, [...(byTeam.get(l.team as string) ?? []), l]);
const teams = [...byTeam.values()];
let dbl: Built | null = null;
if (teams.length >= 2) for (const a of teams[0]) for (const b of teams[1]) { const p = jointProbability([a, b], cat.corr, NFL_TODAY.finalSims) as number; if (!dbl || p > dbl.p) dbl = { legs: [a, b], p }; }
if (dbl && dbl.p < NFL_TODAY.minChance) dbl = null;

const out = {
  game: GAME, game_id: GID, kickoff: `${game.weekday} ${game.kick}`, day: game.day, venue: game.venue,
  built_from: D.meta.built, made_at: new Date().toISOString(), listings: { source: listed.source, pulled_at: listed.pulled_at },
  script: (D.script_sgp.find((x: { game: string }) => x.game === GID)?.notes ?? []) as string[],
  rules: ["Slips are built around the mismatches: at least half the legs come from strong matchups where the game has them.", "Touchdown legs clear only when the scorer's matchup is not weak once the defence's red-zone record against his kind of touchdown is counted (rushing TDs to backs, TDs to receivers, to tight ends, quarterback runs).", "Weather lifts a back only when his run matchup is not already weak; it always drops the passing game a step outdoors in rain, snow or wind of 15 mph or more.", "At each size the second option does not carry the first one's weakest leg.", ...(UNPRICED ? ["Every leg is a rung DraftKings lists (read from ESPN). ESPN carries no NFL prices today, so check each slip's price in the app."] : []), ...(MATCH.weather?.bad ? [`Weather: ${MATCH.weather.note}.`] : []), "Each leg is set by its matchup: a strong mismatch steps up a rung (66%+), a neutral matchup takes a floor rung (75%+), a weak one stays conservative (80%+).", `Every props leg is a rung a sportsbook lists, at its listed price; receptions start at ${NFL_TODAY.receptionsFrom}+.`, `At most one leg under 65% and at most ${NFL_TODAY.maxLegsPerPlayer} legs per player.`, "Props slips carry no touchdown leg; SGP + anytime TD slips carry exactly one, from a scorer the algorithm clears for parlays.", `The 4-leg SGP pick is the game's core slip. No slip under ${Math.round(NFL_TODAY.minChance * 100)}% is issued, except the lotto.`, slateNote(SHIFTS), ...[...displaced].map((n) => `${n} carries no rushing leg: the algorithm flags him as displaced (${atd.held.find((h) => h[0] === n)?.[2].replace(/^displaced: /, "")}).`)],
  sgps, hybrids, lotto, rush,
  atd: { singles: board, double: dbl ? toSlip("Anytime TD double", "atd", dbl, true, "One scorer from each team: teammates share the same touchdowns.") : null, held: atd.held.filter((h) => atd.board.some((b) => b.name === h[0] && b.game === GID)).map((h) => ({ name: h[0], why: h[2] })) },
};
writeFileSync(root + `model/output/nfl_today_${GID}.json`, JSON.stringify(out));
const line = (s: { title: string; pick: boolean; p: number; fair: number; legs: { text: string }[] }) => `  ${s.pick ? "*" : " "} ${s.title.padEnd(26)} ${(s.p * 100).toFixed(1).padStart(5)}%  fair ${String(s.fair).padStart(6)}  ${s.legs.map((l) => l.text).join("; ")}`;
console.log(`${GAME}: floor pool ${floorPool.length}, aggressive pool ${aggressivePool.length}, TD-eligible ${tdEligible.map((l) => l.player).join(", ")}`);
for (const s of [...rush, ...sgps, ...hybrids, ...(lotto ? [lotto] : []), ...(out.atd.double ? [out.atd.double] : [])]) console.log(line(s));
