import { test } from "node:test";
import assert from "node:assert/strict";
import { neighbours, splitView, tierSlips } from "./gameTabs.ts";

test("splitView: a view on its own is the core card; the game follows the dot", () => {
  assert.deepEqual(splitView("sgp"), { view: "sgp", game: null });
  assert.deepEqual(splitView(""), { view: "", game: null });
  assert.deepEqual(splitView("sgp.401910063"), { view: "sgp", game: "401910063" });
  assert.deepEqual(splitView("sgp."), { view: "sgp", game: null });
});

type T = { kind: string; chance: number };
const tiers = (slips: T[], core: string[], next: string[], rest: string[] = []) =>
  tierSlips(slips, (t) => t.kind, (t) => t.chance, core, next, rest);

test("tierSlips: the highest-chance 4-leg is the core slip and the other 4-leg comes next", () => {
  const a = { kind: "props_4", chance: 0.41 }, b = { kind: "props_4b", chance: 0.46 };
  const s6 = { kind: "star_6", chance: 0.3 }, p6 = { kind: "props_6", chance: 0.28 }, up = { kind: "band_up6", chance: 0.2 };
  const out = tiers([a, b, p6, up, s6], ["props_4", "props_4b"], ["props_4", "props_4b", "star_6", "star_8"], ["props_6", "band_up6"]);
  assert.equal(out.core, b);
  assert.deepEqual(out.next, [a, s6]);
  assert.deepEqual(out.rest, [p6, up]);
});

test("tierSlips: the rest follows the kinds named; kinds not named go last, as issued", () => {
  const atg = { kind: "atg", chance: 0.1 }, odd = { kind: "new_kind", chance: 0.5 }, closer = { kind: "closer", chance: 0.75 };
  const four = { kind: "sgp4", chance: 0.5 }, six = { kind: "sgp6", chance: 0.35 }, eight = { kind: "sgp8", chance: 0.2 };
  const out = tiers([odd, atg, eight, closer, six, four], ["sgp4"], ["sgp6", "sgp8"], ["closer", "atg"]);
  assert.equal(out.core, four);
  assert.deepEqual(out.next, [six, eight]);
  assert.deepEqual(out.rest, [closer, atg, odd]);
});

test("tierSlips: no core slip without a 4-leg, and no slip is dropped", () => {
  const atg = { kind: "atg", chance: 0.1 }, six = { kind: "sgp6", chance: 0.3 };
  const out = tiers([atg, six], ["sgp4"], ["sgp6", "sgp8"], ["closer", "atg"]);
  assert.equal(out.core, null);
  assert.equal(out.next.length + out.rest.length, 2);
  assert.deepEqual(tiers([], ["sgp4"], ["sgp6"]), { core: null, next: [], rest: [] });
});

test("neighbours: the games either side of the open one", () => {
  const games = [{ id: "a" }, { id: "b" }, { id: "c" }];
  assert.deepEqual(neighbours(games, "b"), { prev: games[0], next: games[2] });
  assert.deepEqual(neighbours(games, "a"), { prev: null, next: games[1] });
  assert.deepEqual(neighbours(games, "c"), { prev: games[1], next: null });
  assert.deepEqual(neighbours(games, "x"), { prev: null, next: null });
});
