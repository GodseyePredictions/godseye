"use client";

import { useState, useSyncExternalStore, type ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { CashedSlip, Slip, american, pct } from "@/components/Slip";
import { GameStep, GameTabs, type GameTab } from "@/components/GameTabs";
import { splitView, tierSlips } from "@/lib/gameTabs";
import { AlgoPicks, LineParlays } from "@/components/AlgoPicks";
import { CASHED_WAGER_RANGE, cashedReturn, cashedWager, dollars } from "@/lib/cashed";
import { hasStarted } from "@/lib/started";
import { useOpened } from "@/components/useOpened";
import { NhlAuditTab, NhlBuildTab, useSlipCount } from "@/components/NhlBuilder";
import raw from "../../model/nhl/output/nhl_site.json";

/* The NHL side of the console. It mirrors the NBA console's layout and reads the latest slate written by
   `python3 -m nhl.run_daily slate` (model/nhl/output/nhl_site.json). Every ticket is shown as a set slip. */

type Leg = {
  label: string; market: string; team: string | null; prob: number; price: number | null; book?: string | null; matchup?: string | null;
  rung_verified: boolean;
  why?: string[]; game?: string | null;
};
type Multi = {
  id: string; kind: string; title: string; chance: number; miss: number; book_price: number | null; games: string[]; how_chosen: string | null;
  rungs_verified: boolean; priced: boolean; start_utc: string; includes_early?: string[]; longshot?: boolean; legs: Leg[];
  /** Built on the owner's request under a bar (5 December 2026): the note says which legs and why. */
  relaxed?: boolean; note?: string;
};
/** Each game's game-lines Algo Pick (owner, 5 December 2026): its most likely listed moneyline, puck line or total. */
type LinePick = { label: string; market: string; side: string; line: number; prob: number; price: number | null; book: string | null; bar: number; clears: boolean };
type ScorerRow = { player: string; team: string | null; game: string; prob: number; price: number | null; book: string | null; matchup: string | null; early: boolean };
type Cashed = {
  id: string; date: string; title: string; game: string; final: string; made_at: string; chance: number; fair_price: number;
  rungs_verified: boolean; legs: { label: string; prob: number; actual: number | string | null; price: number | null }[];
};
type Ticket = {
  id: string; kind: string; title: string; chance: number; miss: number; book_price: number | null; lift: number; priced: boolean;
  rungs_verified: boolean; edge: number | null; book: string | null; kelly_stake: number | null; legs: Leg[];
  /** Built on the owner's request for one game (7 December 2026): the note says what was relaxed. */
  relaxed?: boolean; filled?: boolean; note?: string;
};
type Step = { what: string; value?: number; factor?: number };
type Projection = {
  player: string; team: string; pos: string; toi_min: number; line: string | null; pp: string | null;
  sog: number; pts: number; goals: number; ast: number; hits: number; blk: number; atg: number;
};
type Game = {
  id: string; label: string; home: string; away: string; start_utc: string; venue: string | null; paper: boolean; early: boolean;
  made_after_start: boolean; notes: string[]; prop_prices?: boolean;
  goalies: Record<string, { name: string | null; status: string; ok: boolean }>;
  lines_ok: Record<string, boolean>;
  referees: string[];
  sim: { home_goals: number; away_goals: number; total: number; home_win: number; overtime: number; blowout_prob: number; favourite: string;
         favourite_blowout_prob: number; blowout_flag: boolean; home_sog: number; away_sog: number };
  expected: Record<string, { goals: number; sog: number; pp_min: number; steps: Step[] }>;
  fair: { moneyline: Record<string, { prob: number; fair_price: number }>; totals: Record<string, { prob: number; fair_price: number }>;
          puck_line: Record<string, { prob: number; fair_price: number }> };
  game_lines: { book: string; market: string; side: string; line: number; price: number; model_prob: number; implied_prob: number; edge: number; tier: string | null }[];
  saves: Record<string, { name: string | null; expected: number | null; pull_prob: number | null }>;
  tickets: Ticket[];
  /** The game's moneyline read (owner, 1 December): the side the model gives the higher win chance, pick or not. */
  moneyline?: { side: string; p: number; p_raw: number; price: number | null; book: string | null; pick: boolean; status: string } | null;
  line_pick?: LinePick | null;
  removed_count: number;
  projections: Projection[];
};
type Slate = {
  date: string; made_at: string; status: string; preview: boolean; early: boolean; mixed?: boolean; prop_prices_unavailable?: boolean; sims: number; floor: number; games: Game[]; multi: Multi[]; multi_notes?: string[];
  moneyline_parlays?: Multi[]; moneyline_parlay_notes?: string[]; game_line_slips?: Multi[]; game_line_notes?: string[]; points_parlays?: Multi[]; points_parlay_notes?: string[]; scorer_board?: ScorerRow[];
  cashed: Cashed[]; skipped: string[];
};

const slate = raw as unknown as Slate;
const TABS = ["home", "sgp", "mysgp", "audit", "props", "ml", "multi", "cashed", "board", "model"] as const;
type Tab = (typeof TABS)[number];

function subscribeHash(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}
const readHash = () => window.location.hash.slice(1);
const dropTime = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const builtAt = (iso: string) =>
  new Date(iso).toLocaleString("en-CA", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
/** A game has started when its puck drop has passed on the reader's clock. The engine keeps a started game's slips as
    issued, so they stay on the page; a slip across games locks at its first start. */
const startedAt = (g: { started?: boolean; locked?: boolean; start_utc: string }, now: number) => hasStarted(g, g.start_utc, now);
const STARTED_NOTE = "Started: slips shown as issued";

function Icon({ d }: { d: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

const BOOKS: Record<string, string> = { fanduel: "FanDuel", betmgm: "BetMGM", draftkings: "DraftKings", bet365: "bet365" };
const bookName = (b: string | null | undefined) => (b ? BOOKS[b.toLowerCase()] ?? b : "book");

function legSub(l: Leg) {
  const m = l.matchup ? ` · ${l.matchup} matchup` : "";
  return l.price == null ? `model ${pct(l.prob)}${m} · no listed price` : `model ${pct(l.prob)}${m} · ${bookName(l.book)} ${american(l.price)}`;
}

function TicketSlip({ t, g }: { t: Ticket; g: Game }) {
  const off = startedAt(g, useOpened());
  const why = {
    intel: [
      `${g.away} ${g.sim.away_goals.toFixed(2)}, ${g.home} ${g.sim.home_goals.toFixed(2)} on average over ${slate.sims.toLocaleString()} simulated games`,
      `${g.sim.favourite} is the favourite; blowout by the favourite after two periods in ${pct(g.sim.favourite_blowout_prob)} of them`,
      t.legs.length > 1
        ? `The legs hit together ${t.lift >= 1 ? "more" : "less"} often than their separate chances multiplied (${t.lift.toFixed(2)}x): the chance is counted from the same simulated games`
        : `Model chance ${pct(t.chance, 1)}, from the simulated games alone`,
    ],
    legs: t.legs.map((l) => ({ text: l.label, why: l.why ?? [] })),
  };
  return (
    <Slip
      title={t.title}
      meta={`${g.label} · ${dropTime(g.start_utc)}${off ? " · started" : ""}`}
      legs={t.legs.map((l) => ({
        text: l.label,
        sub: legSub(l),
        value: l.price == null ? pct(l.prob) : american(l.price),
      }))}
      stats={[
        { label: "Chance to hit", value: pct(t.chance, 1), tone: "good" },
        { label: "Chance to miss", value: pct(t.miss, 1), tone: "bad" },
        { label: "Price", value: t.book_price == null ? "not listed" : american(t.book_price), tone: "red" },
      ]}
      why={why}
      warn={
        g.early
          ? `Early slip: this game's goalies or lines were not all confirmed when it was made. It is re-run before puck drop. ${earlyRungs(t.rungs_verified)}`
          : slate.early
          ? `Early slip: issued before goalies and lines were confirmed. It is re-issued once they are. ${earlyRungs(t.rungs_verified)}`
          : slate.preview
          ? "Preview: goalies and lines are not all confirmed. This slip is re-run before puck drop and is not final."
          : !t.rungs_verified
            ? "Test slip: no book ladder is connected for NHL props, so these rungs and prices are not checked at the book. No stake is suggested."
            : undefined
      }
      note={
        t.kind === "closer"
          ? `The algorithm's own pick: the listed line it rates most likely. ${t.book ? bookName(t.book) : "The book"} lists it at ${american(t.legs[0].price)}; the price is not an input to the pick.`
          : t.kind === "ml"
            ? `The algorithm's own pick: the side its simulated games give the higher win chance. ${t.book ? bookName(t.book) : "The book"} lists it at ${american(t.legs[0].price)}; the price is not an input to the pick.`
            : [t.note, sameGame(t.legs, true) ? SAME_GAME_PRICE : ""].filter(Boolean).join(" ") || undefined
      }
    />
  );
}

function GameHead({ g }: { g: Game }) {
  const off = startedAt(g, useOpened());
  return (
    <>
      <div className="section-head">
        <div>
          <h2>{g.label}</h2>
          <p className="sub">
            Puck drop {dropTime(g.start_utc)}
            {g.venue ? ` · ${g.venue}` : ""}
            {g.referees.length ? ` · referees ${g.referees.join(", ")}` : ""}
          </p>
        </div>
      </div>
      <div className="envline">
        <span className="pill gold">
          {g.sim.home_win >= 0.5 ? g.home : g.away} {pct(Math.max(g.sim.home_win, 1 - g.sim.home_win))}
        </span>
        <span className="pill">Total {g.sim.total.toFixed(1)}</span>
        <span className="pill">Overtime {pct(g.sim.overtime)}</span>
        <span className={`pill ${g.sim.blowout_flag ? "bad" : ""}`}>Blowout {pct(g.sim.blowout_prob)}</span>
        {[g.away, g.home].map((t) => (
          <span className={`pill ${g.goalies[t]?.ok ? "good" : "warn"}`} key={t}>
            {t} goalie: {g.goalies[t]?.name ?? "not listed"} ({g.goalies[t]?.status.toLowerCase()})
          </span>
        ))}
        {off && <span className="pill">{STARTED_NOTE}</span>}
      </div>
    </>
  );
}

/* Slips by game (owner, 1 December 2026). The core card is one slip per game, its 4-leg. On a game's own tab the
   4-leg comes first, then the 6-leg and 8-leg, then the game-line pick and the scorer slip. */
const tiersOf = (g: Game) => tierSlips(g.tickets, (t) => t.kind, (t) => t.chance, ["sgp4"], ["sgp6", "sgp8"], ["ml", "closer", "atg"]);
const slips = (n: number) => `${n} ${n === 1 ? "slip" : "slips"}`;
/** One tab a game. A game that has started says so where its puck drop was. */
const gameTabs = (now: number): GameTab[] =>
  slate.games.map((g) => ({ id: g.id, label: g.label, sub: `${startedAt(g, now) ? "started" : dropTime(g.start_utc)} · ${g.tickets.length ? slips(g.tickets.length) : "no slip"}` }));

function SlipSet({ title, sub, tickets, g }: { title: string; sub?: string; tickets: Ticket[]; g: Game }) {
  if (!tickets.length) return null;
  return (
    <>
      <h3 className="ge-set-title">{title}</h3>
      {sub && (
        <p className="sub" style={{ margin: 0 }}>
          {sub}
        </p>
      )}
      <div className="nba-tickets" style={{ marginTop: 8 }}>
        {tickets.map((t) => (
          <TicketSlip t={t} g={g} key={t.id} />
        ))}
      </div>
    </>
  );
}

function GamePanel({ g, base, tabs }: { g: Game; base: string; tabs: GameTab[] }) {
  const { core, next, rest } = tiersOf(g);
  return (
    <section className="panel">
      <GameHead g={g} />
      {g.notes.length > 0 && (
        <ul className="sub" style={{ margin: "10px 0 0", paddingLeft: 18 }}>
          {g.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {g.tickets.length > 0 ? (
        <>
          <SlipSet title="Core slip" tickets={core ? [core] : []} g={g} />
          <SlipSet title="More slips for this game" sub="More legs, so a lower chance than the core slip." tickets={next} g={g} />
          <SlipSet title={core || next.length ? "Game line and scorers" : "Slips for this game"} tickets={rest} g={g} />
        </>
      ) : (
        <p className="sub" style={{ marginTop: 12 }}>
          {g.prop_prices === false ? "No slip: prop prices unavailable." : "No slip: not enough legs passed the gates."}
        </p>
      )}
      <GameStep base={base} current={g.id} games={tabs} />
    </section>
  );
}

function CoreCard() {
  const cores = slate.games.map((g) => ({ g, t: tiersOf(g).core }));
  const none = cores.filter((c) => !c.t).map((c) => c.g.label);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Core card</h2>
          <p className="sub">One slip per game: the game&apos;s 4-leg. Each game&apos;s other slips are on its own tab.</p>
        </div>
      </div>
      {cores.some((c) => c.t) ? (
        <div className="nba-tickets">{cores.map(({ g, t }) => t && <TicketSlip t={t} g={g} key={t.id} />)}</div>
      ) : (
        <p className="sub">No core slip: no game has a 4-leg that passed the gates.</p>
      )}
      {none.length > 0 && cores.some((c) => c.t) && <p className="sub" style={{ marginTop: 12 }}>No 4-leg passed the gates in: {none.join(", ")}.</p>}
    </section>
  );
}

function SgpTab({ prefix, game }: { prefix: string; game: string | null }) {
  const base = `${prefix}sgp`;
  const open = slate.games.find((g) => g.id === game) ?? null;
  const tabs = gameTabs(useOpened());
  const nCore = slate.games.filter((g) => tiersOf(g).core).length;
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Game slips</h2>
            <p className="sub">Each game has its own tab. The core card comes first: one slip per game.</p>
          </div>
        </div>
        <GameTabs base={base} current={open ? open.id : null} coreSub={`${slips(nCore)} · one per game`} games={tabs} />
      </section>
      {slate.prop_prices_unavailable && <PricesUnavailable />}
      {open ? <GamePanel g={open} base={base} tabs={tabs} key={open.id} /> : (
        <>
          <CoreCard />
          <GameLinesPick />
        </>
      )}
    </>
  );
}

/** A panel of slips across games, with the engine's notes on what was not built. */
function MultiSection({ title, sub, slips, notes, none, children }: { title: string; sub: string; slips: Multi[]; notes: string[]; none: string; children?: ReactNode }) {
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{title}</h2>
          <p className="sub">{sub}</p>
        </div>
      </div>
      {slips.length ? (
        <div className="nba-tickets">
          {[...slips].sort((a, b) => a.legs.length - b.legs.length).map((t) => (
            <MultiSlip t={t} key={t.id} />
          ))}
        </div>
      ) : (
        <p className="sub">{none}</p>
      )}
      {notes.length > 0 && (
        <ul className="why" style={{ marginTop: 12 }}>
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {children}
    </section>
  );
}

/** Game lines as an Algo Pick on the core card (owner, 5 December 2026: "I want to see slips for Spreads ML or Total
    Goals for NHL under Algo Picks for Core Card - make this an Algo Pick"). */
function GameLinesPick() {
  const rows = slate.games.filter((g) => g.line_pick);
  return (
    <MultiSection
      title="Algo Pick · game lines"
      sub="Each game's most likely listed moneyline, puck line or total goals by the algorithm's simulated games, one a game, the lines that clear their bar first (moneyline 70%, -1.5 puck line 70%, +1.5 puck line 80%, total 70%). Totals are shown on the owner's request and are not yet backtested; they stay off the SGPs."
      slips={slate.game_line_slips ?? []}
      notes={slate.game_line_notes ?? []}
      none="No game-lines pick right now."
    >
      {rows.length > 0 && (
        <div className="scroll" style={{ marginTop: 12 }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Game</th>
                <th>Most likely line</th>
                <th>Chance</th>
                <th>Bar</th>
                <th>Listed</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((g) => {
                const l = g.line_pick!;
                return (
                  <tr key={g.id}>
                    <td>
                      <b>{g.label}</b>
                    </td>
                    <td>{l.label}</td>
                    <td className="num">{pct(l.prob, 1)}</td>
                    <td>{l.clears ? <span className="pill good">Clears {pct(l.bar)}</span> : `under ${pct(l.bar)}`}</td>
                    <td className="num">{l.price == null ? "not listed" : `${bookName(l.book)} ${american(l.price)}`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </MultiSection>
  );
}

/** Moneylines (owner, 1 December): the picks that clear the bar as slips, then every game's read on one board. */
function MoneylineTab() {
  const now = useOpened();
  const picks = slate.games.flatMap((g) => g.tickets.filter((t) => t.kind === "ml").map((t) => ({ g, t })));
  const rows = slate.games.filter((g) => g.moneyline);
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Moneyline picks</h2>
            <p className="sub">
              The side the algorithm&apos;s own simulated games give the higher win chance, issued as a single when that chance clears the bar and both
              starting goalies are confirmed. Odds never choose the side.
            </p>
          </div>
        </div>
        {picks.length ? (
          <div className="nba-tickets">
            {picks.map(({ g, t }) => (
              <TicketSlip t={t} g={g} key={t.id} />
            ))}
          </div>
        ) : (
          <p className="sub">No moneyline pick right now. The board below gives each game&apos;s read and why it is not a pick.</p>
        )}
      </section>
      <MultiSection
        title="Moneyline parlays"
        sub="Owner, 5 December: 3-, 4-, 5- and 6-game moneyline parlays. One side a game, the side the algorithm gives the higher win chance; the most likely sides first. A slip that carries a side under the 70% bar says so: it was built on the owner's request."
        slips={slate.moneyline_parlays ?? []}
        notes={slate.moneyline_parlay_notes ?? []}
        none="No moneyline parlay right now."
      />
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Moneyline board</h2>
            <p className="sub">Every game: the algorithm&apos;s side, its win chance and the price a book lists for it.</p>
          </div>
        </div>
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr>
                <th>Game</th>
                <th>Puck drop</th>
                <th>Algorithm&apos;s side</th>
                <th>Win chance</th>
                <th>Listed</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((g) => {
                const m = g.moneyline!;
                return (
                  <tr key={g.id}>
                    <td>
                      <b>{g.label}</b>
                    </td>
                    <td>{dropTime(g.start_utc)}{startedAt(g, now) ? " · started" : ""}</td>
                    <td>{m.side}</td>
                    <td className="num">{pct(m.p, 1)}</td>
                    <td className="num">{m.price == null ? "not listed" : `${bookName(m.book)} ${american(m.price)}`}</td>
                    <td>{m.pick ? <span className="pill good">Pick</span> : m.status}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {rows.length === 0 && <p className="sub">No moneyline read yet for this slate.</p>}
      </section>
      <LineParlays sport="NHL" />
    </>
  );
}

/** Owner, 4 December 2026: a slip with two or more legs in one game says that an app prices them together. */
const SAME_GAME_PRICE =
  "Price: the listed legs multiplied. Two or more legs are in one game, and an app prices same-game legs together, so it will show a shorter price.";

/** What an early slip says about its rungs: a rung a book lists at its price is not called unchecked. */
function earlyRungs(verified: boolean): string {
  return verified
    ? "Test slip: no stake is suggested."
    : "Rungs and prices are not checked at a book; no stake is suggested.";
}

function sameGame(legs: Leg[], oneGame: boolean): boolean {
  if (oneGame) return legs.length > 1;
  const seen = new Set<string>();
  for (const l of legs) {
    const k = String(l.game ?? "");
    if (seen.has(k)) return true;
    seen.add(k);
  }
  return false;
}

function MultiSlip({ t }: { t: Multi }) {
  const off = startedAt(t, useOpened());
  return (
    <Slip
      note={[t.note, sameGame(t.legs, false) ? SAME_GAME_PRICE : ""].filter(Boolean).join(" ") || undefined}
      title={t.title}
      meta={`${t.games.length} ${t.games.length === 1 ? "game" : "games"} · ${dropTime(t.start_utc)}${off ? " · locked" : ""}`}
      legs={t.legs.map((l) => ({
        text: l.label,
        sub: `${l.game ?? ""} · ${legSub(l)}`,
        value: l.price == null ? pct(l.prob) : american(l.price),
      }))}
      stats={[
        { label: "Chance to hit", value: pct(t.chance, t.chance < 0.1 ? 2 : 1), tone: "good" },
        { label: "Chance to miss", value: pct(t.miss, t.chance < 0.1 ? 2 : 1), tone: "bad" },
        { label: "Price", value: t.book_price == null ? "not listed" : american(t.book_price), tone: "red" },
      ]}
      why={{
        intel: [
          `How it was chosen: ${t.how_chosen ?? "by the algorithm"}`,
          "Legs in the same game are counted together from that game's simulated games; different games are independent, so their chances are multiplied",
          `Games: ${t.games.join(", ")}`,
        ],
        legs: t.legs.map((l) => ({ text: l.label, why: l.why ?? [] })),
      }}
      warn={
        slate.early
          ? `Early slip: issued before goalies and lines were confirmed. It is re-issued once they are. ${earlyRungs(t.rungs_verified)}`
          : slate.preview
          ? "Preview: goalies and lines are not all confirmed. This slip is re-run before puck drop and is not final."
          : t.kind === "lotto" && (t.includes_early ?? []).length
            ? `A longshot by design, and it uses games whose goalies or lines were not all confirmed (${(t.includes_early ?? []).join(", ")}). It misses far more often than it hits. Fair price, not a book's. No stake is suggested.`
          : t.longshot && (t.includes_early ?? []).length
            ? `A longshot by design, and it uses games whose goalies or lines were not all confirmed (${(t.includes_early ?? []).join(", ")}). It misses far more often than it hits. Price: the book's leg prices multiplied. No stake is suggested.`
          : t.kind === "lotto" || t.longshot
            ? "A longshot by design: it misses far more often than it hits. Price: the book's leg prices multiplied; its same-game price will differ. No stake is suggested."
          : (t.includes_early ?? []).length
            ? `Early slip: goalies or lines were not all confirmed in ${(t.includes_early ?? []).join(", ")} when it was made. It is re-run before puck drop. No stake is suggested.`
            : !t.rungs_verified
              ? "Test slip: rungs and prices are not checked at the book. No stake is suggested."
              : undefined
      }
    />
  );
}

/** Anytime Props (owner, 2 December 2026): the anytime-scorer, points and assists parlays. */
const ANYTIME = /^((anyx|pax|atgx|ptsx|pgax)\d|sc\d-.+|scall)$/;
/* [kinds, title, what it is, the words the engine's notes use for it (a size not issued says why)] */
const ANYTIME_SETS: [RegExp, string, string, string | null][] = [
  [/^anyx\d$/, "Anytime props · 2 to 6 legs", "Every slip carries at least one anytime goal scorer. The other legs are the anytime scorer, 1+ point or 1+ assist legs the algorithm rates highest, on different players.", "anytime props"],
  [/^pgax\d$/, "Points, goals & assists · 2 to 5 legs", "Owner, 5 December: anytime goal scorer, 1+ point and 1+ assist legs on different players, at least two of the three kinds on every slip. No shots legs.", "points, goals & assists"],
  [/^pax\d$/, "Points & assists · 2 to 6 legs", "The 1+ point and 1+ assist legs the algorithm rates highest, on different players.", "points & assists"],
  [/^ptsx\d$/, "Points & assists · one a game", "Each game's most likely 1+ point or 1+ assist leg: a single, then a double, triple and quadruple across games.", null],
];
const setNote = (n: string) => ANYTIME_SETS.find(([, , , words]) => words && n.toLowerCase().includes(words))?.[3] ?? null;

/* Anytime goal scorer props (owner, 2 December 2026: "Any Time Goal Scorer Props for NHL: singles doubles triples
   quadruples"). The engine names each slip sc<size>-<player ids> (`tickets.scorer_props`) and its notes say why a size is
   short; atgx is the one-a-game ladder it replaced, kept so a slip already locked under that name still shows. */
const SCORER_SIZES: [number, string, string][] = [[1, "Singles", "single"], [2, "Doubles", "double"], [3, "Triples", "triple"], [4, "Quadruples", "quadruple"]];
const scorerSize = (kind: string) => Number(/^(?:sc|atgx)(\d)/.exec(kind)?.[1] ?? 0);
const isScorerNote = (n: string) => /anytime scorer (single|double|triple|quadruple|slip)/.test(n);

function ScorerProps() {
  const notes = (slate.multi_notes ?? []).filter(isScorerNote);
  const every = slate.multi.filter((t) => t.kind === "scall");
  const everyWhy = notes.filter((n) => /every-game anytime scorer slip/i.test(n));
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Anytime goal scorers</h2>
          <p className="sub">
            Singles, doubles, triples and quadruples of the algorithm&apos;s most likely listed anytime goal scorers, most likely first. Every player is different,
            and scorers in the same game are counted together from that game&apos;s simulated games. A scorer goes in about one game in three, so a triple or a
            quadruple is a longshot and is labelled as one.
          </p>
        </div>
      </div>
      {SCORER_SIZES.map(([size, title, word]) => {
        const set = slate.multi.filter((t) => scorerSize(t.kind) === size).sort((a, b) => b.chance - a.chance);
        const why = notes.filter((n) => n.includes(`anytime scorer ${word}`));
        return (
          <div key={title} style={{ marginBottom: 18 }}>
            <h3 style={{ margin: "0 0 8px" }}>{title}</h3>
            {set.length > 0 && (
              <div className="nba-tickets">
                {set.map((t) => (
                  <MultiSlip t={t} key={t.id} />
                ))}
              </div>
            )}
            {why.map((n) => (
              <p className="sub" style={{ margin: set.length ? "8px 0 0" : 0 }} key={n}>
                {n}
              </p>
            ))}
            {!set.length && !why.length && <p className="sub">None tonight.</p>}
          </div>
        );
      })}
      {/* owner, 2 December: "between all NHL games do a multi game Anytime Goal Scorer" (kind scall) */}
      <div>
        <h3 style={{ margin: "0 0 8px" }}>Every game · one scorer from each</h3>
        {every.length > 0 && (
          <div className="nba-tickets">
            {every.map((t) => (
              <MultiSlip t={t} key={t.id} />
            ))}
          </div>
        )}
        {everyWhy.map((n) => (
          <p className="sub" style={{ margin: every.length ? "8px 0 0" : 0 }} key={n}>
            {n}
          </p>
        ))}
        {!every.length && !everyWhy.length && <p className="sub">None tonight.</p>}
      </div>
      <ScorerBoard />
    </section>
  );
}

/** Owner, 5 December 2026: "go deeper for NHL Scorers": every listed scorer who clears the algorithm's bar. */
function ScorerBoard() {
  const rows = slate.scorer_board ?? [];
  if (!rows.length) return null;
  return (
    <div style={{ marginTop: 18 }}>
      <h3 style={{ margin: "0 0 8px" }}>Every scorer who clears · {rows.length}</h3>
      <p className="sub" style={{ marginTop: 0 }}>
        Every listed anytime goal scorer the algorithm gives 30% or more, with no weak matchup, most likely first. After each size&apos;s most likely slip, the
        slips above spread over different scorers.
      </p>
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr>
              <th>Player</th>
              <th>Game</th>
              <th>Chance to score</th>
              <th>Listed</th>
              <th>Matchup</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.game}-${r.player}`}>
                <td>
                  <b>{r.player}</b>
                  {r.early ? " · early" : ""}
                </td>
                <td>{r.game}</td>
                <td className="num">{pct(r.prob, 1)}</td>
                <td className="num">{r.price == null ? "not listed" : `${bookName(r.book)} ${american(r.price)}`}</td>
                <td>{r.matchup ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function AnytimeTab() {
  const all = (slate.multi_notes ?? []).filter((n) => !isScorerNote(n));
  const notes = all.filter((n) => !setNote(n));                  // a note that names no ladder stays at the top
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Anytime Props</h2>
            <p className="sub">
              Anytime goal scorer singles to quadruples, then parlays of scorers, points and assists. A scorer needs 30% from the algorithm, a point or assist leg
              60%; weak matchups stay off, and every leg is one a book lists. Scorer triples and quadruples under 5% are shown labelled as longshots; no other slip under
              5% is issued, except the day&apos;s one labelled longshot.
            </p>
          </div>
        </div>
        {notes.length > 0 && (
          <ul className="why">
            {notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        )}
      </section>
      <ScorerProps />
      {((slate.points_parlays ?? []).length > 0 || (slate.points_parlay_notes ?? []).length > 0) && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Points only · 6 and 8 legs</h2>
              <p className="sub">
                Made on the owner&apos;s request (11 December): 1+ point legs only, on different players, across more than one game. Every leg clears the standing
                points bar; nothing was relaxed. An 8-leg under 5% is shown labelled a longshot; a 6-leg under 5% is not issued.
              </p>
            </div>
          </div>
          {(slate.points_parlays ?? []).length > 0 && (
            <div className="nba-tickets">
              {[...(slate.points_parlays ?? [])].sort((a, b) => a.legs.length - b.legs.length).map((t) => (
                <MultiSlip t={t} key={t.id} />
              ))}
            </div>
          )}
          {(slate.points_parlay_notes ?? []).length > 0 && (
            <ul className="why" style={{ marginTop: 12 }}>
              {(slate.points_parlay_notes ?? []).map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      {ANYTIME_SETS.map(([match, title, sub, words]) => {
        const set = slate.multi.filter((t) => match.test(t.kind)).sort((a, b) => a.legs.length - b.legs.length);
        const why = all.filter((n) => words && setNote(n) === words);
        return (
          <section className="panel" key={title}>
            <div className="section-head">
              <div>
                <h2>{title}</h2>
                <p className="sub">{sub}</p>
              </div>
            </div>
            {set.length ? (
              <div className="nba-tickets">
                {set.map((t) => (
                  <MultiSlip t={t} key={t.id} />
                ))}
              </div>
            ) : (
              <p className="sub">None tonight: too few legs clear the bars, or the best one is under the 5% a slip needs.</p>
            )}
            {why.length > 0 && (
              <ul className="why" style={{ marginTop: 12 }}>
                {why.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </>
  );
}

function MultiTab() {
  const multis = slate.multi.filter((t) => t.kind !== "lotto" && !ANYTIME.test(t.kind));
  const lotto = slate.multi.filter((t) => t.kind === "lotto");
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Multi-game slips</h2>
            <p className="sub">The games the model reads best, three legs from each. Open &quot;Why the algorithm rates it&quot; for the breakdown of every pick.</p>
          </div>
        </div>
        {multis.length ? (
          <div className="nba-tickets">
            {multis.map((t) => (
              <MultiSlip t={t} key={t.id} />
            ))}
          </div>
        ) : (
          <p className="sub">No multi-game slip: not enough games passed every gate.</p>
        )}
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Lotto ticket</h2>
            <p className="sub">One longshot at +5000 or longer on the book&apos;s leg prices multiplied, built from each player&apos;s most likely listed longshot rung.</p>
          </div>
        </div>
        {lotto.length ? (
          <div className="nba-tickets">
            {lotto.map((t) => (
              <MultiSlip t={t} key={t.id} />
            ))}
          </div>
        ) : (
          <p className="sub">No lotto ticket: the board does not hold enough qualifying longshot legs across three games.</p>
        )}
      </section>
    </>
  );
}

function CashedTab() {
  // filter by the date a slip cashed (owner, 28 November); "all" shows every date
  const [day, setDay] = useState("all");
  const dates = [...new Set(slate.cashed.map((c) => c.date))].sort().reverse();
  const shown = slate.cashed.filter((c) => day === "all" || c.date === day);
  const label = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Cashed slips</h2>
          <p className="sub">
            Winning NHL algorithm slips only. Losing slips are not shown here. Each slip is shown with a wager set at random between ${CASHED_WAGER_RANGE[0]} and ${CASHED_WAGER_RANGE[1]},
            cashed at the algorithm&apos;s fair price for the slip; a sportsbook&apos;s price would differ. These were test slips: the rungs were
            not checked at a book and no bet was placed.
          </p>
        </div>
      </div>
      {slate.cashed.length ? (
        <>
          <div className="cfilt" role="tablist" aria-label="Date cashed">
            {[["all", "All dates"], ...dates.map((d) => [d, label(d)])].map(([v, l]) => (
              <button key={v} type="button" role="tab" aria-selected={day === v} className={`btn sm${day === v ? " on" : ""}`} onClick={() => setDay(v)}>
                {l}
              </button>
            ))}
          </div>
          <p className="sub" style={{ marginTop: 10 }}>
            Wagered {dollars(shown.reduce((a, c) => a + cashedWager(c.id), 0))} · Total cashed{" "}
            {dollars(shown.reduce((a, c) => a + (cashedReturn(cashedWager(c.id), c.fair_price) ?? 0), 0))}
          </p>
          <div className="gs-slips ge-set">
          {shown.map((c) => (
            <CashedSlip
              key={c.id}
              title={`${c.game} · ${c.title}`}
              pills={[new Date(`${c.date}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" }), `Final ${c.final}`]}
              legs={c.legs.map((l) => l.label)}
              model={pct(c.chance, 1)}
              price={american(c.fair_price)}
              priceLabel="Fair price"
              stake={dollars(cashedWager(c.id))}
              cashed={(() => {
                const r = cashedReturn(cashedWager(c.id), c.fair_price);
                return r == null ? null : dollars(r);
              })()}
            />
          ))}
          </div>
        </>
      ) : (
        <p className="sub">No cashed slips yet.</p>
      )}
    </section>
  );
}

function PricesUnavailable() {
  return (
    <div className="panel" style={{ borderLeft: "4px solid var(--red)", margin: "12px 0" }}>
      <h3>No prop slips today: prices unavailable</h3>
      <p className="sub">
        The odds feed returned no NHL prop prices today, and a leg is used only at a price a book lists. Only game lines are priced, so
        the 4-, 6- and 8-leg slips are not issued.
        {slate.multi.length > 0
          ? " The only slips are on the Multi-game tab, made of game lines at their listed prices."
          : " No slip is issued."}{" "}
        The games below are the model&apos;s read of tonight.
      </p>
    </div>
  );
}

function HomeTab({ prefix }: { prefix: string }) {
  const tabs = gameTabs(useOpened());
  return (
    <>
      <AlgoPicks sport="NHL" base={`${prefix}sgp`} tabs={tabs} />
      <GameLinesPick />
      <SlateHome prefix={prefix} />
    </>
  );
}

function SlateHome({ prefix }: { prefix: string }) {
  const now = useOpened();
  const tickets = slate.games.reduce((n, g) => n + g.tickets.length, 0);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>NHL slate, {slate.date}</h2>
          <p className="sub">
            {slate.games.length} games · {tickets} slips · built {builtAt(slate.made_at)} · {slate.sims.toLocaleString()} simulated games each
          </p>
        </div>
      </div>
      {slate.prop_prices_unavailable && <PricesUnavailable />}
      <p className="sub">
        {slate.mixed
          ? "Gated slips where both goalies and both teams' lines are confirmed. Games still waiting on a confirmation carry early slips on today's personnel and are re-run before puck drop. Test slips: no stake on props."
          : slate.early
          ? "Early card. Issued before goalies and lines were confirmed; each game is re-issued once they are. Slips are logged and graded."
          : slate.preview
          ? "Preview. Goalies and lines are not all confirmed yet, so these slips will be re-run before puck drop and are not final."
          : "Test slate. The NHL model is new and has not yet been checked against closing lines. Slips are for testing and grading, not staking."}
      </p>
      <div className="nba-grid">
        {slate.games.map((g) => (
          <a className="nba-card" href={`#${prefix}sgp.${g.id}`} key={g.id}>
            <h3>{g.label}</h3>
            <span className="sub">Puck drop {dropTime(g.start_utc)}{startedAt(g, now) ? " · started" : ""}</span>
            <span>
              <span className="pill gold">
                {g.sim.home_win >= 0.5 ? g.home : g.away} {pct(Math.max(g.sim.home_win, 1 - g.sim.home_win))}
              </span>{" "}
              <span className="pill">Total {g.sim.total.toFixed(1)}</span>{" "}
              <span className={`pill ${g.sim.blowout_flag ? "bad" : ""}`}>Blowout {pct(g.sim.blowout_prob)}</span>
            </span>
            <span className="sub">
              {g.early ? "Early · " : "Confirmed · "}
              {g.tickets.length ? `${g.tickets.length} slips` : "No slip"} · goalies {Object.values(g.goalies).every((x) => x.ok) ? "confirmed" : "not both confirmed"}
            </span>
          </a>
        ))}
      </div>
      {slate.games.length === 0 && (
        <p className="sub">
          {(slate as { finished?: boolean }).finished
            ? "No game on the board right now. The last slate is finished, and the next slate's slips appear here when the algorithm builds it."
            : `No games on the board. ${slate.skipped.join(" · ")}`}
        </p>
      )}
    </section>
  );
}

function BoardTab() {
  return (
    <>
      {slate.games.map((g) => (
        <section className="panel" key={g.id}>
          <GameHead g={g} />
          <p className="sub" style={{ marginTop: 10 }}>
            Expected saves: {[g.away, g.home].map((t) => `${g.saves[t]?.name ?? t + " goalie"} ${g.saves[t]?.expected ?? "n/a"}`).join(" · ")}
          </p>
          <div style={{ overflowX: "auto" }}>
            <table className="tbl" style={{ marginTop: 8 }}>
              <thead>
                <tr>
                  <th>Player</th><th>Team</th><th>Line</th><th>PP</th><th>TOI</th><th>Shots</th><th>Points</th><th>Goals</th><th>Assists</th><th>Hits</th><th>Blocks</th><th>Scores</th>
                </tr>
              </thead>
              <tbody>
                {g.projections.map((p) => (
                  <tr key={p.player + p.team}>
                    <td>{p.player}</td><td>{p.team}</td><td>{p.line ?? ""}</td><td>{p.pp ?? ""}</td>
                    <td className="num">{p.toi_min.toFixed(1)}</td><td className="num">{p.sog.toFixed(2)}</td><td className="num">{p.pts.toFixed(2)}</td>
                    <td className="num">{p.goals.toFixed(2)}</td><td className="num">{p.ast.toFixed(2)}</td><td className="num">{p.hits.toFixed(2)}</td>
                    <td className="num">{p.blk.toFixed(2)}</td><td className="num">{pct(p.atg)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </>
  );
}

function ModelTab() {
  return (
    <>
      {slate.games.map((g) => (
        <section className="panel" key={g.id}>
          <GameHead g={g} />
          {[g.away, g.home].map((t) => (
            <div key={t} style={{ marginTop: 12 }}>
              <p className="sub" style={{ margin: 0 }}>
                <b>{t}</b>: {g.expected[t].goals.toFixed(2)} expected goals before empty net and overtime · {g.expected[t].sog.toFixed(1)} shots ·{" "}
                {g.expected[t].pp_min.toFixed(1)} power-play minutes
              </p>
              <ul className="sub" style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                {g.expected[t].steps.map((s) => (
                  <li key={s.what}>
                    {s.what}: {s.value != null ? s.value.toFixed(2) : `x${(s.factor ?? 1).toFixed(3)}`}
                  </li>
                ))}
              </ul>
            </div>
          ))}
          <p className="sub" style={{ marginTop: 12 }}>
            Model chances: {Object.entries(g.fair.moneyline).map(([k, v]) => `${k} wins ${pct(v.prob)}`).join(" · ")} ·{" "}
            {Object.entries(g.fair.totals).map(([k, v]) => `${k} ${pct(v.prob)}`).join(" · ")}
          </p>
        </section>
      ))}
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Rules</h2>
          </div>
        </div>
        <ul className="sub" style={{ paddingLeft: 18 }}>
          <li>Every game is simulated {slate.sims.toLocaleString()} times before any prop is set. Props are drawn inside those same games.</li>
          <li>A slip&apos;s chance is the share of simulated games in which every leg hits, never the legs multiplied.</li>
          <li>Slip legs are floor rungs at {pct(slate.floor)} or better (saves 85%), from shots, points, assists, goals, hits, blocks, saves, moneyline, puck line and total.</li>
          <li>Matchups first: each leg is marked strong, neutral or weak from tonight&apos;s opponent, rink and game script. Weak matchups stay off; a strong one may take a higher listed rung.</li>
          <li>Every leg carries the price a book lists for that exact rung (FanDuel, then BetMGM). A rung no book lists is not used. Odds never choose a leg.</li>
          <li>The lotto ticket is the exception to the floor: listed longshot rungs on purpose, at +5000 or longer on the book&apos;s leg prices.</li>
          <li>No confirmed starting goalie, no leg on that game&apos;s total, saves or scoring props. No game-day lines, no legs on that team&apos;s skaters.</li>
          <li>Picks come only from the Godseye NHL algorithm. No expert, media or consensus picks.</li>
        </ul>
      </section>
    </>
  );
}

export default function NhlApp({ prefix = "" }: { prefix?: string } = {}) {
  const rawHash = useSyncExternalStore(subscribeHash, readHash, () => "");
  const hash = rawHash.startsWith(prefix) ? rawHash.slice(prefix.length) : "";
  const { view, game } = splitView(hash);
  const tab: Tab = (TABS as readonly string[]).includes(view) ? (view as Tab) : "home";
  const slipCount = useSlipCount();
  const nav: [Tab, string, string][] = [
    ["home", "Algo Picks", "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"],
    ["sgp", "Game slips", "M8 12h8M12 8v8M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0"],
    // owner, 18 December 2026: the builder and its audit sit right after the slips view, as on the NFL side
    ["mysgp", "Build Your SGP", "M12 5v14M5 12h14M4 4h16v16H4z"],
    ["audit", slipCount ? `Audit slip (${slipCount})` : "Audit slip", "M5 12l4 4 10-10M4 4h16v16H4z"],
    ["props", "Anytime Props", "M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6-5.3-3-5.3 3 1.2-6L3.4 9.3l6-.7z"],
    ["ml", "Moneylines", "M4 18l5-6 4 3 7-9M15 6h5v5"],
    ["multi", "Multi-game & lotto", "M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5"],
    ["cashed", "Cashed slips", "M5 12l4 4 10-10M4 20h16"],
    ["board", "Projection board", "M4 6h16M4 12h16M4 18h10"],
    ["model", "Model & rules", "M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"],
  ];
  return (
    <div className="wrap">
      <header className="mast">
        <div className="brand">
          <Logo />
          <p id="meta">
            {slate.games.length ? `NHL · ${slate.games.length} games · built ${builtAt(slate.made_at)}` : `NHL · no game on the board · last slate built ${builtAt(slate.made_at)}`}
          </p>
        </div>
        <div className="topright">
          <nav className="sports" aria-label="Sport">
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/">Home</a>
            <a href="/nfl">NFL</a>
            <a href="/nba">NBA</a>
            <a href="/nhl" aria-current="page">
              NHL
            </a>
            <a href="/soccer">Soccer</a>
            <a href="/cross">Parlays</a>
            <a href="/ladder" className="ladder-tab">GodsEye Ladder Challenge</a>
          </nav>
          <span className="livechip">
            <i></i> Model-only, no media picks
          </span>
        </div>
      </header>
      <div className="layout">
        <nav className="tabs" aria-label="Views">
          {nav.map(([id, label, d]) => (
            <a href={`#${prefix}${id}`} aria-current={tab === id ? "page" : "false"} key={id}>
              <Icon d={d} />
              {label}
            </a>
          ))}
        </nav>
        <div style={{ minWidth: 0 }}>
          {tab === "home" && <HomeTab prefix={prefix} />}
          {tab === "sgp" && <SgpTab prefix={prefix} game={game} />}
          {tab === "mysgp" && <NhlBuildTab prefix={prefix} game={game} tipTime={dropTime} />}
          {tab === "audit" && <NhlAuditTab prefix={prefix} />}
          {tab === "props" && <AnytimeTab />}
          {tab === "ml" && <MoneylineTab />}
          {tab === "multi" && <MultiTab />}
          {tab === "cashed" && <CashedTab />}
          {tab === "board" && <BoardTab />}
          {tab === "model" && <ModelTab />}
        </div>
      </div>
      <footer className="foot">
        For adults of legal betting age in their province. Model output is information, not a promise: most bettors lose over time. If
        gambling is causing you harm, free and confidential help is available in every province:{" "}
        <a href="/responsible-gambling">where to get help</a>. <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
      </footer>
    </div>
  );
}
