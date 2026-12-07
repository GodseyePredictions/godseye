/* GodsEye intel for one NFL game (owner, 7 December 2026): the algorithm's read of the game, results only. It is
   shown first on the game's tab on Game Slips, before any pick. The file (model/output/nfl_intel.json) holds
   verdicts, marks and what they mean for each offensive player, never a metric value: the full sheet with the
   metrics is private. The public build refuses the file if it shows one (`metricsShown` in src/lib/public-build.ts). */
import type { MouseEvent } from "react";
import raw from "../../model/output/nfl_intel.json";
import { Slip } from "@/components/Slip";

type Line = { text: string; sub?: string; value?: string };
type Card = { title: string; lines: Line[]; note?: string };
type Sheet = { game_id: string; game: string; title: string; as_of: string; cards: Card[]; closing?: string };
const I = raw as unknown as { made_at: string; games: Sheet[] };

/** The games that have an intel sheet, for a link from the core page. */
export const intelGames = (): { id: string; game: string; title: string }[] => I.games.map((g) => ({ id: g.game_id, game: g.game, title: g.title }));

// The address bar holds the console's view, so the picks are reached by scrolling, not by a link.
const toPicks = (e: MouseEvent<HTMLElement>) => {
  let el = e.currentTarget.closest(".panel")?.nextElementSibling;
  while (el && !el.classList.contains("panel")) el = el.nextElementSibling;
  el?.scrollIntoView({ block: "start", behavior: "smooth" });
};

export function NflIntel({ gameId }: { gameId: string }) {
  const s = I.games.find((g) => g.game_id === gameId);
  if (!s) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{s.game}: GodsEye intel</h2>
          <p className="sub">
            {s.title}. The algorithm&apos;s read of the game, before the picks: who has the edge in each matchup and what it means for every offensive player.{" "}
            {s.as_of}
          </p>
          <div className="gstep">
            <button type="button" className="btn sm primary" onClick={toPicks}>
              Skip to the picks ↓
            </button>
          </div>
        </div>
      </div>
      <div className="gs-slips ge-set">
        {s.cards.map((c) => (
          <Slip
            key={c.title}
            plain
            badge="GodsEye intel"
            title={c.title}
            legs={c.lines.map((l) => ({ text: l.text, sub: l.sub, value: l.value, state: l.value === "Strong" ? ("in" as const) : undefined }))}
            note={c.note}
          />
        ))}
      </div>
      {s.closing && <p className="sub">{s.closing}</p>}
    </section>
  );
}
