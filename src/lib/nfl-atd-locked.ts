/** Touchdown slips across games that have locked stay on the Anytime TD tab as issued (owner, 27 December 2026).
    A slip locks at its first kick-off: here, when one of its legs is in a game named as started. A re-run keeps the
    locked slips of the file it replaces; a new day's started games are other games, so nothing carries over. */
export type AtdLeg = { text: string; game_id?: string };
export type AtdSlip = { legs: AtdLeg[]; locked?: boolean; [k: string]: unknown };

const key = (s: AtdSlip) => s.legs.map((l) => l.text).sort().join("|");

export function keepLocked(prev: { slips?: AtdSlip[]; locked?: AtdSlip[] } | null | undefined, started: string[]): AtdSlip[] {
  if (!prev || !started.length) return [];
  const on = new Set(started), seen = new Set<string>(), out: AtdSlip[] = [];
  for (const s of [...(prev.locked ?? []), ...(prev.slips ?? [])]) {
    if (!s.legs?.some((l) => l.game_id && on.has(l.game_id)) || seen.has(key(s))) continue;
    seen.add(key(s));
    out.push({ ...s, locked: true });
  }
  return out;
}
