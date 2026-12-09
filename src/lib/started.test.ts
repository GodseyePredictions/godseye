import { test } from "node:test";
import assert from "node:assert/strict";
import { flaggedStarted, hasStarted } from "./started.ts";

const TIP = "2026-12-11T00:30:00+00:00";
const before = Date.parse("2026-12-11T00:29:59Z");
const after = Date.parse("2026-12-11T00:30:00Z");

test("the engine's own flag says a game has started, whatever the clock", () => {
  assert.equal(flaggedStarted({}), false);
  assert.equal(flaggedStarted({ started: true }), true);
  assert.equal(flaggedStarted({ locked: true }), true);
  assert.equal(hasStarted({ started: true }, TIP, 0), true);
  assert.equal(hasStarted({ locked: true }, TIP, before), true);
});

test("a game starts on the reader's clock at its start time, not before", () => {
  assert.equal(hasStarted({}, TIP, before), false);
  assert.equal(hasStarted({}, TIP, after), true);
  assert.equal(hasStarted({}, "2026-12-11T00:30:00Z", after), true);
});

test("with no clock, or no readable start, only the flag counts", () => {
  assert.equal(hasStarted({}, TIP, 0), false);
  assert.equal(hasStarted({}, null, after), false);
  assert.equal(hasStarted({}, undefined, after), false);
  assert.equal(hasStarted({}, "not a time", after), false);
});
