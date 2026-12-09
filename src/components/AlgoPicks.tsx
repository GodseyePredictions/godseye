"use client";

import { useState } from "react";
import { american, pct } from "@/components/Slip";
import { CrossCard, X, et, type AlgoMeta, type CrossSlip } from "@/components/CrossApp";
import type { GameTab } from "@/components/GameTabs";
import { hasStarted } from "@/lib/started";

/* A sport's Algo Picks (owner, 2 December 2026): "When you click NBA do Algo Picks right at the screen where you can
   see all the other games. Issue Algo Picks but only Cross Game picks from the Algo. Make this a tiered approach. Also
   issue earlier games combined vs the later games combined. +150 +250 +350 +450 +600 +1000."

   The picks are built by `python3 -m cross.build` (model/cross/tiers.py) from the slips and lines that sport's own
   algorithm has issued, at most one part per game. Shared by the NBA and NHL consoles. */

type Sport = "NBA" | "NHL";
const tierSlipsOf = (sport: Sport, scope: string): CrossSlip[] =>
  X.slips.filter((s) => s.kind.startsWith(`${sport.toLowerCase()}-tier-${scope}-`)).sort((a, b) => (a.tier ?? 0) - (b.tier ?? 0));
const linesOf = (sport: Sport): CrossSlip[] =>
  X.slips.filter((s) => s.kind.startsWith(`${sport.toLowerCase()}-lines-`)).sort((a, b) => (a.legs_n ?? 0) - (b.legs_n ?? 0));
const metaOf = (sport: Sport): AlgoMeta | undefined => X.algo?.[sport];

/** Algo Picks a member can size in the bankroll box. A price is filled in only when every part is a single line: a
    part that is a same-game slip is priced by the book at its own same-game price, so the figure here is an estimate.
    A pick that has locked (its first game has started, by the builder's flag or the reader's clock `now`) can no longer
    be placed, so it is not offered. */
export function algoStakePicks(sport: Sport, now = 0) {
  return X.slips
    .filter((s) => s.kind.startsWith(`${sport.toLowerCase()}-tier-`) || s.kind.startsWith(`${sport.toLowerCase()}-lines-`))
    .filter((s) => !hasStarted({ locked: s.locked }, s.start_utc, now))
    .map((s) => ({ id: s.id, label: s.title, chance: s.chance, price: s.parts.every((p) => p.kind === "line") ? s.book_price : null }));
}

function scopeSub(meta: AlgoMeta, key: string): string {
  if (!meta.first || !meta.early_until) return "";
  if (key === "early") return `Games starting ${et(meta.first)} to ${et(meta.early_until)}. Every early pick carries a game that starts before ${et(meta.early_until)}.`;
  if (key === "late") return `Games starting ${et(meta.early_until)} or later.`;
  return "Every game that has not started.";
}

/** The sport's landing screen: every game's tab in view, then the tiered cross-game picks for all games, the early
    games and the later games. */
export function AlgoPicks({ sport, base, tabs }: { sport: Sport; base: string; tabs: GameTab[] }) {
  const meta = metaOf(sport);
  const [scope, setScope] = useState("all");
  const picks = tierSlipsOf(sport, scope);
  const info = meta?.scopes.find((s) => s.key === scope);
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Algo Picks</h2>
            <p className="sub">
              Cross-game picks from tonight&apos;s {sport} algorithm, in six price tiers. Every game has its own tab: pick one to see its slips.
            </p>
          </div>
        </div>
        <nav className="gtabs" aria-label="Games">
          <a className="gchip" href={`#${base.replace(/sgp$/, "home")}`} aria-current="page">
            <b>Algo Picks</b>
            <small>cross-game · by tier</small>
          </a>
          {tabs.map((g) => (
            <a className="gchip" href={`#${base}.${g.id}`} key={g.id}>
              <b>{g.label}</b>
              <small>{g.sub}</small>
            </a>
          ))}
        </nav>
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Cross-game picks by tier</h2>
            <p className="sub">
              +150, +250, +350, +450, +600 and +1000. Each tier is the highest-chance set of the algorithm&apos;s own slips and lines that pays at least its label, one
              part per game. The price only names the tier; it never chooses a part.
            </p>
          </div>
        </div>
        {meta ? (
          <>
            <nav className="gtabs" aria-label="Which games" style={{ marginBottom: 12 }}>
              {meta.scopes.map((s) => (
                <button className="gchip" type="button" onClick={() => setScope(s.key)} aria-current={scope === s.key ? "page" : undefined} key={s.key}>
                  <b>{s.title}</b>
                  <small>
                    {tierSlipsOf(sport, s.key).length} {tierSlipsOf(sport, s.key).length === 1 ? "pick" : "picks"}
                  </small>
                </button>
              ))}
            </nav>
            <p className="sub" style={{ margin: "0 0 12px" }}>
              {scopeSub(meta, scope)}
            </p>
            {picks.length ? (
              <div className="gs-slips ge-set">
                {picks.map((s) => (
                  <CrossCard s={s} title={`+${s.tier} tier`} key={s.id} />
                ))}
              </div>
            ) : (
              <p className="empty">No {info?.title.toLowerCase() ?? ""} pick right now.</p>
            )}
            {!!info?.notes.length && (
              <ul className="why" style={{ marginTop: 12 }}>
                {info.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </>
        ) : (
          <p className="empty">No cross-game picks have been built for tonight yet.</p>
        )}
        <ul className="why" style={{ marginTop: 12 }}>
          <li>A pick&apos;s chance is its parts&apos; chances multiplied, because different games do not affect each other. No pick under 5% is issued.</li>
          <li>A pick locks when its first game starts and stays as issued. Only games that have not started are used.</li>
          <li>The price is the parts&apos; listed prices multiplied. A book prices a same-game slip its own way, so check the combined price at yours.</li>
        </ul>
      </section>
    </>
  );
}

/** The sport's moneyline & spread parlays (three a sport) and why any is missing. */
export function LineParlays({ sport }: { sport: Sport }) {
  const slips = linesOf(sport);
  const notes = metaOf(sport)?.lines_notes ?? [];
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Moneyline &amp; spread parlays</h2>
          <p className="sub">
            The {sport} algorithm&apos;s most likely moneylines and spreads that clear its bar, one per game, joined. The side and the order come from the
            algorithm&apos;s chance alone.
          </p>
        </div>
      </div>
      {slips.length ? (
        <div className="gs-slips ge-set">
          {slips.map((s) => (
            <CrossCard s={s} title={`${s.legs_n}-leg parlay`} key={s.id} />
          ))}
        </div>
      ) : (
        <p className="empty">No {sport} moneyline &amp; spread parlay tonight.</p>
      )}
      {!!notes.length && (
        <ul className="why" style={{ marginTop: 12 }}>
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

export type CoreRead = { title: string; chance: number; price: number | null; none?: boolean; ml?: { side: string; chance: number; price: number | null } };

/** GodsEye betting strategy by start window (owner, 2 December 2026): the early games, the middle of the night and the
    late games, each with its games' core slips and the cross-game picks that fit it. Every number is the algorithm's;
    stakes come from the member's own settings in the bankroll box. */
export function WindowStrategy({ sport, base, core }: { sport: Sport; base: string; core: Record<string, CoreRead | undefined> }) {
  const meta = metaOf(sport);
  if (!meta?.windows.length) return null;
  const game = (id: string) => meta.games.find((g) => g.id === id);
  const cut = meta.early_until ? new Date(meta.early_until).getTime() : 0;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>GodsEye betting strategy · by start time</h2>
          <p className="sub">
            Tonight split into windows by start time. Each window lists its games&apos; core slips and the cross-game picks that fit it. Size any of them with your
            own settings in the box above.
          </p>
        </div>
      </div>
      {meta.windows.map((w, i) => {
        const games = w.game_ids.map(game).filter((g): g is NonNullable<ReturnType<typeof game>> => !!g);
        if (!games.length) return null;
        const from = et(games[0].start_utc);
        const to = et(games[games.length - 1].start_utc);
        const early = new Date(games[0].start_utc).getTime() < cut;
        const picks = tierSlipsOf(sport, early ? "early" : "late");
        const starts = new Date(w.from_utc).getTime();
        // a later pick is listed under a window only while it is still open there: its first game starts in the window or after it
        const fit = early ? picks : picks.filter((s) => new Date(s.start_utc).getTime() >= starts);
        return (
          <div key={w.key} style={{ marginBottom: 18 }}>
            <h3 style={{ margin: "0 0 6px" }}>
              Window {i + 1} · {from === to ? from : `${from} to ${to}`}
            </h3>
            <div className="scroll">
              <table className="tbl">
                <thead>
                  <tr>
                    {["Game", "Start", "Core slip", "Chance", "Listed price", "Moneyline pick"].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {games.map((g) => {
                    const c = core[g.id];
                    return (
                      <tr key={g.id}>
                        <td>
                          <a href={`#${base}.${g.id}`}>
                            <b>{g.label}</b>
                          </a>
                        </td>
                        <td>{et(g.start_utc)}</td>
                        <td>{c && !c.none ? c.title : "No core slip"}</td>
                        <td className="num">{c && !c.none ? pct(c.chance) : ""}</td>
                        <td className="num">{c && !c.none ? (c.price == null ? "check the app" : american(c.price)) : ""}</td>
                        <td>{c?.ml ? `${c.ml.side} ${pct(c.ml.chance)}${c.ml.price == null ? "" : ` · ${american(c.ml.price)}`}` : "none"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="sub" style={{ margin: "10px 0 6px" }}>
              {early
                ? "Cross-game picks for this window: the early picks. Each carries a game from this window and may add games from the next start time."
                : "Cross-game picks still open in this window: the later picks whose first game starts here or after."}
            </p>
            {fit.length ? (
              <div className="scroll">
                <table className="tbl">
                  <thead>
                    <tr>
                      {["Tier", "Parts", "Chance", "Listed prices multiplied", "Locks"].map((h) => (
                        <th key={h}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {fit.map((s) => (
                      <tr key={s.id}>
                        <td>
                          <b>+{s.tier}</b>
                        </td>
                        <td>{s.parts.map((p) => `${p.game}: ${p.title}`).join(" · ")}</td>
                        <td className="num">{pct(s.chance, 1)}</td>
                        <td className="num">{s.book_price == null ? "check the app" : american(s.book_price)}</td>
                        <td>{et(s.start_utc)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="empty">
                {early
                  ? "No early pick right now."
                  : "No cross-game pick starts in this window: the later picks lock at their first game. Play this window's own slips."}
              </p>
            )}
          </div>
        );
      })}
      <ul className="why">
        <li>Stakes come from your own bankroll and risk profile: quarter-Kelly on the algorithm&apos;s chance, capped by your max per bet and your nightly exposure.</li>
        <li>Your nightly exposure cap covers every window together. What goes on the early games comes off what is left for the later ones.</li>
        <li>Do not raise a stake in a later window to win back an early loss. Your unit is set weekly, not after a result.</li>
        <li>A cross-game pick locks at its first start. An early pick can carry a game from the next start time, so check before you put that game on a later pick too.</li>
        <li>Your stop-loss, profit lock and cool-off apply across the whole night. Bet smarter, survive the variance: no pick is a promise.</li>
      </ul>
    </section>
  );
}
