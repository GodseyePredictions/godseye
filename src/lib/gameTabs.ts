/* Slips by game (owner, 1 December 2026): on the NBA and NHL sides each game has its own tab, and the core card,
   one 4-leg per game, comes first. A game's tab has its own address, "<view>.<game id>" in the page's hash, so
   links and the back button work. */

/** "sgp.401910063" is the sgp view opened on that game; "sgp" alone is the view's first tab (the core card). */
export function splitView(hash: string): { view: string; game: string | null } {
  const i = hash.indexOf(".");
  return i < 0 ? { view: hash, game: null } : { view: hash.slice(0, i), game: hash.slice(i + 1) || null };
}

export type Tiers<T> = { core: T | null; next: T[]; rest: T[] };

/** A game's slips in the order they are shown.
    `core`: the highest-chance slip among `coreKinds` (the game's 4-leg), or null when none was issued.
    `next`: the other slips whose kind is in `nextKinds`, in that order.
    `rest`: every other slip, in the order of `restKinds`; kinds not named keep their issued order at the end. */
export function tierSlips<T>(
  slips: T[],
  kindOf: (t: T) => string,
  chanceOf: (t: T) => number,
  coreKinds: string[],
  nextKinds: string[],
  restKinds: string[] = [],
): Tiers<T> {
  const cores = slips.filter((t) => coreKinds.includes(kindOf(t)));
  const core = cores.length ? cores.reduce((a, b) => (chanceOf(b) > chanceOf(a) ? b : a)) : null;
  const others = slips.filter((t) => t !== core);
  const byOrder = (order: string[]) => (a: T, b: T) => order.indexOf(kindOf(a)) - order.indexOf(kindOf(b));
  const next = others.filter((t) => nextKinds.includes(kindOf(t))).sort(byOrder(nextKinds));
  const left = others.filter((t) => !nextKinds.includes(kindOf(t)));
  const rest = [
    ...left.filter((t) => restKinds.includes(kindOf(t))).sort(byOrder(restKinds)),
    ...left.filter((t) => !restKinds.includes(kindOf(t))),
  ];
  return { core, next, rest };
}

/** The games either side of the open one, for the links under a game's slips. */
export function neighbours<G extends { id: string }>(games: G[], id: string): { prev: G | null; next: G | null } {
  const i = games.findIndex((g) => g.id === id);
  return i < 0 ? { prev: null, next: null } : { prev: games[i - 1] ?? null, next: games[i + 1] ?? null };
}
