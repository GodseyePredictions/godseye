"use client";

import { createContext, useContext, useSyncExternalStore } from "react";
import { Logo } from "@/components/Logo";
import { Slip, american, pct } from "@/components/Slip";
import { GameStep, GameTabs, type GameTab } from "@/components/GameTabs";
import { splitView, tierSlips } from "@/lib/gameTabs";
import { dayInView, dayLabel, kickedOff, leagueList, roundDays } from "@/lib/soccerDays";
import site from "../../model/soccer/output/soccer_site.json";
import round from "../../model/soccer/output/soccer_round.json";

/* The soccer side of the console (owner, 2 December 2026: a test build). It follows the NHL console's layout and reads
   the slates written by `python3 -m soccer.run_daily`. Every ticket is shown as a set slip. Soccer picks come only from
   the soccer engine.

   A league round runs over several days (4 December 2026). The engine writes one slate for each day of the round
   (model/soccer/output/soccer_round.json, "days") and the page shows one day at a time, with a tab for each day.
   When no round is written, the page shows the single day's slate (model/soccer/output/soccer_site.json). */

type Leg = {
  label: string; market: string; team?: string | null; game?: string | null; prob: number; price: number | null; book?: string | null; matchup?: string | null; why?: string[];
  /** The book lists the leg, but the feed could not tie a price to it: the price is in the book's app. */
  price_in_app?: boolean;
};
type Ticket = {
  id: string; kind: string; title: string; chance: number; miss?: number; book_price: number | null; book?: string | null; lift?: number | null; legs: Leg[];
  how_chosen?: string | null; relaxed?: boolean;
};
type Read = { side: string; p: number; price: number | null; book: string | null; pick: boolean; status: string };
type ScorerRead = { player: string; team: string; start: number; score: number; score_or_assist: number; listed?: boolean; price: number | null; book: string | null };
type Game = {
  scorer_reads?: ScorerRead[];
  id: string; league?: string; label: string; home: string; away: string; start_utc: string; early?: boolean; started?: boolean; locked?: boolean; notes?: string[];
  lineups_ok?: Record<string, boolean>;
  sim?: { home_goals: number; away_goals: number; home_win: number; draw: number; away_win: number } | null;
  moneyline?: Read | null; double_chance?: Read | null; tickets?: Ticket[];
};
type Multi = Ticket & { games?: string[]; slot?: number; shape?: string | null; locked?: boolean };
/** A leg on the Algo Locks board: `listed` names every book that lists it inside the board's price range. */
type LockLeg = Leg & { listed?: { book: string; price: number }[]; locked?: boolean };
/* `parlays`: the day's four parlays across its matches (owner, 4 December 2026), in the owner's order (`slot` 1 to 4):
   goal scorer + result or double chance + match goals; match result + match goals; double chance + match goals; a mix
   of the algorithm's markets. `parlay_notes` says why one of the four was not issued.

   A day of a European competition (owner, 8 December 2026: the Champions League) carries `competition` and `unrated`.
   Each rated match has one same-game slip made on request (kind `ucl_sgp`), `parlays` holds the slip across the day's
   rated matches, and `unrated` names every match the algorithm does not rate, with the reason.

   Algo Locks (owner, 8 December 2026): `locks` is the day's board of the algorithm's surest listed legs (its chance at
   `min_prob` or better, a listed price of `min_price` or longer). `parlays` then also holds the parlay built from them
   (kind `ucl_locks`) and the both-teams-to-score parlay across the rated matches (kind `ucl_btts`).

   The owner's league-day request (11 December 2026, for 12 December): each match carries one more same-game slip made
   on request (kind `req_sgp`, from shots on target, team goals, team corners, double chance, moneyline, both teams to
   score and total goals), and `asked` holds the slips across matches, the moneyline parlays and the double chance
   parlays, each section with its notes on what was not issued. */
type Asked = { title: string; notes?: string[]; sections: { id: string; title: string; sub?: string; slips: Multi[]; notes?: string[] }[] };
type Slate = {
  date: string; made_at: string; status: string; early?: boolean; sims?: number; notes?: string[]; games: Game[];
  multi?: Multi[]; parlays?: Multi[]; parlay_notes?: string[]; skipped?: string[];
  competition?: string | null; unrated?: string[];
  locks?: { min_prob: number; min_price: number; notes?: string[]; legs: LockLeg[] } | null;
  asked?: Asked | null;
};

const days = roundDays(round as unknown as { days?: Slate[] }, site as unknown as Slate).map((s) => ({
  ...s,
  games: s.games.map((g) => ({ ...g, id: String(g.id), tickets: g.tickets ?? [], notes: g.notes ?? [] })),
}));
type Day = (typeof days)[number];
type G = Day["games"][number];
/** A round of more than one day has day tabs, and every link inside the page then carries its day. */
const MANY = days.length > 1;
const dayPart = (d: Day) => (MANY ? `.${d.date}` : "");
/** Every slip issued for the day: each match's own, the day's parlays and its multi-match slips. */
const slipCount = (d: Day) => d.games.reduce((n, g) => n + g.tickets.length, 0) + (d.parlays ?? []).length + (d.multi ?? []).length;
/** The day in view. Every panel below reads its slate and matches from here. */
const DayInView = createContext<Day>(days[0]);
const useDay = () => useContext(DayInView);
/** The time the page was opened (0 on the server's copy, which has no clock). A slip locks at its first start, so a
    match whose start has passed is shown as kicked off even when the slate was last built before it. */
const Clock = createContext(0);
const useNow = () => useContext(Clock);
const TABS = ["home", "sgp", "parlays", "ml", "model"] as const;
type Tab = (typeof TABS)[number];

function subscribeHash(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}
const readHash = () => window.location.hash.slice(1);
/* The time the page was opened, read once. The server's copy of the page has no clock (0), so it opens on the round's
   first day and the reader's browser then moves to the first day with a match still to kick off. */
let opened: number | null = null;
const readOpened = () => (opened ??= Date.now());
const never = () => () => {};
const kickOff = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const builtAt = (iso: string) =>
  new Date(iso).toLocaleString("en-CA", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const BOOKS: Record<string, string> = { draftkings: "DraftKings", bet365: "bet365", fanduel: "FanDuel" };
const bookName = (b: string | null | undefined) => (b ? BOOKS[b.toLowerCase()] ?? b : "book");
const slips = (n: number) => `${n} ${n === 1 ? "slip" : "slips"}`;
const matches = (n: number) => `${n} ${n === 1 ? "match" : "matches"}`;
const tiersOf = (g: G) => tierSlips(g.tickets, (t) => t.kind, (t) => t.chance, ["sgp4", "ucl_sgp", "req_sgp"], ["sgp6"], ["ml", "dc", "atg"]);
/** A book prices legs from one match together: said on every slip made on request with more than one leg in a match. */
const SAME_MATCH = "A book prices legs from the same match together, so its price for this slip will differ from the listed prices multiplied.";
/** The engine writes a slip's price as the legs' decimal prices multiplied; slips show American prices. */
const slipPrice = (d: number | null | undefined) => (d == null || d <= 1 ? null : d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1)));
const TEST = "Test slip: the soccer algorithm is new and has not been checked against closing prices. No stake is suggested.";
/** What a leg says about its price: the listed price; "price in app" when the book lists the leg and the feed has no price for it; or that no book lists it. */
const legListing = (l: Leg) => (l.price != null ? `${bookName(l.book)} ${american(l.price)}` : l.price_in_app ? `${bookName(l.book)} · price in app` : "no listed price");
const legValue = (l: Leg) => (l.price != null ? american(l.price) : l.price_in_app ? "in app" : pct(l.prob));
/** A slip's price: the listed prices multiplied, or "in app" when a leg's price is only in the book's app. */
const slipValue = (t: Ticket) => {
  const price = slipPrice(t.book_price);
  return price != null ? american(price) : t.legs.some((l) => l.price_in_app) ? "in app" : "not listed";
};

function Icon({ d }: { d: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

function TicketSlip({ t, g }: { t: Ticket; g: G }) {
  const intel: string[] = [];
  if (g.sim) {
    intel.push(`${g.home} ${g.sim.home_goals.toFixed(2)}, ${g.away} ${g.sim.away_goals.toFixed(2)} goals on average over the simulated matches`);
    intel.push(`${g.home} win ${pct(g.sim.home_win)}, draw ${pct(g.sim.draw)}, ${g.away} win ${pct(g.sim.away_win)}`);
  }
  if (t.legs.length > 1) intel.push("The chance is counted from the same simulated matches, not from the legs multiplied");
  return (
    <Slip
      title={t.title}
      badge={g.label}
      meta={kickOff(g.start_utc)}
      legs={t.legs.map((l) => ({
        text: l.label,
        sub: `model ${pct(l.prob)}${l.matchup ? ` · ${l.matchup} matchup` : ""} · ${legListing(l)}`,
        value: legValue(l),
      }))}
      stats={[
        { label: "Chance to hit", value: pct(t.chance, 1), tone: "good" },
        { label: "Chance to miss", value: pct(t.miss ?? 1 - t.chance, 1), tone: "bad" },
        { label: t.how_chosen && t.legs.length > 1 && slipPrice(t.book_price) != null ? "Listed prices multiplied" : "Price", value: slipValue(t), tone: "red" },
      ]}
      why={{ intel, legs: t.legs.map((l) => ({ text: l.label, why: l.why ?? [] })) }}
      warn={g.early ? `Early test slip: this match's line-ups were not confirmed when it was made. ${TEST}` : TEST}
      note={
        t.kind === "ml" || t.kind === "dc"
          ? `The algorithm's own pick: the side its simulated matches rate most likely. ${bookName(t.book ?? t.legs[0]?.book)} lists it at ${american(t.legs[0]?.price)}; the price is not an input to the pick.`
          : t.how_chosen
            ? [t.how_chosen, t.legs.length > 1 && !/prices legs from/i.test(t.how_chosen) ? SAME_MATCH : null].filter(Boolean).join(" ")
            : undefined
      }
    />
  );
}

function SlipSet({ title, sub, tickets, g }: { title: string; sub?: string; tickets: Ticket[]; g: G }) {
  if (!tickets.length) return null;
  return (
    <>
      <h3 className="ge-set-title">{title}</h3>
      {sub && <p className="sub" style={{ margin: 0 }}>{sub}</p>}
      <div className="nba-tickets" style={{ marginTop: 8 }}>
        {tickets.map((t) => <TicketSlip t={t} g={g} key={t.id} />)}
      </div>
    </>
  );
}

function ScorerReads({ g }: { g: G }) {
  const rows = g.scorer_reads ?? [];
  if (!rows.length) return null;
  return (
    <>
      <h3 className="ge-set-title">Scorer reads</h3>
      <p className="sub" style={{ margin: 0 }}>
        Model read: not a slip. The chances are if he starts; void if he does not. &quot;Not listed&quot; means no book in our feeds lists him, so he
        cannot be a leg.
      </p>
      <div className="scroll" style={{ marginTop: 8 }}>
        <table className="tbl">
          <thead>
            <tr><th>Player</th><th>Team</th><th>To start</th><th>To score</th><th>Score or assist</th><th>Listed to score</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.team}-${r.player}`}>
                <td><b>{r.player}</b></td>
                <td>{r.team}</td>
                <td className="num">{pct(r.start)}</td>
                <td className="num">{pct(r.score, 1)}</td>
                <td className="num">{pct(r.score_or_assist, 1)}</td>
                <td className="num">{r.price == null ? "not listed" : `${bookName(r.book)} ${american(r.price)}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function GamePanel({ g, base, cardAt, tabs }: { g: G; base: string; cardAt: string; tabs: GameTab[] }) {
  const { core, next, rest } = tiersOf(g);
  const off = kickedOff(g, useNow());
  const request = !!useDay().competition;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{g.label}</h2>
          <p className="sub">{g.league ? `${g.league} · ` : ""}Kick-off {kickOff(g.start_utc)}</p>
        </div>
      </div>
      <div className="envline">
        {g.sim && <span className="pill gold">{g.home} {pct(g.sim.home_win)} · draw {pct(g.sim.draw)} · {g.away} {pct(g.sim.away_win)}</span>}
        {g.sim && <span className="pill">Goals {(g.sim.home_goals + g.sim.away_goals).toFixed(1)}</span>}
        {!(off && g.early) && <span className={`pill ${g.early ? "warn" : "good"}`}>{g.early ? "Line-ups not confirmed" : "Line-ups confirmed"}</span>}
        {off && <span className="pill">Kicked off: slips locked as issued</span>}
      </div>
      {g.notes.length > 0 && (
        <ul className="sub" style={{ margin: "10px 0 0", paddingLeft: 18 }}>
          {g.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
      {g.tickets.length > 0 ? (
        <>
          <SlipSet title={request ? "Same-game slip" : "Core slip"} tickets={core ? [core] : []} g={g} />
          <SlipSet title="More slips for this match" sub="More legs, so a lower chance than the core slip." tickets={next} g={g} />
          <SlipSet title={core || next.length ? "Match result and scorers" : "Slips for this match"} tickets={rest} g={g} />
        </>
      ) : (
        <p className="sub" style={{ marginTop: 12 }}>{request ? "No same-game slip for this match: the notes above say why." : "No slip: not enough legs passed the gates."}</p>
      )}
      <ScorerReads g={g} />
      <GameStep base={base} core={cardAt} current={g.id} games={tabs} />
    </section>
  );
}

/** The matches of a competition day the algorithm does not rate, each with the reason. They carry no slip. */
function Unrated() {
  const day = useDay();
  const rows = day.unrated ?? [];
  if (!rows.length) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Not rated</h2>
          <p className="sub">
            {day.competition ?? "This competition"}: the algorithm rates a match only when it holds a rating and a squad for both clubs. These matches carry
            no slip and no read.
          </p>
        </div>
      </div>
      <ul className="sub" style={{ margin: 0, paddingLeft: 18 }}>
        {rows.map((n) => <li key={n}>{n}</li>)}
      </ul>
    </section>
  );
}

function CoreCard({ parlaysAt }: { parlaysAt: string }) {
  const day = useDay();
  const { games } = day;
  const request = !!day.competition;
  const cores = games.map((g) => ({ g, t: tiersOf(g).core }));
  const none = cores.filter((c) => !c.t).map((c) => c.g.label);
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>{request ? `${day.competition}: one slip per rated match` : "Core card"}</h2>
            <p className="sub">
              {request
                ? "Each rated match's same-game slip, made on request from shots on target, the match result, double chance, anytime scorer and total goals. Every leg and every chance is the algorithm's own."
                : "One slip per match: its 4-leg. Each match's other slips are on its own tab."}
            </p>
          </div>
        </div>
        {cores.some((c) => c.t) ? (
          <div className="nba-tickets">{cores.map(({ g, t }) => t && <TicketSlip t={t} g={g} key={t.id} />)}</div>
        ) : (
          <p className="sub">{request ? "No same-game slip was issued for this day." : "No core slip yet: no match has a 4-leg that passed the gates."}</p>
        )}
        {none.length > 0 && cores.some((c) => c.t) && (
          <p className="sub" style={{ marginTop: 12 }}>
            {request ? `No same-game slip in: ${none.join(", ")}. The match's own tab says why.` : `No 4-leg passed the gates in: ${none.join(", ")}.`}
          </p>
        )}
        <p className="sub" style={{ marginTop: 12 }}>
          {request
            ? day.locks
              ? "Algo Locks, the slip across the day's rated matches and the both-teams-to-score parlay are"
              : "The slip across the day's rated matches is"
            : "The day's four parlays and the slips with legs from more than one match are"} on the{" "}
          <a href={`#${parlaysAt}`}>Parlays</a> view.
        </p>
      </section>
      <Unrated />
    </>
  );
}

/** A slip with legs from more than one match: one of the day's parlays, or a multi-match slip. */
function CrossSlip({ t, badge }: { t: Multi; badge?: string }) {
  const day = useDay();
  const now = useNow();
  const legGames = t.legs.map((l) => l.game).filter((x): x is string => !!x);
  const from = new Set([...(t.games ?? []), ...legGames]);
  // Early while any match it draws from is still waiting for its line-ups.
  const early = from.size ? day.games.some((g) => from.has(g.label) && g.early) : !!day.early;
  // Locked from its first kick-off: by the engine's own flag, or by the reader's clock when the slate is older than that.
  const locked = !!t.locked || day.games.some((g) => from.has(g.label) && kickedOff(g, now));
  // Two legs in one match: a book prices those together, so what it pays is not the legs' prices multiplied.
  // A slip whose legs do not name their match shares one when it has more legs than matches.
  const sameMatch = legGames.length ? new Set(legGames).size < legGames.length : from.size > 0 && t.legs.length > from.size;
  const price = slipPrice(t.book_price);
  return (
    <Slip
      title={badge ? t.title.replace(/^Slip \d+:\s*/, "") : t.title}
      meta={`${matches(from.size || (t.games ?? []).length)} · ${t.legs.length} legs`}
      legs={t.legs.map((l) => ({
        text: l.game ? `${l.label} · ${l.game}` : l.label,
        sub: `model ${pct(l.prob)}${l.matchup ? ` · ${l.matchup} matchup` : ""} · ${legListing(l)}`,
        value: legValue(l),
      }))}
      stats={[
        { label: "Chance to hit", value: pct(t.chance, 1), tone: "good" },
        { label: "Chance to miss", value: pct(t.miss ?? 1 - t.chance, 1), tone: "bad" },
        { label: sameMatch && price != null ? "Listed prices multiplied" : "Price", value: slipValue(t), tone: "red" },
      ]}
      why={{ legs: t.legs.map((l) => ({ text: l.game ? `${l.label} · ${l.game}` : l.label, why: l.why ?? [] })) }}
      badge={badge ?? (t.kind === "lotto" ? "Longshot" : undefined)}
      note={
        // The engine's own note may already say how a book prices legs from one match; it is not said twice.
        [t.how_chosen, sameMatch && !/prices legs from/i.test(t.how_chosen ?? "") ? "A book prices legs from the same match together, so its price for this slip will differ from the listed prices multiplied." : null]
          .filter(Boolean)
          .join(" ") || undefined
      }
      // Only a player leg carries a team; a slip of match markets alone has no leg that can be void for a line-up.
      warn={`${locked ? "Locked: a match on this slip has kicked off. It is shown as issued. " : early ? "Early: line-ups are not confirmed. " : ""}${t.legs.some((l) => !!l.team) ? "A player leg is void if he does not start. " : ""}${TEST}`}
    />
  );
}

/* The parlay notes of a request day say which slip each is about by how they start. */
const LOCKS_NOTE = /^Algo Locks/;
const BTTS_NOTE = /^Both teams to score parlay/;

function NoteList({ notes }: { notes: string[] }) {
  if (!notes.length) return null;
  return (
    <ul className="sub" style={{ margin: "12px 0 0", paddingLeft: 18 }}>
      {notes.map((n) => <li key={n}>{n}</li>)}
    </ul>
  );
}

/** Algo Locks (owner, 8 December 2026): the day's surest listed legs by the algorithm's own chance, and the parlay
    built from them. The price range only keeps very short legs off the board. */
function AlgoLocks() {
  const day = useDay();
  const now = useNow();
  const board = day.locks;
  if (!board) return null;
  const parlay = (day.parlays ?? []).filter((t) => t.kind === "ucl_locks");
  const notes = [...(board.notes ?? []), ...(day.parlay_notes ?? []).filter((n) => LOCKS_NOTE.test(n))];
  const off = (l: LockLeg) => !!l.locked || day.games.some((g) => g.label === l.game && kickedOff(g, now));
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Algo Locks</h2>
          <p className="sub">
            The algorithm&apos;s surest listed legs across the day&apos;s {day.competition ? "rated " : ""}matches: every leg its simulated matches give {pct(board.min_prob)} or
            better, at a listed price of {american(board.min_price)} or longer. A lock is its most likely call, not a promise. {TEST}
          </p>
        </div>
      </div>
      {board.legs.length > 0 ? (
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr><th>Leg</th><th>Model</th><th>Listed</th></tr>
            </thead>
            <tbody>
              {/* Three columns, the match under its leg and one book a line, so the board reads on a phone without a sideways swipe. */}
              {board.legs.map((l) => (
                <tr key={`${l.game}-${l.label}`}>
                  <td>
                    <b>{l.label}</b>
                    <div className="sub">{l.game}{off(l) ? " · kicked off" : ""}</div>
                  </td>
                  <td className="num">{pct(l.prob, 1)}</td>
                  <td className="num">
                    {l.listed?.length
                      ? l.listed.map((x) => <div key={x.book} style={{ whiteSpace: "nowrap" }}>{bookName(x.book)} {american(x.price)}</div>)
                      : legListing(l)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="sub">No leg clears both bars for this day.</p>
      )}
      {parlay.length > 0 && (
        <div className="nba-tickets" style={{ marginTop: 12 }}>
          {parlay.map((t) => <CrossSlip t={t} badge="Algo Locks" key={t.id} />)}
        </div>
      )}
      <NoteList notes={notes} />
    </section>
  );
}

/** Both teams to score across the day's rated matches (owner, 8 December 2026): its own parlay, one leg a match. */
function BttsParlay() {
  const day = useDay();
  const parlay = (day.parlays ?? []).filter((t) => t.kind === "ucl_btts");
  const notes = (day.parlay_notes ?? []).filter((n) => BTTS_NOTE.test(n));
  if (!parlay.length && !notes.length) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Both teams to score parlay</h2>
          <p className="sub">
            Each rated match&apos;s both-teams-to-score leg, yes or no, whichever the algorithm&apos;s simulated matches rate likelier. This market has
            not passed the algorithm&apos;s own check yet, so these legs are untested.
          </p>
        </div>
      </div>
      {parlay.length > 0 && (
        <div className="nba-tickets">
          {parlay.map((t) => <CrossSlip t={t} badge="Untested market" key={t.id} />)}
        </div>
      )}
      <NoteList notes={notes} />
    </section>
  );
}

function MultiSlips() {
  const multi = useDay().multi ?? [];
  if (!multi.length) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Multi-match slips</h2>
          <p className="sub">Legs from more than one match, chosen by the algorithm&apos;s chance alone.</p>
        </div>
      </div>
      <div className="nba-tickets">
        {multi.map((t) => <CrossSlip t={t} key={t.id} />)}
      </div>
    </section>
  );
}

/** The slips the owner asked for on a league day (11 December 2026): across matches, moneyline and double chance. */
function AskedSlips() {
  const asked = useDay().asked;
  if (!asked) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{asked.title}</h2>
          <p className="sub">
            Every leg and every chance is the algorithm&apos;s own; a price only says what a book lists. Each match&apos;s own slip made on request is on its tab.
          </p>
        </div>
      </div>
      <NoteList notes={asked.notes ?? []} />
      {asked.sections.map((sec) => (
        <div key={sec.id}>
          <h3 className="ge-set-title">{sec.title}</h3>
          {sec.sub && <p className="sub" style={{ margin: 0 }}>{sec.sub}</p>}
          {sec.slips.length > 0 ? (
            <div className="nba-tickets" style={{ marginTop: 8 }}>
              {sec.slips.map((t) => <CrossSlip t={t} key={t.id} />)}
            </div>
          ) : (
            <p className="sub">None issued.</p>
          )}
          <NoteList notes={sec.notes ?? []} />
        </div>
      ))}
    </section>
  );
}

/** The day's parlays across its matches: the four shapes the owner set (4 December 2026), then the multi-match slips. */
function ParlaysTab() {
  const day = useDay();
  // Algo Locks and the both-teams-to-score parlay have their own panels; the rest are the slips across the day's matches.
  const own = (t: Multi) => t.kind === "ucl_locks" || t.kind === "ucl_btts";
  const parlays = [...(day.parlays ?? [])].filter((t) => !own(t)).sort((a, b) => (a.slot ?? 99) - (b.slot ?? 99));
  const notes = (day.parlay_notes ?? []).filter((n) => !LOCKS_NOTE.test(n) && !BTTS_NOTE.test(n));
  // A day the engine built no parlays for (a slate from before 4 December) shows its multi-match slips alone.
  const built = day.parlays !== undefined || notes.length > 0;
  if (!built) {
    return (day.multi ?? []).length || day.asked ? (
      <>
      <AskedSlips />
      {(day.multi ?? []).length > 0 && <MultiSlips />}
      </>
    ) : (day.multi ?? []).length ? (
      <MultiSlips />
    ) : (
      <section className="panel">
        <div className="section-head"><div><h2>Parlays</h2></div></div>
        <p className="sub">No slip across matches for this day.</p>
      </section>
    );
  }
  const request = !!day.competition;
  return (
    <>
      <AlgoLocks />
      <AskedSlips />
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>{request ? "Across the day's rated matches" : "The day's four parlays"}</h2>
            <p className="sub">
              {request
                ? "One leg from every match the algorithm rates: each match's most likely leg among shots on target, the match result, double chance, anytime scorer, total goals and both teams to score, at one book. Every leg and every chance is the algorithm's own, and a price only says what a book lists."
                : "Four parlays across the day's matches, each built to its own shape: a goal scorer with the result and match goals; match result with match goals; double chance with match goals; and a mix of the algorithm's markets. Every leg and every chance is the algorithm's own, and a price only says what a book lists."}
            </p>
          </div>
        </div>
        {parlays.length > 0 ? (
          <div className="nba-tickets">
            {parlays.map((t) => <CrossSlip t={t} badge={request ? (/longshot/i.test(t.title) ? "Longshot" : undefined) : t.slot ? `Slip ${t.slot}` : undefined} key={t.id} />)}
          </div>
        ) : (
          <p className="sub">{request ? "No slip across the day's matches was issued." : notes.length ? "None of the four was issued for this day." : "No parlay for this day yet."}</p>
        )}
        <NoteList notes={notes} />
      </section>
      <BttsParlay />
      <MultiSlips />
      <Unrated />
    </>
  );
}

function SgpTab({ prefix, game }: { prefix: string; game: string | null }) {
  const day = useDay();
  const now = useNow();
  const { games } = day;
  const base = `${prefix}sgp`;
  const cardAt = `${base}${dayPart(day)}`;
  const open = games.find((g) => g.id === game) ?? null;
  const tabs: GameTab[] = games.map((g) => ({ id: g.id, label: g.label, sub: `${kickedOff(g, now) ? "kicked off" : kickOff(g.start_utc)} · ${g.tickets.length ? slips(g.tickets.length) : "no slip"}` }));
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Match slips</h2>
            <p className="sub">Each match has its own tab. The core card comes first: one slip per match.</p>
          </div>
        </div>
        <GameTabs base={base} core={cardAt} current={open ? open.id : null} coreSub={`${slips(games.filter((g) => tiersOf(g).core).length)} · one per match`} games={tabs} />
      </section>
      {open ? <GamePanel g={open} base={base} cardAt={cardAt} tabs={tabs} key={open.id} /> : <CoreCard parlaysAt={`${prefix}parlays${dayPart(day)}`} />}
    </>
  );
}

function ReadBoard({ title, sub, pick, empty }: { title: string; sub: string; pick: (g: G) => Read | null | undefined; empty: string }) {
  const rows = useDay().games.filter((g) => pick(g));
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{title}</h2>
          <p className="sub">{sub}</p>
        </div>
      </div>
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr><th>Match</th><th>Kick-off</th><th>Algorithm&apos;s side</th><th>Chance</th><th>Listed</th><th>Status</th></tr>
          </thead>
          <tbody>
            {rows.map((g) => {
              const m = pick(g)!;
              return (
                <tr key={g.id}>
                  <td><b>{g.label}</b></td>
                  <td>{kickOff(g.start_utc)}</td>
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
      {rows.length === 0 && <p className="sub">{empty}</p>}
    </section>
  );
}

function LinesTab() {
  const picks = useDay().games.flatMap((g) => g.tickets.filter((t) => t.kind === "ml" || t.kind === "dc").map((t) => ({ g, t })));
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Match result and double chance picks</h2>
            <p className="sub">The side the algorithm&apos;s own simulated matches rate most likely. Odds never choose the side.</p>
          </div>
        </div>
        {picks.length ? (
          <div className="nba-tickets">{picks.map(({ g, t }) => <TicketSlip t={t} g={g} key={t.id} />)}</div>
        ) : (
          <p className="sub">
            No single is issued on a match result or double chance for this day. The algorithm&apos;s read of every match is below; where a
            result or double chance leg is on a slip, it is on the Parlays view.
          </p>
        )}
      </section>
      <ReadBoard title="Match result board" sub="Every match: the algorithm's side to win, its chance and the price a book lists for it." pick={(g) => g.moneyline} empty="No match result read yet for this slate." />
      <ReadBoard title="Double chance board" sub="Every match: the algorithm's double chance side, its chance and the listed price." pick={(g) => g.double_chance} empty="No double chance read yet for this slate." />
    </>
  );
}

function HomeTab({ prefix }: { prefix: string }) {
  const slate = useDay();
  const now = useNow();
  const { games } = slate;
  const leagues = leagueList(games);
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>{leagues ? `Soccer: ${leagues}` : "Soccer"}</h2>
            <p className="sub">Test build. {MANY ? `${dayLabel(slate.date)} · ` : ""}{matches(games.length)} · {slips(slipCount(slate))} · built {builtAt(slate.made_at)}</p>
          </div>
        </div>
        <p className="sub">{TEST} Bet smarter, survive the variance.</p>
        {(slate.parlays ?? []).length > 0 && (
          <p style={{ margin: "12px 0 0" }}>
            <a className="btn sm" href={`#${prefix}parlays${dayPart(slate)}`}>
              {slate.competition ? (slate.locks ? "Algo Locks and the parlays →" : "The slip across the rated matches →") : "The day's four parlays →"}
            </a>
          </p>
        )}
        {(slate.notes ?? []).length > 0 && (
          <ul className="sub" style={{ margin: "10px 0 0", paddingLeft: 18 }}>
            {(slate.notes ?? []).map((n) => <li key={n}>{n}</li>)}
          </ul>
        )}
      </section>
      <section className="panel">
        <div className="section-head"><div><h2>Matches</h2></div></div>
        <div className="scroll">
          <table className="tbl">
            <thead><tr><th>Match</th><th>League</th><th>Kick-off</th><th>Line-ups</th><th>Slips</th></tr></thead>
            <tbody>
              {games.map((g) => (
                <tr key={g.id}>
                  <td><a href={`#${prefix}sgp.${g.id}`}><b>{g.label}</b></a></td>
                  <td>{g.league ?? ""}</td>
                  <td>{kickOff(g.start_utc)}{kickedOff(g, now) ? " · kicked off" : ""}</td>
                  <td>{g.early ? (kickedOff(g, now) ? "not confirmed when issued" : "not confirmed") : "confirmed"}</td>
                  <td className="num">{g.tickets.length || "none"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <Unrated />
    </>
  );
}

function ModelTab() {
  const slate = useDay();
  return (
    <section className="panel">
      <div className="section-head"><div><h2>Model &amp; rules</h2></div></div>
      <ul className="sub" style={{ paddingLeft: 18 }}>
        <li>Every pick comes from the soccer algorithm alone: its own simulated matches, built from each club&apos;s and each player&apos;s numbers this season.</li>
        <li>Odds never make a pick. A price only confirms a book lists the leg and says what the slip pays.</li>
        <li>
          Each player leg is marked strong, neutral or weak from what the opponent concedes. A shots or shots on target leg marked weak stays
          off. A scorer slip takes the likeliest listed scorer and shows his mark.
        </li>
        <li>Markets: match result, double chance, total match goals, shots, shots on target, anytime goal scorer.</li>
        <li>
          The day&apos;s four parlays are built to set shapes across the day&apos;s matches. Their legs are not held to the leg floor of the match
          slips, and each slip says so.
        </li>
        <li>No slip the algorithm gives under 5% is issued.</li>
        {(slate.notes ?? []).map((n) => <li key={n}>{n}</li>)}
      </ul>
    </section>
  );
}

/** One tab for each day of the round. A day's tab keeps the reader on the view they are on. */
function DayTabs({ base, current }: { base: string; current: string }) {
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>This round, day by day</h2>
          <p className="sub">Each day has its own slate. The page opens on the first day with a match still to kick off.</p>
        </div>
      </div>
      <nav className="gtabs" aria-label="Days">
        {days.map((d) => (
          <a className="gchip" href={`#${base}.${d.date}`} aria-current={d.date === current ? "page" : undefined} key={d.date}>
            <b>{dayLabel(d.date)}</b>
            <small>{d.competition ? `${d.competition} · ` : ""}{matches(d.games.length)} · {slipCount(d) ? slips(slipCount(d)) : "no slip"}</small>
          </a>
        ))}
      </nav>
    </section>
  );
}

export default function SoccerApp({ prefix = "" }: { prefix?: string } = {}) {
  const rawHash = useSyncExternalStore(subscribeHash, readHash, () => "");
  const now = useSyncExternalStore(never, readOpened, () => 0);
  const hash = rawHash.startsWith(prefix) ? rawHash.slice(prefix.length) : "";
  const { view, game: token } = splitView(hash);
  const { day: slate, game } = dayInView(days, token, now);
  const { games } = slate;
  const tab: Tab = (TABS as readonly string[]).includes(view) ? (view as Tab) : "home";
  const nav: [Tab, string, string][] = [
    ["home", "Home", "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"],
    ["sgp", "Match slips", "M8 12h8M12 8v8M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0"],
    ["parlays", "Parlays", "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M3 18l9 5 9-5"],
    ["ml", "Result & double chance", "M4 18l5-6 4 3 7-9M15 6h5v5"],
    ["model", "Model & rules", "M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"],
  ];
  return (
    <div className="wrap">
      <header className="mast">
        <div className="brand">
          <Logo />
          <p id="meta">
            {games.length
              ? `Soccer · ${MANY ? `${dayLabel(slate.date)} · ` : ""}${matches(games.length)} · built ${builtAt(slate.made_at)}`
              : `Soccer · no match on the board · last slate built ${builtAt(slate.made_at)}`}
          </p>
        </div>
        <div className="topright">
          <nav className="sports" aria-label="Sport">
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/">Home</a>
            <a href="/nfl">NFL</a>
            <a href="/nba">NBA</a>
            <a href="/nhl">NHL</a>
            <a href="/soccer" aria-current="page">Soccer</a>
            <a href="/cross">Parlays</a>
            <a href="/ladder" className="ladder-tab">GodsEye Ladder Challenge</a>
          </nav>
          <span className="livechip"><i></i> Model-only, no media picks</span>
        </div>
      </header>
      <div className="layout">
        <nav className="tabs" aria-label="Views">
          {nav.map(([id, label, d]) => (
            <a href={`#${prefix}${id}${dayPart(slate)}`} aria-current={tab === id ? "page" : "false"} key={id}>
              <Icon d={d} />
              {label}
            </a>
          ))}
        </nav>
        <Clock.Provider value={now}>
        <DayInView.Provider value={slate}>
          <div style={{ minWidth: 0 }}>
            {MANY && tab !== "model" && <DayTabs base={`${prefix}${tab}`} current={slate.date} />}
            {/* a finished day is left off the live views (src/lib/finished.ts): with no match to show, say so */}
            {games.length === 0 && tab !== "model" && (
              <section className="panel">
                <div className="section-head">
                  <div>
                    <h2>Soccer</h2>
                    <p className="sub">No match on the board right now. The last slate is finished, and the next slate&apos;s slips appear here when the algorithm builds it.</p>
                  </div>
                </div>
                <p className="sub">{TEST} Bet smarter, survive the variance.</p>
              </section>
            )}
            {games.length > 0 && tab === "home" && <HomeTab prefix={prefix} />}
            {games.length > 0 && tab === "sgp" && <SgpTab prefix={prefix} game={game} />}
            {games.length > 0 && tab === "parlays" && <ParlaysTab />}
            {games.length > 0 && tab === "ml" && <LinesTab />}
            {tab === "model" && <ModelTab />}
          </div>
        </DayInView.Provider>
        </Clock.Provider>
      </div>
      <footer className="foot">
        For adults of legal betting age in their province. Model output is information, not a promise: most bettors lose over time. If
        gambling is causing you harm, free and confidential help is available in every province:{" "}
        <a href="/responsible-gambling">where to get help</a>. <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
      </footer>
    </div>
  );
}
