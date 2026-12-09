/* A game that has started (9 December 2026). A slip locks at its first start. The NBA and NHL engines keep a started
   game's slips in their output as issued, so the page still shows them. They read as started, and they are no longer
   picks to place or to size a stake for. */

export type StartFlags = { started?: boolean; locked?: boolean };

/** The engine's own word that a game has started. The NBA engine marks a game it kept on a re-run `started` and
    `locked` (`kept_games` in model/nba/run_slate.py). */
export const flaggedStarted = (g: StartFlags): boolean => !!g.started || !!g.locked;

/** A game or slip has started when the engine says so, or when its start has passed on the reader's clock. `now` is 0
    where there is no clock (the server's copy of the page), and then only the engine's own flags count. */
export function hasStarted(g: StartFlags, startUtc: string | null | undefined, now: number): boolean {
  if (flaggedStarted(g)) return true;
  if (!(now > 0) || !startUtc) return false;
  const t = Date.parse(startUtc);
  return Number.isFinite(t) && t <= now;
}
