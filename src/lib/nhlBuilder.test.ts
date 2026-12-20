import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { jointProbability, legCorrelation } from "./advisor/joint.ts";
import { nhlCatalog, type RatedLeg } from "./advisor/legs.ts";
import { addLeg, applyAudit, auditSlip, buildBoard, gameStarted, ideasFor, openGame, parseStored, refusal, removeLeg, scoreSlip, swapLeg, type SlipLeg } from "./nhlBuilder.ts";

// two games of a real slate run, trimmed to five skaters a team (model/nhl/audit_export.py wrote the audit part)
type ALeg = { player_id: number; player: string; team: string; market: string; rung: number; p: number; p_raw: number; price: number | null; book: string | null; matchup: string; verified: boolean; why: number[] };
type AGame = { id: string; home: string; away: string; lines: string[]; legs: ALeg[]; corr: Record<string, number> };
const FX = JSON.parse(readFileSync(new URL("../../fixtures/algo/nhl-audit-sample.json", import.meta.url), "utf8")) as
  { site: { made_at: string; games: { id: string; start_utc: string }[] }; audit: { made_at: string; games: AGame[] } };
const G1 = "2026020565"; // CAR @ COL, 02:00 UTC
const G2 = "2026020566"; // NYI @ VGK, 03:00 UTC
const BEFORE = Date.parse("2026-12-19T01:00:00Z");
const BETWEEN = Date.parse("2026-12-19T02:00:00Z");
const BOARD = buildBoard(FX.site, FX.audit);
const BLAKE = "8482809", EHLERS = "8477940", AHO = "8478427", JARVIS = "8482093", WALKER = "8480336", NECAS = "8480039", STONE = "8475913", HERTL = "8476881";
const NAME: Record<string, string> = Object.fromEntries(FX.audit.games.flatMap((g) => g.legs.map((l) => [String(l.player_id), l.player])));
const leg = (playerId: string, market: string, threshold: number, gameId = G1): SlipLeg => ({ gameId, playerId, player: NAME[playerId] ?? playerId, market: market as SlipLeg["market"], threshold });
const rated = (l: SlipLeg) => BOARD.catalog.legs.find((c) => c.gameId === l.gameId && c.playerId === l.playerId && c.market === l.market && c.threshold === l.threshold) as RatedLeg;
const src = (gameId: string, playerId: string, market: string, rung: number) => FX.audit.games.find((g) => g.id === gameId)!.legs.find((l) => String(l.player_id) === playerId && l.market === market && l.rung === rung)!;

test("the board lists every game and every listed rung with the engine's numbers, and opens each menu nearest the 70% floor", () => {
  assert.equal(BOARD.note, null);
  assert.deepEqual(BOARD.games.map((g) => g.label), ["CAR @ COL", "NYI @ VGK"]);
  const g = BOARD.games[0];
  assert.equal(g.early, true);
  assert.equal(typeof g.goalies.COL.ok, "boolean");
  const blake = g.players.find((p) => p.id === BLAKE)!;
  assert.deepEqual(blake.menus.map((m) => m.market), ["sog", "nhl_pts", "nhl_ast", "nhl_goals"], "the SGP markets a book lists, in order; no hits or blocks without a listed rung");
  const sog = blake.menus[0];
  assert.deepEqual(sog.rungs.map((r) => r.threshold), [1, 2, 3, 4, 5]);
  assert.equal(sog.rungs[sog.open].threshold, 2, "63.6% is closer to 70% than 90.0%");
  const s = src(G1, BLAKE, "sog", 2);
  assert.deepEqual([sog.rungs[1].p, sog.rungs[1].pRaw, sog.rungs[1].price, sog.rungs[1].book, sog.rungs[1].verified], [s.p, s.p_raw, s.price, "draftkings", true]);
  assert.equal(sog.mark, "neutral");
  assert.equal(blake.menus[1].mark, "strong");
  assert.ok(sog.rungs[1].why.length > 0 && sog.rungs[1].why.every((w) => typeof w === "string"), "the engine's own breakdown");
  assert.equal(BOARD.catalog.legs.length, FX.audit.games.reduce((n, x) => n + x.legs.length, 0));
});

test("numbers from two runs are never mixed, and a rung no book lists is not offered", () => {
  const other = buildBoard(FX.site, { ...FX.audit, made_at: "2026-12-18T10:00:00+00:00" });
  assert.equal(other.games.length, 0);
  assert.match(other.note ?? "", /not loaded/);
  assert.equal(nhlCatalog(FX.site, { ...FX.audit, made_at: "x" }).legs.length, 0);
  // a rung with no listed price is left off; a paper rung (the engine's own mark) is offered as not verified, with no price
  const games = FX.audit.games.map((g) => ({ ...g, legs: g.legs.map((l) =>
    String(l.player_id) === BLAKE && l.market === "sog" && l.rung === 2 ? { ...l, price: null }
    : String(l.player_id) === BLAKE && l.market === "sog" && l.rung === 3 ? { ...l, price: null, book: null, verified: false } : l) }));
  const b = buildBoard(FX.site, { ...FX.audit, games });
  const sog = b.games[0].players.find((p) => p.id === BLAKE)!.menus[0];
  assert.deepEqual(sog.rungs.map((r) => r.threshold), [1, 3, 4, 5]);
  assert.deepEqual([sog.rungs[1].verified, sog.rungs[1].price], [false, null]);
  assert.match(refusal(b, leg(BLAKE, "sog", 2), BEFORE) ?? "", /No book in the feed lists/);
  const scored = scoreSlip([leg(BLAKE, "sog", 3), leg(AHO, "sog", 1)], b, BEFORE);
  assert.equal(scored.legs[0].verified, false);
  assert.equal(scored.listed, null, "no joined price when a leg has no listed price");
  assert.ok(auditSlip(scored, b, BEFORE).legs[0].why.some((w) => /Rung not verified/.test(w)));
});

test("adding, removing and swapping legs", () => {
  let r = addLeg([], leg(BLAKE, "sog", 1), BOARD, BEFORE);
  assert.ok(r.ok);
  r = addLeg(r.slip, leg(AHO, "nhl_pts", 1), BOARD, BEFORE);
  r = addLeg(r.slip, leg(STONE, "sog", 1, G2), BOARD, BEFORE);
  assert.equal(r.slip.length, 3, "legs from several games share one slip");
  assert.equal(addLeg(r.slip, leg(BLAKE, "sog", 1), BOARD, BEFORE).ok, false, "the same leg twice");
  const changed = addLeg(r.slip, leg(BLAKE, "sog", 2), BOARD, BEFORE);
  assert.ok(changed.ok && changed.slip.length === 3 && changed.slip[0].threshold === 2, "a second rung of the market takes the first one's place");
  assert.match(addLeg(r.slip, leg(BLAKE, "sog", 9), BOARD, BEFORE).message, /No book in the feed lists/);
  assert.match(addLeg(r.slip, leg(BLAKE, "hits", 1), BOARD, BEFORE).message, /No book in the feed lists/, "hits only at a listed rung");
  assert.match(addLeg(r.slip, leg("999", "sog", 1), BOARD, BEFORE).message, /unrated/);
  assert.match(addLeg(r.slip, leg(BLAKE, "sog", 1, "nope"), BOARD, BEFORE).message, /not on tonight's board/);
  assert.deepEqual(removeLeg(r.slip, 1).map((l) => l.playerId), [BLAKE, STONE]);
  const sw = swapLeg(r.slip, 1, leg(EHLERS, "nhl_pts", 1), BOARD, BEFORE);
  assert.ok(sw.ok && sw.slip[1].playerId === EHLERS);
  assert.equal(swapLeg(r.slip, 1, leg(BLAKE, "sog", 1), BOARD, BEFORE).ok, false);
  assert.deepEqual(parseStored(JSON.stringify([...r.slip, { gameId: 1 }, { ...leg(BLAKE, "pts", 1) }, "x"])), r.slip, "anything that is not an NHL leg is dropped");
  assert.deepEqual(parseStored("{"), []);
});

test("a started game is locked: its legs cannot be added, and a leg already on the slip is left out of every number", () => {
  assert.equal(openGame(BOARD, null, BEFORE)!.id, G1);
  assert.equal(openGame(BOARD, null, BETWEEN)!.id, G2, "opens on the next game still to start");
  assert.equal(openGame(BOARD, G1, BETWEEN)!.id, G1);
  assert.ok(gameStarted(BOARD.games[0], BETWEEN) && !gameStarted(BOARD.games[1], BETWEEN));
  assert.match(addLeg([], leg(BLAKE, "sog", 1), BOARD, BETWEEN).message, /has started/);
  assert.equal(swapLeg([leg(STONE, "sog", 1, G2)], 0, leg(BLAKE, "sog", 1), BOARD, BETWEEN).ok, false);
  const slip = [leg(BLAKE, "sog", 1), leg(STONE, "sog", 1, G2), leg(HERTL, "sog", 1, G2)];
  const s = scoreSlip(slip, BOARD, BETWEEN);
  assert.deepEqual(s.legs.map((l) => l.state), ["started", "rated", "rated"]);
  assert.equal(s.joint, jointProbability([rated(slip[1]), rated(slip[2])], BOARD.catalog.corr));
  assert.equal(auditSlip(s, BOARD, BETWEEN).legs[0].verdict, "started");
});

test("the slip's chance is the correlation engine's: same-game legs counted together, games multiplied, never the legs multiplied", () => {
  const a = [leg(BLAKE, "nhl_pts", 1), leg(BLAKE, "nhl_ast", 1), leg(AHO, "sog", 2)];
  const b = [leg(STONE, "sog", 1, G2), leg(HERTL, "nhl_pts", 1, G2)];
  const sa = scoreSlip(a, BOARD, BEFORE), sb = scoreSlip(b, BOARD, BEFORE), sab = scoreSlip([...a, ...b], BOARD, BEFORE);
  assert.equal(sa.joint, jointProbability(a.map(rated), BOARD.catalog.corr));
  assert.equal(sab.joint, jointProbability([...a, ...b].map(rated), BOARD.catalog.corr));
  assert.ok(Math.abs((sab.joint as number) - (sa.joint as number) * (sb.joint as number)) < 1e-12, "games multiply");
  const product = a.map(rated).reduce((x, l) => x * l.prob, 1);
  assert.ok((sa.joint as number) > product * 1.3, "a point and an assist for one player rise together: far above the legs multiplied");
  // the pair's number is the engine's, read from the file under the engine's own market names
  const key = [`${BLAKE}:pts:1`, `${BLAKE}:ast:1`].sort().join("|");
  const stored = FX.audit.games[0].corr[key];
  assert.ok(stored > 0.5);
  assert.equal(legCorrelation(rated(a[0]), rated(a[1]), BOARD.catalog.corr!), stored);
  assert.equal(legCorrelation(rated(leg(BLAKE, "sog", 1)), rated(leg(BLAKE, "sog", 2)), BOARD.catalog.corr!), 0.95, "two rungs of one market are nested");
  assert.equal(legCorrelation(rated(a[0]), rated(b[0]), BOARD.catalog.corr!), 0, "different games: unrelated");
  assert.equal(sab.games, 2);
  assert.ok(sab.sameGame);
  assert.equal(typeof sab.listed, "number");
  assert.equal(scoreSlip([a[0]], BOARD, BEFORE).joint, rated(a[0]).prob);
  assert.ok(sa.legs[0].why.length > 0);
});

test("suggestions are the engine's floor rungs: no weak matchup, no price in the ranking, the shots cap kept", () => {
  const slip = [leg(BLAKE, "sog", 3), leg(AHO, "sog", 1), leg(EHLERS, "sog", 1)];
  const s = scoreSlip(slip, BOARD, BEFORE);
  const ideas = ideasFor(s, BOARD, BEFORE);
  const safer = ideas.swap.find((x) => x.index === 0)!;
  assert.deepEqual([safer.to.playerId, safer.to.market, safer.to.threshold], [BLAKE, "sog", 1], "38% is under the floor: the highest listed rung that clears it");
  assert.ok((safer.after as number) > (s.joint as number));
  // three Carolina shots legs are on the slip, Colorado is marked weak, and no Carolina point leg clears 70%: nothing to add
  assert.equal(ideas.add.length, 0);
  // with two on the slip, one more Carolina shots leg fits that team's shot script (three at most), and no weak or scorer leg is offered
  const two = ideasFor(scoreSlip([leg(AHO, "sog", 1), leg(EHLERS, "sog", 1)], BOARD, BEFORE), BOARD, BEFORE);
  assert.ok(two.add.length > 0);
  for (const a of two.add) {
    const m = rated(a.leg);
    assert.ok(m.prob >= 0.7 && m.mark !== "weak" && m.market !== "nhl_goals", a.label);
    assert.equal(refusal(BOARD, a.leg, BEFORE), null);
  }
  assert.equal(two.add.filter((a) => a.leg.market === "sog" && rated(a.leg).team === "CAR").length, 1);
  assert.ok(ideas.remove.some((r) => /costs the slip most/.test(r.reason)));
});

test("the audit marks every leg Start, Swap or Remove by the engine's own bars", () => {
  const slip = [leg(AHO, "sog", 1), leg(BLAKE, "sog", 3), leg(NECAS, "sog", 1), leg(WALKER, "nhl_goals", 1), leg(JARVIS, "nhl_goals", 1)];
  const s = scoreSlip(slip, BOARD, BEFORE);
  const audit = auditSlip(s, BOARD, BEFORE);
  const by = (i: number) => audit.legs[i];
  assert.equal(by(0).verdict, "start");
  assert.equal(by(1).verdict, "swap");
  const rec = by(1).options.find((o) => o.recommended)!;
  assert.deepEqual([rec.leg.playerId, rec.leg.threshold], [BLAKE, 1]);
  assert.ok(by(1).options.some((o) => o.tag === "safer rung" || o.tag === "the engine's swap"));
  assert.ok(by(1).options.every((o) => o.after !== null));
  assert.ok(["remove", "swap"].includes(by(2).verdict), "a weak matchup does not stay");
  assert.equal(by(3).verdict, "remove", "a scorer under the 30% bar");
  assert.ok(by(3).why.some((w) => /30% bar/.test(w)));
  assert.ok(s.grade!.rules.some((r) => r.rule === "weak-matchup"));
  assert.ok(s.grade!.rules.some((r) => r.rule === "scorers"));
  const next = applyAudit(slip, audit);
  assert.ok(next.length < slip.length && next.some((l) => l.playerId === BLAKE && l.threshold === 1));
  // one 1+ point leg at the 60% points bar stands (owner, 14 December 2026); a second one does not
  const bar = auditSlip(scoreSlip([leg(AHO, "sog", 1), leg(AHO, "nhl_pts", 1), leg(BLAKE, "nhl_pts", 1)], BOARD, BEFORE), BOARD, BEFORE);
  assert.equal(bar.legs[1].verdict, "start");
  assert.ok(bar.legs[1].why.some((w) => /60% points bar/.test(w)));
  assert.notEqual(bar.legs[2].verdict, "start");
  // a clean slip: every leg a Start
  const clean = auditSlip(scoreSlip([leg(AHO, "sog", 1), leg(STONE, "sog", 1, G2), leg(HERTL, "sog", 1, G2)], BOARD, BEFORE), BOARD, BEFORE);
  assert.deepEqual(clean.legs.map((l) => l.verdict), ["start", "start", "start"]);
});
