import { test } from "node:test";
import assert from "node:assert/strict";
import { minStrong, returningNote, sameTeamNote, strongCount, tdSetOk } from "./nfl-slip-rules.ts";

const leg = (player: string, market: string, team = "BUF", strong = false) => ({ player, market, team, strong });
const isStrong = (l: { market: string; strong: boolean }) => l.market !== "atd" && l.strong;

test("strong-leg count: the standing rule counts every strong leg in the pool", () => {
  const pool = [leg("A", "rec", "BUF", true), leg("A", "rec_yds", "BUF", true), leg("B", "rush_yds", "GB", true), leg("C", "rec", "GB")];
  assert.equal(strongCount(pool, [], isStrong, 2, false), 3);
  assert.equal(minStrong(8, 3), 3);
  assert.equal(minStrong(4, 3), 2);
});

test("strong-leg count with NFL_TD_LEAD_FIT: only the strong legs the slip can carry", () => {
  // BUF @ GB, 13 December 2026: a touchdown leg takes one of its scorer's two places, so both of his strong props cannot go on
  const pool = [leg("A", "rec", "BUF", true), leg("A", "rec_yds", "BUF", true), leg("B", "rush_yds", "GB", true), leg("B", "carries", "GB", true), leg("C", "rec", "GB")];
  const tds = [leg("A", "atd"), leg("B", "atd", "GB")];
  assert.equal(strongCount(pool, tds, isStrong, 2, false), 4);
  assert.equal(strongCount(pool, tds, isStrong, 2, true), 2);
  assert.equal(minStrong(8, strongCount(pool, tds, isStrong, 2, false)), 4);
  assert.equal(minStrong(8, strongCount(pool, tds, isStrong, 2, true)), 2);
  // with no fixed leg the fit changes nothing while no player has more strong legs than he may carry
  assert.equal(strongCount(pool, [], isStrong, 2, true), 4);
  // a player with three strong legs still carries two
  assert.equal(strongCount([...pool, leg("A", "tgt", "BUF", true)], [], isStrong, 2, true), 4);
});

test("strong-leg count: a slip that does not lead with mismatches asks for none", () => {
  assert.equal(minStrong(6, 5, false), 0);
});

test("touchdown sets: a double takes one scorer from each team unless NFL_TD_SAME_TEAM is on", () => {
  const pos = (l: { player: string }) => ({ Back: "RB", Back2: "RB", Wide: "WR", Qb: "QB" })[l.player] ?? "WR";
  const same = [leg("Back", "atd", "JAX"), leg("Wide", "atd", "JAX")];
  const split = [leg("Back", "atd", "JAX"), leg("Wide", "atd", "PIT")];
  assert.equal(tdSetOk(split, pos, false), true);
  assert.equal(tdSetOk(same, pos, false), false);
  assert.equal(tdSetOk(same, pos, true), true);
  // the setting never lets two backs of one team share a slip
  assert.equal(tdSetOk([leg("Back", "atd", "JAX"), leg("Back2", "atd", "JAX")], pos, true), false);
  // three scorers: one back and up to three pass-catchers a team, with or without the setting
  assert.equal(tdSetOk([leg("Back", "atd", "JAX"), leg("Wide", "atd", "JAX"), leg("W2", "atd", "JAX")], pos, false), true);
});

test("returning players: a slip that carries one says so, and no other slip does", () => {
  const r = new Set(["Bhayshul Tuten", "Brenton Strange"]);
  assert.equal(returningNote([leg("Someone", "rec")], r), "");
  assert.equal(returningNote([leg("Someone", "rec")], new Set()), "");
  const one = returningNote([leg("Bhayshul Tuten", "atd"), leg("Bhayshul Tuten", "rush_yds"), leg("Someone", "rec")], r);
  assert.ok(one.startsWith("Returning players: Bhayshul Tuten is on this slip on the owner's read."));
  assert.ok(one.includes("him as a single") && one.includes("his chance is"));
  const two = returningNote([leg("Bhayshul Tuten", "atd"), leg("Brenton Strange", "rec")], r);
  assert.ok(two.startsWith("Returning players: Bhayshul Tuten, Brenton Strange are on this slip"));
  assert.ok(two.includes("them as singles") && two.includes("their chances are"));
});

test("same-team note: only on a slip whose two touchdown scorers are teammates", () => {
  assert.equal(sameTeamNote([leg("A", "atd", "JAX"), leg("B", "atd", "PIT")]), "");
  assert.equal(sameTeamNote([leg("A", "atd", "JAX"), leg("B", "rec", "JAX")]), "");
  assert.ok(sameTeamNote([leg("A", "atd", "JAX"), leg("B", "atd", "JAX"), leg("C", "rec", "PIT")]).startsWith("Both touchdown scorers are from JAX"));
});
