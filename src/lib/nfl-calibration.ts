/* NFL self-learning at slip time (owner, 1 December 2026). The correction is fitted in Python from graded slip legs
   (model/nfl/learning/calibrate.py, written to model/nfl/outputs/slip_calibration.json): one shift per market on the
   log-odds scale. Here it is only applied: the corrected chance replaces the raw one for the rung floors and on the
   slip, and the raw chance is kept beside it. No fitting happens in the web code. */

export type Shifts = Record<string, { shift: number; samples: number }>;

/** Move a chance by `shift` on the log-odds scale (the same formula as calibrate.apply in Python). */
export function shiftChance(p: number, shift: number): number {
  if (!shift || p <= 0 || p >= 1) return p;
  return 1 / (1 + Math.exp(-(Math.log(p / (1 - p)) + shift)));
}

/** Apply each market's shift to the legs, in place. A leg keeps its raw chance in `probRaw`. Returns how many moved. */
export function calibrateLegs<T extends { market: string; prob: number; probRaw?: number }>(legs: T[], shifts: Shifts): number {
  let moved = 0;
  for (const l of legs) {
    const raw = l.probRaw ?? l.prob;
    const s = shifts[l.market]?.shift ?? 0;
    l.probRaw = raw;
    l.prob = shiftChance(raw, s);
    if (s) moved++;
  }
  return moved;
}

const NAMES: Record<string, string> = { atd: "anytime TD", rec: "receptions", rec_yds: "receiving yards", rush_yds: "rushing yards", pass_yds: "passing yards", pass_att: "pass attempts", carries: "carries", pass_td: "passing TDs" };
const pct = (p: number) => `${Math.round(p * 100)}%`;

/** One line for a leg's breakdown, or "" when its market has no correction. */
export function legNote(market: string, raw: number, shifts: Shifts): string {
  const c = shifts[market];
  if (!c?.shift) return "";
  return `Self-learning: the algorithm's ${(raw * 100).toFixed(1)}% reads ${(shiftChance(raw, c.shift) * 100).toFixed(1)}% after ${c.samples} graded slip legs in ${NAMES[market] ?? market}.`;
}

/** One line for a slate's notes: what each corrected market's 75% (40% for touchdowns) now reads. */
export function slateNote(shifts: Shifts): string {
  const parts = Object.entries(shifts).filter(([, c]) => c.shift).map(([m, c]) => {
    const at = m === "atd" ? 0.4 : 0.75;
    return `${NAMES[m] ?? m} ${pct(at)} reads ${(shiftChance(at, c.shift) * 100).toFixed(1)}% (${c.samples} graded)`;
  });
  return parts.length
    ? `Self-learning: each market's chances are corrected by what graded slip legs have shown: ${parts.join("; ")}. The shift is shrunk by sample size and capped.`
    : "Self-learning: no market has enough graded slip legs to move yet.";
}
