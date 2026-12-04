import { Logo } from "@/components/Logo";
import { Slip, american, pct } from "@/components/Slip";
import { cashOutLadder, rungsNeeded } from "@/lib/ladder";
import { toDecimal } from "@/lib/odds";
import raw from "../../model/output/cross_sport.json";

/* The GodsEye Ladder Challenge (owner, 3 December 2026: "create the ladder challenge for tonight's NFL games. Have an
   option for NHL. Option for NBA. Make 2 options per sport. Publish it. Create a tab that says GodsEye Ladder
   Challenge"). Tonight's rung options are written by `python3 -m cross.build` (model/cross/ladder.py) into
   model/output/cross_sport.json; the plan's tables are drawn here from the same plan with src/lib/ladder.ts.
   The page shows options and the plan. It never shows how a rung went: results stay private. */

type Leg = { label: string; p: number; price: number | null; book: string | null; game: string; start_utc: string; mark: string | null; from: string | null; why: string[]; early: boolean };
type Option = {
  id: string; sport: string; date: string; slot: number; pick: boolean; kind: "single" | "parlay" | "same_game"; title: string; chance: number; miss: number;
  price: number | null; priced: boolean; exact: boolean; book: string | null; start_utc: string; games: string[]; early: boolean; note: string;
  parts: { title: string; game: string; chance: number; price: number | null; legs: number }[]; made_at: string; locked?: boolean; legs: Leg[];
};
type Next = { title: string; chance: number; price: number | null; priced: boolean; exact: boolean; legs: string[]; book: string | null };
type SportBlock = { sport: string; games: string[]; options: Option[]; next: Next[]; notes: string[] };
type Plan = { start: number; goal: number; band: number[]; plan_price: number; split: number; stake_back_after_rung: number; bank_from_rung: number; bank_share: number; same_game_min: number };
type Ladder = { date: string; made_at: string; plan: Plan; sports: SportBlock[] };

const L = (raw as unknown as { ladder?: Ladder }).ladder;

const money = (x: number) => `$${x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signed = (x: number) => (Math.abs(x) < 0.005 ? "Even" : `${x < 0 ? "−" : "+"}${money(Math.abs(x))}`);
const et = (iso: string) => new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const builtAt = (iso: string) =>
  new Date(iso).toLocaleString("en-CA", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const dayOf = (date: string) => new Date(`${date}T12:00:00Z`).toLocaleDateString("en-CA", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" });

function legSub(l: Leg) {
  const price = l.price != null ? `${l.book ?? "book"} ${american(l.price)}` : `${l.book ?? "book"} · price in app`;
  return `${l.game} · ${et(l.start_utc)} · ${price}` + (l.mark ? ` · matchup ${l.mark}` : "");
}

function OptionCard({ o, sport }: { o: Option; sport: string }) {
  const games = o.games.length === 1 ? o.games[0] : `${o.games.length} games`;
  const intel =
    o.kind === "same_game"
      ? [
          ...o.parts.map((p) => `${p.title}: ${pct(p.chance, 1)} by the ${sport} algorithm` + (p.price != null ? `, listed prices multiplied ${american(p.price)}` : "") + "."),
          "Each part is from a different game, and games do not affect each other, so the chance is each part's own chance multiplied.",
        ]
      : o.kind === "parlay"
        ? [
            `Every leg is on a slip the ${sport} algorithm issued: ${[...new Set(o.legs.map((l) => l.from).filter(Boolean))].join(", ")}.`,
            "Each leg is from a different game, and games do not affect each other, so the chance is the legs' own chances multiplied.",
          ]
        : [];
  return (
    <Slip
      title={o.title}
      meta={`${sport} · ${games} · ${et(o.start_utc)}`}
      badge={o.locked ? (o.pick ? "Locked · algo pick" : "Locked · option 2") : o.pick ? "Algo pick" : "Option 2"}
      pick={o.pick && !o.locked}
      legs={o.legs.map((l) => ({ text: l.label, sub: legSub(l), value: pct(l.p) }))}
      stats={[
        { label: "Chance to hit", value: pct(o.chance, 1), tone: "red" },
        { label: "Chance to miss", value: pct(o.miss, 1) },
        o.price == null
          ? { label: "Price", value: "In the app" }
          : { label: o.exact ? (o.legs.length > 1 ? `${o.book ?? "Book"}, legs multiplied` : (o.book ?? "Listed")) : "Listed prices multiplied", value: american(o.price) },
      ]}
      why={{ intel, legs: o.kind === "same_game" ? [] : o.legs.map((l) => ({ text: l.label, why: l.why ?? [] })) }}
      note={[o.note, o.locked ? "Locked: its first game has started, so it stays as it was issued and can no longer be placed as issued." : ""].filter(Boolean).join(" ")}
    />
  );
}

function SportPanel({ s }: { s: SportBlock }) {
  // An option locks when its first game starts. The sport is then refilled from its games still to start (owner, 3 December
  // 2026: "Update cash out ladder challenge"), so the open options lead and the locked ones follow, as issued.
  const open = s.options.filter((o) => !o.locked);
  const locked = s.options.filter((o) => o.locked);
  const where = s.games.length === 1 ? s.games[0] : s.games.length ? `${s.games.length} games still to start` : "";
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{s.sport}</h2>
          <p className="sub">
            {open.length
              ? `${open.length === 1 ? "One option" : "Two options"} from the ${s.sport} algorithm${where ? ` · ${where}` : ""}. The outlined slip is its pick.`
              : locked.length
                ? `No ${s.sport} option to place right now${where ? ` · ${where}` : ""}. Its latest locked options are below, as issued.`
                : `No ${s.sport} option right now.`}
          </p>
        </div>
      </div>
      {open.length > 0 && (
        <div className="gs-slips ge-set">
          {open.map((o) => (
            <OptionCard o={o} sport={s.sport} key={o.id} />
          ))}
        </div>
      )}
      {s.notes.length > 0 && (
        <ul className="why" style={{ marginTop: 12 }}>
          {s.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {s.next.length > 0 && (
        <>
          <h3 style={{ margin: "16px 0 6px" }}>Next in line</h3>
          <p className="sub" style={{ marginBottom: 6 }}>
            The next plays in the range by the algorithm&apos;s chance, each sharing no player with the ones above it. Use one if a price has moved out of the range or a player is scratched.
          </p>
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Play</th>
                  <th>Chance</th>
                  <th>Price</th>
                </tr>
              </thead>
              <tbody>
                {s.next.map((n) => (
                  <tr key={n.title + n.legs.join()}>
                    <td>{n.legs.length > 1 ? n.legs.join(" + ") : n.title}</td>
                    <td>{pct(n.chance, 1)}</td>
                    <td>{n.price == null ? "In the app" : `${n.exact ? (n.book ?? "") : "Legs multiplied"} ${american(n.price)}`.trim()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {locked.length > 0 && (
        <>
          <h3 style={{ margin: "16px 0 6px" }}>Locked</h3>
          <p className="sub" style={{ marginBottom: 6 }}>
            Issued earlier tonight. Their first game has started, so they stay as they were issued and can no longer be placed as issued.
          </p>
          <div className="gs-slips ge-set">
            {locked.map((o) => (
              <OptionCard o={o} sport={s.sport} key={o.id} />
            ))}
          </div>
        </>
      )}
    </section>
  );
}

function Mast({ built }: { built?: string }) {
  return (
    <header className="mast">
      <div className="brand">
        <Logo />
        <p id="meta">GodsEye Ladder Challenge{built ? ` · built ${builtAt(built)}` : ""}</p>
      </div>
      <div className="topright">
        {/* Plain links on purpose: each sport page loads its own data and scripts, so switching is a full page load. */}
        <nav className="sports" aria-label="Sport">
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/">Home</a>
          <a href="/nfl">NFL</a>
          <a href="/nba">NBA</a>
          <a href="/nhl">NHL</a>
          <a href="/soccer">Soccer</a>
          <a href="/cross">Parlays</a>
          <a href="/ladder" className="ladder-tab" aria-current="page">
            GodsEye Ladder Challenge
          </a>
        </nav>
        <span className="livechip">
          <i></i> Model-only, no media picks
        </span>
      </div>
    </header>
  );
}

const Foot = () => (
  <footer className="foot">
    Bet smarter, survive the variance. For adults of legal betting age in their province. Model output is information, not a promise: most ladders end early and most
    bettors lose over time. Never bet money you cannot afford to lose. If gambling is causing you harm, free and confidential help is available in every province:{" "}
    <a href="/responsible-gambling">where to get help</a>. <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
  </footer>
);

export default function LadderApp() {
  if (!L) {
    return (
      <div className="wrap">
        <Mast />
        <section className="panel" style={{ marginTop: 16 }}>
          <p className="empty">Tonight&apos;s rung has not been built yet.</p>
        </section>
        <Foot />
      </div>
    );
  }
  const P = L.plan;
  const [lo, hi] = P.band;
  const half = P.start / P.split;
  const rungs = cashOutLadder(P.start, P.goal, P.plan_price, { stakeBackAfterRung: P.stake_back_after_rung, bankFromRung: P.bank_from_rung, bankShare: P.bank_share });
  const plain = rungsNeeded(P.start, P.goal, P.plan_price);
  const fair = 1 / toDecimal(P.plan_price);
  const all = fair ** rungs.length;
  const last = rungs[rungs.length - 1];
  const share = `${Math.round(P.bank_share * 100)}%`;
  return (
    <div className="wrap">
      <Mast built={L.made_at} />
      <section className="panel" style={{ marginTop: 16 }}>
        <div className="section-head">
          <div>
            <h2>GodsEye Ladder Challenge</h2>
            <p className="sub">
              {money(P.start)} to {money(P.goal)}, one rung at a time. Every rung is an algorithm pick that pays {american(lo)} to {american(hi)}. Money comes off the ladder on a
              fixed schedule, and money that comes off never goes back on.
            </p>
          </div>
        </div>
        <div className="kpis">
          <div className="kpi">
            <div className="k">Start</div>
            <div className="v">{money(P.start)}</div>
            <div className="d">
              {P.split === 2 ? "two" : P.split} {money(half)} slips on rung 1
            </div>
          </div>
          <div className="kpi">
            <div className="k">Goal</div>
            <div className="v">{money(P.goal)}</div>
            <div className="d">banked plus riding</div>
          </div>
          <div className="kpi">
            <div className="k">Rung price</div>
            <div className="v">
              {american(lo)} to {american(hi)}
            </div>
            <div className="d">planned at {american(P.plan_price)}</div>
          </div>
          <div className="kpi">
            <div className="k">Rungs</div>
            <div className="v">{rungs.length}</div>
            <div className="d">wins in a row at {american(P.plan_price)}</div>
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Tonight&apos;s rung · {dayOf(L.date)}</h2>
            <p className="sub">
              Two options from each sport&apos;s own algorithm. On rung 1 the {money(P.start)} goes on as two {money(half)} slips in different games; after that the whole balance
              rides on one slip. Options are rebuilt on every slate refresh until their first game starts, then they lock and the sport&apos;s next two come from its games still to start. This page shows tonight&apos;s options and the plan, not
              how earlier rungs went.
            </p>
          </div>
        </div>
      </section>
      {L.sports.map((s) => (
        <SportPanel s={s} key={s.sport} />
      ))}

      <section className="panel">
        <div className="section-head">
          <div>
            <h2>The rules</h2>
          </div>
        </div>
        <ol className="why">
          <li>
            <b>Algorithm plays only.</b> Every rung is built from what the NFL, NBA or NHL algorithm issued that day: its slips, the legs on them, and its game lines that clear
            the bar. No hunches, no media picks. NHL slips are test slips until that engine is checked against closing prices.
          </li>
          <li>
            <b>
              The price range is {american(lo)} to {american(hi)}.
            </b>{" "}
            A rung is the algorithm&apos;s highest-chance play in that range. Nothing shorter (too many rungs), nothing longer (too rarely hits).
          </li>
          <li>
            <b>Odds never make a pick.</b> Every play and every chance comes from the algorithm&apos;s own inputs. The price only keeps a rung inside the range, so legs are never
            added to chase a bigger payout.
          </li>
          <li>
            <b>Exact prices first.</b> A rung is a straight single, or a parlay across different games at one book: the book pays those at the listed prices multiplied. An app
            prices a same-game slip shorter than its legs multiplied, so one is used only when its legs multiply to {american(P.same_game_min)} or longer, and it is a rung only
            when the app shows {american(lo)} to {american(hi)}.
          </li>
          <li>
            <b>Split the first rung.</b> {money(P.start)} goes on as two {money(half)} slips in different games. One win keeps the ladder alive.
          </li>
          <li>
            <b>Cash out on schedule.</b> After rung {P.stake_back_after_rung} the {money(P.start)} stake comes back. From rung {P.bank_from_rung} on, {share} of every win is banked
            before the rest rolls.
          </li>
          <li>
            <b>Banked money is finished.</b> It is never put back on the ladder, and no new money is ever added. If a rung loses, the ladder is over and what is banked is the
            result.
          </li>
          <li>
            <b>Confirm before placing.</b> Every player on the slip must be active, and the book must list every leg at a price that keeps the slip in the range.
          </li>
        </ol>
      </section>

      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Rung by rung, at {american(P.plan_price)}</h2>
            <p className="sub">
              The plan if every rung wins at the planning price of {american(P.plan_price)}. Real prices differ rung to rung inside the range; the cash-out rules stay the same.
              This is the plan, not a forecast.
            </p>
          </div>
        </div>
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr>
                <th>Rung</th>
                <th>Stake</th>
                <th>Returns</th>
                <th>Cash out</th>
                <th>Banked so far</th>
                <th>Rolls on</th>
                <th>Banked + riding</th>
              </tr>
            </thead>
            <tbody>
              {rungs.map((r) => (
                <tr key={r.rung}>
                  <td>{r.rung}</td>
                  <td>{money(r.stake)}</td>
                  <td>{money(r.returns)}</td>
                  <td>{r.cashOut ? money(r.cashOut) : "–"}</td>
                  <td>{money(r.banked)}</td>
                  <td>{r.rolls ? money(r.rolls) : "–"}</td>
                  <td>{money(r.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="sub" style={{ marginTop: 10 }}>
          Rung {last.rung} takes the total past {money(P.goal)}, so everything comes off there.
          {Number.isFinite(plain) && plain < rungs.length
            ? ` Without any cash-outs the same ladder would need ${plain} rungs; the cash-outs cost ${rungs.length - plain} extra and mean a late loss still leaves money banked.`
            : ""}
        </p>
      </section>

      <section className="panel">
        <div className="section-head">
          <div>
            <h2>What a loss leaves you with</h2>
            <p className="sub">A losing rung ends the ladder. What has been banked by then is the result.</p>
          </div>
        </div>
        <div className="scroll">
          <table className="tbl">
            <thead>
              <tr>
                <th>If the ladder ends on</th>
                <th>You walk away with</th>
                <th>Against the {money(P.start)} start</th>
              </tr>
            </thead>
            <tbody>
              {rungs.map((r, i) => {
                const kept = i === 0 ? 0 : rungs[i - 1].banked;
                return (
                  <tr key={r.rung}>
                    <td>Rung {r.rung}</td>
                    <td>{money(kept)}</td>
                    <td>{signed(kept - P.start)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <h3 style={{ margin: "16px 0 6px" }}>The odds, stated plainly</h3>
        <p className="sub" style={{ maxWidth: "80ch" }}>
          A slip priced exactly at fair value at {american(P.plan_price)} wins {pct(fair, 1)} of the time. {rungs.length} of those in a row happens about {pct(all, 2)} of the
          time (1 in {Math.round(1 / all).toLocaleString("en-US")}). Reaching the stake-back point at rung {P.stake_back_after_rung} happens about{" "}
          {pct(fair ** P.stake_back_after_rung, 1)} of the time. A rung the algorithm gives a higher chance than its price implies lifts these numbers, and one it gives a lower
          chance lowers them. Most ladders end early. The {money(P.start)} is spent the moment the ladder starts.
        </p>
      </section>
      <Foot />
    </div>
  );
}
