import { test } from "node:test";
import assert from "node:assert/strict";
import { keepLocked } from "./nfl-atd-locked.ts";

const slip = (...legs: [string, string][]) => ({ title: "x", legs: legs.map(([text, game_id]) => ({ text, game_id })) });

test("keepLocked: a slip with a leg in a started game stays, marked locked, as issued", () => {
  const a = slip(["A TD", "g1"], ["B TD", "g2"]), b = slip(["C TD", "g2"], ["D TD", "g3"]);
  const kept = keepLocked({ slips: [a, b] }, ["g1"]);
  assert.equal(kept.length, 1);
  assert.equal(kept[0].locked, true);
  assert.deepEqual(kept[0].legs, a.legs);
});

test("keepLocked: earlier locked slips carry on, the same legs are listed once, and a new day keeps none", () => {
  const a = slip(["A TD", "g1"], ["B TD", "g2"]);
  const prev = { locked: [{ ...a, locked: true }], slips: [slip(["B TD", "g2"], ["A TD", "g1"]), slip(["E TD", "g3"], ["F TD", "g2"])] };
  assert.equal(keepLocked(prev, ["g1", "g2"]).length, 2);
  assert.deepEqual(keepLocked(prev, []), []);
  assert.deepEqual(keepLocked(prev, ["h1"]), []);
  assert.deepEqual(keepLocked(null, ["g1"]), []);
});
