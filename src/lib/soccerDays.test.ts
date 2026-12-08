import { test } from "node:test";
import assert from "node:assert/strict";
import { dayInView, dayLabel, kickedOff, leagueList, openDay, roundDays } from "./soccerDays.ts";

const fri = { date: "2026-12-04", games: [{ id: "espn:1", start_utc: "2026-12-04T19:30Z" }, { id: "espn:2", start_utc: "2026-12-04T20:00Z" }] };
const sat = { date: "2026-12-05", games: [{ id: "espn:3", start_utc: "2026-12-05T12:30Z" }, { id: "espn:4", start_utc: "2026-12-05T20:00Z" }] };
const sun = { date: "2026-12-06", games: [{ id: "espn:5", start_utc: "2026-12-06T14:00Z" }] };
const days = [fri, sat, sun];
const at = (iso: string) => Date.parse(iso);

test("roundDays: the round's days in date order", () => {
  assert.deepEqual(roundDays({ days: [sun, fri, sat] }, fri), [fri, sat, sun]);
});

test("roundDays: with no round written, the single day's slate is the round", () => {
  assert.deepEqual(roundDays({ days: [] }, fri), [fri]);
  assert.deepEqual(roundDays({}, fri), [fri]);
  assert.deepEqual(roundDays(null, fri), [fri]);
});

test("roundDays: an entry with no date or no matches list is not a day", () => {
  const broken = [{ date: "Saturday", games: [] }, { date: "2026-12-05" }] as unknown as (typeof fri)[];
  assert.deepEqual(roundDays({ days: [sat, ...broken] }, fri), [sat]);
  assert.deepEqual(roundDays({ days: broken }, fri), [fri]);
});

test("openDay: the first day with a match still to kick off", () => {
  assert.equal(openDay(days, at("2026-12-04T05:00Z")), fri);
  assert.equal(openDay(days, at("2026-12-04T19:45Z")), fri); // one Friday match has started, one has not
  assert.equal(openDay(days, at("2026-12-04T20:00Z")), sat); // a match kicking off this minute has started
  assert.equal(openDay(days, at("2026-12-05T21:00Z")), sun);
});

test("openDay: once every match has started, the last day", () => {
  assert.equal(openDay(days, at("2026-12-07T09:00Z")), sun);
  assert.equal(openDay([fri], at("2026-12-09T09:00Z")), fri);
});

test("dayInView: a date after the view opens that day with no match open", () => {
  assert.deepEqual(dayInView(days, "2026-12-06", at("2026-12-04T05:00Z")), { day: sun, game: null });
});

test("dayInView: a match is shown on its own day, whatever day the page would open on", () => {
  assert.deepEqual(dayInView(days, "espn:4", at("2026-12-04T05:00Z")), { day: sat, game: "espn:4" });
  assert.deepEqual(dayInView(days, "espn:1", at("2026-12-06T05:00Z")), { day: fri, game: "espn:1" });
});

test("dayInView: nothing, a date outside the round or an unknown match opens the page's day", () => {
  const now = at("2026-12-05T13:00Z");
  assert.deepEqual(dayInView(days, null, now), { day: sat, game: null });
  assert.deepEqual(dayInView(days, "2026-12-09", now), { day: sat, game: null });
  assert.deepEqual(dayInView(days, "espn:99", now), { day: sat, game: null });
});

test("dayInView: match ids written as numbers are matched as text", () => {
  const numbered = [{ date: "2026-12-04", games: [{ id: 401882698, start_utc: "2026-12-04T19:30Z" }] }];
  assert.deepEqual(dayInView(numbered, "401882698", at("2026-12-04T05:00Z")), { day: numbered[0], game: "401882698" });
});

test("dayLabel: the slate's own day, in no time zone", () => {
  assert.equal(dayLabel("2026-12-04"), "Fri 4 Dec");
  assert.equal(dayLabel("2026-12-05"), "Sat 5 Dec");
  assert.equal(dayLabel("2027-01-01"), "Fri 1 Jan");
});

test("leagueList: the leagues on the day, each once, in the order they first appear", () => {
  const g = (league?: string | null) => ({ league });
  assert.equal(leagueList([g("Bundesliga"), g("Ligue 1"), g("Serie A"), g("Bundesliga"), g("La Liga")]), "Bundesliga, Ligue 1, Serie A and La Liga");
  assert.equal(leagueList([g("Premier League"), g("La Liga")]), "Premier League and La Liga");
  assert.equal(leagueList([g("Serie A"), g("Serie A")]), "Serie A");
  assert.equal(leagueList([g(null), g()]), "");
});

test("kickedOff: by the engine's flag, or by the clock once the start has passed", () => {
  const g = { start_utc: "2026-12-04T19:30Z" };
  assert.equal(kickedOff(g, at("2026-12-04T19:29Z")), false);
  assert.equal(kickedOff(g, at("2026-12-04T19:30Z")), true);
  assert.equal(kickedOff(g, at("2026-12-04T21:00Z")), true);
  assert.equal(kickedOff({ ...g, started: true }, at("2026-12-04T10:00Z")), true);
});

test("kickedOff: with no clock only the engine's flag counts", () => {
  assert.equal(kickedOff({ start_utc: "2020-01-01T00:00Z" }, 0), false);
  assert.equal(kickedOff({ start_utc: "2020-01-01T00:00Z", started: true }, 0), true);
});
