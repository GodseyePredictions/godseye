/* GodsEye intel for one NFL game (owner, 7 December 2026): the algorithm's read of the game, results only. It is
   shown first on the game's tab on Game Slips, before any pick, as one sheet of titles and headlines, white with
   black writing: not as slips (owner, the same evening: "dont make them slips just make it a 1 pager sheet with
   titles and headlines", "please make the background white with black writing").
   The file (model/output/nfl_intel.json) holds verdicts, marks and what they mean for each offensive player, never
   a metric value: the full sheet with the metrics is private. The public build refuses the file if it shows one
   (`metricsShown` in src/lib/public-build.ts). */
import type { MouseEvent } from "react";
import raw from "../../model/output/nfl_intel.json";
import { intelColumns } from "@/lib/nflIntel";

type Line = { label: string; headline: string; tag?: string };
type Section = { title: string; lines: Line[]; note?: string };
type Sheet = { game_id: string; game: string; title: string; when?: string; as_of: string; sections: Section[]; closing?: string };
const I = raw as unknown as { made_at: string; games: Sheet[] };

/** The games that have an intel sheet, for a link from the core page. */
export const intelGames = (): { id: string; game: string; title: string }[] => I.games.map((g) => ({ id: g.game_id, game: g.game, title: g.title }));

// The address bar holds the console's view, so the picks are reached by scrolling, not by a link.
const toPicks = (e: MouseEvent<HTMLElement>) => {
  let el = e.currentTarget.closest(".panel")?.nextElementSibling;
  while (el && !el.classList.contains("panel")) el = el.nextElementSibling;
  el?.scrollIntoView({ block: "start", behavior: "smooth" });
};

/* One column of the sheet. The sheet is white paper with black writing (owner, 7 December 2026), so its titles and
   lines use the Godseye slip's own type (src/styles/slip.css), which is made for that ground. */
function Column({ sections }: { sections: Section[] }) {
  return (
    <div>
      {sections.map((x) => (
        <div key={x.title} style={{ marginBottom: 20 }}>
          <header className="gs-slip-head">
            <h3 className="gs-slip-title">{x.title}</h3>
          </header>
          <ul className="gs-slip-legs">
            {x.lines.map((l) => (
              <li key={l.label} className={l.tag === "Strong" ? "in" : undefined}>
                <span>
                  {l.label}
                  <small>{l.headline}</small>
                </span>
                {l.tag && <span className="num">{l.tag}</span>}
              </li>
            ))}
          </ul>
          {x.note && <p className="gs-slip-note">{x.note}</p>}
        </div>
      ))}
    </div>
  );
}

export function NflIntel({ gameId }: { gameId: string }) {
  const s = I.games.find((g) => g.game_id === gameId);
  if (!s) return null;
  const [left, right] = intelColumns(s.sections);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{s.game}: GodsEye intel</h2>
          <p className="sub">
            {s.title}
            {s.when ? ` · ${s.when}` : ""}. The algorithm&apos;s read of the game, before the picks: who has the edge in each matchup and what it means for every
            offensive player. {s.as_of}
          </p>
          <div className="gstep">
            <button type="button" className="btn sm primary" onClick={toPicks}>
              Skip to the picks ↓
            </button>
          </div>
        </div>
      </div>
      {/* one sheet, not a set of slips */}
      <article className="gs-slip plain">
        <div className="teams" style={{ gap: "0 36px", marginTop: 0 }}>
          <Column sections={left} />
          <Column sections={right} />
        </div>
        {s.closing && <p className="gs-slip-note">{s.closing}</p>}
      </article>
    </section>
  );
}
