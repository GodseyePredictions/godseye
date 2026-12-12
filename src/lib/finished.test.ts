import { test } from "node:test";
import assert from "node:assert/strict";
import { FINISHED_AFTER_HOURS, liveJson, nflDayEnd, slateFinished } from "./finished.ts";

const at = (iso: string) => Date.parse(iso);

test("slateFinished: only when every game started 12 hours or more ago", () => {
  assert.equal(FINISHED_AFTER_HOURS, 12);
  const night = ["2026-12-12T00:00:00Z", "2026-12-12T03:00:00Z"];
  assert.equal(slateFinished(night, at("2026-12-12T14:59:00Z")), false); // the late game is inside the 12 hours
  assert.equal(slateFinished(night, at("2026-12-12T15:00:00Z")), true);
  assert.equal(slateFinished(night, at("2026-12-11T23:00:00Z")), false); // not started
});

test("slateFinished: an empty slate, an unreadable start or no clock keeps the slate", () => {
  assert.equal(slateFinished([], at("2026-12-12T15:00:00Z")), false);
  assert.equal(slateFinished(["2026-12-12T00:00:00Z", null], at("2026-12-13T15:00:00Z")), false);
  assert.equal(slateFinished(["not a time"], at("2026-12-13T15:00:00Z")), false);
  assert.equal(slateFinished(["2026-12-12T00:00:00Z"], 0), false);
});

test("nflDayEnd: the end of the day in Eastern time, at the latest", () => {
  assert.equal(nflDayEnd("2026-12-10"), "2026-12-11T05:00:00.000Z");
  assert.equal(nflDayEnd("Thursday"), null);
  assert.equal(nflDayEnd(undefined), null);
});

test("liveJson: last night's NBA slate leaves the page the next day, whole", () => {
  const nba = { run_at: "2026-12-12T00:21:22+00:00", n_sims: 10000, book: "draftkings", games: [{ id: "1", tip_utc: "2026-12-12T01:00:00+00:00", tickets: [{}] }], value_locks: [{}], multi: [] };
  assert.equal(liveJson("nba_site.json", nba, at("2026-12-12T12:59:00Z")), nba); // still inside the 12 hours: untouched
  const off = liveJson("nba_site.json", nba, at("2026-12-12T17:00:00Z")) as Record<string, unknown>;
  assert.deepEqual(off.games, []);
  assert.deepEqual(off.value_locks, []);
  assert.equal(off.finished, true);
  assert.equal(off.run_at, nba.run_at);
  assert.equal(nba.games.length, 1); // the engine's own data is not changed
});

test("liveJson: a finished NHL slate keeps its Cashed slips and drops every slip list", () => {
  const nhl = {
    date: "2026-12-11", games: [{ id: "g", start_utc: "2026-12-12T00:00:00Z" }, { id: "h", start_utc: "2026-12-12T03:30:00Z" }],
    multi: [{}], multi_notes: ["n"], points_parlays: [{}], scorer_board: [{}], skipped: ["x"], cashed: [{ id: "c" }],
  };
  assert.equal(liveJson("nhl_site.json", nhl, at("2026-12-12T15:00:00Z")), nhl); // the late game started 11.5 hours ago
  const off = liveJson("nhl_site.json", nhl, at("2026-12-12T15:30:00Z")) as Record<string, unknown>;
  for (const k of ["games", "multi", "multi_notes", "points_parlays", "scorer_board", "skipped"]) assert.deepEqual(off[k], [], k);
  assert.deepEqual(off.cashed, [{ id: "c" }]);
  assert.equal(off.finished, true);
});

test("liveJson: Thursday night's NFL slips leave at noon Eastern on Friday", () => {
  const nfl = { made_at: "2026-12-11T00:42:50.757Z", rules: ["r"], games: [{ game_id: "2026_14_MIN_NE", day: "2026-12-10" }], combos: [], cross: [], cross_notes: ["c"], algo: [], weather: [] };
  assert.equal(liveJson("nfl_today.json", nfl, at("2026-12-11T16:59:00Z")), nfl);
  const off = liveJson("nfl_today.json", nfl, at("2026-12-11T17:00:00Z")) as Record<string, unknown>;
  assert.deepEqual(off.games, []);
  assert.deepEqual(off.cross_notes, []);
  assert.deepEqual(off.rules, ["r"]);
});

test("liveJson: a slate still to start, another file, or a file with no games passes through", () => {
  const open = { games: [{ start_utc: "2026-12-12T18:00:00Z" }], multi: [{}] };
  assert.equal(liveJson("nhl_site.json", open, at("2026-12-12T17:00:00Z")), open);
  const other = { days: [{ date: "2026-12-04" }] };
  assert.equal(liveJson("soccer_other.json", other, at("2026-12-12T17:00:00Z")), other);
  const none = { games: [], multi: [] };
  assert.equal(liveJson("nba_site.json", none, at("2026-12-12T17:00:00Z")), none);
});

test("liveJson: the NFL day's touchdown slips leave with its Game Slips, and not before", () => {
  const today = { games: [{ game_id: "2026_14_MIN_NE", day: "2026-12-10" }] };
  const atd = { made_at: "2026-12-11T00:42:51.005Z", games: ["MIN @ NE · Thu 8:15 pm ET"], listings: { source: "DraftKings" }, rules: ["r"], reads: [{}], pool: [{}], left: [{}], slips: [{}] };
  assert.equal(liveJson("nfl_atd_slips.json", atd, at("2026-12-11T16:00:00Z"), today), atd);
  assert.equal(liveJson("nfl_atd_slips.json", atd, at("2026-12-12T16:00:00Z")), atd); // without the day's file nothing is decided
  const off = liveJson("nfl_atd_slips.json", atd, at("2026-12-12T16:00:00Z"), today) as Record<string, unknown>;
  for (const k of ["games", "rules", "reads", "pool", "left", "slips"]) assert.deepEqual(off[k], [], k);
  assert.deepEqual(off.listings, { source: "DraftKings" });
  const week = { games: ["BUF @ KC"], slips: [{}] };
  assert.equal(liveJson("nfl_atd_week.json", week, at("2026-12-12T16:00:00Z"), today), week); // later games: not touched
});

test("liveJson: the cross-sport file drops last night's slips, Algo Picks and ladder options part by part", () => {
  const last = "2026-12-12T00:00:00+00:00", tonight = "2026-12-13T00:00:00+00:00";
  const cross = {
    made_at: "2026-12-11T22:00:00+00:00",
    slips: [
      { id: "old", start_utc: last, parts: [{ start_utc: last }, { start_utc: "2026-12-12T03:00:00+00:00" }] },
      { id: "mixed", start_utc: last, parts: [{ start_utc: last }, { start_utc: tonight }] },
      { id: "new", start_utc: tonight, parts: [{ start_utc: tonight }] },
      { id: "noparts", start_utc: last, parts: [] },
    ],
    notes: ["n"],
    algo: {
      NBA: { tiers: [150], labels: ["+150"], first: last, early_until: last, windows: [{}], games: [{ id: "1", start_utc: last }], scopes: [{}], lines_notes: ["x"] },
      NHL: { tiers: [150], labels: ["+150"], first: tonight, early_until: tonight, windows: [{}], games: [{ id: "2", start_utc: last }, { id: "3", start_utc: tonight }], scopes: [{}], lines_notes: [] },
    },
    ladder: { date: "2026-12-11", plan: {}, sports: [
      { sport: "NBA", games: ["SA @ BOS"], options: [{ id: "a", start_utc: last }], next: [{}], notes: [] },
      { sport: "NHL", games: ["MTL @ CBJ"], options: [{ id: "b", start_utc: last }, { id: "c", start_utc: tonight }], next: [{}], notes: [] },
      { sport: "NFL", games: [], options: [], next: [], notes: ["No NFL game tonight that has not started."] },
    ] },
  };
  assert.equal(liveJson("cross_sport.json", cross, at("2026-12-12T11:00:00Z")), cross); // inside the 12 hours: untouched
  const off = liveJson("cross_sport.json", cross, at("2026-12-12T16:00:00Z")) as typeof cross;
  assert.deepEqual(off.slips.map((s) => s.id), ["mixed", "new"]);
  assert.deepEqual(off.algo.NBA.games, []);
  assert.deepEqual(off.algo.NBA.scopes, []);
  assert.equal(off.algo.NBA.first, null);
  assert.deepEqual(off.algo.NBA.tiers, [150]);
  assert.equal(off.algo.NHL, cross.algo.NHL); // a game still to start: the board stays whole
  assert.deepEqual(off.ladder.sports[0], { sport: "NBA", games: [], options: [], next: [], notes: ["No NBA game tonight that has not started."] });
  assert.equal(off.ladder.sports[1], cross.ladder.sports[1]);
  assert.equal(off.ladder.sports[2], cross.ladder.sports[2]); // no option: nothing to decide
  assert.equal(cross.slips.length, 4); // the builder's own file is not changed
});

test("liveJson: a soccer day leaves the round once every match on it kicked off 12 hours or more ago", () => {
  const round = {
    made_at: "2026-12-12T19:12:59+00:00",
    days: [
      { date: "2026-12-09", competition: "Champions League", games: [{ id: 1, start_utc: "2026-12-09T17:45Z" }, { id: 2, start_utc: "2026-12-09T20:00Z" }], parlays: [{}] },
      { date: "2026-12-12", competition: null, games: [{ id: 3, start_utc: "2026-12-12T13:00Z" }, { id: 4, start_utc: "2026-12-12T20:00Z" }], parlays: [{}] },
    ],
  };
  const sat = liveJson("soccer_round.json", round, at("2026-12-12T19:30:00Z")) as typeof round;
  assert.deepEqual(sat.days.map((d) => d.date), ["2026-12-12"]); // the day in play stays whole, started matches and all
  assert.equal(sat.days[0], round.days[1]);
  assert.deepEqual((liveJson("soccer_round.json", round, at("2026-12-13T07:59:00Z")) as typeof round).days.map((d) => d.date), ["2026-12-12"]);
  assert.deepEqual((liveJson("soccer_round.json", round, at("2026-12-13T08:00:00Z")) as typeof round).days, []);
  const open = { days: [{ date: "2026-12-12", games: [{ id: 4, start_utc: "2026-12-12T20:00Z" }] }] };
  assert.equal(liveJson("soccer_round.json", open, at("2026-12-12T19:30:00Z")), open); // nothing to take off: untouched
  assert.equal(round.days.length, 2); // the engine's own file keeps every day
});

test("liveJson: the soccer day the page falls back to empties once it is finished", () => {
  const site = {
    date: "2026-12-12", made_at: "2026-12-12T19:12:59+00:00", status: "final", sims: 20000,
    games: [{ id: 3, start_utc: "2026-12-12T13:00Z" }, { id: 4, start_utc: "2026-12-12T20:00Z" }],
    multi: [{}], parlays: [{}], parlay_notes: ["n"], notes: ["n"], skipped: ["s"], locks: { legs: [{}] }, asked: { sections: [{}] }, cashed: [],
  };
  assert.equal(liveJson("soccer_site.json", site, at("2026-12-13T07:00:00Z")), site);
  const off = liveJson("soccer_site.json", site, at("2026-12-13T08:00:00Z")) as Record<string, unknown>;
  for (const k of ["games", "multi", "parlays", "parlay_notes", "notes", "skipped"]) assert.deepEqual(off[k], [], k);
  assert.equal(off.locks, null);
  assert.equal(off.asked, null);
  assert.equal(off.finished, true);
  assert.equal(off.date, "2026-12-12");
});
