import { test } from "node:test";
import assert from "node:assert/strict";
import { calibrateLegs, legNote, shiftChance, slateNote } from "./nfl-calibration.ts";

test("shiftChance: a log-odds shift, with no shift leaving the chance alone", () => {
  assert.equal(shiftChance(0.75, 0), 0.75);
  assert.ok(Math.abs(shiftChance(0.75, 0.1013) - 0.7685) < 0.0005);
  assert.ok(Math.abs(shiftChance(0.4, -0.0301) - 0.3928) < 0.0005);
  assert.ok(Math.abs(shiftChance(0.5, 0.35) - 0.5866) < 0.0005);
  assert.equal(shiftChance(1, 0.2), 1);
  assert.equal(shiftChance(0, 0.2), 0);
});

test("shiftChance: a shift and its opposite cancel", () => {
  for (const p of [0.05, 0.37, 0.75, 0.93]) assert.ok(Math.abs(shiftChance(shiftChance(p, 0.2), -0.2) - p) < 1e-12);
});

test("calibrateLegs: each market takes its own shift and keeps the raw chance", () => {
  const legs = [
    { market: "rec", prob: 0.75 },
    { market: "atd", prob: 0.4 },
    { market: "rush_yds", prob: 0.7 },
  ];
  const moved = calibrateLegs(legs, { rec: { shift: 0.1, samples: 74 }, atd: { shift: -0.03, samples: 59 } });
  assert.equal(moved, 2);
  assert.ok(legs[0].prob > 0.75 && legs[1].prob < 0.4);
  assert.equal(legs[2].prob, 0.7);
  assert.deepEqual(legs.map((l) => (l as { probRaw?: number }).probRaw), [0.75, 0.4, 0.7]);
});

test("calibrateLegs: applying twice does not stack the correction", () => {
  const legs = [{ market: "rec", prob: 0.75 }];
  const shifts = { rec: { shift: 0.1, samples: 74 } };
  calibrateLegs(legs, shifts);
  const once = legs[0].prob;
  calibrateLegs(legs, shifts);
  assert.equal(legs[0].prob, once);
});

test("notes: a leg says what its chance reads; a slate lists the corrected markets", () => {
  const shifts = { rec: { shift: 0.1013, samples: 74 }, pass_yds: { shift: 0, samples: 12 } };
  assert.match(legNote("rec", 0.75, shifts), /75\.0% reads 76\.9% after 74 graded slip legs in receptions/);
  assert.equal(legNote("pass_yds", 0.75, shifts), "");
  assert.equal(legNote("rush_yds", 0.75, shifts), "");
  assert.match(slateNote(shifts), /receptions 75% reads 76\.9% \(74 graded\)/);
  assert.match(slateNote({}), /no market has enough graded slip legs/);
});
