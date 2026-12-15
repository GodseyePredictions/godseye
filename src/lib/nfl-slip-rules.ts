// Slip rules of the NFL day's builder (scripts/nfl-today.ts) that are switched by an on-request setting, kept here so
// they can be tested: the strong-leg count (NFL_TD_LEAD_FIT), two scorers from one team (NFL_TD_SAME_TEAM) and the
// returning-players note (NFL_RETURNING). They rate nothing: every chance is the algorithm's.

type Leg = { player: string; team?: string; market: string };

/** How many strong legs a slip is asked to lead with: half its legs, or every strong leg there is when there are fewer. */
export const minStrong = (n: number, strongHere: number, lead = true) => (lead ? Math.min(Math.ceil(n / 2), strongHere) : 0);

/** The strong legs counted for a slip. Standing rule: every strong leg in the pool. With `fit` (NFL_TD_LEAD_FIT): only the ones
 * the slip can carry, since a player carries at most `maxPerPlayer` legs and a fixed leg of his (a touchdown) takes one place. */
export function strongCount<L extends Leg>(pool: L[], fixed: L[], isStrong: (l: L) => boolean, maxPerPlayer: number, fit: boolean): number {
  const strong = pool.filter(isStrong);
  if (!fit) return strong.length;
  return [...new Set(strong.map((l) => l.player))].reduce(
    (t, pl) => t + Math.min(strong.filter((l) => l.player === pl).length, Math.max(0, maxPerPlayer - fixed.filter((l) => l.player === pl).length)), 0);
}

/** Touchdown scorers who may share a slip: one back, one quarterback and three pass-catchers a team; a double takes one scorer
 * from each team unless `sameTeam` (NFL_TD_SAME_TEAM) is on. */
export function tdSetOk<L extends Leg>(set: L[], posOf: (l: L) => string, sameTeam: boolean): boolean {
  const teams = new Map<string, L[]>();
  for (const l of set) teams.set(l.team as string, [...(teams.get(l.team as string) ?? []), l]);
  if (set.length === 2 && teams.size < 2 && !sameTeam) return false;
  return [...teams.values()].every((t) => t.filter((l) => posOf(l) === "RB").length <= 1 && t.filter((l) => posOf(l) === "QB").length <= 1 && t.filter((l) => !["RB", "QB"].includes(posOf(l))).length <= 3);
}

/** The note on a slip that carries a player whose single-only hold the owner lifted (NFL_RETURNING). */
export function returningNote(legs: Leg[], returning: Set<string>): string {
  const n = [...new Set(legs.map((l) => l.player).filter((x) => returning.has(x)))];
  return n.length ? `Returning players: ${n.join(", ")} ${n.length > 1 ? "are" : "is"} on this slip on the owner's read. The algorithm played ${n.length > 1 ? "them as singles" : "him as a single"} only this week, and ${n.length > 1 ? "their chances are" : "his chance is"} rated on ${n.length > 1 ? "their" : "his"} usual role.` : "";
}

/** The note on a slip whose two touchdown scorers are teammates. */
export function sameTeamNote(legs: Leg[]): string {
  const td = legs.filter((l) => l.market === "atd");
  return td.length === 2 && td[0].team === td[1].team ? `Both touchdown scorers are from ${td[0].team}, built on the owner's request: the standing rule takes one scorer from each team. Teammates share the same touchdowns, and the chance shown accounts for that.` : "";
}
