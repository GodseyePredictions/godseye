import type { MouseEvent } from "react";
import { neighbours } from "@/lib/gameTabs";

/* The tab bar on a sport's slips view (owner, 1 December 2026): "Core card" first, then one tab per game.
   The tabs are links ("#<view>" and "#<view>.<game id>"), so every game's tab has its own address. They wrap,
   so every game shows without sideways scrolling. Shared by the NBA, NHL and soccer consoles.
   `core` is the core card's address when it is not the view's own: the soccer page shows one day of a round at a
   time, and its core card carries the day ("<view>.<YYYY-MM-DD>"). */

export type GameTab = { id: string; label: string; sub: string };

export function GameTabs({ base, core = base, current, coreSub, games, showCore = true }: { base: string; core?: string; current: string | null; coreSub: string; games: GameTab[]; showCore?: boolean }) {
  return (
    <nav className="gtabs" aria-label="Games">
      {/* a view with no core card (the NBA builder) lists the games only */}
      {showCore && (
        <a className="gchip" href={`#${core}`} aria-current={current === null ? "page" : undefined}>
          <b>Core card</b>
          <small>{coreSub}</small>
        </a>
      )}
      {games.map((g) => (
        <a className="gchip" href={`#${base}.${g.id}`} aria-current={current === g.id ? "page" : undefined} key={g.id}>
          <b>{g.label}</b>
          <small>{g.sub}</small>
        </a>
      ))}
    </nav>
  );
}

/** Under a game's slips: the game before, the core card, the game after. */
export function GameStep({ base, core = base, current, games }: { base: string; core?: string; current: string; games: GameTab[] }) {
  const { prev, next } = neighbours(games, current);
  // The next view replaces this one in place, so the reader is taken back up to the games' tab bar.
  const toTabs = (e: MouseEvent<HTMLElement>) => {
    const bar = e.currentTarget.closest(".wrap")?.querySelector('.gtabs[aria-label="Games"]')?.closest(".panel");
    setTimeout(() => bar?.scrollIntoView({ block: "start" }), 0);
  };
  return (
    <nav className="gstep" aria-label="Other games">
      {prev ? (
        <a className="btn sm" href={`#${base}.${prev.id}`} onClick={toTabs}>
          ← {prev.label}
        </a>
      ) : (
        <span />
      )}
      <a className="btn sm" href={`#${core}`} onClick={toTabs}>
        Core card
      </a>
      {next ? (
        <a className="btn sm" href={`#${base}.${next.id}`} onClick={toTabs}>
          {next.label} →
        </a>
      ) : (
        <span />
      )}
    </nav>
  );
}
