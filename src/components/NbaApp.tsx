"use client";

import { AdvisorChat } from "./AdvisorChat";
import { ScreenshotAudit } from "./ScreenshotAudit";
import { PasteTab } from "./PasteSlip";
import { NO_BETS, readBets, subscribeBets, writeBets } from "./betsStore";
import { BankrollStrategy, type Pick as StakePick } from "./BankrollStrategy";
import { useState, useSyncExternalStore } from "react";
import { Logo } from "@/components/Logo";
import { CashedSlip, Slip } from "@/components/Slip";
import { GameStep, GameTabs, type GameTab } from "@/components/GameTabs";
import { splitView, tierSlips } from "@/lib/gameTabs";
import { CASHED_WAGER_RANGE, cashedReturn, cashedWager } from "@/lib/cashed";
import raw from "../../model/nba/output/nba_site.json";
import rawTrack from "../../model/nba/output/nba_track.json";
import rawStrategy from "../../model/nba/output/nba_strategy.json";
import rawCashed from "../../model/nba/output/nba_cashed.json";

/* The NBA side of the console. It mirrors the NFL console's layout and reads the latest slate
   written by `python3 -m nba.run_slate` (model/nba/output/nba_site.json). */

type Leg = { label: string; p: number; price: number | null; reason: string | null; ev?: number | null; kelly_stake?: number | null };
type Ticket = {
  id: string;
  type: string;
  joint: number;
  naive: number;
  book_price: number | null;
  fair_price: number;
  ev: number | null;
  price_is_estimate: boolean;
  legs: Leg[];
};
type Player = {
  name: string;
  team: string;
  status: string;
  role: string;
  role_change: string;
  min_mean: number;
  min_p10: number;
  min_p90: number;
  pts: number;
  reb: number;
  ast: number;
  fg3m: number;
  stl: number;
  blk: number;
  gate_pts: number;
  gate_fg3m: number;
  blowout_exposure: number;
  inout_notes: string;
  adjustments: string[];
};
/** The game's moneyline read (owner, 1 December): the side the engine's own simulation gives the higher win chance. */
type Moneyline = { side: string; p: number; p_raw?: number; price: number | null; book?: string | null; pick: boolean; why?: string | null };
type Three = { ours: number; market: number | null; blend: number };
type Game = {
  id: string;
  home: string;
  away: string;
  tip_utc: string;
  preview: boolean;
  notes: string[];
  tickets: Ticket[];
  moneyline?: Moneyline | null;
  singles: Leg[];
  players: Player[];
  availability: { name: string; status: string; reason: string | null }[];
  card: {
    pace: { ours: number };
    margin_home: Three;
    total: Three;
    market_weight: number;
    win_prob_home: number;
    blowout_prob: number;
    close_prob: number;
    blowout_warning: boolean;
    scripts: { script: string; probability: number; who: string; players: string }[];
  };
};
type Multi = {
  id: string;
  type: string;
  n_legs: number;
  joint: number;
  fair_price: number;
  book_price: number | null;
  ev: number | null;
  parts: { matchup: string; joint: number; legs: Leg[] }[];
};
const slate = raw as unknown as {
  run_at: string; n_sims: number; games: Game[]; book: string | null; multi: Multi[];
  value_locks?: { matchup: string; legs: Leg[] }[];
};
type TrackLeg = { label: string; p: number; price: number | null; result: string; actual: number | null };
type TrackTicket = { id: string; game: string; type: string; result: string; joint: number; price: number | null; hit: number; n: number; legs: TrackLeg[] };
const track = rawTrack as unknown as {
  made_at: string;
  slates: { date: string; issued_at: string; graded: number; won: number; tickets: TrackTicket[] }[];
  totals: Record<string, { tickets: number; won: number; expected: number; units: number }>;
};
const BOOK = slate.book === "draftkings" ? "DraftKings" : slate.book === "bet365" ? "bet365" : "the book";

const TABS = ["home", "sgp", "ml", "multi", "lotto", "strategy", "cashed", "advisor", "shot", "paste", "track", "board", "scripts", "avail", "model"] as const;
type Tab = (typeof TABS)[number];

const TICKET_NAMES: Record<string, string> = {
  props_4: "4-leg props SGP",
  props_4b: "Second 4-leg props SGP",
  props_6: "6-leg props SGP",
  props_8: "8-leg props SGP",
  multi_12: "12 props, 3 games",
  multi_15: "15 props, 3 games",
  multi_all: "All-games slip",
  band_safe6: "Safe 6-leg SGP (+100 to +200)",
  band_real6: "Realistic 6-leg SGP (+201 to +300)",
  band_up6: "Upside 6-leg SGP (+301 to +400)",
  star_6: "Star 6-leg SGP",
  star_8: "Star 8-leg SGP",
  value_locks: "Locks parlay",
  lotto: "Lotto slip",
  moneyline: "Moneyline",
  game_script: "Game-script SGP",
  double_double: "Double-double ticket",
};

function subscribeHash(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}
const readHash = () => window.location.hash.slice(1);
// Tab links are "#sgp" on the site and "#nba-sgp" in the single-file preview, where NFL and NBA share one page.

const pct = (p: number | null | undefined, d = 0) => (p == null ? "n/a" : `${(p * 100).toFixed(d)}%`);
const signed = (v: number | null | undefined) => (v == null ? "n/a" : `${v > 0 ? "+" : ""}${v.toFixed(1)}`);
const american = (a: number | null | undefined) => (a == null ? "no price" : a > 0 ? `+${a}` : `−${Math.abs(a)}`);
const heat = (p: number) => (p >= 0.85 ? 5 : p >= 0.75 ? 4 : p >= 0.65 ? 3 : p >= 0.5 ? 2 : 1);

function tipTime(iso: string) {
  return new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
}
function builtAt(iso: string) {
  return (
    new Date(iso).toLocaleString("en-CA", {
      weekday: "short",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZone: "America/Toronto",
    }) + " ET"
  );
}

function Icon({ d }: { d: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

function Prob({ p }: { p: number }) {
  return (
    <span className="prob" data-heat={heat(p)}>
      {pct(p)}
    </span>
  );
}

function StatusPill({ status }: { status: string }) {
  const cls = status === "confirmed_in" ? "good" : status === "out" || status === "doubtful" ? "bad" : status === "questionable" ? "warn" : "neutral";
  return <span className={`pill ${cls}`}>{status.replace("_", " ")}</span>;
}

const reasons = (r: string | null | undefined) => (r ?? "").split(";").map((x) => x.trim()).filter(Boolean);

/** One algorithm ticket, drawn as the Godseye slip: the same slip as on the landing page, NFL and NHL. */
function TicketCard({ t, game, lock, when }: { t: Ticket; game: Game; lock?: boolean; when?: boolean }) {
  const kind = t.type.replace("preview_", "");
  const single = kind === "moneyline";
  const notes: string[] = single
    ? ["The algorithm's own pick: the side its simulated games give the higher win chance. The price is not an input to the pick."]
    : [`Multiplying the legs would say ${pct(t.naive, 1)}.`];
  if (t.ev != null && !single) notes.push(`Expected value at this price: ${signed(t.ev * 100)}%.`);
  if (!game.preview && t.price_is_estimate) notes.push(`The price is ${BOOK}'s leg prices multiplied together. Its same-game price will be lower.`);
  if (!game.preview && t.ev != null && t.ev < 0) notes.push(`The model rates this below ${BOOK}'s price. On the first graded slate the book's prices were the more accurate.`);
  return (
    <Slip
      title={`${lock ? "Lock · " : ""}${TICKET_NAMES[kind] ?? kind}`}
      meta={`${game.away} @ ${game.home}${when ? ` · ${tipTime(game.tip_utc)}` : ""}`}
      legs={t.legs.map((l) => ({ text: l.label, sub: l.price != null ? `${BOOK} ${american(l.price)}` : undefined, value: pct(l.p) }))}
      why={{ legs: t.legs.map((l) => ({ text: l.label, why: reasons(l.reason) })) }}
      stats={[
        { label: "Chance to hit", value: pct(t.joint, 1), tone: "red" },
        { label: "Chance to miss", value: pct(1 - t.joint, 1) },
        t.book_price == null
          ? { label: "Fair odds", value: american(t.fair_price) }
          : { label: t.price_is_estimate ? "Legs multiplied" : `${BOOK} odds`, value: american(t.book_price) },
      ]}
      note={notes.join(" ")}
      warn={game.preview ? "Model-only: the rung and price have not been checked at bet365." : undefined}
    />
  );
}

function GameHeader({ g }: { g: Game }) {
  const c = g.card;
  return (
    <>
      <div className="section-head">
        <div>
          <h2>
            {g.away} @ {g.home}
          </h2>
          <p className="sub">Tip {tipTime(g.tip_utc)}</p>
        </div>
      </div>
      <div className="envline">
        <span className="pill gold">
          {c.margin_home.blend >= 0 ? g.home : g.away} by {Math.abs(c.margin_home.blend).toFixed(1)}
        </span>
        <span className="pill">Total {c.total.blend.toFixed(1)}</span>
        <span className="pill">
          {g.home} win {pct(c.win_prob_home)}
        </span>
        <span className={`pill ${c.blowout_warning ? "bad" : ""}`}>Blowout {pct(c.blowout_prob)}</span>
        <span className="pill">Close game {pct(c.close_prob)}</span>
      </div>
    </>
  );
}

function ScriptCard({ g }: { g: Game }) {
  const c = g.card;
  return (
    <section className="panel" id={`g-${g.id}`}>
      <GameHeader g={g} />
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr>
              <th></th>
              <th>Our number</th>
              <th>Market</th>
              <th>Blend</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{g.home} margin</td>
              <td className="num">{signed(c.margin_home.ours)}</td>
              <td className="num">{signed(c.margin_home.market)}</td>
              <td className="num">{signed(c.margin_home.blend)}</td>
            </tr>
            <tr>
              <td>Total points</td>
              <td className="num">{c.total.ours.toFixed(1)}</td>
              <td className="num">{c.total.market == null ? "n/a" : c.total.market.toFixed(1)}</td>
              <td className="num">{c.total.blend.toFixed(1)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="sub">
        Pace {c.pace.ours} possessions.{" "}
        {c.margin_home.market == null
          ? "No market line was available, so the blend is our number alone."
          : `The blend leans ${pct(c.market_weight)} on the market.`}
      </p>
      <h3 style={{ marginTop: 14 }}>Most likely scripts</h3>
      <ul className="nba-scripts">
        {c.scripts.map((s) => (
          <li key={s.script}>
            <Prob p={s.probability} />
            <span>
              {s.script}
              <small>{s.who}</small>
              {s.players && <small>{s.players}</small>}
            </span>
          </li>
        ))}
      </ul>
      {c.blowout_warning && (
        <div className="warns" style={{ marginTop: 12 }}>
          <div>
            Blowout warning: starters&apos; higher rungs are left off tickets and every leg must still clear 70% inside the simulated blowouts.
          </div>
        </div>
      )}
    </section>
  );
}

function HomeTab({ prefix }: { prefix: string }) {
  const tickets = slate.games.flatMap((g) => g.tickets.map((t) => ({ g, t })));
  const best = [...tickets].filter((x) => x.t.type.endsWith("props_4")).sort((a, b) => b.t.joint - a.t.joint).slice(0, 3);
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Tonight&apos;s NBA slate</h2>
            <p className="sub">
              {slate.games.length} games · built {builtAt(slate.run_at)} · {slate.n_sims.toLocaleString()} simulated games each
            </p>
          </div>
        </div>
        <div className="nba-grid">
          {slate.games.map((g) => (
            <a className="nba-card" href={`#${prefix}sgp.${g.id}`} key={g.id}>
              <h3>
                {g.away} @ {g.home}
              </h3>
              <span className="sub">Tip {tipTime(g.tip_utc)}</span>
              <span>
                <span className="pill gold">
                  {g.card.margin_home.blend >= 0 ? g.home : g.away} by {Math.abs(g.card.margin_home.blend).toFixed(1)}
                </span>{" "}
                <span className="pill">Total {g.card.total.blend.toFixed(1)}</span>{" "}
                <span className={`pill ${g.card.blowout_warning ? "bad" : ""}`}>Blowout {pct(g.card.blowout_prob)}</span>
              </span>
              <span className="sub">
                {g.tickets.length ? `${g.tickets.length} tickets` : "No bet"} · {g.availability.filter((a) => a.status === "questionable").length} questionable
              </span>
            </a>
          ))}
        </div>
      </section>
      <ValueLocks />
      {best.length > 0 && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Highest-probability 4-leg tickets</h2>
              <p className="sub">Ranked by the model&apos;s chance that every leg hits. Every game has its own tab under Game SGPs.</p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {best.map(({ g, t }) => (
              <div key={t.id}>
                <p className="sub" style={{ margin: "0 0 6px" }}>
                  {g.away} @ {g.home}
                </p>
                <TicketCard t={t} game={g} />
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  );
}


/** Slip-eligible legs priced in the value range, with the parlay the algorithm builds from them. */
function ValueLocks() {
  const rows = (slate.value_locks ?? []).flatMap((v) => v.legs.map((l) => ({ m: v.matchup, l }))).sort((a, b) => b.l.p - a.l.p);
  const parlay = slate.multi?.find((m) => m.type === "value_locks");
  if (!rows.length) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Locks of the evening</h2>
          <p className="sub">
            The algorithm&apos;s strongest legs priced between −300 and +100 at {BOOK}. Every one clears the slip rules.
            {parlay && <> The parlay built from them is under Multi-game slips: {pct(parlay.joint, 1)} chance, {american(parlay.book_price)}.</>}
          </p>
        </div>
      </div>
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr>
              {["Leg", "Game", "Model", BOOK].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ m, l }) => (
              <tr key={m + l.label}>
                <td>
                  <b>{l.label}</b>
                </td>
                <td>{m}</td>
                <td className="num">
                  <Prob p={l.p} />
                </td>
                <td className="num">{american(l.price)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/* Slips by game (owner, 1 December 2026). The core card is one slip per game, its highest-chance 4-leg (the Lock).
   On a game's own tab the Lock comes first, then the second 4-leg and the Star slips, then the longer slips. */
const kindOf = (t: Ticket) => t.type.replace("preview_", "");
const CORE_KINDS = ["props_4", "props_4b"];
const NEXT_KINDS = ["props_4", "props_4b", "star_6", "star_8"];
const REST_KINDS = ["props_6", "props_8", "band_up6", "band_safe6", "band_real6", "game_script", "double_double"];
const isMl = (t: Ticket) => kindOf(t) === "moneyline";
const tiersOf = (g: Game) => tierSlips(g.tickets.filter((t) => !isMl(t)), kindOf, (t) => t.joint, CORE_KINDS, NEXT_KINDS, REST_KINDS);
/** The read for the board. Until the engine's own line is in the output, the side and chance come from its game card. */
const moneylineOf = (g: Game): Moneyline =>
  g.moneyline ?? { side: g.card.win_prob_home >= 0.5 ? g.home : g.away, p: Math.max(g.card.win_prob_home, 1 - g.card.win_prob_home), price: null, pick: false };
const matchup = (g: Game) => `${g.away} @ ${g.home}`;
const slips = (n: number) => `${n} ${n === 1 ? "slip" : "slips"}`;

function CoreCard() {
  const cores = slate.games.map((g) => ({ g, t: tiersOf(g).core }));
  const none = cores.filter((c) => !c.t).map((c) => matchup(c.g));
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Core card</h2>
          <p className="sub">
            One slip per game: the game&apos;s highest-chance 4-leg, its Lock. Each game&apos;s other slips are on its own tab.
          </p>
        </div>
      </div>
      {cores.some((c) => c.t) ? (
        <div className="gs-slips ge-set">{cores.map(({ g, t }) => t && <TicketCard t={t} game={g} lock when key={t.id} />)}</div>
      ) : (
        <p className="empty">No core slip today: no game has a 4-leg that clears the rules.</p>
      )}
      {none.length > 0 && cores.some((c) => c.t) && <p className="sub">No 4-leg cleared the rules in: {none.join(", ")}.</p>}
    </section>
  );
}

function GameSlips({ g, base, tabs }: { g: Game; base: string; tabs: GameTab[] }) {
  const { core, next, rest } = tiersOf(g);
  return (
    <section className="panel">
      <GameHeader g={g} />
      {g.tickets.length > 0 ? (
        <>
          {core && (
            <>
              <h3 className="ge-set-title">Core slip</h3>
              <div className="gs-slips ge-set">
                <TicketCard t={core} game={g} lock />
              </div>
            </>
          )}
          {next.length > 0 && (
            <>
              <h3 className="ge-set-title">More slips for this game</h3>
              <div className="gs-slips ge-set">
                {next.map((t) => (
                  <TicketCard t={t} game={g} key={t.id} />
                ))}
              </div>
            </>
          )}
          {g.tickets.some(isMl) && (
            <>
              <h3 className="ge-set-title">Moneyline</h3>
              <div className="gs-slips ge-set">
                {g.tickets.filter(isMl).map((t) => (
                  <TicketCard t={t} game={g} key={t.id} />
                ))}
              </div>
            </>
          )}
          {rest.length > 0 && (
            <>
              <h3 className="ge-set-title">Longer shots</h3>
              <p className="sub" style={{ margin: 0 }}>
                More legs or a longer price, so a lower chance than the core slip.
              </p>
              <div className="gs-slips ge-set">
                {rest.map((t) => (
                  <TicketCard t={t} game={g} key={t.id} />
                ))}
              </div>
            </>
          )}
        </>
      ) : (
        <p className="empty">No bet for this game.</p>
      )}
      {g.notes
        .filter((n) => !n.startsWith("MODEL-ONLY"))
        .map((n) => (
          <p className="sub" key={n}>
            {n.replace("game_script:", "Game-script ticket:").replace("double_double:", "Double-double ticket:").replace("props_4b:", "Second 4-leg ticket:").replace("props_4:", "4-leg ticket:").replace("props_6:", "6-leg ticket:")}
          </p>
        ))}
      {g.singles.length > 0 && (
        <>
          <h3 style={{ marginTop: 14 }}>Singles (edge rungs, straight bets only)</h3>
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Leg</th>
                  <th>Model</th>
                  <th>Book</th>
                  <th>Expected value</th>
                  <th>Stake (quarter Kelly)</th>
                </tr>
              </thead>
              <tbody>
                {g.singles.map((s) => (
                  <tr key={s.label}>
                    <td>{s.label}</td>
                    <td>
                      <Prob p={s.p} />
                    </td>
                    <td className="num">{american(s.price)}</td>
                    <td className="num">{signed((s.ev ?? 0) * 100)}%</td>
                    <td className="num">{pct(s.kelly_stake, 2)} of bankroll</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <GameStep base={base} current={g.id} games={tabs} />
    </section>
  );
}

function SgpTab({ prefix, game }: { prefix: string; game: string | null }) {
  const anyPreview = slate.games.some((g) => g.preview);
  const base = `${prefix}sgp`;
  const open = slate.games.find((g) => g.id === game) ?? null;
  const tabs: GameTab[] = slate.games.map((g) => ({ id: g.id, label: matchup(g), sub: `${tipTime(g.tip_utc)} · ${g.tickets.length ? slips(g.tickets.length) : "no bet"}` }));
  const nCore = slate.games.filter((g) => tiersOf(g).core).length;
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Game SGPs</h2>
            <p className="sub">Each game has its own tab. The core card comes first: one slip per game.</p>
          </div>
        </div>
        <GameTabs base={base} current={open ? open.id : null} coreSub={`${slips(nCore)} · one per game`} games={tabs} />
      </section>
      {anyPreview && (
        <section className="panel">
          <div className="warns">
            <div>
              These are model-only tickets. No bet365 prices are loaded yet, so the thresholds are standard milestones (10+, 15+, 20+ and so
              on), not rungs read from the book. Check that each rung exists and what it pays before you place anything. Only players
              cleared on the official injury report are used.
            </div>
          </div>
        </section>
      )}
      {open ? <GameSlips g={open} base={base} tabs={tabs} key={open.id} /> : <CoreCard />}
    </>
  );
}

/** Moneylines (owner, 1 December): the picks that clear the bar as slips, then every game's read on one board. */
function MoneylineTab() {
  const picks = slate.games.flatMap((g) => g.tickets.filter(isMl).map((t) => ({ g, t })));
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Moneyline picks</h2>
            <p className="sub">
              The side the algorithm&apos;s own simulated games give the higher win chance, issued as a single when that chance clears the bar. Odds never
              choose the side.
            </p>
          </div>
        </div>
        {picks.length ? (
          <div className="gs-slips ge-set">
            {picks.map(({ g, t }) => (
              <TicketCard t={t} game={g} when key={t.id} />
            ))}
          </div>
        ) : (
          <p className="empty">No moneyline pick tonight: no side clears the bar.</p>
        )}
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Moneyline board</h2>
            <p className="sub">Every game: the algorithm&apos;s side, its win chance and the price {BOOK} lists for it.</p>
          </div>
        </div>
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr>
                {["Game", "Tip", "Algorithm's side", "Win chance", "Listed", "Status"].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {slate.games.map((g) => {
                const m = moneylineOf(g);
                return (
                  <tr key={g.id}>
                    <td>
                      <b>{matchup(g)}</b>
                    </td>
                    <td>{tipTime(g.tip_utc)}</td>
                    <td>{m.side}</td>
                    <td className="num">{pct(m.p, 1)}</td>
                    <td className="num">{m.price == null ? "not listed" : `${BOOK} ${american(m.price)}`}</td>
                    <td>{m.pick ? <span className="pill good">Pick</span> : "under the bar a moneyline pick needs"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

function MultiTab() {
  if (!slate.multi?.length)
    return (
      <section className="panel">
        <p className="empty">No multi-game slip today.</p>
      </section>
    );
  return (
    <>
      <section className="panel">
        <p className="sub" style={{ margin: 0 }}>
          Slips that join legs from several games. Games do not affect each other, so a slip&apos;s chance is each game&apos;s
          counted chance multiplied together. Prices are {BOOK}&apos;s leg prices multiplied.
          {slate.multi.some((m) => m.type === "lotto") && " The lotto ticket has its own tab."}
        </p>
      </section>
      {slate.multi
        .filter((m) => m.type !== "lotto")
        .map((m) => (
          <MultiSlip m={m} key={m.id} />
        ))}
    </>
  );
}

/** The lotto ticket: every game's longest price-band slip joined into one long shot. */
function LottoTab() {
  const lotto = slate.multi?.find((m) => m.type === "lotto");
  if (!lotto)
    return (
      <section className="panel">
        <div className="section-head">
          <h2>Lotto ticket</h2>
        </div>
        <p className="empty">No lotto ticket today: it needs a price-band slip in every game on the slate.</p>
      </section>
    );
  return (
    <>
      <section className="panel">
        <p className="sub" style={{ margin: 0 }}>
          One long-shot slip for the night: each game&apos;s longest-priced 6-leg slip joined into one. Every leg is still rated 75% or
          better on its own, but all {lotto.n_legs} have to hit. The model gives it a {pct(lotto.joint, 1)} chance, so expect it to lose
          about {Math.round(1 / lotto.joint) - 1} times in {Math.round(1 / lotto.joint)}. Stake it small.
        </p>
      </section>
      <MultiSlip m={lotto} />
    </>
  );
}

/** A slip that joins legs from several games, drawn as one Godseye slip. */
function MultiSlip({ m }: { m: Multi }) {
  const title = m.type === "lotto" ? "Lotto slip" : m.type === "value_locks" ? "Locks parlay" : `${m.n_legs}-leg multi-game`;
  return (
    <div className="gs-slips ge-set ge-wide">
      <Slip
        title={title}
        meta={`${m.n_legs} props · ${m.parts.length} games`}
        legs={m.parts.flatMap((p) => p.legs.map((l) => ({ text: l.label, sub: `${p.matchup} · ${BOOK} ${american(l.price)}`, value: pct(l.p) })))}
        stats={[
          { label: "Chance to hit", value: pct(m.joint, 1), tone: "red" },
          { label: "Chance to miss", value: pct(1 - m.joint, 1) },
          { label: "Fair odds", value: american(m.fair_price) },
          { label: "Legs multiplied", value: american(m.book_price) },
        ]}
        note={
          `Each game's part: ${m.parts.map((p) => `${p.matchup} ${pct(p.joint)}`).join(", ")}.` +
          (m.ev != null ? ` Model against the price: ${signed(m.ev * 100)}%.` : "")
        }
      />
    </div>
  );
}

function ResultPill({ r }: { r: string }) {
  const cls = r === "won" ? "good" : r === "lost" ? "bad" : r === "pending" ? "gold" : "neutral";
  return <span className={`pill ${cls}`}>{r === "won" ? "Cashed" : r === "lost" ? "Lost" : r === "pending" ? "Pending" : "Void"}</span>;
}

type StrategyRow = { slip: string; type: string; stake: number; chance: number; price: number; profit: number };
type Strategy = {
  date: string;
  built: string;
  intro: string;
  notes: string[];
  bankrolls: { size: number; staked: number; reserve: number; win_chance: number; lose_all: number; typical: number; rows: StrategyRow[] }[];
  cross_game: { name: string; chance: number; price: number; min_price: number; legs: { game: string; label: string; p: number; price: number }[] };
};
const strategy = rawStrategy as unknown as Strategy;

function StrategyHead({ title, sub }: { title: string; sub?: string }) {
  return (
    <div className="section-head">
      <div>
        <h2>{title}</h2>
        {sub && <p className="sub">{sub}</p>}
      </div>
    </div>
  );
}

/** Staking plans for one night's slips at two bankroll sizes. Hidden once that night is over. */
const TICKET_NAME: Record<string, string> = { props_4: "4-leg props SGP", props_4b: "Second 4-leg props SGP", props_6: "6-leg props SGP" };
/** Tonight's slips and singles for the "size a pick" box. A slip's multiplied leg prices are an estimate, so no price is filled in for it. */
const stakePicks: StakePick[] = slate.games
  .filter((g) => !g.preview)
  .flatMap((g) => [
    ...g.tickets.map((t) => ({
      id: t.id,
      label: `${g.away} @ ${g.home}: ${TICKET_NAME[t.type] ?? t.type}`,
      chance: t.joint,
      price: t.price_is_estimate ? null : t.book_price,
    })),
    ...g.singles
      .filter((l) => l.price != null)
      .map((l, i) => ({ id: `${g.id}-single-${i}`, label: `${g.away} @ ${g.home}: ${l.label} (single)`, chance: l.p, price: l.price })),
  ]);

/** The personal bankroll settings, then the posted staking plan for one night's slips. The plan is hidden once that night is over. */
function StrategyTab() {
  // the plan is for the slate dated `strategy.date` (Eastern); it goes stale the next morning
  const [stale] = useState(() => new Date(Date.now() - 11 * 3600e3).toISOString().slice(0, 10) > strategy.date);
  if (stale) return <BankrollStrategy picks={stakePicks} />;
  return (
    <>
      <BankrollStrategy picks={stakePicks} />
      <section className="panel">
        <StrategyHead title="Posted plan for tonight" sub={strategy.built} />
        <p className="sub" style={{ maxWidth: "75ch" }}>
          {strategy.intro}
        </p>
      </section>
      {strategy.bankrolls.map((b) => (
        <section className="panel" key={b.size}>
          <StrategyHead title={`$${b.size} bankroll`} sub={`Stake $${b.staked}, hold $${b.reserve} in reserve`} />
          <div className="kpis" style={{ marginBottom: 12 }}>
            {[
              ["Staked", `$${b.staked}`],
              ["Chance of a winning night", pct(b.win_chance)],
              ["Typical night", `about +$${b.typical}`],
              ["Lose all staked", pct(b.lose_all)],
            ].map(([k, v]) => (
              <div className="kpi" key={k}>
                <div className="k">{k}</div>
                <div className="v">{v}</div>
              </div>
            ))}
          </div>
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  {["Slip", "Type", "Stake", "Model chance", "Listed price", "Profit if it cashes"].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {b.rows.map((r) => (
                  <tr key={r.slip}>
                    <td>
                      <b>{r.slip}</b>
                    </td>
                    <td>{r.type}</td>
                    <td className="num">${r.stake}</td>
                    <td className="num">{pct(r.chance, r.chance < 0.1 ? 1 : 0)}</td>
                    <td className="num">{american(r.price)}</td>
                    <td className="num">about ${r.profit}</td>
                  </tr>
                ))}
                <tr>
                  <td>Held in reserve</td>
                  <td />
                  <td className="num">${b.reserve}</td>
                  <td />
                  <td />
                  <td />
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      ))}
      <section className="panel">
        <StrategyHead
          title={strategy.cross_game.name}
          sub={`Model chance about ${pct(strategy.cross_game.chance)} · listed ${american(strategy.cross_game.price)} · take only at ${american(strategy.cross_game.min_price)} or better`}
        />
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr>
                <th>Game</th>
                <th>Leg</th>
                <th>Model</th>
                <th>{BOOK}</th>
              </tr>
            </thead>
            <tbody>
              {strategy.cross_game.legs.map((l) => (
                <tr key={l.label}>
                  <td>{l.game}</td>
                  <td>
                    <b>{l.label}</b>
                  </td>
                  <td className="num">{pct(l.p)}</td>
                  <td className="num">{american(l.price)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel">
        <StrategyHead title="How to use it" />
        <ul className="why">
          {strategy.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </section>
    </>
  );
}

type CashedSlip = {
  id: string; date: string; game: string; type: string; n_legs: number; price: number; chance: number;
  stake: number; returned: number; profit: number; legs: { label: string; actual: number | null }[];
};
type Cashed = {
  made_at: string; from: string | null; to: string | null; issued: number; cashed: number;
  all_staked: number; all_net: number;
  nights: { date: string; issued: number; cashed: number }[];
  stake_rule: { long_price: number; long: number; short: number };
  slips: CashedSlip[];
};
const cashed = rawCashed as unknown as Cashed;
const money = (v: number) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const longDate = (d: string) => new Date(d + "T12:00:00Z").toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" });

/** Winning algorithm slips, each with a wager: a random example amount (src/lib/cashed.ts). No count of slips issued or lost. */
const shortDate = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

function CashedTab() {
  if (!cashed.slips.length)
    return (
      <section className="panel">
        <StrategyHead title="Cashed slips" />
        <p className="empty">No graded slips yet.</p>
      </section>
    );
  const wager = (s: { id: string }) => cashedWager(s.id);
  const back = (s: { id: string; price: number }) => cashedReturn(wager(s), s.price) ?? 0;
  const staked = cashed.slips.reduce((a, s) => a + wager(s), 0);
  const returned = cashed.slips.reduce((a, s) => a + back(s), 0);
  return (
    <>
      <section className="panel">
        <StrategyHead
          title="Cashed slips"
          sub={`Algorithm slips that won, ${cashed.from ? longDate(cashed.from) : ""} to ${cashed.to ? longDate(cashed.to) : ""}`}
        />
        <div className="kpis" style={{ marginBottom: 12 }}>
          {[
            ["Wagered", money(staked)],
            ["Total cashed", money(returned)],
          ].map(([k, v]) => (
            <div className="kpi" key={k}>
              <div className="k">{k}</div>
              <div className="v">{v}</div>
            </div>
          ))}
        </div>
        <p className="sub" style={{ maxWidth: "80ch" }}>
          This page lists winning slips only; slips that lost are not shown. Wagers are example amounts between ${CASHED_WAGER_RANGE[0]} and ${CASHED_WAGER_RANGE[1]}, not bets that were placed. Returns use the listed price, which is{" "}
          {BOOK}&apos;s leg prices multiplied together; a real same-game price pays less. Every slip was issued before tip-off and graded from
          the official box score.
        </p>
      </section>
      {cashed.nights
        .filter((n) => n.cashed > 0)
        .sort((a, b) => (a.date < b.date ? 1 : -1))
        .map((n) => (
          <section className="panel" key={n.date}>
            <StrategyHead title={longDate(n.date)} />
            <div className="gs-slips ge-set">
              {cashed.slips
                .filter((s) => s.date === n.date)
                .map((s) => (
                  <CashedSlip
                    key={s.id}
                    title={`${s.game} · ${s.type}`}
                    pills={[shortDate(s.date)]}
                    legs={s.legs.map((l) => l.label)}
                    model={pct(s.chance, 1)}
                    price={american(s.price)}
                    stake={money(wager(s))}
                    cashed={money(back(s))}
                  />
                ))}
            </div>
          </section>
        ))}
    </>
  );
}

function TrackTab() {
  const [open, setOpen] = useState<string | null>(null);
  const order = ["props_4", "props_6", "props_8", "multi_12", "multi_15", "multi_all"];
  const rows = order.filter((k) => track.totals[k]).map((k) => ({ k, ...track.totals[k] }));
  const all = rows.reduce((a, r) => ({ tickets: a.tickets + r.tickets, won: a.won + r.won, expected: a.expected + r.expected, units: a.units + r.units }), { tickets: 0, won: 0, expected: 0, units: 0 });
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Track record</h2>
            <p className="sub">Every slip issued here, graded from the official box score. Updated {builtAt(track.made_at)}.</p>
          </div>
        </div>
        {rows.length === 0 ? (
          <p className="empty">Nothing graded yet.</p>
        ) : (
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Slip</th>
                  <th>Graded</th>
                  <th>Cashed</th>
                  <th>Model expected</th>
                  <th>Units at 1 per slip</th>
                </tr>
              </thead>
              <tbody>
                {[...rows, { k: "all", ...all }].map((r) => (
                  <tr key={r.k}>
                    <td>{r.k === "all" ? <b>All slips</b> : (TICKET_NAMES[r.k] ?? r.k)}</td>
                    <td className="num">{r.tickets}</td>
                    <td className="num">{r.won}</td>
                    <td className="num">{r.expected.toFixed(1)}</td>
                    <td className="num">{signed(r.units)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="sub">
          Units use {BOOK}&apos;s leg prices multiplied together; a real same-game price pays less. A short record like this one is mostly
          luck in either direction.
        </p>
      </section>
      {track.slates.map((sl) => (
        <section className="panel" key={sl.date}>
          <div className="section-head">
            <div>
              <h2>{new Date(sl.date + "T12:00:00Z").toLocaleDateString("en-CA", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" })}</h2>
              <p className="sub">
                Issued {builtAt(sl.issued_at)} · {sl.graded ? `${sl.won} of ${sl.graded} cashed` : `${sl.tickets.length} slips pending`}
              </p>
            </div>
          </div>
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Game</th>
                  <th>Slip</th>
                  <th>Result</th>
                  <th>Legs hit</th>
                  <th>Model chance</th>
                  <th>Price</th>
                </tr>
              </thead>
              <tbody>
                {sl.tickets.map((t) => (
                  <TrackRow key={t.id} t={t} open={open === t.id} toggle={() => setOpen(open === t.id ? null : t.id)} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </>
  );
}

function TrackRow({ t, open, toggle }: { t: TrackTicket; open: boolean; toggle: () => void }) {
  return (
    <>
      <tr onClick={toggle} style={{ cursor: "pointer" }}>
        <td>{t.game}</td>
        <td>{TICKET_NAMES[t.type] ?? t.type}</td>
        <td>
          <ResultPill r={t.result} />
        </td>
        <td className="num">{t.result === "pending" ? `${t.n} legs` : `${t.hit} of ${t.n}`}</td>
        <td className="num">{pct(t.joint, 1)}</td>
        <td className="num">{american(t.price)}</td>
      </tr>
      {open && (
        <tr>
          <td colSpan={6}>
            <ul className="why">
              {t.legs.map((l) => (
                <li key={l.label}>
                  {l.label} · model {pct(l.p)} · {american(l.price)} · <ResultPill r={l.result} />
                  {l.actual != null && l.result !== "void" ? ` (finished with ${l.actual})` : ""}
                </li>
              ))}
            </ul>
          </td>
        </tr>
      )}
    </>
  );
}

function BoardTab() {
  const [gid, setGid] = useState(slate.games[0]?.id ?? "");
  const [open, setOpen] = useState<string | null>(null);
  const g = slate.games.find((x) => x.id === gid) ?? slate.games[0];
  if (!g) return <section className="panel"><p className="empty">No games on the slate.</p></section>;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Projection board</h2>
          <p className="sub">Averages across the simulated games, if the player takes the floor. Click a row for the adjustments behind it.</p>
        </div>
        <select className="nba-select" value={g.id} onChange={(e) => setGid(e.target.value)} aria-label="Game">
          {slate.games.map((x) => (
            <option key={x.id} value={x.id}>
              {x.away} @ {x.home}
            </option>
          ))}
        </select>
      </div>
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr>
              <th>Player</th>
              <th>Status</th>
              <th>Role</th>
              <th>Minutes (10th to 90th)</th>
              <th>PTS</th>
              <th>REB</th>
              <th>AST</th>
              <th>3PM</th>
              <th>STL</th>
              <th>BLK</th>
              <th>Shooting gate</th>
            </tr>
          </thead>
          <tbody>
            {g.players.map((p) => (
              <FragmentRow key={p.name} p={p} open={open === p.name} toggle={() => setOpen(open === p.name ? null : p.name)} />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function FragmentRow({ p, open, toggle }: { p: Player; open: boolean; toggle: () => void }) {
  return (
    <>
      <tr onClick={toggle} style={{ cursor: "pointer" }}>
        <td>
          <b>{p.name}</b> <span className="sub">{p.team}</span>
        </td>
        <td>
          <StatusPill status={p.status} />
        </td>
        <td>{p.role}</td>
        <td className="num">
          {p.min_mean.toFixed(1)} ({p.min_p10.toFixed(0)} to {p.min_p90.toFixed(0)})
        </td>
        <td className="num">{p.pts.toFixed(1)}</td>
        <td className="num">{p.reb.toFixed(1)}</td>
        <td className="num">{p.ast.toFixed(1)}</td>
        <td className="num">{p.fg3m.toFixed(1)}</td>
        <td className="num">{p.stl.toFixed(1)}</td>
        <td className="num">{p.blk.toFixed(1)}</td>
        <td>
          <span className={`pill ${p.gate_pts ? "good" : "neutral"}`}>points {p.gate_pts ? "pass" : "fail"}</span>{" "}
          <span className={`pill ${p.gate_fg3m ? "good" : "neutral"}`}>threes {p.gate_fg3m ? "pass" : "fail"}</span>
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={11}>
            <div className="why">
              {p.role_change && (
                <p>
                  <b>Role change:</b> {p.role_change}
                </p>
              )}
              <p>
                <b>What moved the projection from baseline:</b>
              </p>
              <ul>
                {p.adjustments.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
              {p.inout_notes && (
                <p>
                  <b>Teammates in and out:</b> {p.inout_notes}
                </p>
              )}
              <p>
                <b>Blowout exposure:</b> {pct(p.blowout_exposure)} of his points, rebounds and assists are lost in simulated blowouts.
              </p>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

function AvailTab() {
  return (
    <>
      <section className="panel">
        <p className="sub" style={{ margin: 0 }}>
          From the official NBA injury report as of {builtAt(slate.run_at)}. Only players marked available, or not listed on a report their
          team has filed, can go on a ticket. Everyone else is held off until a later report clears them.
        </p>
      </section>
      {slate.games.map((g) => (
        <section className="panel" key={g.id}>
          <div className="section-head">
            <div>
              <h2>
                {g.away} @ {g.home}
              </h2>
            </div>
          </div>
          {g.availability.length === 0 ? (
            <p className="empty">Everyone on both rosters is cleared.</p>
          ) : (
            <div className="scroll">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Player</th>
                    <th>Status</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {g.availability.map((a) => (
                    <tr key={a.name}>
                      <td>{a.name}</td>
                      <td>
                        <StatusPill status={a.status} />
                      </td>
                      <td>{a.reason ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
    </>
  );
}

function ModelTab() {
  const rules = [
    ["Algorithm only", "Every pick comes from the model's own output. No expert, media or consensus picks."],
    ["No verified availability, no leg", "A player without a cleared status on the official injury report cannot be on a ticket."],
    ["70% floor", "Every same-game parlay leg must have a model chance of 70% or better. Lower-chance value rungs are straight singles only."],
    ["Three props tickets per game", "A 4-leg, a 6-leg and an 8-leg from points, rebounds, assists and threes, best legs from either team."],
    ["Only rungs the book lists", "Legs are milestone rungs read from the book's ladder, each checked against the player's over/under line."],
    ["Game script first", "The game is simulated before any player number. Blowout risk is checked before a leg is considered."],
    ["Counted, never multiplied", "A ticket's chance is the share of simulated games in which every leg hits."],
    ["Every number explained", "Each projection lists what moved it from the player's baseline."],
  ];
  const tested = [
    ["Legs the model called 70 to 80%", "hit 77.1%", "79,294 legs"],
    ["Legs the model called 80 to 90%", "hit 86.3%", "71,821 legs"],
    ["Final margin inside the simulated 10 to 90% band", "79.4% of games", "target 80%"],
    ["Blowouts", "predicted 45.7%, actual 47.0%", "2,462 games"],
    ["4-leg tickets", "modelled 63.0%, hit 64.8%", "2,462 tickets"],
    ["6-leg tickets", "modelled 46.4%, hit 51.0%", "2,462 tickets"],
  ];
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>How the NBA model works</h2>
            <p className="sub">Each game is played 10,000 times. Players are simulated inside those same games.</p>
          </div>
        </div>
        <ol>
          <li>Availability: who is cleared, questionable or out, from the official injury report.</li>
          <li>Game script: pace, margin and total, blended with the market line, then 10,000 simulated games.</li>
          <li>Minutes: each player&apos;s minutes in each simulated game, including who sits in a blowout.</li>
          <li>Rates: per-minute shots, rebounds, assists, steals and blocks, moved by recent form, the opponent and who is out.</li>
          <li>Player simulation: each simulated game&apos;s team totals are shared out among the players on the floor.</li>
          <li>Tickets: legs that clear the rules, combined by their joint chance.</li>
        </ol>
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Rules</h2>
          </div>
        </div>
        <div className="scroll">
          <table className="tbl">
            <tbody>
              {rules.map(([a, b]) => (
                <tr key={a}>
                  <td>
                    <b>{a}</b>
                  </td>
                  <td>{b}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>How it tested</h2>
            <p className="sub">Walk-forward over 2024-25 and 2025-26, using only what was known before each tip-off.</p>
          </div>
        </div>
        <div className="scroll">
          <table className="tbl">
            <tbody>
              {tested.map(([a, b, c]) => (
                <tr key={a}>
                  <td>{a}</td>
                  <td className="num">{b}</td>
                  <td className="sub">{c}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="warns" style={{ marginTop: 12 }}>
          <div>
            The test measured how often legs hit, not profit. There were no historical bet365 prices to test against, so nothing here shows
            the model beats the book. Known weak spots: double-doubles and triple-doubles are under-forecast, and the model has no data on
            defensive schemes or individual matchups.
          </div>
        </div>
      </section>
    </>
  );
}

/** Paste a slip on the NBA side. A saved bet joins the same list the NFL side's "My bets" shows. */
function NbaPaste() {
  const bets = useSyncExternalStore(subscribeBets, readBets, () => NO_BETS);
  const [saved, setSaved] = useState(0);
  return (
    <>
      {saved > 0 && (
        <section className="panel">
          <p className="sub" style={{ margin: 0 }}>
            Saved. It counts toward tonight in Bankroll Strategy, and it is listed with your other bets under{" "}
            <a href="/nfl#bets">My bets</a>, where you mark it won or lost.
          </p>
        </section>
      )}
      {/* a new key after each save gives an empty form */}
      <PasteTab
        key={saved}
        defaultSport="NBA"
        bets={bets}
        onSave={(b) => {
          writeBets([b, ...readBets()]);
          setSaved((n) => n + 1);
        }}
      />
      <p className="t-note">Your bets are saved in this browser only. They are not sent anywhere, and clearing your browser data removes them.</p>
    </>
  );
}

export default function NbaApp({ prefix = "" }: { prefix?: string } = {}) {
  const raw_hash = useSyncExternalStore(subscribeHash, readHash, () => "");
  const hash = raw_hash.startsWith(prefix) ? raw_hash.slice(prefix.length) : "";
  const { view, game } = splitView(hash);
  const tab: Tab = (TABS as readonly string[]).includes(view) ? (view as Tab) : "home";
  const hasLotto = !!slate.multi?.some((m) => m.type === "lotto");
  // [view, label, icon, the group heading shown above it]
  const all: [Tab, string, string, string?][] = [
    ["home", "Home", "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"],
    ["sgp", "Game SGPs", "M8 12h8M12 8v8M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0", "Picks"],
    ["ml", "Moneylines", "M4 18l5-6 4 3 7-9M15 6h5v5"],
    ["multi", "Multi-game slips", "M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5"],
    ["lotto", "Lotto ticket", "M4 8h16v3a2 2 0 0 0 0 4v3H4v-3a2 2 0 0 0 0-4zM10 8v10"],
    ["strategy", "Bankroll Strategy", "M4 19h16M6 16V8M11 16V5M16 16v-6"],
    ["cashed", "Cashed slips", "M5 12l4 4 10-10M4 20h16"],
    ["advisor", "Advisor chat", "M4 5h16v11H9l-5 4z", "Tools"],
    ["shot", "Audit a screenshot", "M4 8h3l2-3h6l2 3h3v11H4zM12 17a3.5 3.5 0 1 0 0-7a3.5 3.5 0 0 0 0 7z"],
    ["paste", "Paste a slip", "M9 4h6v3H9zM7 5H5v15h14V5h-2M8 12h8M8 16h5"],
    ["board", "Projection board", "M4 6h16M4 12h16M4 18h10"],
    ["scripts", "Game scripts", "M4 5h16M4 12h10M4 19h16M17 9l3 3-3 3"],
    ["avail", "Availability", "M4 12l5 5L20 6"],
    ["model", "Model & rules", "M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2", "Model"],
  ];
  // a tab with nothing issued today is left out of the menu (the 12-prop, 15-prop and lotto slips stopped on 1 December)
  const hasMulti = !!slate.multi?.some((m) => m.type !== "lotto");
  const nav = all.filter(([id]) => (id !== "lotto" || hasLotto) && (id !== "multi" || hasMulti));
  return (
    <div className="wrap">
      <header className="mast">
        <div className="brand">
          <Logo />
          <p id="meta">
            NBA · {slate.games.length} games · built {builtAt(slate.run_at)}
          </p>
        </div>
        <div className="topright">
          {/* Plain links on purpose: each sport page loads its own data and scripts, so switching is a full page load. */}
          <nav className="sports" aria-label="Sport">
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/">Home</a>
            <a href="/nfl">NFL</a>
            <a href="/nba" aria-current="page">
              NBA
            </a>
            <a href="/nhl">NHL</a>
            <a href="/cross">Cross</a>
          </nav>
          <span className="livechip">
            <i></i> Model-only, no media picks
          </span>
        </div>
      </header>
      <div className="layout">
        <nav className="tabs" aria-label="Views">
          {nav.map(([id, label, d, group]) => (
            <span key={id} style={{ display: "contents" }}>
              {group && <span className="navgrp">{group}</span>}
              <a href={`#${prefix}${id}`} aria-current={tab === id ? "page" : "false"}>
                <Icon d={d} />
                {label}
              </a>
            </span>
          ))}
        </nav>
        <div style={{ minWidth: 0 }}>
          {tab === "home" && <HomeTab prefix={prefix} />}
          {tab === "sgp" && <SgpTab prefix={prefix} game={game} />}
          {tab === "ml" && <MoneylineTab />}
          {tab === "multi" && <MultiTab />}
          {tab === "lotto" && <LottoTab />}
          {tab === "strategy" && <StrategyTab />}
          {tab === "cashed" && <CashedTab />}
          {tab === "advisor" && <AdvisorChat sport="NBA" />}
          {tab === "shot" && <ScreenshotAudit defaultSport="NBA" />}
          {tab === "paste" && <NbaPaste />}
          {tab === "track" && <TrackTab />}
          {tab === "board" && <BoardTab />}
          {tab === "scripts" && slate.games.map((g) => <ScriptCard g={g} key={g.id} />)}
          {tab === "avail" && <AvailTab />}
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
