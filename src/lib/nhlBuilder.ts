/* "Build Your SGP" for the NHL side: the board of rated rungs, the bet slip, its live score, its suggestions and its audit.

   Nothing here works out a probability of its own. Every leg's chance, price, matchup mark and breakdown is the NHL
   engine's (model/nhl/output/nhl_audit.json, written by model/nhl/audit_export.py on every slate run). The chance of
   the whole slip is the correlation engine's (jointProbability in src/lib/advisor/joint.ts) on the pair correlations
   the engine measured in each game's own simulations: legs in one game are counted together, games multiply. Grading
   and suggestions are the shared slip grader and suggester (src/lib/slip). A price is the book's listed price for the
   rung and never chooses or ranks a leg: no price is handed to the grader. */
import { decimalToAmerican } from "./bets.ts";
import { parlayDecimal } from "./odds.ts";
import { hasStarted } from "./started.ts";
import { NHL_SGP_RULES, TICKET_RULES } from "./advisor/audit.ts";
import { fairAmerican, jointProbability, legCorrelation } from "./advisor/joint.ts";
import { MARKET_LABEL, NHL_MARKET, nhlCatalog, type Catalog, type Market, type RatedLeg } from "./advisor/legs.ts";
import { gradeSlip, type SlipGrade } from "./slip/grade.ts";
import { legLabel, suggestChanges, SUGGEST_CONFIG, type Suggestions } from "./slip/suggest.ts";

export const BUILDER = {
  /** Each market's menu opens on the listed rung closest to the NHL leg floor (70%, `tickets.floor_prob`). */
  openAt: TICKET_RULES.NHL.floor,
  /** The SGP markets (owner, 4 December 2026), in the order shown. Hits and blocked shots appear only at a rung a book lists. */
  markets: ["sog", "nhl_pts", "nhl_ast", "nhl_goals", "hits", "nhl_blk"] as Market[],
  maxLegs: 12,
  /** Adds offered beside the slip. */
  adds: 4,
  storageKey: "ge_nhl_slip",
};

export type Mark = "strong" | "neutral" | "weak";
export type Rung = { threshold: number; p: number; pRaw: number | null; price: number | null; book: string | null; verified: boolean; why: string[] };
export type MarketMenu = { market: Market; mark: Mark | null; rungs: Rung[]; /** index of the rung the menu opens on */ open: number };
export type BuilderPlayer = { id: string; name: string; team: string; menus: MarketMenu[] };
export type Goalie = { name: string | null; status: string | null; ok: boolean };
export type BuilderGame = {
  id: string; away: string; home: string; label: string; start: string | null;
  /** Early: goalies or lines were not all confirmed when the engine rated it. */
  early: boolean; goalies: Record<string, Goalie>; linesOk: Record<string, boolean>; players: BuilderPlayer[];
};
export type Board = {
  built: string;
  games: BuilderGame[];
  catalog: Catalog;
  /** Why the board is empty, when it is. */
  note: string | null;
};

/** A leg on the bet slip: the player's milestone in one market of one game. */
export type SlipLeg = { gameId: string; playerId: string; player: string; market: Market; threshold: number };

type SiteGame = { id: string | number; home: string; away: string; start_utc?: string; early?: boolean; goalies?: Record<string, { name?: string | null; status?: string | null; ok?: boolean }>; lines_ok?: Record<string, boolean> };
type Site = { made_at?: string; preview?: boolean; games?: SiteGame[] };
type AuditLeg = { player_id?: number | string; player?: string; team?: string; market?: string; rung?: number; p?: number; p_raw?: number; price?: number | null;
                  book?: string | null; matchup?: string | null; verified?: boolean; why?: number[] };
type AuditGame = { id: string | number; lines?: string[]; legs?: AuditLeg[] };
type Audit = { made_at?: string; games?: AuditGame[] };

const closest = (rungs: Rung[], target: number) => rungs.reduce((best, r, i) => (Math.abs(r.p - target) < Math.abs(rungs[best].p - target) ? i : best), 0);
const asMark = (m: unknown): Mark | null => (m === "strong" || m === "neutral" || m === "weak" ? m : null);
const BOOK: Record<string, string> = { draftkings: "DraftKings", fanduel: "FanDuel", betmgm: "BetMGM", bet365: "bet365" };
export const bookName = (b: string | null) => (b ? (BOOK[b] ?? b) : "the book");

/**
 * Tonight's board: every game, every player, every rung the engine rates and a book lists. Numbers from two runs are
 * never mixed: without audit data from the slate's own run the board is empty and says why.
 */
export function buildBoard(siteData: unknown, auditData: unknown): Board {
  const site = (siteData ?? {}) as Site;
  const audit = (auditData ?? {}) as Audit;
  const catalog = nhlCatalog(site, audit);
  const built = site.made_at ?? "";
  const games = site.games ?? [];
  if (!games.length) return { built, games: [], catalog, note: "No game on the board right now." };
  if (site.preview) return { built, games: [], catalog, note: "The slate on the page is a preview, so there is nothing to build from yet." };
  if (!audit.games?.length || !built || audit.made_at !== built)
    return { built, games: [], catalog, note: "The rated rungs for tonight's slate are not loaded, so there is nothing to build from yet." };

  const byId = new Map(audit.games.map((g) => [String(g.id), g]));
  const out: BuilderGame[] = games.map((g) => {
    const a = byId.get(String(g.id));
    const lines = a?.lines ?? [];
    const byPlayer = new Map<string, { id: string; name: string; team: string; rows: AuditLeg[] }>();
    for (const l of a?.legs ?? []) {
      if (l.player_id == null || !l.player || !l.market || !(l.market in NHL_MARKET) || typeof l.rung !== "number" || typeof l.p !== "number") continue;
      // a rung with no listed price is offered only when the engine marks it a paper rung (no book ladder in hand)
      const priced = typeof l.price === "number" && Number.isFinite(l.price);
      if (!priced && l.verified !== false) continue;
      const id = String(l.player_id);
      if (!byPlayer.has(id)) byPlayer.set(id, { id, name: l.player, team: l.team ?? "", rows: [] });
      byPlayer.get(id)!.rows.push(l);
    }
    const players: BuilderPlayer[] = [...byPlayer.values()].map((bp) => {
      const menus: MarketMenu[] = [];
      for (const market of BUILDER.markets) {
        const seen = new Set<number>();
        const rows = bp.rows.filter((r) => NHL_MARKET[r.market as string] === market).sort((x, y) => (x.rung as number) - (y.rung as number))
          .filter((r) => (seen.has(r.rung as number) ? false : (seen.add(r.rung as number), true)));
        const rungs: Rung[] = rows.map((r) => ({
          threshold: r.rung as number, p: r.p as number, pRaw: typeof r.p_raw === "number" ? r.p_raw : null,
          price: typeof r.price === "number" && r.verified !== false ? r.price : null, book: r.book ?? null, verified: r.verified !== false,
          why: (r.why ?? []).map((i) => lines[i]).filter((s): s is string => typeof s === "string"),
        }));
        if (rungs.length) menus.push({ market, mark: asMark(rows[0].matchup), rungs, open: closest(rungs, BUILDER.openAt) });
      }
      return { id: bp.id, name: bp.name, team: bp.team, menus };
    });
    const lead = (p: BuilderPlayer) => p.menus[0]?.rungs[p.menus[0].open]?.p ?? 0;
    players.sort((x, y) => BUILDER.markets.indexOf(x.menus[0].market) - BUILDER.markets.indexOf(y.menus[0].market) || lead(y) - lead(x));
    const goalies: Record<string, Goalie> = {};
    for (const [t, v] of Object.entries(g.goalies ?? {})) goalies[t] = { name: v.name ?? null, status: v.status ?? null, ok: !!v.ok };
    return { id: String(g.id), away: g.away, home: g.home, label: `${g.away} @ ${g.home}`, start: g.start_utc ?? null, early: !!g.early, goalies, linesOk: g.lines_ok ?? {}, players };
  });
  return { built, games: out, catalog, note: null };
}

export const gameStarted = (g: BuilderGame, now: number) => hasStarted({}, g.start, now);

/** The game the builder opens on: the one asked for, else the next still to start, else the first on the board. */
export function openGame(board: Board, asked: string | null, now: number): BuilderGame | null {
  return board.games.find((g) => g.id === asked) ?? board.games.find((g) => !gameStarted(g, now)) ?? board.games[0] ?? null;
}

const find = (board: Board, leg: SlipLeg) => {
  const game = board.games.find((g) => g.id === leg.gameId) ?? null;
  const player = game?.players.find((p) => p.id === leg.playerId) ?? null;
  const menu = player?.menus.find((m) => m.market === leg.market) ?? null;
  const rung = menu?.rungs.find((r) => r.threshold === leg.threshold) ?? null;
  return { game, player, menu, rung };
};
export const sameLeg = (a: SlipLeg, b: SlipLeg) => a.gameId === b.gameId && a.playerId === b.playerId && a.market === b.market && a.threshold === b.threshold;
export const rungLabel = (market: Market, threshold: number) => (market === "nhl_goals" && threshold === 1 ? "anytime goal scorer" : `${threshold}+ ${MARKET_LABEL[market]}`);
export const slipLegLabel = (l: SlipLeg) => `${l.player} ${rungLabel(l.market, l.threshold)}`;

/** Why a leg may not go on the slip, or null when it may. */
export function refusal(board: Board, leg: SlipLeg, now: number): string | null {
  const { game, player, rung } = find(board, leg);
  if (!game) return "That game is not on tonight's board.";
  if (gameStarted(game, now)) return `${game.label} has started, so its legs can no longer be added.`;
  if (!player) return "The engine does not rate that player tonight: unrated.";
  if (!rung) return `No book in the feed lists ${slipLegLabel(leg)}, or the engine does not rate it.`;
  return null;
}

export type SlipChange = { slip: SlipLeg[]; ok: boolean; message: string };

/** Add a leg. A second rung of a market the player already has on the slip takes the first one's place. */
export function addLeg(slip: SlipLeg[], leg: SlipLeg, board: Board, now: number): SlipChange {
  const why = refusal(board, leg, now);
  if (why) return { slip, ok: false, message: why };
  if (slip.some((l) => sameLeg(l, leg))) return { slip, ok: false, message: `${slipLegLabel(leg)} is already on your slip.` };
  const at = slip.findIndex((l) => l.gameId === leg.gameId && l.playerId === leg.playerId && l.market === leg.market);
  if (at >= 0) return { slip: slip.map((l, i) => (i === at ? leg : l)), ok: true, message: `Changed to ${slipLegLabel(leg)}.` };
  if (slip.length >= BUILDER.maxLegs) return { slip, ok: false, message: `A slip holds at most ${BUILDER.maxLegs} legs.` };
  return { slip: [...slip, leg], ok: true, message: `Added ${slipLegLabel(leg)}.` };
}

export const removeLeg = (slip: SlipLeg[], index: number): SlipLeg[] => slip.filter((_, i) => i !== index);

/** Put another leg in a leg's place. Refused on the same grounds as an add. */
export function swapLeg(slip: SlipLeg[], index: number, leg: SlipLeg, board: Board, now: number): SlipChange {
  if (!slip[index]) return { slip, ok: false, message: "That leg is no longer on your slip." };
  const why = refusal(board, leg, now);
  if (why) return { slip, ok: false, message: why };
  if (slip.some((l, i) => i !== index && sameLeg(l, leg))) return { slip, ok: false, message: `${slipLegLabel(leg)} is already on your slip.` };
  return { slip: slip.map((l, i) => (i === index ? leg : l)), ok: true, message: `Swapped in ${slipLegLabel(leg)}.` };
}

/** The slip as it was stored: anything that is not a well-formed NHL leg is dropped. */
export function parseStored(text: string | null): SlipLeg[] {
  if (!text) return [];
  try {
    const v = JSON.parse(text) as unknown;
    if (!Array.isArray(v)) return [];
    return v.filter((l): l is SlipLeg => !!l && typeof l === "object" && typeof l.gameId === "string" && typeof l.playerId === "string" && typeof l.player === "string"
      && typeof l.market === "string" && BUILDER.markets.includes(l.market) && typeof l.threshold === "number" && Number.isFinite(l.threshold)).slice(0, BUILDER.maxLegs);
  } catch {
    return [];
  }
}

export type ScoredLeg = {
  leg: SlipLeg;
  label: string;
  game: string;
  /** rated: in every number. unrated: the engine no longer rates it. started: its game has begun, shown as added. */
  state: "rated" | "unrated" | "started";
  p: number | null;
  pRaw: number | null;
  price: number | null;
  book: string | null;
  /** False for a paper rung: the engine rates it, and no book in hand lists it. */
  verified: boolean;
  early: boolean;
  mark: Mark | null;
  /** The engine's own breakdown of the leg (model/nhl/explain.py). */
  why: string[];
  note: string;
  match: RatedLeg | null;
};
export type SlipScore = {
  legs: ScoredLeg[];
  rated: number;
  games: number;
  /** The chance every rated leg hits, from the correlation engine. */
  joint: number | null;
  jointNote: string;
  fair: number | null;
  /** The listed prices of the rated legs multiplied, when each has one. */
  listed: number | null;
  sameGame: boolean;
  /** 100 x the slip's chance per leg (its geometric mean), as on the NFL builder. */
  score: number | null;
  grade: SlipGrade | null;
};

export const letter = (score: number) => (score >= 82 ? "A" : score >= 76 ? "B" : score >= 70 ? "C" : score >= 62 ? "D" : "E");

/** Score the slip as it stands. Legs in a started game, and legs the engine does not rate, are shown and left out of every number. */
export function scoreSlip(slip: SlipLeg[], board: Board, now: number, sims?: number): SlipScore {
  const rows = slip.map((leg) => ({ leg, ...find(board, leg) }));
  const live = rows.filter((r) => r.game && !gameStarted(r.game, now));
  const grade = live.length
    ? gradeSlip(live.map((r) => ({ player: r.leg.player, market: r.leg.market, threshold: r.leg.threshold, side: "over" as const, odds: null, text: slipLegLabel(r.leg) })), board.catalog, { sims })
    : null;
  const graded = new Map(live.map((r, i) => [r.leg, grade!.legs[i]]));
  const legs: ScoredLeg[] = rows.map((r) => {
    const g = graded.get(r.leg);
    const started = !!r.game && gameStarted(r.game, now);
    const rated = !started && g?.status === "rated" && !!g.match && !!r.rung;
    return {
      leg: r.leg, label: slipLegLabel(r.leg), game: r.game?.label ?? "not on tonight's board",
      state: started ? "started" : rated ? "rated" : "unrated",
      p: rated ? (g!.match as RatedLeg).prob : null, pRaw: rated ? r.rung!.pRaw : null, price: rated ? r.rung!.price : null, book: rated ? r.rung!.book : null,
      verified: rated ? r.rung!.verified : true, early: !!r.game?.early, mark: r.menu?.mark ?? null, why: rated ? r.rung!.why : [],
      note: started ? "Its game has started: shown as added, and left out of the numbers."
        : rated ? "" : "Unrated: the engine does not rate this rung tonight, or no book in the feed lists it any more.",
      match: rated ? (g!.match as RatedLeg) : null,
    };
  });
  const ratedLegs = legs.filter((l) => l.state === "rated");
  const matches = ratedLegs.map((l) => l.match as RatedLeg);
  // the grader has already run the engine on exactly these legs unless one of them lost its listed rung
  const joint = !matches.length ? null : grade && grade.rated === matches.length ? grade.joint : jointProbability(matches, board.catalog.corr, sims);
  const gameIds = new Set(matches.map((m) => m.gameId));
  const prices = ratedLegs.map((l) => l.price);
  return {
    legs, rated: matches.length, games: gameIds.size, joint,
    jointNote: !matches.length ? "No rated leg on the slip yet." : joint === null ? "Not stated: the correlations for these legs are not loaded, and multiplying the legs would be a guess."
      : matches.length === 1 ? "One rated leg: the chance is that leg's chance."
      : `Counted by the correlation engine over ${matches.length} legs in ${gameIds.size} ${gameIds.size === 1 ? "game" : "games"}: legs in one game are counted together from that game's simulations, and games multiply. Never the legs multiplied.`,
    fair: joint === null ? null : fairAmerican(joint),
    listed: prices.length && prices.every((p) => p !== null) ? decimalToAmerican(parlayDecimal(prices as number[])) : null,
    sameGame: matches.length > gameIds.size,
    score: joint !== null && joint > 0 && matches.length ? 100 * Math.pow(joint, 1 / matches.length) : null,
    grade,
  };
}

const toSlipLeg = (l: RatedLeg): SlipLeg | null =>
  l.gameId && l.playerId && l.threshold !== null ? { gameId: l.gameId, playerId: l.playerId, player: l.player, market: l.market, threshold: l.threshold } : null;
const indexOfMatch = (score: SlipScore, m: RatedLeg) => score.legs.findIndex((l) => l.match === m);

export type SwapIdea = { index: number; from: string; to: SlipLeg; toLabel: string; p: number; reason: string; after: number | null };
export type RemoveIdea = { index: number; label: string; reason: string; after: number | null };
export type AddIdea = { leg: SlipLeg; label: string; p: number; price: number | null; rises: boolean; reason: string; after: number | null };
export type Ideas = { base: number | null; swap: SwapIdea[]; remove: RemoveIdea[]; add: AddIdea[]; notes: string[] };

/**
 * Swap, remove and add ideas. Swaps and rule removals are the shared suggester's (src/lib/slip/suggest.ts), which
 * reads the NHL catalogue: floor rungs only, weak matchups off, the engine's caps on shots legs. The leg that costs
 * the slip most is the one whose removal lifts the engine's joint chance most. Everything is ranked by the engine's
 * chance; no price takes part.
 */
export function ideasFor(score: SlipScore, board: Board, now: number): Ideas {
  const out: Ideas = { base: score.joint, swap: [], remove: [], add: [], notes: [] };
  if (!score.grade || !score.rated) return out;
  const corr = board.catalog.corr;
  const rated = score.legs.filter((l) => l.state === "rated");
  const matches = rated.map((l) => l.match as RatedLeg);
  const quick = (legs: RatedLeg[]) => (legs.length ? jointProbability(legs, corr, SUGGEST_CONFIG.searchSims) : null);
  const usable = (l: SlipLeg | null): l is SlipLeg => !!l && refusal(board, l, now) === null;

  const base: Suggestions = suggestChanges(score.grade, board.catalog);
  for (const s of base.swap) {
    const to = toSlipLeg(s.to);
    const index = indexOfMatch(score, s.from);
    if (index < 0 || !usable(to)) continue;
    out.swap.push({ index, from: legLabel(s.from), to, toLabel: legLabel(s.to), p: s.to.prob, reason: s.reason, after: quick(matches.map((m) => (m === s.from ? s.to : m))) });
  }
  for (const r of base.remove) {
    const index = indexOfMatch(score, r.leg);
    if (index >= 0) out.remove.push({ index, label: legLabel(r.leg), reason: r.reason, after: quick(matches.filter((m) => m !== r.leg)) });
  }
  if (matches.length > 1) {
    const costs = matches.map((m) => ({ m, after: quick(matches.filter((o) => o !== m)) })).filter((c) => c.after !== null).sort((a, b) => (b.after as number) - (a.after as number));
    const worst = costs[0];
    if (worst && !out.remove.some((r) => r.index === indexOfMatch(score, worst.m)))
      out.remove.push({ index: indexOfMatch(score, worst.m), label: legLabel(worst.m), reason: "The leg that costs the slip most: taking it off lifts the slip's chance more than any other.", after: worst.after });
  }
  if (score.rated < BUILDER.maxLegs) {
    const longer = suggestChanges(score.grade, board.catalog, { legCount: score.legs.filter((l) => l.state !== "started").length + BUILDER.adds });
    for (const a of longer.add) {
      const leg = toSlipLeg(a.leg);
      if (!usable(leg) || !corr) continue;
      const withRest = matches.reduce((sum, m) => sum + legCorrelation(a.leg, m, corr), 0);
      const { rung } = find(board, leg);
      out.add.push({ leg, label: legLabel(a.leg), p: a.leg.prob, price: rung?.price ?? null, rises: withRest > 0.08, reason: a.reason, after: quick([...matches, a.leg]) });
    }
  }
  out.notes = base.notes.filter((n) => !/type the new price|price feed/.test(n));
  return out;
}

export type Verdict = "start" | "swap" | "remove" | "unrated" | "started";
export type AuditOption = { leg: SlipLeg; label: string; tag: string; p: number; price: number | null; after: number | null; recommended: boolean };
export type AuditedLeg = { index: number; label: string; game: string; verdict: Verdict; p: number | null; price: number | null; mark: Mark | null; verified: boolean; why: string[]; options: AuditOption[]; after: number | null };
export type SlipAudit = { base: number | null; legs: AuditedLeg[]; counts: Record<Verdict, number> };

const pc = (p: number) => `${(100 * p).toFixed(1)}%`;

/** The Start, Swap or Remove review of the bet slip, leg by leg, with the swap options the engine can score. */
export function auditSlip(score: SlipScore, board: Board, now: number): SlipAudit {
  const ideas = ideasFor(score, board, now);
  const corr = board.catalog.corr;
  const floor = TICKET_RULES.NHL.floor;
  const matches = score.legs.filter((l) => l.state === "rated").map((l) => l.match as RatedLeg);
  const quick = (legs: RatedLeg[]) => (legs.length ? jointProbability(legs, corr, SUGGEST_CONFIG.searchSims) : null);
  const counts: Record<Verdict, number> = { start: 0, swap: 0, remove: 0, unrated: 0, started: 0 };
  const legs: AuditedLeg[] = score.legs.map((l, index) => {
    const base = { index, label: l.label, game: l.game, p: l.p, price: l.price, mark: l.mark, verified: l.verified };
    if (l.state !== "rated") return { ...base, verdict: l.state, why: [l.note], options: [], after: null };
    const p = l.p as number;
    const scorer = l.leg.market === "nhl_goals";
    const multi = matches.length > 1;
    const swap = ideas.swap.find((s) => s.index === index);
    const rule = ideas.remove.find((r) => r.index === index && !/costs the slip most/.test(r.reason));
    const graded = score.grade!.legs.find((g) => g.match === l.match);
    const why: string[] = [];
    if (swap) why.push(swap.reason);
    if (rule) why.push(rule.reason);
    if (!swap && !rule) {
      why.push(scorer
        ? `The engine gives it ${pc(p)}${p >= NHL_SGP_RULES.scorerMin ? `, at or above the ${Math.round(100 * NHL_SGP_RULES.scorerMin)}% bar its own slips ask of a goal scorer` : `, under the ${Math.round(100 * NHL_SGP_RULES.scorerMin)}% bar its own slips ask of a goal scorer`}.`
        : `The engine gives it ${pc(p)}${p >= floor ? `, at or above the ${Math.round(100 * floor)}% leg floor` : `, under the ${Math.round(100 * floor)}% leg floor the engine's own slips use`}.`);
      if (l.mark) why.push(`Matchup ${l.mark}.`);
      if (graded?.withRest != null && multi) why.push(graded.withRest > 0.08 ? "It rises with your other legs." : graded.withRest < -0.04 ? "It works against your other legs." : "It is close to independent of your other legs.");
    }
    if (!l.verified) why.push("Rung not verified: no book in hand lists it. Check your book.");
    // the other listed rungs of the same market, nearest first: a safer one below, a higher one above
    const { menu } = find(board, l.leg);
    const at = menu ? menu.rungs.findIndex((r) => r.threshold === l.leg.threshold) : -1;
    const options: AuditOption[] = [];
    const offer = (leg: SlipLeg, tag: string, recommended: boolean) => {
      const m = board.catalog.legs.find((c) => c.gameId === leg.gameId && c.playerId === leg.playerId && c.market === leg.market && c.threshold === leg.threshold);
      const rung = find(board, leg).rung;
      if (!m || !rung || refusal(board, leg, now) || options.some((o) => sameLeg(o.leg, leg)) || score.legs.some((x) => sameLeg(x.leg, leg))) return;
      options.push({ leg, label: slipLegLabel(leg), tag, p: m.prob, price: rung.price, after: quick(matches.map((x) => (x === l.match ? m : x))), recommended });
    };
    if (swap) offer(swap.to, "the engine's swap", true);
    if (menu && at >= 0) {
      if (at > 0) offer({ ...l.leg, threshold: menu.rungs[at - 1].threshold }, "safer rung", false);
      if (at < menu.rungs.length - 1) offer({ ...l.leg, threshold: menu.rungs[at + 1].threshold }, "higher rung", false);
    }
    // the engine's own bars on a slip: a weak matchup stays off; a prop leg under the floor, or a scorer under the scorer
    // bar, that no safer listed rung or stronger leg can stand in for comes off
    const weak = !swap && !rule && multi && l.mark === "weak";
    // one 1+ point leg at the 60% points bar is a standing leg on the engine's own slips: the first such leg on the slip
    const atBar = (x: ScoredLeg) => x.state === "rated" && x.leg.market === "nhl_pts" && x.leg.threshold === 1 && (x.p as number) >= NHL_SGP_RULES.pointsBar && (x.p as number) < floor;
    const barLeg = atBar(l) && score.legs.find(atBar) === l;
    if (barLeg && !swap && !rule) why.push(`A 1+ point leg at the ${Math.round(100 * NHL_SGP_RULES.pointsBar)}% points bar: the engine's own slips may carry one under the leg floor.`);
    const under = !swap && !rule && multi && !weak && !barLeg && (scorer ? p < NHL_SGP_RULES.scorerMin : !!graded?.flags.includes("below-floor"));
    if (weak) why.push("The engine keeps weak matchups off its own slips, and rates no stronger leg to put in its place.");
    if (under) why.push(scorer ? "The engine's own slips carry no goal scorer under that bar." : "Under the floor for slip legs, and the engine rates no safer listed rung or stronger leg to put in its place.");
    const verdict: Verdict = swap && options.some((o) => o.recommended) ? "swap" : rule || weak || under ? "remove" : "start";
    return { ...base, verdict, why, options, after: verdict === "remove" ? (rule?.after ?? quick(matches.filter((x) => x !== l.match))) : null };
  });
  for (const l of legs) counts[l.verdict]++;
  return { base: score.joint, legs, counts };
}

/** The slip after every Swap and Remove verdict is applied. */
export function applyAudit(slip: SlipLeg[], audit: SlipAudit): SlipLeg[] {
  return slip.flatMap((leg, i) => {
    const a = audit.legs.find((l) => l.index === i);
    if (a?.verdict === "remove") return [];
    const rec = a?.verdict === "swap" ? a.options.find((o) => o.recommended) : null;
    return [rec ? rec.leg : leg];
  });
}
