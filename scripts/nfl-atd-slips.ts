/**
 * Anytime-TD-only slips across a day's NFL games, for the site's "Anytime TD" tab.
 *
 *   node scripts/nfl-atd-slips.ts            writes model/output/nfl_atd_slips.json
 *
 * Reads the day's games and parlay holds from model/output/nfl_atd_versions.json (scripts/nfl-atd-versions.py), each
 * game's matchups (model/output/nfl_matchups_<game>.json, scripts/nfl-matchups.py) and listed prices
 * (model/output/nfl_listed_rungs_<game>.json). Every chance is the NFL algorithm's (public/console/data.js); combined
 * chances come from its correlation engine (src/lib/advisor/joint.ts).
 *
 * Who may go on a slip:
 *   - ground (owner, 26 November): a back's matchup must clear, i.e. not weak once the run defence is checked; a quarterback
 *     goes on only when the defence he faces is not stingy against the run;
 *   - air (receivers and tight ends): only when the matchup clears, i.e. the player's matchup is not weak once the
 *     defence is checked (a defence stingy against his position pulls the tag down a step, a soft one lifts it);
 *   - a book must list the player's anytime TD, at 20% or better by the algorithm, and not held or singles-only.
 * Several scorers from one game or one team may share a slip (owner, 26 November): per team at most one back, the
 * quarterback and three pass-catchers; teammates share touchdowns and the chance accounts for that.
 * Prices never choose a leg. They show what each leg pays.
 *
 * Owner, 1 December 2026 (after grading Week 12): touchdown-only parlays of three or more legs went 0 of 110, so only
 * doubles are built, and nothing the algorithm gives under 5%. Touchdown lottos stop: the day's one lotto is an SGP
 * (scripts/nfl-combos.py). Longer touchdown slips are built only when the owner asks for them, e.g. NFL_ATD_SIZES="2,3,4".
 * Self-learning: each scorer's chance is corrected by what graded slip legs have shown (src/lib/nfl-calibration.ts).
 *
 * Owner, 3 December 2026 ("ATDs for tonight's game that clears and carries over to Sunday"): with NFL_ATD_ANCHOR="<game ids>"
 * every slip carries a scorer who clears in an anchor game (tonight's) and the rest from the other games in the file, so
 * the slip starts tonight and carries into Sunday. Nothing under 5%; a size the bar stops is listed with its chance.
 * Every run also writes `reads`: each game's roof, surface and weather, both defences against the run, receivers and
 * tight ends and in the red zone, both play-callers, and each scorer's mark, straight from the algorithm's own files.
 *
 * Owner, 3 December 2026 (evening): "for ATDs analyze best options doesn't matter if they are air (WRs or TE) or Running
 * Back": the pick was already the highest chance whatever the mix; the second option is now simply the next best that
 * differs by two legs, and no longer has to mix ground and air. "Include Kyren and Kenneth Walker": NFL_TD_INCLUDE="Name,
 * Name" is the owner's own read. A scorer named there goes into the pool whatever bar the algorithm has on him (single
 * only, held, a mark that does not clear); his chance is still the algorithm's, and a slip that carries him says so.
 */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { nflCatalog, parseConsoleData, type RatedLeg } from "../src/lib/advisor/legs.ts";
import { fairAmerican, jointProbability } from "../src/lib/advisor/joint.ts";
import { toDecimal } from "../src/lib/odds.ts";
import { calibrateLegs, slateNote, type Shifts } from "../src/lib/nfl-calibration.ts";
import { keepLocked } from "../src/lib/nfl-atd-locked.ts";

/** `sizes`: doubles only (owner, 1 December). `lotto`: no touchdown lottos. `slipMinChance`: no slip under 5%. */
export const NFL_ATD = { minChance: 0.2, slipMinChance: 0.05, sizes: [2], lotto: [] as number[], perGameSizes: [3, 4], lottoKeep: 1500, keep: 400, rate: 60, searchSims: 40_000, finalSims: 400_000 };
// longer touchdown slips on the owner's request only: NFL_ATD_SIZES="2,3,4" (per-game slips follow for the sizes 3 and 4 it names)
const ASKED = (process.env.NFL_ATD_SIZES ?? "").split(",").map(Number).filter((n) => Number.isInteger(n) && n >= 2);
const SIZES = ASKED.length ? ASKED : NFL_ATD.sizes;
const ANCHOR = (process.env.NFL_ATD_ANCHOR ?? "").split(/[\s,]+/).filter(Boolean);
const INCLUDE = new Set((process.env.NFL_TD_INCLUDE ?? "").split(",").map((x) => x.trim()).filter(Boolean));

const root = new URL("..", import.meta.url).pathname;
const read = (f: string) => JSON.parse(readFileSync(root + f, "utf8"));
const src = readFileSync(root + "public/console/data.js", "utf8");
const D = JSON.parse(src.slice(src.indexOf("{"), src.lastIndexOf("}") + 1));
const cat = nflCatalog(parseConsoleData(src));
// self-learning: the correction fitted from graded slip legs replaces each leg's raw chance (kept in probRaw)
const CAL_FILE = root + "model/nfl/outputs/slip_calibration.json";
const SHIFTS: Shifts = existsSync(CAL_FILE) ? JSON.parse(readFileSync(CAL_FILE, "utf8")).current ?? {} : {};
calibrateLegs(cat.legs, SHIFTS);
const atd = read("model/output/nfl_atd_versions.json") as { games: string[]; held: string[][] };
const G = Object.fromEntries(D.games.map((g: { id: string }) => [g.id, g]));
const when = (gid: string) => `${G[gid].away} @ ${G[gid].home} · ${String(G[gid].weekday).slice(0, 3)} ${G[gid].kick}`;

// ---- prices and matchups for every game of the day
const prices = new Map<string, Record<string, number>>();
const match = new Map<string, { tag: string; defence: string; index: number; opp?: string; weather_step?: number; td_tag?: string; td_defence?: string }>();
type MatchFile = { weather?: { roof: string; surface: string; sky: string; temp: number; wind: number; bad: boolean; note: string }; defences: Record<string, { run: string; wr: string; te: string; td?: Record<string, { tag: string; text: string }> }> };
const matchFile = new Map<string, MatchFile>();
let anyUnpriced = false;
const runD = new Map<string, string>();
let pulled = "", source = "";
for (const g of atd.games) {
  const L = read(`model/output/nfl_listed_rungs_${g}.json`);
  pulled = pulled && pulled < L.pulled_at ? pulled : L.pulled_at; source = L.source; if (L.priced === false) anyUnpriced = true;
  for (const r of L.rungs) if (r.market === "atd") prices.set(r.player.toLowerCase(), r.prices);
  const M = read(`model/output/nfl_matchups_${g}.json`);
  matchFile.set(g, M as MatchFile);
  for (const [name, m] of Object.entries(M.players as Record<string, { tag: string; defence: string; index: number; opp: string }>)) match.set(name, m);
  for (const [t, d] of Object.entries(M.defences as Record<string, { run: string }>)) runD.set(t, d.run);
}
const order = ["weak", "neutral", "strong"] as const;
const tagOf = (name: string) => {
  const m = match.get(name); if (!m) return "neutral";
  let i = order.indexOf(m.tag as (typeof order)[number]);
  if (m.defence.startsWith("stingy")) i = Math.max(0, i - 1);
  if (m.defence.startsWith("soft")) i = Math.min(2, i + 1);
  // weather step (scripts/nfl-matchups.py): the passing game down; a back up only when his run matchup is not weak, before or
  // after the defence step (owner, 29 November)
  const step = m.weather_step ?? 0;
  if (!(step > 0 && (i === 0 || m.tag === "weak"))) i = Math.max(0, Math.min(2, i + step));
  return order[i];
};
// the touchdown mark: the matchup mark stepped by the defence's red-zone record against this kind of touchdown (owner, 29 November)
const tdTagOf = (name: string) => {
  let i = order.indexOf(tagOf(name) as (typeof order)[number]);
  const t = match.get(name)?.td_tag;
  if (t === "stingy") i = Math.max(0, i - 1);
  if (t === "soft") i = Math.min(2, i + 1);
  return order[i];
};
const best = (p: Record<string, number> | undefined) => (p ? Object.entries(p).sort((a, b) => toDecimal(b[1]) - toDecimal(a[1]))[0] : null);
const book = (b: string) => (b === "draftkings" ? "DraftKings" : "FanDuel");

// ---- the pool
const ground = (pos: string) => pos === "RB" || pos === "QB";
/** Why a scorer's matchup does not clear, or "" when it does. A back or pass-catcher clears when his matchup is not weak once the defence is checked; a quarterback when the run defence he faces is not stingy. */
const blocked = (name: string, pos: string) => {
  const m = match.get(name), tag = tdTagOf(name), rz = m?.td_defence ? `; ${m.td_defence}` : "";
  if (pos === "QB") { const d = m?.opp ? runD.get(m.opp) ?? "" : ""; return d.startsWith("stingy") ? `ground matchup does not clear: ${d}` : m?.td_tag === "stingy" ? `ground matchup does not clear: ${m.td_defence}` : ""; }
  if (pos === "RB") return tag === "weak" ? `ground matchup does not clear: weak, ${m?.defence ?? ""}${rz}` : "";
  return tag === "weak" ? `air matchup does not clear: weak, ${m?.defence ?? ""}${rz}` : "";
};
const held = new Map(atd.held.map((h) => [h[0], h[2]]));
const heldTeams = new Set(atd.held.filter((h) => /backup-QB/.test(h[2])).map((h) => h[1]));
type P = { name: string; team: string; pos: string; game: string; p: number; raw: number; leg: RatedLeg; tag: string; /** on the owner's read: the bar the algorithm has on him */ asked: string };
const tdLeg = (name: string) => cat.legs.find((l) => l.player === name && l.market === "atd") as RatedLeg | undefined;
// the owner's own read (model/nfl/data/ticket_overrides.txt) lifts the single-only hold here as it does in the weekly build's own
// boards: the console data's player list is written without it (13 December 2026, Brock Bowers)
const LIFTED = new Set(existsSync(root + "model/nfl/data/ticket_overrides.txt") ? readFileSync(root + "model/nfl/data/ticket_overrides.txt", "utf8").split("\n").map((s) => s.trim().toLowerCase()).filter((s) => s && !s.startsWith("#")) : []);
const considered = (D.players as { name: string; team: string; pos: string; game: string; p: number; singles: boolean }[]).filter((x) => atd.games.includes(x.game))
  .map((x) => ({ ...x, raw: x.p, p: tdLeg(x.name)?.prob ?? x.p })).filter((x) => x.p >= NFL_ATD.minChance);
const left: { name: string; team: string; why: string }[] = [];
const pool: P[] = [];
for (const x of considered) {
  const leg = tdLeg(x.name), tag = tdTagOf(x.name), m = match.get(x.name);
  const why = x.singles && !LIFTED.has(x.name.toLowerCase()) ? "singles only this week" : held.has(x.name) ? `held out of parlays: ${held.get(x.name)}` : heldTeams.has(x.team) ? "team held out of touchdown parlays (backup-QB offence)"
    : !prices.has(x.name.toLowerCase()) ? "no book lists his anytime TD" : !leg ? "not in the algorithm's catalogue"
    : blocked(x.name, x.pos);
  // the owner's own read lifts the algorithm's bar on a named scorer, never a missing listing
  const asked = INCLUDE.has(x.name) && !!why && prices.has(x.name.toLowerCase()) && !!leg;
  if (why && !asked) { left.push({ name: x.name, team: x.team, why }); continue; }
  pool.push({ name: x.name, team: x.team, pos: x.pos, game: x.game, p: x.p, raw: x.raw, leg: leg as RatedLeg, tag, asked: asked ? why : "" });
}

// ---- search: team by team, keeping the best partial slips of each size by the product of chances
const teams = [...new Set(pool.map((x) => x.team))];
const ONE_TEAM = process.env.NFL_ATD_ONE_TEAM === "1";
const TWO_BACKS = Number(process.env.NFL_ATD_BACKS ?? 1) >= 2;
function options(team: string, oneEach: boolean, n: number, from: P[] = pool): P[][] {
  const ps = from.filter((x) => x.team === team).sort((a, b) => b.p - a.p);
  const out: P[][] = [[]];
  if (oneEach) return out.concat(ps.map((x) => [x]));
  const rb = ps.filter((x) => x.pos === "RB").slice(0, 2), qb = ps.filter((x) => x.pos === "QB").slice(0, 1), air = ps.filter((x) => !ground(x.pos)).slice(0, 4);
  // two pass-catchers per team, three at twelve legs
  const airSets: P[][] = [[]];
  for (let mask = 1; mask < 1 << air.length; mask++) { const set = air.filter((_, i) => mask & (1 << i)); if (set.length <= 3) airSets.push(set); }
  // one back per team; NFL_ATD_BACKS=2 (on the owner's request only) also allows a team's two backs on one slip
  const backSets: P[][] = [[], ...rb.map((x) => [x]), ...(TWO_BACKS && rb.length === 2 ? [rb] : [])];
  for (const r of backSets) for (const q of [[], ...qb.map((x) => [x])]) for (const a of airSets) { const s = [...r, ...q, ...a]; if (s.length) out.push(s); }
  return out;
}
type C = { legs: P[]; naive: number };
function search(n: number, from: P[] = pool, keep = NFL_ATD.keep): C[] {
  // several scorers from one game or team may share a slip (owner, 26 November); the correlation engine prices that in
  // owner, 20 December 2026 ("you also put 3 ATDS on the 11am slate from the same team ... pick 1"): NFL_ATD_ONE_TEAM=1 keeps a slip
  // across games to one scorer a team, the team's best that the rest of the slip allows
  const oneEach = ONE_TEAM;
  let states: C[] = [{ legs: [], naive: 1 }];
  for (const t of [...new Set(from.map((x) => x.team))]) {
    const next: C[] = [];
    for (const s of states) for (const o of options(t, oneEach, n, from)) if (s.legs.length + o.length <= n) next.push({ legs: [...s.legs, ...o], naive: o.reduce((a, x) => a * x.p, s.naive) });
    // keep the best states at each size
    const bySize = new Map<number, C[]>();
    for (const c of next) bySize.set(c.legs.length, [...(bySize.get(c.legs.length) ?? []), c]);
    states = [...bySize.values()].flatMap((cs) => cs.sort((a, b) => b.naive - a.naive).slice(0, keep));
  }
  return states.filter((c) => c.legs.length === n).sort((a, b) => b.naive - a.naive).slice(0, NFL_ATD.rate);
}
const multiplied = (ps: (number | null)[]) => { if (ps.some((x) => x == null)) return null; const d = ps.reduce((a: number, x) => a * toDecimal(x as number), 1); return d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1)); };
const NAME: Record<number, string> = { 2: "double", 3: "triple", 4: "quadruple" };
const twoBacks = (c: C) => [...new Set(c.legs.map((x) => x.team))].some((t) => c.legs.filter((x) => x.team === t && x.pos === "RB").length > 1);
const stopped: string[] = [];      // sizes the 5% bar stopped, with the chance of the most likely slip
// Owner, 6 December 2026: "Anytime Touchdowns also need to consider best match ups for WRS and TES ... make a 6 leg ATD Slip
// 8 Leg Atd Slip 10 Leg Atd Slip 12 Leg ATD Slip 2 variations of each." A size of LONG legs or more asked for by name is
// shown under the 5% bar too, labelled Longshot. From AIR_FROM legs the second variation is air-led: at least half its
// scorers are receivers and tight ends whose matchup clears, with the highest chance among those.
const LONG = 5, AIR_FROM = 6;
function build(n: number, from: P[], label: (n: number) => string, extra: Record<string, unknown> = {}, minStrong = 0, cands?: C[], asked = false) {
  const rated = (cands ?? search(n, from, minStrong ? NFL_ATD.lottoKeep : NFL_ATD.keep)).filter((c) => c.legs.filter((x) => x.tag === "strong").length >= minStrong).slice(0, NFL_ATD.rate).map((c) => ({ ...c, p: jointProbability(c.legs.map((x) => x.leg), cat.corr, NFL_ATD.searchSims) as number })).sort((a, b) => b.p - a.p);
  if (!rated.length) return [];
  // the pick is the highest chance, whether its scorers are backs or pass-catchers
  const chosen = [rated[0]];
  // the second option is the next best that differs by two legs or more and does not carry the pick's weakest leg, so one
  // miss cannot sink both (owner, 29 November: 1 or 2 picks at each size). It no longer has to mix ground and air (owner,
  // 3 December: the best options, air or ground).
  const weakest = [...rated[0].legs].sort((a, b) => a.p - b.p)[0];
  const differs = (c: (typeof rated)[number]) => c.legs.filter((x) => !rated[0].legs.includes(x)).length >= Math.min(2, n - 1) && !c.legs.includes(weakest);
  const airLed = asked && n >= AIR_FROM;
  const nAirOf = (c: C) => c.legs.filter((x) => !ground(x.pos)).length;
  const airRated = !airLed ? [] : search(n, [...from.filter((x) => !ground(x.pos)), ...from.filter((x) => ground(x.pos)).sort((a, b) => b.p - a.p).slice(0, Math.floor(n / 2))])
    .filter((c) => nAirOf(c) >= Math.ceil(n / 2)).slice(0, NFL_ATD.rate).map((c) => ({ ...c, p: jointProbability(c.legs.map((x) => x.leg), cat.corr, NFL_ATD.searchSims) as number })).sort((a, b) => b.p - a.p);
  const differsBy2 = (c: C) => c.legs.filter((x) => !rated[0].legs.includes(x)).length >= 2;
  const airPick = airRated.find(differsBy2);
  const s = airPick ?? rated.slice(1).find(differs);
  if (s) chosen.push(s);
  const longshotOk = asked && n >= LONG;
  return chosen.map((c, i) => {
    const p = jointProbability(c.legs.map((x) => x.leg), cat.corr, NFL_ATD.finalSims) as number;
    if (p < NFL_ATD.slipMinChance && !extra.lotto && !longshotOk) {                            // nothing under the chance bar is issued
      if (i === 0) stopped.push(`${label(n)}: not issued. The algorithm gives its most likely one ${(p * 100).toFixed(1)}%, under the ${Math.round(NFL_ATD.slipMinChance * 100)}% bar.`);
      return null;
    }
    const legs = [...c.legs].sort((a, b) => atd.games.indexOf(a.game) - atd.games.indexOf(b.game) || b.p - a.p).map((x) => {
      const bp = best(prices.get(x.name.toLowerCase()));
      return { text: `${x.name} anytime TD`, p: x.p, raw: x.raw, ...(x.asked ? { fill: true, asked: true } : {}), side: ground(x.pos) ? "Ground" : "Air", who: `${x.team} ${x.pos}`, game: when(x.game), game_id: x.game, listed: bp ? `${book(bp[0])} ${bp[1] > 0 ? "+" : ""}${bp[1]}` : prices.has(x.name.toLowerCase()) ? "DraftKings · price in app" : "", price: bp ? bp[1] : null,
        matchup: (x.pos === "QB" ? `ground matchup clears: ${runD.get(match.get(x.name)?.opp ?? "") ?? ""}` : `${tagOf(x.name)} ${ground(x.pos) ? "ground" : "air"} matchup: ${match.get(x.name)?.defence ?? ""}`) + (match.get(x.name)?.td_defence ? `; touchdown mark ${tdTagOf(x.name)}: ${match.get(x.name)?.td_defence}` : "") };
    });
    const nAir = c.legs.filter((x) => !ground(x.pos)).length;
    const shared = new Set(c.legs.map((x) => x.team)).size < c.legs.length;
    const askedLegs = c.legs.filter((x) => x.asked);
    const notes = [twoBacks(c) ? "Carries both backs from one team, on the owner's request. They share the same touchdowns, and the chance shown accounts for that."
      : shared ? "Carries more than one scorer from a team. Teammates share touchdowns, and the chance shown accounts for that." : "",
      ...askedLegs.map((x) => `Carries ${x.name} on the owner's read. The algorithm's own bar on him: ${x.asked}.`),
      i === 1 && airPick ? "Air-led variation: at least half the scorers are receivers and tight ends whose matchup clears." : "",
      longshotOk && p < NFL_ATD.slipMinChance ? "A size asked for by name: shown under the 5% bar, labelled a longshot." : ""].filter(Boolean);
    return { title: label(n), size: n, ...extra, mix: `${n - nAir} ground + ${nAir} air`, pick: i === 0, p, fair: fairAmerican(p) as number,
      listedMultiplied: multiplied(legs.map((l) => l.price)), legs, ...(askedLegs.length ? { relaxed: true } : {}), ...(longshotOk && p < NFL_ATD.slipMinChance ? { longshot: true } : {}),
      note: notes.length ? notes.join(" ") : undefined };
  }).filter((x): x is NonNullable<typeof x> => !!x).map((x, i) => ({ ...x, pick: i === 0 }));
}
// Carry-over slips (NFL_ATD_ANCHOR): one or two scorers who clear in the anchor games, the rest from the other games.
// The anchor scorers are fixed first, because a search by chance alone would never keep the less likely anchor leg.
function anchored(n: number): C[] {
  const inA = pool.filter((x) => ANCHOR.includes(x.game)).sort((a, b) => b.p - a.p).slice(0, 4), rest = pool.filter((x) => !ANCHOR.includes(x.game));
  const sets: P[][] = inA.map((x) => [x]);
  for (let i = 0; i < inA.length; i++) for (let j = i + 1; j < inA.length; j++) if (!(inA[i].team === inA[j].team && inA[i].pos === "RB" && inA[j].pos === "RB")) sets.push([inA[i], inA[j]]);
  return sets.filter((a) => a.length < n).flatMap((a) => search(n - a.length, rest).slice(0, 30).map((c) => ({ legs: [...a, ...c.legs], naive: a.reduce((z, x) => z * x.p, c.naive) })))
    .sort((a, b) => b.naive - a.naive);
}
const title = (k: number) => (NAME[k] ? `Anytime TD ${NAME[k]}` : `${k}-leg anytime TD`);
const slips = ANCHOR.length ? SIZES.flatMap((n) => build(n, pool, (k) => `Carry-over ${title(k).replace("Anytime TD ", "TD ")}`, { carry: true }, 0, anchored(n)))
  : SIZES.flatMap((n) => build(n, pool, title, {}, 0, undefined, ASKED.includes(n)));
// ---- lotto touchdown slips across the slate: built around the mismatches, at least half the legs strong matchups
const lotto = NFL_ATD.lotto.flatMap((n) => build(n, pool, (k) => `Lotto · ${k}-leg anytime TD`, { lotto: true }, Math.ceil(n / 2)));
// ---- each game's own touchdown slips: several scorers from one game
const perGame = ANCHOR.length ? [] : atd.games.flatMap((g) => { const from = pool.filter((x) => x.game === g); const label = `${G[g].away} @ ${G[g].home}`;
  return from.length >= 3 ? NFL_ATD.perGameSizes.filter((n) => SIZES.includes(n) && n <= from.length).flatMap((n) => build(n, from, (k) => `${label}: ${k}-leg TD`, { game_id: g })) : []; });

// ---- each game's touchdown read (owner, 3 December): conditions, both defences, both play-callers and every scorer's mark
const strip = (t: string) => t.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&#39;|&apos;/g, "'");
const allPlayers = D.players as { name: string; team: string; pos: string; game: string; p: number; why?: string[] }[];
const reads = atd.games.map((g) => {
  const M = matchFile.get(g), gm = G[g] as { away: string; home: string; venue?: string; weekday: string; kick: string; roof?: string };
  const calls = [gm.away, gm.home].map((t) => {
    const top = allPlayers.filter((x) => x.game === g && x.team === t).sort((a, b) => b.p - a.p)[0];
    return ((top?.why ?? []).map(strip).find((x) => x.startsWith("Play-calling:")) ?? "").replace(/^Play-calling:\s*/, "");
  }).filter(Boolean);
  const w = M?.weather;
  return { game_id: g, game: `${gm.away} @ ${gm.home}`, kickoff: `${gm.weekday} ${gm.kick}`, venue: gm.venue ?? "",
    conditions: w ? `${({ dome: "Indoors (dome)", closed: "Indoors (roof closed)", open: "Outdoors (roof open)" } as Record<string, string>)[w.roof] ?? "Outdoors"}, ${w.surface}. ${w.note[0].toUpperCase()}${w.note.slice(1)}.` : "",
    defences: Object.entries(M?.defences ?? {}).map(([team, d]) => ({ team, run: d.run, wr: d.wr, te: d.te, red_zone: ["RB", "WR", "TE", "QB"].map((k) => d.td?.[k]?.text ?? "").filter(Boolean) })),
    calls,
    scorers: considered.filter((x) => x.game === g).sort((a, b) => b.p - a.p).slice(0, 10).map((x) => {
      const m = match.get(x.name), off = left.find((l) => l.name === x.name)?.why ?? "";
      const inPool = pool.find((q) => q.name === x.name);
      return { name: x.name, team: x.team, pos: x.pos, p: x.p, mark: tdTagOf(x.name), clears: !!inPool && !inPool.asked, ...(inPool?.asked ? { asked: true } : {}), why: inPool?.asked ? `on the slips on the owner's read. The algorithm's own bar on him: ${inPool.asked}` : off,
        matchup: m ? `${m.defence}${m.td_defence ? `; ${m.td_defence}` : ""}` : "" };
    }) };
});

const out = { made_at: new Date().toISOString(), label: process.env.NFL_ATD_LABEL ?? "", games: atd.games.map(when), listings: { source, pulled_at: pulled },
  anchor: ANCHOR.map(when), stopped, reads,
  rules: ["Ground: a back goes on only when his matchup clears (not weak once the run defence is checked); a quarterback only when the defence he faces is not stingy against the run.",
    "Air (receivers and tight ends): only when the matchup clears, i.e. not weak once the defence is checked. A defence stingy against his position pulls a player down a step; a soft one lifts him.",
    ONE_TEAM ? "One scorer a team on every slip here, on the owner's request (20 December): the team's most likely scorer who clears." : "Several scorers from one game or one team may share a slip; the chance shown accounts for teammates sharing touchdowns.",
    ...(ANCHOR.length ? [`Carry-over: every slip here carries a scorer who clears in ${ANCHOR.map((g) => `${G[g].away} @ ${G[g].home}`).join(", ")} and the rest from the later games, so it starts with that game and carries into the others. It locks at the first kick-off. The later legs are on today's injury reports: confirm them before their games.`] : []),
    SIZES.some((n) => n > 2) ? "Slips of three or more scorers are built here on the owner's request." : `Touchdown parlays are doubles only, and none under ${Math.round(NFL_ATD.slipMinChance * 100)}%: slips of three or more scorers are not built.`,
    ...(pool.some((x) => x.asked) ? [`On the owner's read, ${pool.filter((x) => x.asked).map((x) => x.name).join(" and ")} may go on a slip although the algorithm keeps ${pool.filter((x) => x.asked).length > 1 ? "them" : "him"} off touchdown parlays. The chance shown is still the algorithm's, and every slip that carries ${pool.filter((x) => x.asked).length > 1 ? "one of them" : "him"} says so.`] : []),
    slateNote(SHIFTS),
    "Red zone (owner, 29 November): each scorer's mark is stepped by how his opponent gives up his kind of touchdown: rushing TDs to backs, TDs to receivers, to tight ends, quarterback runs. Stingy pulls him down a step, soft lifts him.",
    "Weather: outdoors in rain, snow or wind of 15 mph or more, the passing game drops a step; a back rises a step only when his run matchup is not already weak.",
    anyUnpriced ? "Every leg is an anytime TD DraftKings lists (read from ESPN). ESPN carries no NFL prices today: check each slip's price in the app." : "Every leg is an anytime TD a book lists, at its listed price."],
  perGame, lotto, pool: pool.map((x) => ({ name: x.name, team: x.team, pos: x.pos, p: x.p, side: ground(x.pos) ? "Ground" : "Air", ...(x.asked ? { asked: true } : {}) })), left, slips };
// Slips that locked at an earlier kick-off stay on the tab as issued (owner, 27 December 2026).
const OUT_FILE = root + (process.env.NFL_ATD_OUT ?? "model/output/nfl_atd_slips.json");
const lockedSlips = keepLocked(existsSync(OUT_FILE) ? JSON.parse(readFileSync(OUT_FILE, "utf8")) : null, (process.env.NFL_STARTED ?? "").split(/[\s,]+/).filter(Boolean));
writeFileSync(OUT_FILE, JSON.stringify({ ...out, locked: lockedSlips }));
console.log(`pool ${pool.length}: ${pool.map((x) => `${x.name} (${ground(x.pos) ? "G" : "A"} ${Math.round(x.p * 100)})`).join(", ")}`);
for (const s of [...slips, ...lotto, ...perGame]) console.log(`  ${s.pick ? "*" : " "} ${s.title.padEnd(22)} ${(s.p * 100).toFixed(2).padStart(6)}%  books ${s.listedMultiplied}  ${s.mix}  ${s.legs.map((l) => l.text.replace(" anytime TD", "")).join(", ")}`);
