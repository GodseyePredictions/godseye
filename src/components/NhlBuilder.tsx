"use client";

/* "Build Your SGP" and "Audit slip" on the NHL side (owner, 18 December 2026), matching the NFL console's builder.
   Every game is a tab and every player lists the rungs the NHL engine rates and a book lists. Tapping + puts the leg
   on a bet slip the two views share, kept in this browser. Every number is the engine's own, through
   src/lib/nhlBuilder.ts: nothing is worked out here. NHL slips are test slips: no stake is suggested anywhere. */
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { GameTabs, type GameTab } from "@/components/GameTabs";
import { Slip, american, pct } from "@/components/Slip";
import { useOpened } from "@/components/useOpened";
import { MARKET_LABEL } from "@/lib/advisor/legs";
import {
  BUILDER, addLeg, applyAudit, auditSlip, bookName, buildBoard, gameStarted, ideasFor, letter, openGame, parseStored, removeLeg, rungLabel, scoreSlip, swapLeg,
  type BuilderGame, type BuilderPlayer, type Ideas, type SlipAudit, type SlipLeg, type SlipScore,
} from "@/lib/nhlBuilder";
import rawSite from "../../model/nhl/output/nhl_site.json";
import rawAudit from "../../model/nhl/output/nhl_audit.json";

const board = buildBoard(rawSite, rawAudit);

// ---- the bet slip: one for the builder and the audit, kept in this browser only
const NONE: SlipLeg[] = [];
let held: SlipLeg[] | null = null;
const watchers = new Set<() => void>();
function readSlip(): SlipLeg[] {
  if (held) return held;
  try {
    held = parseStored(window.localStorage.getItem(BUILDER.storageKey));
  } catch {
    held = [];
  }
  return held;
}
function writeSlip(next: SlipLeg[]) {
  held = next;
  try {
    window.localStorage.setItem(BUILDER.storageKey, JSON.stringify(next));
  } catch {
    // private window or blocked storage: the slip lasts for this visit
  }
  watchers.forEach((w) => w());
}
const watchSlip = (cb: () => void) => {
  watchers.add(cb);
  return () => void watchers.delete(cb);
};
const useSlip = () => useSyncExternalStore(watchSlip, readSlip, () => NONE);
/** How many legs are on the bet slip, for the menu. */
export const useSlipCount = () => useSlip().length;

const SHORT: Record<string, string> = { sog: "Shots on goal", nhl_pts: "Points", nhl_ast: "Assists", nhl_goals: "Goals", hits: "Hits", nhl_blk: "Blocked shots" };
const FLOOR = `${Math.round(BUILDER.openAt * 100)}%`;
const TEST = "Test slip: no NHL market has been validated against closing lines yet, so no stake is suggested.";
const NOT_VERIFIED = "rung not verified";
const one = (p: number | null) => pct(p, 1);
const move = (base: number | null, after: number | null) =>
  base === null || after === null ? "" : `slip ${one(base)} → ${one(after)} (${after >= base ? "+" : "−"}${Math.abs((after - base) * 100).toFixed(1)} pts)`;
const SAME_GAME = "An app prices same-game legs together and shows a shorter price than the legs multiplied.";

/** Work that runs the correlation engine many times is done after the page has drawn, so a tap answers at once. */
function useLater<T>(make: () => T, key: string): T | null {
  const [done, setDone] = useState<{ key: string; value: T } | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDone({ key, value: make() }), 30);
    return () => clearTimeout(t);
    // `make` reads only what `key` names
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return done && done.key === key ? done.value : null;
}

function ScoreSlip({ score, title }: { score: SlipScore; title: string }) {
  const n = score.legs.length;
  return (
    <Slip
      title={title}
      meta={`${n} ${n === 1 ? "leg" : "legs"}${score.games > 1 ? ` · ${score.games} games` : ""}`}
      legs={score.legs.map((l) => ({
        text: l.label,
        sub: l.state === "rated"
          ? `${l.game}${l.early ? " · early" : ""}${l.mark ? ` · matchup ${l.mark}` : ""} · ${l.verified ? `${bookName(l.book)} ${american(l.price)}` : `${NOT_VERIFIED}: check your book`}`
          : `${l.game} · ${l.state}`,
        value: l.state === "rated" ? pct(l.p) : l.state,
      }))}
      stats={[
        { label: "Chance to hit", value: one(score.joint), tone: "good" },
        { label: "Chance to miss", value: score.joint === null ? "–" : one(1 - score.joint), tone: "bad" },
        { label: "Fair price", value: american(score.fair) },
        { label: "Listed legs multiplied", value: american(score.listed) },
        { label: "SGP score", value: score.score === null ? "–" : `${score.score.toFixed(0)} ${letter(score.score)}`, tone: "red" },
      ]}
      note={
        <>
          {TEST} {score.jointNote} {score.sameGame ? SAME_GAME : ""} Prices are the book&apos;s listed price for each rung, read when the slate was built: check them in your app.
          {score.legs.some((l) => l.early && l.state === "rated") ? " A leg marked early is from a game whose goalies or lines were not all confirmed when it was rated." : ""}
        </>
      }
      warn={
        score.legs.some((l) => l.state !== "rated") ? "A leg marked unrated or started is shown as you added it and is left out of every number."
        : score.legs.some((l) => !l.verified) ? "A rung marked not verified is one no book in hand lists: the engine rates it, and it is not offered as a book's rung."
        : undefined
      }
    />
  );
}

function Suggestions({ ideas, score, act }: { ideas: Ideas | null; score: SlipScore; act: (next: { slip: SlipLeg[]; message: string }) => void }) {
  const now = useOpened();
  const slip = score.legs.map((l) => l.leg);
  if (!ideas) return <p className="sub" style={{ marginTop: 12 }}>Working out swap, remove and add suggestions…</p>;
  return (
    <div className="suggest">
      <div>
        <h3>Swap suggestions</h3>
        {ideas.swap.length ? ideas.swap.map((s) => (
          <div className="sug" key={`${s.index}-${s.toLabel}`}>
            <span>
              Swap <b>{s.from}</b> → <b>{s.toLabel}</b> <span className="pill">{pct(s.p)}</span>
              <br />
              <span className="sub">{s.reason}</span>
            </span>
            <span className="sugr">
              {move(ideas.base, s.after)}{" "}
              <button className="btn sm" onClick={() => act(swapLeg(slip, s.index, s.to, board, now))}>Swap</button>
            </span>
          </div>
        )) : <p className="sub">No swap is called for: no leg is under the floor or working against the others.</p>}
      </div>
      <div>
        <h3>Remove suggestions</h3>
        {ideas.remove.length ? ideas.remove.map((r) => (
          <div className="sug" key={`${r.index}-${r.label}`}>
            <span>
              Remove <b>{r.label}</b>
              <br />
              <span className="sub">{r.reason}</span>
            </span>
            <span className="sugr">
              {move(ideas.base, r.after)}{" "}
              <button className="btn sm" onClick={() => act({ slip: removeLeg(slip, r.index), message: `Removed ${r.label}.` })}>Remove</button>
            </span>
          </div>
        )) : <p className="sub">Add a second leg first.</p>}
      </div>
      <div>
        <h3>Add suggestions</h3>
        {ideas.add.length ? ideas.add.map((a) => (
          <div className="sug" key={a.label}>
            <span>
              Add <b>{a.label}</b> <span className="pill">{pct(a.p)}</span> <span className="pill">{a.price === null ? NOT_VERIFIED : american(a.price)}</span>
              {a.rises && <> <span className="pill good">rises with your legs</span></>}
            </span>
            <span className="sugr">
              {move(ideas.base, a.after)}{" "}
              <button className="btn sm" onClick={() => act(addLeg(slip, a.leg, board, now))}>Add</button>
            </span>
          </div>
        )) : <p className="sub">No floor rung in these games fits the ticket rules beside your legs.</p>}
        <p className="sub">Ranked by the engine&apos;s chance alone. A price never picks a leg.</p>
      </div>
    </div>
  );
}

function PlayerRow({ g, p, off, onAdd }: { g: BuilderGame; p: BuilderPlayer; off: boolean; onAdd: (leg: SlipLeg) => void }) {
  const [picked, setPicked] = useState<Record<string, number>>({});
  return (
    <div className="prow">
      <div className="line1">
        <span className="nm">
          {p.name}
          <small>{p.team}</small>
        </span>
      </div>
      <div className="propgrid">
        {p.menus.map((m) => {
          const at = picked[m.market] ?? m.open;
          const r = m.rungs[at];
          return (
            <label key={m.market}>
              {SHORT[m.market] ?? MARKET_LABEL[m.market]}
              {m.mark && <span className={`pill ${m.mark === "strong" ? "good" : m.mark === "weak" ? "bad" : ""}`}>{m.mark}</span>}
              <select value={at} onChange={(e) => setPicked({ ...picked, [m.market]: Number(e.target.value) })} aria-label={`${p.name} ${MARKET_LABEL[m.market]} rung`}>
                {m.rungs.map((x, i) => (
                  <option value={i} key={x.threshold}>
                    {m.market === "nhl_goals" && x.threshold === 1 ? "Anytime" : `${x.threshold}+`} · {pct(x.p)} · {x.verified ? american(x.price) : NOT_VERIFIED}
                  </option>
                ))}
              </select>
              <button
                className="btn sm" disabled={off} aria-label={`Add ${p.name} ${rungLabel(m.market, r.threshold)}`}
                onClick={() => onAdd({ gameId: g.id, playerId: p.id, player: p.name, market: m.market, threshold: r.threshold })}
              >
                +
              </button>
            </label>
          );
        })}
      </div>
    </div>
  );
}

/** The goalie and line confirmations the engine had when it rated the game. */
function Confirmations({ g }: { g: BuilderGame }) {
  return (
    <div className="row" style={{ flexWrap: "wrap", gap: 6, margin: "8px 0 0" }}>
      <span className={`pill ${g.early ? "warn" : "good"}`}>{g.early ? "Early: not all confirmed" : "Goalies and lines confirmed"}</span>
      {[g.away, g.home].map((t) => (
        <span className={`pill ${g.goalies[t]?.ok ? "good" : "warn"}`} key={`g-${t}`}>
          {t} goalie: {g.goalies[t]?.name ?? "not listed"} ({(g.goalies[t]?.status ?? "unconfirmed").toLowerCase()})
        </span>
      ))}
      {[g.away, g.home].map((t) => (
        <span className={`pill ${g.linesOk[t] ? "good" : "warn"}`} key={`l-${t}`}>
          {t} lines: {g.linesOk[t] ? "confirmed" : "not confirmed"}
        </span>
      ))}
    </div>
  );
}

const slipKey = (slip: SlipLeg[], now: number) => `${JSON.stringify(slip)}|${now}`;

export function NhlBuildTab({ prefix, game, tipTime }: { prefix: string; game: string | null; tipTime: (iso: string) => string }) {
  const now = useOpened();
  const slip = useSlip();
  const [msg, setMsg] = useState("");
  const open = openGame(board, game, now);
  const score = useMemo(() => scoreSlip(slip, board, now), [slip, now]);
  const ideas = useLater(() => ideasFor(score, board, now), slipKey(slip, now));
  const act = (r: { slip: SlipLeg[]; message: string }) => {
    if (r.slip !== slip) writeSlip(r.slip);
    setMsg(r.message);
  };
  if (!open)
    return (
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Build Your SGP</h2>
            <p className="sub">{board.note} The next slate&apos;s players and rungs appear here when the engine builds it.</p>
          </div>
        </div>
      </section>
    );
  const tabs: GameTab[] = board.games.map((g) => ({
    id: g.id, label: g.label,
    sub: `${gameStarted(g, now) ? "started" : g.start ? tipTime(g.start) : ""}${g.early ? " · early" : ""} · ${g.players.length} players`,
  }));
  const off = gameStarted(open, now);
  const col = (team: string) => (
    <div className="teamcol">
      <h3>{team}</h3>
      {open.players.filter((p) => p.team === team).map((p) => (
        <PlayerRow g={open} p={p} off={off} key={`${open.id}-${p.name}`} onAdd={(leg) => act(addLeg(slip, leg, board, now))} />
      ))}
    </div>
  );
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Build Your SGP</h2>
            <p className="sub">
              Pick a game and tap + on any rung: it goes straight onto your bet slip and is scored below. Legs from several games
              share one slip. {TEST}
            </p>
          </div>
          <div className="row">
            <a className="btn primary" href={`#${prefix}audit`}>
              Audit slip · {slip.length} {slip.length === 1 ? "leg" : "legs"}
            </a>
          </div>
        </div>
        <GameTabs base={`${prefix}mysgp`} current={open.id} coreSub="" games={tabs} showCore={false} />
      </section>
      <section className="panel" id="nhl-betslip">
        <div className="section-head">
          <div>
            <h2>
              Your bet slip · <span data-slip-count>{slip.length}</span> {slip.length === 1 ? "leg" : "legs"}
            </h2>
            <p className="sub" aria-live="polite">{msg || "Scored live from the engine's chances and the correlations measured in each game's simulations."}</p>
          </div>
          {slip.length > 0 && (
            <div className="row">
              <button className="btn ghost" onClick={() => act({ slip: [], message: "Slip cleared." })}>Clear slip</button>
            </div>
          )}
        </div>
        {slip.length === 0 ? (
          <div className="empty">No legs on your slip yet. Tap + on any line below.</div>
        ) : (
          <>
            <ScoreSlip score={score} title="Your SGP" />
            <div className="mylegs">
              {score.legs.map((l, i) => (
                <div className="myleg" key={l.label + l.leg.gameId}>
                  <div className="line1">
                    <span className="nm">
                      {l.label}
                      <small>{l.game}</small>
                    </span>
                    <span className="prob">{l.state === "rated" ? pct(l.p) : l.state}</span>
                    <button className="x" aria-label={`Remove ${l.label}`} onClick={() => act({ slip: removeLeg(slip, i), message: `Removed ${l.label}.` })}>×</button>
                  </div>
                  {l.state === "rated" ? (
                    <details>
                      <summary>Intel</summary>
                      <ul className="why">
                        {l.why.map((w, k) => <li key={k}>{w}</li>)}
                        {l.pRaw !== null && l.p !== null && Math.abs(l.pRaw - l.p) >= 0.0005 && (
                          <li>Calibrated from graded legs: {pct(l.pRaw, 1)} raw reads {pct(l.p, 1)}.</li>
                        )}
                        {l.verified ? <li>Listed at {bookName(l.book)} at {american(l.price)}; the price is not an input to the chance.</li> : <li>Rung not verified: no book in hand lists it. Check your book.</li>}
                        {l.why.length === 0 && <li>The engine&apos;s output carries no breakdown for this leg.</li>}
                      </ul>
                    </details>
                  ) : (
                    <p className="sub" style={{ margin: "3px 0 0" }}>{l.note}</p>
                  )}
                </div>
              ))}
            </div>
            <Suggestions ideas={ideas} score={score} act={act} />
          </>
        )}
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Players · {open.label}</h2>
            <p className="sub">
              {off ? "Started: its legs can no longer be added. " : ""}Each menu opens on the listed rung closest to the {FLOOR} leg floor and shows the
              engine&apos;s chance, the listed price and the matchup mark. Only rungs a book lists are offered; hits and blocked shots appear only
              when a book lists them.{open.early ? " Early: this game was rated before its goalies and lines were all confirmed, and is re-run before puck drop." : ""}
            </p>
            <Confirmations g={open} />
          </div>
        </div>
        <div className="teams">
          {col(open.away)}
          {col(open.home)}
        </div>
      </section>
    </>
  );
}

const VERDICT: Record<string, [string, string]> = { start: ["START", "good"], swap: ["SWAP", "warn"], remove: ["REMOVE", "bad"], unrated: ["UNRATED", "warn"], started: ["STARTED", ""] };

export function NhlAuditTab({ prefix }: { prefix: string }) {
  const now = useOpened();
  const slip = useSlip();
  const score = useMemo(() => scoreSlip(slip, board, now), [slip, now]);
  const audit: SlipAudit | null = useLater(() => auditSlip(score, board, now), slipKey(slip, now));
  const [msg, setMsg] = useState("");
  const act = (r: { slip: SlipLeg[]; message: string }) => {
    if (r.slip !== slip) writeSlip(r.slip);
    setMsg(r.message);
  };
  if (!slip.length)
    return (
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Audit slip</h2>
            <p className="sub">
              Your bet slip is empty. Add legs in <a href={`#${prefix}mysgp`}>Build Your SGP</a>, then come back: every leg is marked Start,
              Swap or Remove, with swap options.
            </p>
          </div>
        </div>
      </section>
    );
  const changes = audit ? audit.counts.swap + audit.counts.remove : 0;
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>
              Audit slip · <span data-slip-count>{slip.length}</span> {slip.length === 1 ? "leg" : "legs"}
            </h2>
            <p className="sub" aria-live="polite">
              {msg || (audit ? `${audit.counts.start} Start · ${audit.counts.swap} Swap · ${audit.counts.remove} Remove${audit.counts.unrated ? ` · ${audit.counts.unrated} unrated` : ""}${audit.counts.started ? ` · ${audit.counts.started} started` : ""}` : "Checking every leg against the engine…")}
            </p>
          </div>
          <div className="row">
            <a className="btn ghost" href={`#${prefix}mysgp`}>Back to the builder</a>
            {audit && changes > 0 && (
              <button className="btn primary" onClick={() => act({ slip: applyAudit(slip, audit), message: `Applied ${changes} ${changes === 1 ? "change" : "changes"}.` })}>
                Apply {changes} {changes === 1 ? "change" : "changes"}
              </button>
            )}
          </div>
        </div>
        <ScoreSlip score={score} title="Your slip" />
      </section>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Leg by leg</h2>
            <p className="sub">
              Start, Swap or Remove from the engine&apos;s chances, its matchup marks and tonight&apos;s correlations. A price never decides a verdict.
              Each swap option shows the slip&apos;s chance after the swap. {TEST}
            </p>
          </div>
        </div>
        {!audit && <p className="sub">Checking every leg against the engine…</p>}
        {audit && audit.legs.map((l) => {
          const [word, tone] = VERDICT[l.verdict];
          return (
            <div className={`aleg v-${l.verdict}`} key={l.index + l.label} data-verdict={l.verdict}>
              <div className="line1">
                <span className={`pill ${tone} vpill`}>{word}</span>
                <span className="nm">
                  {l.label}
                  <small>{l.game}</small>
                </span>
                {l.p !== null && <span className="prob">{pct(l.p)}</span>}
                {l.price !== null && <span className="pill">{american(l.price)}</span>}
                {l.mark && <span className={`pill ${l.mark === "strong" ? "good" : l.mark === "weak" ? "bad" : ""}`}>{l.mark}</span>}
                {!l.verified && <span className="pill warn">{NOT_VERIFIED}</span>}
              </div>
              <ul className="why">
                {l.why.map((w, k) => <li key={k}>{w}</li>)}
              </ul>
              {l.options.length > 0 && (
                <div className="opts">
                  <div className="lbl">{l.verdict === "swap" ? "Swap options (the engine's first)" : "Swap options"}</div>
                  {l.options.map((o) => (
                    <div className={`sug${o.recommended ? " rec" : ""}`} key={o.label} data-swap-option>
                      <span>
                        <b>{o.label}</b> <span className="pill">{o.tag} · {pct(o.p)}</span> <span className="pill">{o.price === null ? NOT_VERIFIED : american(o.price)}</span>
                        {o.recommended && <> <span className="pill good">recommended</span></>}
                      </span>
                      <span className="sugr">
                        {move(audit.base, o.after)}{" "}
                        <button className="btn sm" onClick={() => act(swapLeg(slip, l.index, o.leg, board, now))}>Swap</button>
                      </span>
                    </div>
                  ))}
                </div>
              )}
              {(l.verdict === "remove" || l.verdict === "unrated" || l.verdict === "started") && (
                <div className="sug">
                  <span>Remove this leg</span>
                  <span className="sugr">
                    {move(audit.base, l.after)}{" "}
                    <button className="btn sm" onClick={() => act({ slip: removeLeg(slip, l.index), message: `Removed ${l.label}.` })}>Remove</button>
                  </span>
                </div>
              )}
            </div>
          );
        })}
        {audit && changes === 0 && audit.counts.unrated + audit.counts.started === 0 && (
          <div className="verdict good" style={{ marginTop: 10 }}>Clean slip: every leg is a Start.</div>
        )}
      </section>
    </>
  );
}
