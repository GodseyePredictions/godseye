/* The soccer round by day (4 December 2026). A league round runs over several days, so the soccer engine writes one
   slate for each day of it (model/soccer/output/soccer_round.json, "days") and the soccer page shows one day at a time.
   The day in view has its own address, "<view>.<YYYY-MM-DD>" in the page's hash, beside a match's "<view>.<match id>",
   so links and the back button work. */

export type DaySlate = { date: string; games: { id: string | number; start_utc: string }[] };

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The round's days in date order. When no round is written, the single day's slate is the round. */
export function roundDays<S extends DaySlate>(round: { days?: S[] | null } | null | undefined, single: S): S[] {
  const days = (round?.days ?? []).filter((d) => d && ISO_DAY.test(d.date) && Array.isArray(d.games));
  return days.length ? [...days].sort((a, b) => a.date.localeCompare(b.date)) : [single];
}

/** The day the page opens on: the first with a match still to kick off, or the last day once every match has started. */
export function openDay<S extends DaySlate>(days: S[], now: number): S {
  return days.find((d) => d.games.some((g) => Date.parse(g.start_utc) > now)) ?? days[days.length - 1];
}

/** What follows the view in the hash: a day, or a match (which is shown on its own day). Anything else opens the page's
    day, with no match open. */
export function dayInView<S extends DaySlate>(days: S[], token: string | null, now: number): { day: S; game: string | null } {
  if (token) {
    const named = days.find((d) => d.date === token);
    if (named) return { day: named, game: null };
    const holds = days.find((d) => d.games.some((g) => String(g.id) === token));
    if (holds) return { day: holds, game: token };
  }
  return { day: openDay(days, now), game: null };
}

/** "2026-12-05" is "Sat 5 Dec". The date is the slate's own day, read as written and moved to no time zone. */
export function dayLabel(date: string): string {
  const [y, m, d] = date.split("-").map(Number);
  return `${WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]} ${d} ${MONTHS[m - 1]}`;
}

/** The leagues with a match on the day, in the order they first appear: "Bundesliga, Serie A and La Liga". */
export function leagueList(games: { league?: string | null }[]): string {
  const names = [...new Set(games.map((g) => g.league).filter((l): l is string => !!l))];
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** A match has kicked off when the engine says so, or when its start has passed on the reader's clock. `now` is 0
    where there is no clock (the server's copy of the page), and then only the engine's own flag counts. */
export function kickedOff(g: { started?: boolean; start_utc: string }, now: number): boolean {
  return !!g.started || (now > 0 && Date.parse(g.start_utc) <= now);
}
