/* The NFL game intel sheet (model/output/nfl_intel.json; owner, 7 December 2026) is one sheet of titles and
   headlines. On a wide screen its sections sit in two columns; this says which sections go in which. */

/** The sheet's sections in two columns of about the same length, in reading order: down the first, then the second. */
export function intelColumns<T extends { lines: unknown[] }>(sections: T[]): [T[], T[]] {
  // a section's length is its headlines plus room for its title
  const size = (x: T) => x.lines.length + 1.4;
  const half = sections.reduce((n, x) => n + size(x), 0) / 2;
  const left: T[] = [], right: T[] = [];
  let seen = 0;
  for (const x of sections) {
    (seen < half ? left : right).push(x);
    seen += size(x);
  }
  return [left, right];
}
