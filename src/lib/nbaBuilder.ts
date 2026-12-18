/* "Build Your SGP" for the NBA side: the board of rated rungs, the bet slip, its live score, its suggestions and its audit.

   Nothing here works out a probability of its own. Every leg's chance is the NBA algorithm's (the ladder in
   model/nba/output/nba_audit.json), the chance of the whole slip is the correlation engine's (jointProbability in
   src/lib/advisor/joint.ts, on the correlations measured in that night's simulations), and grading and suggestions are
   the shared slip grader and suggester (src/lib/slip). A price is the book's listed price for the rung, and it never
   chooses or ranks a leg: no price is handed to the grader, so nothing is removed or swapped on value against a price. */
import { decimalToAmerican } from "./bets.ts";
import { parlayDecimal } from "./odds.ts";
import { hasStarted } from "./started.ts";
import { fairAmerican, jointProbability, legCorrelation } from "./advisor/joint.ts";
import { MARKET_LABEL, nbaCatalog, type Catalog, type Market, type RatedLeg } from "./advisor/legs.ts";
import { gradeSlip, type SlipGrade } from "./slip/grade.ts";
import { legLabel, suggestChanges, SUGGEST_CONFIG, type Suggestions } from "./slip/suggest.ts";

export const BUILDER = {
  /** Each market's menu opens on the listed rung closest to the NBA leg floor (80%, CLAUDE.md, 1 December 2026). */
  openAt: 0.8,
  /** The markets shown, in this order: the four props markets, then the combos when the ladder carries them. */
  markets: ["pts", "reb", "ast", "fg3m", "pra", "pr", "pa"] as Market[],
  /** NBA rule 2: only a player confirmed in for tonight may carry a leg. */
  confirmed: "confirmed_in",
  maxLegs: 12,
  /** Adds offered beside the slip. */
  adds: 4,
  storageKey: "ge_nba_slip",
};

export type Mark = "strong" | "neutral" | "weak";
export type Rung = { threshold: number; line: number; p: number; price: number; note: string | null };
export type MarketMenu = { market: Market; mark: Mark | null; rungs: Rung[]; /** index of the rung the menu opens on */ open: number };
export type BuilderPlayer = { id: string | null; name: string; team: string; status: string | null; confirmed: boolean; menus: MarketMenu[]; intel: string[] };
export type BuilderGame = { id: string; away: string; home: string; label: string; tip: string | null; started?: boolean; locked?: boolean; players: BuilderPlayer[] };
export type Board = {
  built: string;
  games: BuilderGame[];
  catalog: Catalog;
  /** Why the board is empty, when it is. */
  note: string | null;
};

/** A leg on the bet slip: the player's milestone in one market of one game. */
export type SlipLeg = { gameId: string; playerId: string; player: string; market: Market; threshold: number };

type SiteLeg = { name?: string; market?: string; reason?: string | null };
type SitePlayer = { name?: string; team?: string; status?: string; role?: string; min_mean?: number; adjustments?: string[]; inout_notes?: string } & Record<string, unknown>;
type SiteGame = {
  id: string; home: string; away: string; tip_utc?: string; preview?: boolean; started?: boolean; locked?: boolean;
  players?: SitePlayer[]; tickets?: { legs: SiteLeg[] }[]; singles?: SiteLeg[];
};
type Site = { run_at?: string; games?: SiteGame[] };
type LadderRow = { player_id?: string; name?: string; team?: string; market?: string; line?: number; side?: string; p?: number; price?: number | null; note?: string | null };
type Audit = { run_at?: string; games?: { id: string; ladder?: LadderRow[] }[] };

const key = (name: string, market: string) => `${name}|${market}`;
const markOf = (reason: string | null | undefined): Mark | null => (/^matchup (strong|neutral|weak)/.exec(reason ?? "")?.[1] as Mark | undefined) ?? null;
const closest = (rungs: Rung[], target: number) => rungs.reduce((best, r, i) => (Math.abs(r.p - target) < Math.abs(rungs[best].p - target) ? i : best), 0);

/** The engine's own read of a player, as written in its output: role, projected minutes and line, and what moved it. */
function playerIntel(p: SitePlayer | undefined): string[] {
  if (!p) return [];
  const out: string[] = [];
  const line = (["pts", "reb", "ast", "fg3m"] as const).filter((m) => typeof p[m] === "number").map((m) => `${(p[m] as number).toFixed(1)} ${MARKET_LABEL[m]}`);
  if (typeof p.min_mean === "number") out.push(`Projected ${p.min_mean.toFixed(0)} minutes${p.role ? ` (${p.role})` : ""}${line.length ? `: ${line.join(", ")}` : ""}`);
  for (const a of p.adjustments ?? []) out.push(a);
  if (p.inout_notes) out.push(p.inout_notes);
  return out;
}

/**
 * Tonight's board: every game, every player, every listed rung the algorithm rates. Numbers from two different runs are
 * never mixed: without audit data from the slate's own run the board is empty and says why.
 */
export function buildBoard(siteData: unknown, auditData: unknown): Board {
  const site = (siteData ?? {}) as Site;
  const audit = (auditData ?? {}) as Audit;
  const catalog = nbaCatalog({ run_at: site.run_at, games: site.games ?? [] }, audit);
  const games = (site.games ?? []).filter((g) => !g.preview);
  if (!games.length) return { built: site.run_at ?? "", games: [], catalog, note: "No game on the board right now." };
  if (!audit.games?.length || !site.run_at || audit.run_at !== site.run_at)
    return { built: site.run_at ?? "", games: [], catalog, note: "The rated rungs for tonight's slate are not loaded, so there is nothing to build from yet." };

  const ladders = new Map(audit.games.map((g) => [g.id, g.ladder ?? []]));
  const out: BuilderGame[] = games.map((g) => {
    const marks = new Map<string, { mark: Mark | null; reason: string }>();
    for (const l of [...(g.singles ?? []), ...(g.tickets ?? []).flatMap((t) => t.legs)])
      if (l.name && l.market && l.reason && !marks.has(key(l.name, l.market))) marks.set(key(l.name, l.market), { mark: markOf(l.reason), reason: l.reason });
    const sitePlayers = new Map((g.players ?? []).filter((p) => p.name).map((p) => [p.name as string, p]));
    const byPlayer = new Map<string, { id: string; name: string; team: string; rows: LadderRow[] }>();
    for (const l of ladders.get(g.id) ?? []) {
      if (!l.player_id || !l.name || !l.market || typeof l.line !== "number" || typeof l.p !== "number") continue;
      // a rung the book does not list is not offered; the ladder's unders are not milestones
      if (l.side !== "over" || typeof l.price !== "number" || !Number.isFinite(l.price)) continue;
      if (!byPlayer.has(l.player_id)) byPlayer.set(l.player_id, { id: l.player_id, name: l.name, team: l.team ?? "", rows: [] });
      byPlayer.get(l.player_id)!.rows.push(l);
    }
    const players: BuilderPlayer[] = [...byPlayer.values()].map((bp) => {
      const sp = sitePlayers.get(bp.name);
      const menus: MarketMenu[] = [];
      for (const market of BUILDER.markets) {
        const seen = new Set<number>();
        const rungs: Rung[] = bp.rows.filter((r) => r.market === market)
          .map((r) => ({ threshold: Math.floor(r.line as number) + 1, line: r.line as number, p: r.p as number, price: r.price as number, note: r.note ?? null }))
          .sort((a, b) => a.threshold - b.threshold)
          .filter((r) => (seen.has(r.threshold) ? false : (seen.add(r.threshold), true)));
        if (rungs.length) menus.push({ market, mark: marks.get(key(bp.name, market))?.mark ?? null, rungs, open: closest(rungs, BUILDER.openAt) });
      }
      const status = sp?.status ?? null;
      return { id: bp.id, name: bp.name, team: bp.team || sp?.team || "", status, confirmed: status === BUILDER.confirmed, menus, intel: playerIntel(sp) };
    });
    // a player on the report with no rated rung is listed too, so it is plain why he cannot be added
    for (const sp of sitePlayers.values())
      if (sp.status && sp.status !== BUILDER.confirmed && !players.some((p) => p.name === sp.name))
        players.push({ id: null, name: sp.name as string, team: sp.team ?? "", status: sp.status, confirmed: false, menus: [], intel: [] });
    players.sort((a, b) => Number(b.menus.length > 0) - Number(a.menus.length > 0) || (b.menus[0]?.rungs[b.menus[0].open]?.p ?? 0) - (a.menus[0]?.rungs[a.menus[0].open]?.p ?? 0));
    return { id: g.id, away: g.away, home: g.home, label: `${g.away} @ ${g.home}`, tip: g.tip_utc ?? null, started: g.started, locked: g.locked, players };
  });
  return { built: site.run_at, games: out, catalog, note: null };
}

export const gameStarted = (g: BuilderGame, now: number) => hasStarted(g, g.tip, now);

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
export const slipLegLabel = (l: SlipLeg) => `${l.player} ${l.threshold}+ ${MARKET_LABEL[l.market]}`;

/** Why a leg may not go on the slip, or null when it may. */
export function refusal(board: Board, leg: SlipLeg, now: number): string | null {
  const { game, player, rung } = find(board, leg);
  if (!game) return "That game is not on tonight's board.";
  if (gameStarted(game, now)) return `${game.label} has started, so its legs can no longer be added.`;
  if (!player) return "The algorithm does not rate that player tonight: unrated.";
  if (!player.confirmed) return `${player.name} is not confirmed for tonight${player.status ? ` (${player.status.replace(/_/g, " ")})` : ""}. No verified availability, no leg.`;
  if (!rung) return `The book does not list ${slipLegLabel(leg)}, or the algorithm does not rate it.`;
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

/** The slip as it was stored: anything that is not a well-formed leg is dropped. */
export function parseStored(text: string | null): SlipLeg[] {
  if (!text) return [];
  try {
    const v = JSON.parse(text) as unknown;
    if (!Array.isArray(v)) return [];
    return v.filter((l): l is SlipLeg => !!l && typeof l === "object" && typeof l.gameId === "string" && typeof l.playerId === "string" && typeof l.player === "string"
      && typeof l.market === "string" && l.market in MARKET_LABEL && typeof l.threshold === "number" && Number.isFinite(l.threshold)).slice(0, BUILDER.maxLegs);
  } catch {
    return [];
  }
}

export type ScoredLeg = {
  leg: SlipLeg;
  label: string;
  game: string;
  /** rated: in every number. unrated: the algorithm no longer rates it. started: its game has begun, shown as added. */
  state: "rated" | "unrated" | "started";
  p: number | null;
  price: number | null;
  mark: Mark | null;
  intel: string[];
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

/** Score the slip as it stands. Legs in a started game, and legs the algorithm does not rate, are shown and left out of every number. */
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
    const reason = r.game && r.player ? null : "The algorithm does not rate this leg tonight.";
    return {
      leg: r.leg, label: slipLegLabel(r.leg), game: r.game?.label ?? "not on tonight's board",
      state: started ? "started" : rated ? "rated" : "unrated",
      p: rated ? (g!.match as RatedLeg).prob : null, price: rated ? r.rung!.price : null, mark: r.menu?.mark ?? null,
      intel: rated ? [...(r.rung!.note ? [r.rung!.note] : []), ...r.player!.intel] : [],
      note: started ? "Its game has started: shown as added, and left out of the numbers." : rated ? "" : (reason ?? g?.note ?? "Unrated: the algorithm does not rate this rung, or the book no longer lists it."),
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
      : `Counted by the correlation engine over ${matches.length} legs in ${gameIds.size} ${gameIds.size === 1 ? "game" : "games"}, from tonight's simulations. Never the legs multiplied.`,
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
 * Swap, remove and add ideas. Swaps and rule removals are the shared suggester's (src/lib/slip/suggest.ts). The leg that
 * costs the slip most is the one whose removal lifts the engine's joint chance most. Adds are the suggester's own
 * picks when asked for a longer slip. Everything is ranked by the algorithm's chance; no price takes part.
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
export type AuditOption = { leg: SlipLeg; label: string; tag: string; p: number; price: number; after: number | null; recommended: boolean };
export type AuditedLeg = { index: number; label: string; game: string; verdict: Verdict; p: number | null; price: number | null; mark: Mark | null; why: string[]; options: AuditOption[]; after: number | null };
export type SlipAudit = { base: number | null; legs: AuditedLeg[]; counts: Record<Verdict, number> };

/** The Start, Swap or Remove review of the bet slip, leg by leg, with the swap options the engine can score. */
export function auditSlip(score: SlipScore, board: Board, now: number): SlipAudit {
  const ideas = ideasFor(score, board, now);
  const corr = board.catalog.corr;
  const matches = score.legs.filter((l) => l.state === "rated").map((l) => l.match as RatedLeg);
  const quick = (legs: RatedLeg[]) => (legs.length ? jointProbability(legs, corr, SUGGEST_CONFIG.searchSims) : null);
  const counts: Record<Verdict, number> = { start: 0, swap: 0, remove: 0, unrated: 0, started: 0 };
  const legs: AuditedLeg[] = score.legs.map((l, index) => {
    const base = { index, label: l.label, game: l.game, p: l.p, price: l.price, mark: l.mark };
    if (l.state !== "rated") return { ...base, verdict: l.state, why: [l.note], options: [], after: null };
    const swap = ideas.swap.find((s) => s.index === index);
    const rule = ideas.remove.find((r) => r.index === index && !/costs the slip most/.test(r.reason));
    const graded = score.grade!.legs.find((g) => g.match === l.match);
    const why: string[] = [];
    if (swap) why.push(swap.reason);
    if (rule) why.push(rule.reason);
    if (!swap && !rule) {
      why.push(`The algorithm gives it ${(100 * (l.p as number)).toFixed(1)}%${(l.p as number) >= BUILDER.openAt ? ", at or above the 80% leg floor" : ", under the 80% leg floor the algorithm's own slips use"}.`);
      if (l.mark) why.push(`Matchup ${l.mark} on tonight's issued slips.`);
      if (graded?.withRest != null && matches.length > 1) why.push(graded.withRest > 0.08 ? "It rises with your other legs." : graded.withRest < -0.04 ? "It works against your other legs." : "It is close to independent of your other legs.");
    }
    // the other listed rungs of the same market, nearest first: a safer one below, a higher one above
    const { menu } = find(board, l.leg);
    const at = menu ? menu.rungs.findIndex((r) => r.threshold === l.leg.threshold) : -1;
    const options: AuditOption[] = [];
    const offer = (leg: SlipLeg, tag: string, recommended: boolean) => {
      const m = board.catalog.legs.find((c) => c.gameId === leg.gameId && c.playerId === leg.playerId && c.market === leg.market && c.threshold === leg.threshold && c.side === "over");
      const rung = find(board, leg).rung;
      if (!m || !rung || refusal(board, leg, now) || options.some((o) => sameLeg(o.leg, leg)) || score.legs.some((x) => sameLeg(x.leg, leg))) return;
      options.push({ leg, label: slipLegLabel(leg), tag, p: m.prob, price: rung.price, after: quick(matches.map((x) => (x === l.match ? m : x))), recommended });
    };
    if (swap) offer(swap.to, "the algorithm's swap", true);
    if (menu && at >= 0) {
      if (at > 0) offer({ ...l.leg, threshold: menu.rungs[at - 1].threshold }, "safer rung", false);
      if (at < menu.rungs.length - 1) offer({ ...l.leg, threshold: menu.rungs[at + 1].threshold }, "higher rung", false);
    }
    // the grader's own floor flag: a leg under it that the suggester found no swap for comes off
    const under = !swap && !rule && matches.length > 1 && !!graded?.flags.includes("below-floor");
    if (under) why.push("Under the floor for parlay legs, and the algorithm rates no safer listed rung or stronger leg to put in its place.");
    const verdict: Verdict = swap && options.some((o) => o.recommended) ? "swap" : rule || under ? "remove" : "start";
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
