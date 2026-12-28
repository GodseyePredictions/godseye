/* A finished slate leaves the live views (owner, 12 December 2026: "Delete yesterdays games it's getting confusing").
   Each engine's site file holds its last slate until its next run, so the morning after a slate the page still showed
   last night's games beside today's. The public build leaves a slate off the live views once every game in it started
   12 hours or more before the build (the ladder page keeps a locked option for the same 12 hours).

   Nothing is deleted from the repository: the engine's own file, its ledger and the Cashed slips tab are untouched.
   A slate with a game still inside the 12 hours stays whole, so a night is never shown in part. */

type Json = null | boolean | number | string | Json[] | { [k: string]: Json };
type Doc = { [k: string]: Json };

export const FINISHED_AFTER_HOURS = 12;
const HOUR = 3_600_000;

/** Whether a slate is finished: it has a game, and every game's start is known and 12 hours or more before `now`.
    A start that cannot be read keeps the slate on the page. */
export function slateFinished(starts: (string | null | undefined)[], now: number): boolean {
  if (!starts.length || !(now > 0)) return false;
  return starts.every((s) => {
    const t = s ? Date.parse(s) : NaN;
    return Number.isFinite(t) && now - t >= FINISHED_AFTER_HOURS * HOUR;
  });
}

/** The latest an NFL game of `day` can kick off. The day's slips carry the day and a kick-off in words, not a UTC
    start, so the day is counted to its end in Eastern time: 05:00 UTC the next day at the latest. */
export function nflDayEnd(day: unknown): string | null {
  if (typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
  return new Date(Date.parse(`${day}T00:00:00Z`) + 29 * HOUR).toISOString();
}

/** What a finished slate takes off the page with it: its games and every slip, pick and note made from them. Anything
    not listed stays (the NHL file's `cashed` showcase, the run's own date). */
const SLATE_KEYS: Record<string, string[]> = {
  "nba_site.json": ["games", "value_locks", "multi"],
  "nhl_site.json": [
    "games", "multi", "multi_notes", "moneyline_parlays", "moneyline_parlay_notes", "game_line_slips", "game_line_notes",
    "points_parlays", "points_parlay_notes", "scorer_board", "skipped",
  ],
  "nfl_today.json": ["games", "combos", "cross", "cross_notes", "cross_early", "cross_early_notes", "algo", "algo_notes", "weather", "weather_notes"],
  // the soccer day the page falls back to when the round holds no day
  "soccer_site.json": ["games", "multi", "parlays", "parlay_notes", "notes", "skipped", "unrated"],
};
/** What a finished soccer day's slate holds beside its lists: the Algo Locks board and the slips asked for by name. */
const SOCCER_BLOCKS = ["locks", "asked"];

/** The NFL day's touchdown slips are built in the same run as its Game Slips and carry no day of their own, so they
    leave the page with them. The week's read and the carry-over slips are for later games and are not touched. */
const WITH_NFL_TODAY: Record<string, string[]> = {
  "nfl_atd_slips.json": ["games", "anchor", "stopped", "reads", "rules", "perGame", "lotto", "pool", "left", "slips", "locked"],
  "nfl_atd_slips_early.json": ["games", "anchor", "stopped", "reads", "rules", "perGame", "lotto", "pool", "left", "slips", "locked"],
};

const starts = (name: string, games: Doc[]): (string | null)[] =>
  games.map((g) => (name === "nba_site.json" ? g.tip_utc : name === "nfl_today.json" ? nflDayEnd(g.day) : g.start_utc) as string | null);

const isDoc = (x: Json | undefined): x is Doc => !!x && typeof x === "object" && !Array.isArray(x);
const emptied = (d: Doc, keys: string[], blocks: string[] = []): Doc => {
  const out: Doc = { ...d, finished: true };
  for (const k of keys) if (Array.isArray(d[k])) out[k] = [];
  for (const k of blocks) if (k in d) out[k] = null;
  return out;
};

/** The soccer round by day (owner, 12 December 2026, asked whether the old soccer days should come off the page as
    well: "Whatever you recommend"). A day leaves the page once every match on it kicked off 12 hours or more ago;
    the days still open, or inside the 12 hours, stay whole. The round file in the repository keeps every day. */
function liveRound(d: Doc, now: number): Doc {
  if (!Array.isArray(d.days)) return d;
  const days = (d.days as Doc[]).filter((day) => !(isDoc(day) && slateFinished((Array.isArray(day.games) ? (day.games as Doc[]) : []).map((g) => g.start_utc as string | null), now)));
  return days.length === d.days.length ? d : { ...d, days };
}

/** Whether a slate file's own slate is finished at `now`. */
export function fileFinished(name: string, data: Json, now: number): boolean {
  if (!SLATE_KEYS[name] || !isDoc(data)) return false;
  const games = Array.isArray(data.games) ? (data.games as Doc[]) : [];
  return slateFinished(starts(name, games), now);
}

/** The cross-sport file (parlays, Algo Picks, ladder options) is rebuilt with each sport's slate and keeps a locked slip
    as issued, so between a night's end and the next build it still holds last night's. The same 12 hours apply, part
    by part: a slip leaves once every game in it started 12 hours or more ago; a sport's Algo Picks board empties once
    every game on it has; a sport's ladder options leave once each one's first start is 12 hours old, which is the
    ladder's own rule (`show_locked_hours` in model/cross/ladder.py). */
function liveCross(d: Doc, now: number): Doc {
  const over = (xs: Json[]) => slateFinished(xs as (string | null)[], now);
  const list = (x: Json | undefined): Doc[] => (Array.isArray(x) ? (x as Doc[]) : []);
  let changed = false;
  const out: Doc = { ...d };
  const slips = list(d.slips).filter((s) => !over(list(s.parts).length ? list(s.parts).map((p) => p.start_utc) : [s.start_utc]));
  if (slips.length !== list(d.slips).length) (out.slips = slips), (changed = true);
  if (isDoc(d.algo)) {
    const algo: Doc = { ...d.algo };
    for (const [sport, m] of Object.entries(d.algo)) {
      if (!isDoc(m) || !over(list(m.games).map((g) => g.start_utc))) continue;
      algo[sport] = { ...m, first: null, early_until: null, windows: [], games: [], scopes: [], lines_notes: [] };
      changed = true;
    }
    out.algo = algo;
  }
  if (isDoc(d.ladder)) {
    const sports = list(d.ladder.sports).map((sp) => {
      if (!over(list(sp.options).map((o) => o.start_utc))) return sp;
      changed = true;
      return { ...sp, games: [], options: [], next: [], notes: [`No ${sp.sport} game tonight that has not started.`] };
    });
    out.ladder = { ...d.ladder, sports };
  }
  return changed ? out : d;
}

/** A sport's slate file as the live views may show it at `now`: unchanged while the slate is open or inside the 12
    hours, and with its games and slips left off, and `finished` set, once it is over. `nflToday` is the NFL day's
    Game Slips file, which says when the day's touchdown slips leave. Other files pass through. */
export function liveJson(name: string, data: Json, now: number, nflToday?: Json): Json {
  if (!isDoc(data)) return data;
  if (name === "cross_sport.json") return liveCross(data, now);
  if (name === "soccer_round.json") return liveRound(data, now);
  if (SLATE_KEYS[name]) return fileFinished(name, data, now) ? emptied(data, SLATE_KEYS[name], name === "soccer_site.json" ? SOCCER_BLOCKS : []) : data;
  if (WITH_NFL_TODAY[name] && nflToday !== undefined && fileFinished("nfl_today.json", nflToday, now) && (data.games as Json[] | undefined)?.length)
    return emptied(data, WITH_NFL_TODAY[name]);
  return data;
}
