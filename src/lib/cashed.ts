/**
 * What a winning slip returns on a wager at the slip's American odds (stake included), and the example wager each
 * cashed slip is shown at. Used by the Cashed slips tabs of every sport.
 */
import { toDecimal } from "./odds.ts";

/** Every cashed slip is shown with a "Wager": a random amount in this range, in dollars (owner, 27 and
 *  30 November 2026; $30 to $250 from 21 December 2026; $50 to $250 for the NBA and NHL
 *  since 23 December 2026: "Scatter the wagers from 50$ to 250$ for cashed nhl and nba slips"). No bet was placed; each Cashed slips tab says so. */
export const CASHED_WAGER_RANGE: [number, number] = [50, 250];

/** A slip's example wager: random within the range, and always the same for the same slip, so a tab's totals do
 *  not move from one build to the next. */
export function cashedWager(seed: string, range: [number, number] = CASHED_WAGER_RANGE): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const [lo, hi] = range;
  return lo + ((h >>> 0) % (hi - lo + 1));
}

export function cashedReturn(wager: number, american: number | null | undefined): number | null {
  if (american == null || !Number.isFinite(american) || Math.abs(american) < 100 || !(wager > 0)) return null;
  return Math.round(wager * toDecimal(american) * 100) / 100;
}

export const dollars = (x: number) => `$${x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
