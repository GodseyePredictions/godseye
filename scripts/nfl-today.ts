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
 *
 * Owner, 3 December 2026 (KC @ LA): sizes asked for by name, for that slate. They are built only when asked for:
 *   NFL_SGP_SIZES="4,6,8,10"   the props SGP sizes (standing: 4, 6, 8)
 *   NFL_SGP_TDS=2              also SGP + 2 anytime TDs at each size (standing: one touchdown leg at most)
 *   NFL_SGP_TDS3="6,8,10"      also SGP + 3 anytime TDs at these props sizes, where three of the game's scorers may share a
 *                              slip (owner, 13 December 2026: "6 leg with 3 atds 8 leg 3 atds 10 leg 3 atds")
 *   NFL_TD_SIZES="2,3,4"       the game's own touchdown parlays (standing: the double)
 *   NFL_ON_REQUEST=1           what the standing rules cannot build is still built and says so on the slip: a touchdown
 *                              place no clearing scorer can take is filled from scorers whose only bar is a weak matchup
 *                              mark, and a tier's pick under 5% is shown labelled a longshot instead of being dropped.
 * An "n-leg SGP + anytime TD" slip carries n props legs plus its touchdown leg or legs (until 3 December the touchdown
 * counted as one of the n). Quarterback props: each quarterback's rated, listed rungs are written out as `qb`.
 *
 * Owner, 3 December 2026 ("Include Kyren and Kenneth Walker"): NFL_TD_INCLUDE="Name, Name" is the owner's own read. A scorer
 * named there may take a touchdown leg whatever bar the algorithm has on him (single only this week, held out of parlays, a
 * touchdown mark that does not clear). His chance is still the algorithm's. A slip that carries him says so and is marked
 * relaxed, and his leg is no sample for the self-learning fit. Props slips and the lotto keep the standing rules.
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { nflCatalog, parseConsoleData, type RatedLeg } from "../src/lib/advisor/legs.ts";
import { fairAmerican, jointProbability } from "../src/lib/advisor/joint.ts";
import { validRung } from "../src/lib/slip/suggest.ts";
import { toDecimal } from "../src/lib/odds.ts";
import { calibrateLegs, legNote, slateNote, type Shifts } from "../src/lib/nfl-calibration.ts";
import * as RULES from "../src/lib/nfl-slip-rules.ts";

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
const askedSizes = (v: string | undefined, min: number) => (v ?? "").split(",").map(Number).filter((n) => Number.isInteger(n) && n >= min);
const SIZES = askedSizes(process.env.NFL_SGP_SIZES, 2).length ? askedSizes(process.env.NFL_SGP_SIZES, 2) : NFL_TODAY.sizes;
const TWO_TDS = Number(process.env.NFL_SGP_TDS ?? 1) >= 2;
// The trimmed card (owner, 21 December 2026: "Yes switch NFL and NHL to the trimmed card"): NFL_SGP_TD_SIZES="4" names the
// props sizes that also get a slip with one anytime TD. Not set, every size does, as before.
const TD_ON_SIZES = askedSizes(process.env.NFL_SGP_TD_SIZES, 2);
const tdOn = (n: number) => !TD_ON_SIZES.length || TD_ON_SIZES.includes(n);
const THREE_TD_SIZES = askedSizes(process.env.NFL_SGP_TDS3, 2);
const TD_SIZES = askedSizes(process.env.NFL_TD_SIZES, 2).length ? askedSizes(process.env.NFL_TD_SIZES, 2) : [2];
const ON_REQUEST = process.env.NFL_ON_REQUEST === "1";
// NFL_PROPS_RELAX=1 (owner, 6 December 2026, HOU @ PIT: "generate 4 leg 6 leg 8 leg parlays"): a size the standing rules cannot
// build is built from every listed rung the algorithm rates 55% or better, and the slip says so.
const PROPS_RELAX = process.env.NFL_PROPS_RELAX === "1";
const INCLUDE = new Set((process.env.NFL_TD_INCLUDE ?? "").split(",").map((x) => x.trim()).filter(Boolean));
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
// Higher milestones on request (owner, 20 December 2026, DET @ MIN: "Check their props to and raise the milestones"). A player
// named in NFL_RUNG_UP takes his highest listed rung the algorithm rates 70% or better, whatever his matchup mark asks for.
// A slip that carries such a rung says so and is relaxed. Nobody else's rung moves, and a single-only player stays off.
const RUNG_UP = new Set((process.env.NFL_RUNG_UP ?? "").split(",").map((x) => x.trim()).filter(Boolean));
const RUNG_UP_BAR = 0.7;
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
// a back the algorithm flags as displaced (a teammate is back and out-carried him) keeps no leg on a slip. Until 3 December
// only his rushing legs came off, but his receiving legs are rated on the snaps he had as the starter too (KC @ LA,
// 3 December: Emmett Johnson 2+ receptions rated 83% on three starts at 82% to 96% of the snaps; beside Kenneth Walker III
// he played 19% to 30% of them). He stays on the board as a single.
const displaced = new Set(atd.held.filter((h) => /^displaced/.test(h[2])).map((h) => h[0]));
const propsOk = (l: RatedLeg, lo: number, hi: number) =>
  !displaced.has(l.player) &&
  l.game === GAME && l.market !== "atd" && l.side === "over" && !l.singlesOnly && l.prob >= lo && l.prob <= hi && validRung(l.market, l.threshold) &&
  !!priceOf(l) && (l.market !== "rec" || (l.threshold as number) >= NFL_TODAY.receptionsFrom);
const listedOk = cat.legs.filter((l) => propsOk(l, RUNG_BY_MATCHUP.strong, 1));
const floorPool: RatedLeg[] = [];
for (const k of new Set(listedOk.map((l) => `${l.player}|${l.market}`))) {
  const [player] = k.split("|");
  const need = RUNG_UP.has(player) ? Math.min(RUNG_BY_MATCHUP[tagOf(player)], RUNG_UP_BAR) : RUNG_BY_MATCHUP[tagOf(player)];
  const rung = listedOk.filter((l) => `${l.player}|${l.market}` === k && l.prob >= need).sort((a, b) => (b.threshold as number) - (a.threshold as number))[0];
  if (rung) floorPool.push(rung);
}
const aggressivePool = cat.legs.filter((l) => propsOk(l, NFL_TODAY.aggressive[0], NFL_TODAY.aggressive[1]));
// the relaxed pool: each player's floor rung where he has one, otherwise his most likely listed rung at 55% or better
const relaxPool: RatedLeg[] = [...floorPool];
{
  const wide = cat.legs.filter((l) => propsOk(l, NFL_TODAY.aggressive[0], 1));
  for (const k of new Set(wide.map((l) => `${l.player}|${l.market}`))) {
    if (floorPool.some((l) => `${l.player}|${l.market}` === k)) continue;
    relaxPool.push(wide.filter((l) => `${l.player}|${l.market}` === k).sort((a, b) => b.prob - a.prob)[0]);
  }
}
let relaxing = false;
const RELAX_NOTE = "Built on the owner's request outside the standing rules: the game has too few legs that clear, so it carries listed rungs the algorithm rates 55% or better, below their matchup rung, and more than one leg may be under 65%.";
// ---- touchdown scorers the algorithm clears for parlays, this game
const held = new Map(atd.held.map((h) => [h[0], h[2]]));
const tdLeg = (name: string) => cat.legs.find((l) => l.player === name && l.market === "atd" && l.game !== undefined) as RatedLeg | undefined;
// a touchdown leg goes on only when its matchup clears (scripts/nfl-atd-slips.ts) once the
// defence is checked: a back or pass-catcher whose matchup is not weak, a quarterback facing a run defence that is not stingy
const tdClears = (name: string, pos: string) =>
  pos === "QB" ? !(MATCH.defences[MATCH.players[name]?.opp]?.run ?? "").startsWith("stingy") && MATCH.players[name]?.td_tag !== "stingy" : tdTagOf(name) !== "weak";
type BoardRow = { name: string; pos: string; game: string; singles: boolean };
/** A scorer the standing rules put on a touchdown parlay: not a single only, not held, and his matchup clears. */
const standing = (b: BoardRow) => !b.singles && !held.has(b.name) && tdClears(b.name, b.pos);
const tdListed = (keep: (b: BoardRow) => boolean) =>
  atd.board.filter((b) => b.game === GID && keep(b)).map((b) => tdLeg(b.name)).filter((l): l is RatedLeg => !!l && l.prob >= 0.2 && !!priceOf(l));
const tdClean = tdListed(standing);
// The owner's own read (NFL_TD_INCLUDE): a named scorer the standing rules keep off may still take a touchdown leg.
const tdAsked = tdListed((b) => INCLUDE.has(b.name) && !standing(b));
const tdEligible = [...tdClean, ...tdAsked];
// On request only (owner, 3 December): scorers whose one bar is a weak matchup mark may fill a touchdown place the standing
// rules leave empty. A player held out of parlays or played as a single only (first game back, questionable, displaced,
// unproven workload, backup-QB offence) never fills: those holds are about whether he plays his role at all.
const tdFill = ON_REQUEST ? tdListed((b) => !INCLUDE.has(b.name) && !b.singles && !held.has(b.name) && !tdClears(b.name, b.pos)) : [];
const isFill = (l: RatedLeg) => tdFill.includes(l);
const isAsked = (l: RatedLeg) => tdAsked.includes(l);
const posOf = (l: RatedLeg) => l.pos ?? MATCH.players[l.player]?.pos ?? "";
/** The bar the algorithm has on a scorer the owner asked for, for the slip's note and the board. */
const barOf = (name: string, pos: string) => {
  const b = atd.board.find((x) => x.name === name && x.game === GID), m = MATCH.players[name];
  return [b?.singles ? "the algorithm plays him as a single only this week" : "", held.has(name) ? `the algorithm holds him out of parlays (${held.get(name)})` : "",
    !tdClears(name, pos) ? (pos === "QB" ? "the run defence he faces is stingy" : `his touchdown matchup does not clear (the defence is ${m?.td_tag === "stingy" && m.td_defence ? m.td_defence : m?.defence ?? "strong against his position"})`) : ""].filter(Boolean).join("; ");
};
/** Why a fill scorer does not clear, for the slip's note. */
const fillWhy = (l: RatedLeg) => {
  const m = MATCH.players[l.player];
  if (posOf(l) === "QB") return `${l.player}, whose matchup does not clear (the run defence he faces is stingy)`;
  return `${l.player}, whose matchup does not clear (the defence is ${m?.td_tag === "stingy" && m.td_defence ? m.td_defence : m?.defence ?? "strong against his position"})`;
};
// NFL_TD_SAME_TEAM=1 (owner, 14 December 2026, PIT @ JAX: "Build JAX double TD"): two scorers from one team may share a
// slip when the game has no scorer on the other side. The slip says so.
const SAME_TEAM_TDS = process.env.NFL_TD_SAME_TEAM === "1";
/** Touchdown scorers who may share a slip: one back a team, three pass-catchers a team; a double takes one scorer from each team. */
const tdSetOk = (set: RatedLeg[]) => RULES.tdSetOk(set, posOf, SAME_TEAM_TDS);
/** The touchdown sets of `k` scorers that relax the least: as few fill legs as the game allows, then the highest chance together. */
function tdSets(k: number, keep = 3): { legs: RatedLeg[]; p: number }[] {
  const all = [...tdEligible, ...tdFill].sort((a, b) => b.prob - a.prob).slice(0, 12);
  const sets: RatedLeg[][] = [];
  const walk = (start: number, cur: RatedLeg[]) => {
    if (cur.length === k) { if (tdSetOk(cur)) sets.push([...cur]); return; }
    for (let i = start; i < all.length; i++) { cur.push(all[i]); walk(i + 1, cur); cur.pop(); }
  };
  walk(0, []);
  if (!sets.length) return [];
  const fills = (x: RatedLeg[]) => x.filter(isFill).length;
  const least = Math.min(...sets.map(fills));
  return sets.filter((x) => fills(x) === least).map((legs) => ({ legs, p: jointProbability(legs, cat.corr, NFL_TODAY.searchSims) as number }))
    .sort((a, b) => b.p - a.p).slice(0, keep);
}

type Built = { legs: RatedLeg[]; p: number };
const allowed = (legs: RatedLeg[], c: RatedLeg) =>
  !(!relaxing && c.prob < UNDER && c.market !== "atd" && legs.some((l) => l.prob < UNDER && l.market !== "atd")) &&
  !legs.some((l) => l.player === c.player && l.market === c.market) && legs.filter((l) => l.player === c.player).length < NFL_TODAY.maxLegsPerPlayer;

/** The `count` highest-chance slips of `n` legs from `pool` (plus `fixed` legs), each differing from the ones before it by at least two legs. */
const strongLeg = (l: RatedLeg) => l.market !== "atd" && tagOf(l.player) === "strong";
function topSlips(pool: RatedLeg[], n: number, fixed: RatedLeg[] = [], count = 2, accept: (p: number) => boolean = () => true, lead = true, naiveMax = 1, fitStrong = false): Built[] {
  const need = n - fixed.length;
  // the strong legs the game has; with `fitStrong`, the ones this slip can carry: a player carries at most maxLegsPerPlayer legs,
  // and a fixed leg (his touchdown) takes one of those places
  const minStrong = RULES.minStrong(n, RULES.strongCount(pool, fixed, strongLeg, NFL_TODAY.maxLegsPerPlayer, fitStrong), lead);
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

type Slip = { title: string; kind: string; pick: boolean; p: number; fair: number; listedMultiplied: number | null; legs: { text: string; p: number; raw: number; record: string; listed: string; why: string[]; fill?: boolean; asked?: boolean }[]; note?: string;
  /** Under the 5% bar: shown, labelled, because the size was asked for by name. */ longshot?: boolean;
  /** Built outside the standing rules (a fill touchdown leg, two touchdown legs, or under the bar). Never a part of a cross-sport slip. */ relaxed?: boolean };
const players = Object.fromEntries((D.players as { name: string; why?: string[]; risk?: string | null; team: string; pos: string }[]).map((p) => [p.name, p]));
const strip = (t: string) => t.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&#39;|&apos;/g, "'");
const isRaised = (l: RatedLeg) => RUNG_UP.has(l.player) && l.market !== "atd" && l.prob >= RUNG_UP_BAR && l.prob < RUNG_BY_MATCHUP[tagOf(l.player)];
const whyOf = (l: RatedLeg) => {
  const w = (players[l.player]?.why ?? []).map(strip);
  const role = w.find((x) => /^(Volume|Red-zone role|Goal-line role)/.test(x)), matchup = w.find((x) => /^(vs |[A-Z]{2,3} O-line)/.test(x));
  const m = MATCH.players[l.player];
  // the rung note says how this rung sits against the mark; an anytime TD has no rung, so it carries none
  const tg = tagOf(l.player);
  const rung = l.market === "atd" ? "" : isRaised(l) ? "raised above its matchup rung on the owner's request" : l.prob < RUNG_BY_MATCHUP[tg] ? "below its matchup rung (rushing, lotto and on-request slips only)" : tg === "strong" && l.prob < RUNG_BY_MATCHUP.neutral ? "stepped up a rung on the mismatch" : tg === "strong" ? "the algorithm still rates this rung high" : tg === "weak" ? "conservative rung" : "floor rung";
  const head = m ? `${tg[0].toUpperCase()}${tg.slice(1)} matchup: ${m.defence}${rung ? `; ${rung}` : ""}.` : "";
  const wx = MATCH.weather?.bad && m?.weather_step ? `Weather: ${MATCH.weather.note}.` : "";
  const rz = l.market === "atd" && m?.td_defence ? `Touchdown mark ${tdTagOf(l.player)}: the defence is ${m.td_defence}.` : "";
  return [head, rz, wx, role, matchup, l.risk ? `Risk: ${l.risk}` : "", legNote(l.market, l.probRaw ?? l.prob, SHIFTS)].filter((x): x is string => !!x).map((x) => (x.length > 220 ? x.slice(0, 220).replace(/\s+\S*$/, "") + "…" : x));
};
/** What a slip says about itself when it was built on request outside the standing rules. */
const requestNote = (kind: string, b: Built) => {
  const fills = b.legs.filter(isFill);
  return [
    kind === "sgp_atd2" ? "Two touchdown legs on one slip, built on request: the standing rule is one." : "",
    kind === "sgp_atd3" ? "Three touchdown legs on one slip, built on request: the standing rule is one." : "",
    fills.length ? `Filled on request with ${fills.map(fillWhy).join("; ")}. Under the standing rules ${fills.length > 1 ? "they are singles" : "he is a single"} only.` : "",
    b.legs.some(isRaised) ? `Higher milestones on the owner's request: ${[...new Set(b.legs.filter(isRaised).map((l) => l.player))].join(", ")} at the highest listed rung the algorithm rates 70% or better, above the rung the matchup mark asks for.` : "",
    ...b.legs.filter(isAsked).map((l) => `Carries ${l.player} on the owner's read: ${barOf(l.player, posOf(l))}.`),
    b.p < NFL_TODAY.minChance && kind !== "lotto" ? "A longshot: the algorithm gives it under 5%. It misses far more often than it hits." : "",
  ].filter(Boolean);
};
// Returning players (owner, 14 December 2026: "add those players BUT flag it as returning players"). Names in NFL_RETURNING
// had their single-only hold lifted on the owner's read (model/nfl/data/ticket_overrides.txt); every slip that carries one says so.
const RETURNING = new Set((process.env.NFL_RETURNING ?? "").split(",").map((x) => x.trim()).filter(Boolean));
const returningNote = (b: Built) => RULES.returningNote(b.legs, RETURNING);
const sameTeamNote = (b: Built) => RULES.sameTeamNote(b.legs);
const toSlip = (title: string, kind: string, b: Built, pick: boolean, note?: string): Slip => ({
  title, kind, pick, p: b.p, fair: fairAmerican(b.p) as number, note: [sameTeamNote(b) && note?.startsWith("One scorer from each team") ? "" : note, ...requestNote(kind, b), returningNote(b), sameTeamNote(b)].filter(Boolean).join(" ") || undefined,
  ...(b.p < NFL_TODAY.minChance && kind !== "lotto" ? { longshot: true } : {}), ...(requestNote(kind, b).length ? { relaxed: true } : {}),
  // the listed prices of the legs multiplied together: what the books charge leg by leg. A book prices a same-game
  // parlay lower than this. Shown so the slip's price is never mistaken for the algorithm's fair price.
  listedMultiplied: (() => { const d = b.legs.reduce((a, l) => { const bp = best(priceOf(l)); return a * (bp ? toDecimal(bp[1]) : NaN); }, 1); return Number.isFinite(d) ? (d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1))) : null; })(),
  legs: b.legs.map((l) => { const bp = best(priceOf(l)); return { text: text(l), p: l.prob, raw: l.probRaw ?? l.prob, record: l.hits != null && l.games ? `cleared in ${l.hits} of ${l.games} games` : "", listed: listedText(l), why: whyOf(l), ...(isFill(l) || isAsked(l) ? { fill: true } : {}), ...(isAsked(l) ? { asked: true } : {}) }; }),
});

// ---- 1. props SGPs, 2. SGP + one anytime TD and, when asked for, 3. SGP + two, at each size: the algorithm's pick and
// the next best. Nothing under the chance bar is issued (owner, 1 December); the lotto further down is the one exception,
// and on request (NFL_ON_REQUEST) a tier's pick under the bar is shown labelled a longshot.
const issue = (bs: Built[]) => bs.filter((b, i) => b.p >= NFL_TODAY.minChance || (ON_REQUEST && i === 0));
const sgps: Slip[] = [], hybrids: Slip[] = [], unbuilt: string[] = [];
const short = (what: string, n: number) => `${what}: not built. ${floorPool.length} props legs clear the rules, and ${n} that fit one slip (at most ${NFL_TODAY.maxLegsPerPlayer} a player, one under 65%, at least half from strong matchups where the game has them) cannot be drawn from them.`;
// On request (NFL_TD_LEAD_FIT=1; owner, 13 December 2026, BUF @ GB: "Don't forget the SGPs with double tds"): a slip with two or
// three touchdown legs that the strong-leg minimum stops is built counting only the strong legs it can carry. A touchdown leg
// takes one of its scorer's places, so the strong legs the game has do not all fit. The slip says so. No other slip changes.
const LEAD_FIT = !!process.env.NFL_TD_LEAD_FIT;
const LEAD_NOTE = `Fewer than half its legs are from strong matchups: a player carries at most ${NFL_TODAY.maxLegsPerPlayer} legs, and a touchdown leg takes one of its scorer's places.`;
const withNote = (s: Slip, extra: string): Slip => ({ ...s, note: [s.note, extra].filter(Boolean).join(" "), relaxed: true });
for (const n of SIZES) {
  let props = issue(topSlips(floorPool, n)), relProps = false;
  if (!props.length && PROPS_RELAX) { relaxing = true; props = issue(topSlips(relaxPool, n, [], 2, () => true, false)); relaxing = false; relProps = true; }
  props.forEach((b, i) => sgps.push(relProps ? { ...toSlip(`${n}-leg SGP`, "sgp", b, i === 0, RELAX_NOTE), relaxed: true } : toSlip(`${n}-leg SGP`, "sgp", b, i === 0)));
  if (!props.length) unbuilt.push(short(`${n}-leg SGP`, n));
  // n props legs plus one anytime TD (owner, 1 December: one at most; slips with two went 0 of 29 in Week 12), from a scorer
  // who clears. When none clears, on request only, the place is filled and the slip says so.
  // NFL_SGP_TD_SIZES limits the one-touchdown slips only; SGP + 2 anytime TDs, asked for by name, is built at every size.
  if (tdOn(n)) {
  let one = issue(tdSets(1, 6).flatMap((t) => topSlips(floorPool, n + 1, t.legs, 1)).sort((a, b) => b.p - a.p).slice(0, 2)), relOne = false;
  if (!one.length && PROPS_RELAX) { relaxing = true; one = issue(tdSets(1, 6).flatMap((t) => topSlips(relaxPool, n + 1, t.legs, 1, () => true, false)).sort((a, b) => b.p - a.p).slice(0, 2)); relaxing = false; relOne = true; }
  one.forEach((b, i) => hybrids.push(relOne ? { ...toSlip(`${n}-leg SGP + anytime TD`, "sgp_atd", b, i === 0, RELAX_NOTE), relaxed: true } : toSlip(`${n}-leg SGP + anytime TD`, "sgp_atd", b, i === 0)));
  // a size no rule builds is said, not skipped (owner, 10 December)
  if (!one.length) unbuilt.push(tdSets(1, 6).length ? short(`${n}-leg SGP + anytime TD`, n) : `${n}-leg SGP + anytime TD: not built. ${tdClean.length} scorer${tdClean.length === 1 ? " clears" : "s clear"} for a touchdown leg in this game${ON_REQUEST ? `, and ${tdFill.length} more could fill the place` : ""}.`);
  }
  // n props legs plus two anytime TDs: only when the owner asks for the tier (NFL_SGP_TDS=2)
  if (TWO_TDS) {
    let two = issue(tdSets(2).flatMap((t) => topSlips(floorPool, n + 2, t.legs, 1)).sort((a, b) => b.p - a.p).slice(0, 1)), fitTwo = false;
    if (!two.length && LEAD_FIT) { two = issue(tdSets(2).flatMap((t) => topSlips(floorPool, n + 2, t.legs, 1, () => true, true, 1, true)).sort((a, b) => b.p - a.p).slice(0, 1)); fitTwo = true; }
    two.forEach((b) => { const s = toSlip(`${n}-leg SGP + 2 anytime TDs`, "sgp_atd2", b, true); hybrids.push(fitTwo ? withNote(s, LEAD_NOTE) : s); });
    if (!two.length) unbuilt.push(tdSets(2).length ? short(`${n}-leg SGP + 2 anytime TDs`, n) : `${n}-leg SGP + 2 anytime TDs: not built. Two touchdown scorers from this game cannot share a slip under the rules.`);
  }
}
// n props legs plus three anytime TDs, on request only (NFL_SGP_TDS3; owner, 13 December 2026: "Where this applies - 6 leg
// with 3 atds 8 leg 3 atds 10 leg 3 atds"): only where three of the game's scorers may share a slip
for (const n of THREE_TD_SIZES) {
  let three = issue(tdSets(3).flatMap((t) => topSlips(floorPool, n + 3, t.legs, 1)).sort((a, b) => b.p - a.p).slice(0, 1)), fitThree = false;
  if (!three.length && LEAD_FIT) { three = issue(tdSets(3).flatMap((t) => topSlips(floorPool, n + 3, t.legs, 1, () => true, true, 1, true)).sort((a, b) => b.p - a.p).slice(0, 1)); fitThree = true; }
  three.forEach((b) => { const s = toSlip(`${n}-leg SGP + 3 anytime TDs`, "sgp_atd3", b, true); hybrids.push(fitThree ? withNote(s, LEAD_NOTE) : s); });
  if (!three.length) unbuilt.push(tdSets(3).length ? short(`${n}-leg SGP + 3 anytime TDs`, n) : `${n}-leg SGP + 3 anytime TDs: not built. Three touchdown scorers from this game cannot share a slip under the rules.`);
}
// ---- rushing-only SGPs (on request, e.g. a rain game; NFL_RUSH_SGP=1): backs' listed rush-yards rungs the algorithm rates
// 55% or better, one rung per player, at most one leg under 65%; the highest-chance slip at each size and the next best
const rush: Slip[] = [];
// NFL_WX_SLIPS=1 (owner, 6 December 2026: a slip and a larger parlay for "weather games") builds them only in a game whose
// weather is bad (rain, snow or wind of 15 mph or more outdoors); scripts/nfl-combos.py joins them across the weather games
if (process.env.NFL_RUSH_SGP || (process.env.NFL_WX_SLIPS && MATCH.weather?.bad)) {
  const rushPool = cat.legs.filter((l) => propsOk(l, NFL_TODAY.aggressive[0], 1) && l.market === "rush_yds");
  for (const n of [2, 3]) issue(topSlips(rushPool, n, [], 2, () => true, false)).forEach((b, i) =>
    rush.push(toSlip(`${n}-leg rushing SGP`, "rush", b, i === 0, "Rushing legs only, made on request for the weather. A leg may sit below its matchup rung; at most one is under 65%.")));
  // and with one anytime TD from a scorer whose matchup clears (the TD legs of the SGP + TD tiers)
  for (const n of [3, 4]) issue(tdClean.flatMap((td) => topSlips(rushPool, n, [td], 1, () => true, false)).sort((a, b) => b.p - a.p).slice(0, 2)).forEach((b, i) =>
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
const lottoPool = [...new Set([...lottoProps.values()].sort((a, b) => b.prob - a.prob))].slice(0, 22).concat(tdClean.slice(0, 4));
const lottoCands = [6, 7, 8].flatMap((n) => topSlips(lottoPool, n, [], 10, (p) => (fairAmerican(p) as number) >= NFL_TODAY.lottoFairFrom, false, 1 / 22)).filter((b) => (fairAmerican(b.p) as number) >= NFL_TODAY.lottoFairFrom && (UNPRICED || (toSlip("", "", b, false).listedMultiplied ?? 0) >= NFL_TODAY.lottoFairFrom)).sort((a, b) => b.p - a.p);
const lotto = lottoCands[0] ? toSlip(`Lotto · ${lottoCands[0].legs.length}-leg`, "lotto", lottoCands[0], true, `Higher rungs and touchdown scorers the algorithm rates ${Math.round(NFL_TODAY.aggressive[0] * 100)}% or better, at most one props leg under 65%. A lotto is 1 in 16 or longer.`) : null;

// ---- 4. anytime TD, this game: the board (singles), and the touchdown parlays: the double, and the longer sizes asked for
const board = atd.board.filter((b) => b.game === GID).slice(0, 10).map((b) => { const l = tdLeg(b.name); const bp = l ? best(priceOf(l)) : null; const p = l ? l.prob : b.p; return { name: b.name, team: b.team, pos: b.pos, p, raw: b.p, fair: fairAmerican(p) as number, flag: INCLUDE.has(b.name) && !standing(b) ? `on touchdown slips on the owner's read; ${barOf(b.name, b.pos)}` : b.singles ? "single only this week" : held.has(b.name) ? `held out of parlays: ${held.get(b.name)}` : !tdClears(b.name, b.pos) ? "matchup does not clear: single only" : "", listed: bp ? `${bp[0] === "draftkings" ? "DraftKings" : "FanDuel"} ${bp[1] > 0 ? "+" : ""}${bp[1]}` : l && priceOf(l) ? "DraftKings · price in app" : "", price: bp ? bp[1] : null, mark: tdTagOf(b.name), clears: standing(b), ...(INCLUDE.has(b.name) && !standing(b) ? { asked: true } : {}), why: l ? whyOf(l) : [] }; });
const TD_NAME: Record<number, string> = { 2: "double", 3: "triple", 4: "quadruple" };
const tdSlips: (Slip & { size: number })[] = [];
for (const n of TD_SIZES) {
  const name = `Anytime TD ${TD_NAME[n] ?? `${n}-leg`}`;
  const set = tdSets(n, 1)[0];
  if (!set) { if (n > 2 || ON_REQUEST) unbuilt.push(`${name}: not built. ${tdClean.length} scorer${tdClean.length === 1 ? " clears" : "s clear"} for a touchdown parlay in this game${tdAsked.length ? `, ${tdAsked.length} more ${tdAsked.length === 1 ? "is" : "are"} on the owner's read` : ""}${ON_REQUEST ? `, and ${tdFill.length} more could fill a place` : ""}.`); continue; }
  const b = { legs: set.legs, p: jointProbability(set.legs, cat.corr, NFL_TODAY.finalSims) as number };
  if (b.p < NFL_TODAY.minChance && !ON_REQUEST) { if (n > 2) unbuilt.push(`${name}: not issued. The algorithm gives its most likely one ${(b.p * 100).toFixed(1)}%, under the 5% bar.`); continue; }
  tdSlips.push({ ...toSlip(name, "atd", b, true, n === 2 ? "One scorer from each team: teammates share the same touchdowns." : "Several scorers from one game. Teammates share touchdowns, and the chance shown accounts for that."), size: n });
}

// ---- 5. quarterback props (owner, 3 December): every rung the algorithm rates that the book lists, for each quarterback
const QB_ORDER = ["pass_yds", "pass_td", "pass_att", "rush_yds", "carries"];
const onSlips = new Set([...sgps, ...hybrids, ...(lotto ? [lotto] : [])].flatMap((x) => x.legs.map((l) => l.text)));
const qb = Object.values((game.qb ?? {}) as Record<string, string>).map((name) => {
  const tg = tagOf(name), need = RUNG_BY_MATCHUP[tg];
  const legs = cat.legs.filter((l) => l.player === name && l.game === GAME && l.market !== "atd" && l.side === "over" && validRung(l.market, l.threshold) && !!priceOf(l) && l.prob >= 0.1)
    .sort((a, b) => QB_ORDER.indexOf(a.market) - QB_ORDER.indexOf(b.market) || (a.threshold as number) - (b.threshold as number));
  return { name, team: players[name]?.team ?? "", mark: tg, defence: MATCH.players[name]?.defence ?? "", needs: need,
    legs: legs.map((l) => ({ text: text(l), p: l.prob, raw: l.probRaw ?? l.prob, record: l.hits != null && l.games ? `cleared in ${l.hits} of ${l.games} games` : "", listed: listedText(l),
      note: l.singlesOnly ? "single only this week" : onSlips.has(text(l)) ? "on today's slips" : l.prob >= need ? "clears for slips" : `single only: under the ${Math.round(need * 100)}% a ${tg} matchup needs` })) };
});

const out = {
  game: GAME, game_id: GID, kickoff: `${game.weekday} ${game.kick}`, day: game.day, venue: game.venue,
  built_from: D.meta.built, made_at: new Date().toISOString(), listings: { source: listed.source, pulled_at: listed.pulled_at },
  script: (D.script_sgp.find((x: { game: string }) => x.game === GID)?.notes ?? []) as string[],
  rules: ["Slips are built around the mismatches: at least half the legs come from strong matchups where the game has them.", "Touchdown legs clear only when the scorer's matchup is not weak once the defence's red-zone record against his kind of touchdown is counted (rushing TDs to backs, TDs to receivers, to tight ends, quarterback runs).", "Weather lifts a back only when his run matchup is not already weak; it always drops the passing game a step outdoors in rain, snow or wind of 15 mph or more.", "At each size the second option does not carry the first one's weakest leg.", ...(UNPRICED ? ["Every leg is a rung DraftKings lists (read from ESPN). ESPN carries no NFL prices today, so check each slip's price in the app."] : []), ...(MATCH.weather?.bad ? [`Weather: ${MATCH.weather.note}.`] : []), "Each leg is set by its matchup: a strong mismatch steps up a rung (66%+), a neutral matchup takes a floor rung (75%+), a weak one stays conservative (80%+).", `Every props leg is a rung a sportsbook lists, at its listed price; receptions start at ${NFL_TODAY.receptionsFrom}+.`, `At most one leg under 65% and at most ${NFL_TODAY.maxLegsPerPlayer} legs per player.`, "Props slips carry no touchdown leg. An n-leg SGP + anytime TD slip is n props legs plus one touchdown leg, from a scorer the algorithm clears for parlays.", `The 4-leg SGP pick is the game's core slip. No slip under ${Math.round(NFL_TODAY.minChance * 100)}% is issued, except the lotto${ON_REQUEST ? " and the sizes asked for by name, which are shown labelled as longshots" : ""}.`,
    ...(ON_REQUEST || TWO_TDS || THREE_TD_SIZES.length || SIZES.some((n) => !NFL_TODAY.sizes.includes(n)) || TD_SIZES.some((n) => n > 2) ? [`Asked for by name for this game: ${[SIZES.some((n) => !NFL_TODAY.sizes.includes(n)) ? `${SIZES.filter((n) => !NFL_TODAY.sizes.includes(n)).join("- and ")}-leg SGPs` : "", TWO_TDS ? "SGP + 2 anytime TDs" : "", THREE_TD_SIZES.length ? `${THREE_TD_SIZES.join("-, ")}-leg SGP + 3 anytime TDs` : "", TD_SIZES.some((n) => n > 2) ? "touchdown triples and quadruples" : ""].filter(Boolean).join(", ")}. The standing rules build one touchdown leg per SGP and touchdown doubles only.${ON_REQUEST ? " Where no scorer who clears can take a touchdown place, it is filled from scorers whose matchup does not clear, and the slip says so. A player held out of parlays or played as a single only never fills." : ""}`] : []), ...(tdAsked.length ? [`On the owner's read, ${tdAsked.map((l) => l.player).join(" and ")} may take a touchdown leg although the algorithm keeps ${tdAsked.length > 1 ? "them" : "him"} off touchdown parlays. The chance shown is still the algorithm's, and every slip that carries ${tdAsked.length > 1 ? "one of them" : "him"} says so.`] : []), slateNote(SHIFTS), ...[...displaced].map((n) => `${n} carries no leg on a slip: the algorithm flags him as displaced (${atd.held.find((h) => h[0] === n)?.[2].replace(/^displaced: /, "")}).`)],
  sgps, hybrids, lotto, rush, qb, unbuilt,
  atd: { singles: board, double: tdSlips.find((x) => x.size === 2) ?? null, more: tdSlips.filter((x) => x.size > 2), held: atd.held.filter((h) => atd.board.some((b) => b.name === h[0] && b.game === GID)).map((h) => ({ name: h[0], why: h[2] })) },
};
for (const r of board as { name: string; flag?: string }[]) if (RETURNING.has(r.name)) r.flag = ["returning player: single-only hold lifted on the owner's read", r.flag].filter(Boolean).join("; ");
writeFileSync(root + `model/output/nfl_today_${GID}.json`, JSON.stringify(out));
const line = (s: { title: string; pick: boolean; p: number; fair: number; legs: { text: string }[] }) => `  ${s.pick ? "*" : " "} ${s.title.padEnd(26)} ${(s.p * 100).toFixed(1).padStart(5)}%  fair ${String(s.fair).padStart(6)}  ${s.legs.map((l) => l.text).join("; ")}`;
console.log(`${GAME}: floor pool ${floorPool.length}, aggressive pool ${aggressivePool.length}, TD-eligible ${tdClean.map((l) => l.player).join(", ")}${tdAsked.length ? `; on the owner's read ${tdAsked.map((l) => l.player).join(", ")}` : ""}`);
for (const s of [...rush, ...sgps, ...hybrids, ...(lotto ? [lotto] : []), ...tdSlips]) console.log(line(s));
for (const u of unbuilt) console.log(`  - ${u}`);
for (const q of qb) console.log(`  QB ${q.name} (${q.mark}, needs ${Math.round(q.needs * 100)}%): ${q.legs.map((l) => `${l.text.replace(q.name + " ", "")} ${(l.p * 100).toFixed(0)}%`).join(", ")}`);
