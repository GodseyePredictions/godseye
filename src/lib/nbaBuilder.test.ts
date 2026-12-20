import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { jointProbability } from "./advisor/joint.ts";
import type { RatedLeg } from "./advisor/legs.ts";
import { addLeg, applyAudit, auditSlip, buildBoard, ideasFor, openGame, parseStored, refusal, removeLeg, scoreSlip, swapLeg, type SlipLeg } from "./nbaBuilder.ts";

type Row = { player_id: string; name: string; team: string; market: string; line: number; side: string; p: number; price: number | null; note: string | null };
const AUDIT = JSON.parse(readFileSync(new URL("../../fixtures/algo/nba-audit-sample.json", import.meta.url), "utf8")) as { run_at: string; games: { id: string; home: string; away: string; ladder: Row[]; corr: Record<string, number> }[] };
const TIP = "2026-11-24T00:30:00+00:00";
const BEFORE = Date.parse("2026-11-24T00:00:00Z");
const AFTER = Date.parse("2026-11-24T00:30:00Z");
const players = [
  ...["h1", "h2", "h3"].map((n) => ({ name: n, team: "HOM", status: "confirmed_in", role: "starter", min_mean: 30, pts: 20, adjustments: ["points +4% from opponent vs position"] })),
  ...["a1", "a2"].map((n) => ({ name: n, team: "AWY", status: "confirmed_in" })),
  { name: "a3", team: "AWY", status: "questionable" },
  { name: "a9", team: "AWY", status: "questionable" },
];
const game = (over: object = {}) => ({
  id: "g1", home: "HOM", away: "AWY", tip_utc: TIP, players, singles: [],
  tickets: [{ legs: [{ name: "h1", market: "pts", reason: "matchup strong: opponent and pace move this stat +5%" }] }], ...over,
});
// the fixture's second game: the same ladder under other ids, tipping an hour later
const second = { ...AUDIT.games[0], id: "g2", home: "HM2", away: "AW2",
  ladder: AUDIT.games[0].ladder.map((l) => ({ ...l, player_id: `x${l.player_id}`, name: `x${l.name}` })),
  corr: Object.fromEntries(Object.entries(AUDIT.games[0].corr).map(([k, v]) => [k.split("|").map((s) => `x${s}`).join("|"), v])) };
const site2 = { run_at: AUDIT.run_at, games: [game(), { ...game(), id: "g2", home: "HM2", away: "AW2", tip_utc: "2026-11-24T01:30:00+00:00",
  players: players.map((p) => ({ ...p, name: `x${p.name}` })), tickets: [] }] };
const BOARD = buildBoard(site2, { ...AUDIT, games: [AUDIT.games[0], second] });
const leg = (playerId: string, market: string, threshold: number, gameId = "g1"): SlipLeg => ({ gameId, playerId, player: playerId, market: market as SlipLeg["market"], threshold });
const rated = (l: SlipLeg) => BOARD.catalog.legs.find((c) => c.gameId === l.gameId && c.playerId === l.playerId && c.market === l.market && c.threshold === l.threshold && c.side === "over") as RatedLeg;

test("the board lists every game and every listed rung, and opens each menu nearest the 80% floor", () => {
  assert.equal(BOARD.games.length, 2);
  const h1 = BOARD.games[0].players.find((p) => p.id === "h1")!;
  assert.deepEqual(h1.menus.map((m) => m.market), ["pts", "reb", "ast", "fg3m", "pra"]);
  const pts = h1.menus[0];
  assert.deepEqual(pts.rungs.map((r) => r.threshold), [18, 22, 26]);
  assert.equal(pts.rungs[pts.open].threshold, 18, "83.9% is the rung closest to 80%");
  assert.equal(pts.rungs[0].p, AUDIT.games[0].ladder[0].p);
  assert.equal(pts.rungs[0].price, -200);
  assert.equal(pts.mark, "strong");
  assert.equal(h1.menus[1].mark, null, "no mark where the slate carries none");
  // unders are not milestones, and a player on the report with no rung is still listed
  assert.ok(!BOARD.games[0].players.find((p) => p.id === "h2")!.menus[0].rungs.some((r) => r.threshold === 21.5));
  assert.equal(BOARD.games[0].players.find((p) => p.name === "a9")!.confirmed, false);
});

test("a rung the book does not list is not offered", () => {
  const audit = { ...AUDIT, games: [{ ...AUDIT.games[0], ladder: AUDIT.games[0].ladder.map((l) => (l.player_id === "h1" && l.market === "pts" && l.line === 21.5 ? { ...l, price: null } : l)) }] };
  const b = buildBoard({ run_at: AUDIT.run_at, games: [game()] }, audit);
  assert.deepEqual(b.games[0].players.find((p) => p.id === "h1")!.menus[0].rungs.map((r) => r.threshold), [18, 26]);
  assert.match(refusal(b, leg("h1", "pts", 22), BEFORE)!, /does not list/);
  assert.equal(addLeg([], leg("h1", "pts", 22), b, BEFORE).ok, false);
});

test("numbers from another run are never used", () => {
  const b = buildBoard({ run_at: "another run", games: [game()] }, AUDIT);
  assert.equal(b.games.length, 0);
  assert.ok(b.note);
  assert.equal(buildBoard({ run_at: AUDIT.run_at, games: [] }, AUDIT).games.length, 0);
});

test("adding, changing a rung, removing and swapping legs", () => {
  let r = addLeg([], leg("h1", "pts", 18), BOARD, BEFORE);
  assert.ok(r.ok);
  r = addLeg(r.slip, leg("a1", "ast", 5), BOARD, BEFORE);
  r = addLeg(r.slip, leg("xh2", "pts", 12, "g2"), BOARD, BEFORE);
  assert.equal(r.slip.length, 3, "legs from two games share one slip");
  assert.equal(addLeg(r.slip, leg("h1", "pts", 18), BOARD, BEFORE).ok, false, "the same leg twice is refused");
  const changed = addLeg(r.slip, leg("h1", "pts", 22), BOARD, BEFORE);
  assert.ok(changed.ok);
  assert.deepEqual(changed.slip.map((l) => l.threshold), [22, 5, 12], "a second rung of the same market takes the first one's place");
  assert.deepEqual(removeLeg(r.slip, 1).map((l) => l.playerId), ["h1", "xh2"]);
  const swapped = swapLeg(r.slip, 0, leg("h2", "pts", 12), BOARD, BEFORE);
  assert.ok(swapped.ok);
  assert.deepEqual(swapped.slip.map((l) => l.playerId), ["h2", "a1", "xh2"]);
  assert.equal(swapLeg(r.slip, 0, leg("a1", "ast", 5), BOARD, BEFORE).ok, false, "a swap may not duplicate a leg");
  assert.equal(swapLeg(r.slip, 9, leg("h2", "pts", 12), BOARD, BEFORE).ok, false);
});

test("a player who is not confirmed for tonight is refused", () => {
  const r = addLeg([], leg("a3", "pts", 4), BOARD, BEFORE);
  assert.equal(r.ok, false);
  assert.match(r.message, /not confirmed/);
  assert.equal(r.slip.length, 0);
  assert.equal(swapLeg([leg("h1", "pts", 18)], 0, leg("a3", "pts", 4), BOARD, BEFORE).ok, false);
  assert.match(refusal(BOARD, leg("nobody", "pts", 10), BEFORE)!, /unrated/);
});

test("a started game is locked: by the engine's flag or by the clock", () => {
  assert.match(addLeg([], leg("h1", "pts", 18), BOARD, AFTER).message, /has started/);
  assert.ok(addLeg([], leg("xh1", "pts", 18, "g2"), BOARD, AFTER).ok, "the later game is still open");
  const flagged = buildBoard({ run_at: AUDIT.run_at, games: [game({ started: true, locked: true })] }, AUDIT);
  assert.equal(addLeg([], leg("h1", "pts", 18), flagged, BEFORE).ok, false);
  assert.equal(openGame(BOARD, null, BEFORE)!.id, "g1");
  assert.equal(openGame(BOARD, null, AFTER)!.id, "g2", "opens on the next game still to start");
  assert.equal(openGame(BOARD, "g1", AFTER)!.id, "g1", "a game asked for by address is opened");
  // a leg already on the slip when its game starts is shown, and left out of the numbers
  const s = scoreSlip([leg("h1", "pts", 18), leg("xh2", "pts", 12, "g2")], BOARD, AFTER);
  assert.deepEqual(s.legs.map((l) => l.state), ["started", "rated"]);
  assert.equal(s.rated, 1);
  assert.equal(s.joint, rated(leg("xh2", "pts", 12, "g2")).prob);
});

test("the slip's chance is the correlation engine's, never the legs multiplied", () => {
  const slip = [leg("h1", "pts", 18), leg("h1", "ast", 5), leg("a1", "pts", 20)];
  const s = scoreSlip(slip, BOARD, BEFORE);
  const engine = jointProbability(slip.map(rated), BOARD.catalog.corr)!;
  assert.equal(s.joint, engine);
  const multiplied = slip.map((l) => rated(l).prob).reduce((a, b) => a * b, 1);
  assert.notEqual(s.joint, multiplied);
  assert.ok(s.sameGame);
  assert.equal(s.listed, 238, "three legs at -200: 1.5 x 1.5 x 1.5 = 3.375");
  assert.ok(Math.abs(s.score! - 100 * Math.cbrt(engine)) < 1e-9);
  assert.deepEqual(s.legs.map((l) => l.p), slip.map((l) => rated(l).prob), "each leg's chance is the algorithm's own");
  assert.equal(s.legs[0].mark, "strong");
  assert.ok(s.legs[0].intel.some((x) => /Projected 30 minutes/.test(x)));
  // legs in different games are independent: the two games' chances multiplied
  const two = scoreSlip([leg("h1", "pts", 18), leg("xa1", "pts", 20, "g2")], BOARD, BEFORE);
  assert.ok(Math.abs(two.joint! - rated(leg("h1", "pts", 18)).prob * rated(leg("xa1", "pts", 20, "g2")).prob) < 1e-12);
  assert.equal(two.sameGame, false);
});

test("a leg the algorithm does not rate is unrated and left out of every number", () => {
  const s = scoreSlip([leg("h1", "pts", 18), leg("h1", "reb", 9)], BOARD, BEFORE);
  assert.deepEqual(s.legs.map((l) => l.state), ["rated", "unrated"]);
  assert.equal(s.legs[1].p, null);
  assert.equal(s.joint, rated(leg("h1", "pts", 18)).prob);
  assert.equal(s.listed, -200);
  assert.equal(scoreSlip([], BOARD, BEFORE).joint, null);
});

test("ideas: swaps to a safer rung, the leg that costs most, adds that keep the rules; none ranked by price", () => {
  const slip = [leg("h1", "pts", 26), leg("a1", "pts", 20), leg("h2", "pts", 12)];
  const score = scoreSlip(slip, BOARD, BEFORE);
  const ideas = ideasFor(score, BOARD, BEFORE);
  const swap = ideas.swap.find((s) => s.index === 0)!;
  assert.equal(swap.to.threshold, 18, "38% is under the floor: the highest rung that clears it");
  assert.ok(swap.after! > score.joint!);
  assert.equal(ideas.remove[0].index, 0, "the 38% leg costs the slip most");
  assert.ok(ideas.remove[0].after! > score.joint!);
  assert.ok(ideas.add.length > 0);
  for (const a of ideas.add) {
    assert.equal(refusal(BOARD, a.leg, BEFORE), null, "an add is always a leg that may be added");
    assert.ok(!slip.some((l) => l.playerId === a.leg.playerId && l.market === a.leg.market));
  }
  // the same slip with every price doubled gives the same ideas: no price takes part
  const dear = buildBoard(site2, { ...AUDIT, games: [{ ...AUDIT.games[0], ladder: AUDIT.games[0].ladder.map((l, i) => ({ ...l, price: i % 2 ? 150 : -900 })) }, second] });
  const again = ideasFor(scoreSlip(slip, dear, BEFORE), dear, BEFORE);
  assert.deepEqual(again.swap.map((s) => s.toLabel), ideas.swap.map((s) => s.toLabel));
  assert.deepEqual(again.add.map((a) => a.label), ideas.add.map((a) => a.label));
  assert.deepEqual(again.remove.map((r) => r.label), ideas.remove.map((r) => r.label));
});

test("audit: every leg is Start, Swap or Remove, with swap options the engine scored", () => {
  const slip = [leg("h1", "pts", 26), leg("a1", "pts", 20), leg("h2", "pts", 12), leg("h1", "reb", 9)];
  const score = scoreSlip(slip, BOARD, BEFORE);
  const audit = auditSlip(score, BOARD, BEFORE);
  assert.deepEqual(audit.legs.map((l) => l.verdict), ["swap", "start", "start", "unrated"]);
  const first = audit.legs[0];
  assert.ok(first.options[0].recommended);
  assert.equal(first.options[0].leg.threshold, 18);
  const start = audit.legs[1];
  assert.deepEqual(start.options.map((o) => o.tag), ["higher rung"], "the lowest rung has only a higher one to offer");
  assert.equal(start.options[0].after, jointProbability([rated(slip[0]), rated(leg("a1", "pts", 24)), rated(slip[2])], BOARD.catalog.corr, 16_000));
  assert.deepEqual(audit.counts, { start: 2, swap: 1, remove: 0, unrated: 1, started: 0 });
  // a leg under the floor with nothing to swap to comes off
  const thin = auditSlip(scoreSlip([leg("h3", "pts", 8), leg("a1", "pts", 20), leg("h1", "ast", 5)], BOARD, BEFORE), BOARD, BEFORE);
  assert.ok(thin.legs.every((l) => l.verdict !== "start" || l.p! >= 0.75), "no leg under the floor is a Start");
  const after = applyAudit(slip, audit);
  assert.deepEqual(after.map((l) => l.threshold), [18, 20, 12, 9]);
  assert.equal(auditSlip(scoreSlip(after.slice(0, 3), BOARD, BEFORE), BOARD, BEFORE).counts.start, 3, "the applied slip is clean");
});

test("the stored slip is read back safely", () => {
  const slip = [leg("h1", "pts", 18)];
  assert.deepEqual(parseStored(JSON.stringify(slip)), slip);
  assert.deepEqual(parseStored("not json"), []);
  assert.deepEqual(parseStored(JSON.stringify([{ gameId: "g1" }, null, { ...slip[0], market: "nope" }])), []);
  assert.deepEqual(parseStored(null), []);
});
