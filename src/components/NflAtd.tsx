/* The NFL "Anytime TD" tab: every touchdown-only slip for the day. Per-game boards, doubles and any longer size asked for
   come from model/output/nfl_today.json (scripts/nfl-today.ts); the slips across the day's games from
   model/output/nfl_atd_slips.json (scripts/nfl-atd-slips.ts). Owner, 3 December 2026: carry-over slips that start with
   today's game and carry into the week's later games (nfl_atd_carry.json), and the rest of the week's touchdown read and
   doubles (nfl_atd_week.json). Every chance is the NFL algorithm's; every leg is one a book lists. */
import today from "../../model/output/nfl_today.json";
import raw from "../../model/output/nfl_atd_slips.json";
import early from "../../model/output/nfl_atd_slips_early.json";
import weekRaw from "../../model/output/nfl_atd_week.json";
import carryRaw from "../../model/output/nfl_atd_carry.json";
import { Slip, american, pct } from "@/components/Slip";

type Leg = { text: string; p: number; side: string; who: string; game: string; listed: string; matchup?: string };
type X = { title: string; size: number; game_id?: string; mix: string; pick: boolean; p: number; listedMultiplied: number | null; legs: Leg[]; note?: string };
type Read = {
  game_id: string; game: string; kickoff: string; venue: string; conditions: string; calls: string[];
  defences: { team: string; run: string; wr: string; te: string; red_zone: string[] }[];
  scorers: { name: string; team: string; pos: string; p: number; mark: string; clears: boolean; why: string; matchup: string }[];
};
type Atd = {
  made_at: string; label?: string; games: string[]; listings: { source: string; pulled_at: string }; rules: string[]; left: { name: string; team: string; why: string }[];
  slips: X[]; locked?: X[]; perGame?: X[]; lotto?: X[]; anchor?: string[]; stopped?: string[]; reads?: Read[];
};
type GLeg = { text: string; p: number; listed?: string; why?: string[] };
type GSlip = { title: string; pick: boolean; p: number; listedMultiplied?: number | null; legs: GLeg[]; note?: string; longshot?: boolean };
type Single = { name: string; team: string; pos: string; p: number; flag: string; listed: string; mark?: string; clears?: boolean };
type Game = { game: string; game_id: string; kickoff: string; atd: { singles: Single[]; double: GSlip | null; more?: GSlip[] } };

const A = raw as unknown as Atd;
const E = early as unknown as Partial<Atd>;
const W = weekRaw as unknown as Partial<Atd>;
const C = carryRaw as unknown as Partial<Atd>;
const T = today as unknown as { games: Game[] };
const chance = (p: number) => (p > 0 && p < 0.001 ? `1 in ${Math.round(1 / p).toLocaleString("en-US")}` : pct(p, p < 0.01 ? 2 : 1));
const et = (iso: string) => new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" });

function CrossCard({ s }: { s: X }) {
  return (
    <Slip
      badge={s.pick ? "Algo pick" : "Godseye slip"}
      pick={s.pick}
      title={s.title}
      meta={s.mix}
      legs={s.legs.map((l) => ({ text: l.text, sub: [l.side, l.who, l.game, l.listed ? `listed ${l.listed}` : ""].filter(Boolean).join(" · "), value: pct(l.p) }))}
      why={{ legs: s.legs.map((l) => ({ text: l.text, why: l.matchup ? [l.matchup[0].toUpperCase() + l.matchup.slice(1) + "."] : [] })) }}
      stats={[
        { label: "Chance to hit", value: chance(s.p), tone: "red" },
        { label: "Chance to miss", value: chance(1 - s.p) },
        { label: "Books' leg prices combined", value: s.listedMultiplied == null ? "Check the app" : american(s.listedMultiplied) },
      ]}
      note={s.note}
    />
  );
}

/** One game's touchdown read: conditions, both defences, both play-callers and each scorer's mark. The scorers who clear
 *  are named up front; the detail folds away, so a week of reads stays a page a phone can scroll. */
function ReadPanel({ r, open }: { r: Read; open?: boolean }) {
  const clear = r.scorers.filter((x) => x.clears);
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{r.game}: touchdown read</h2>
          <p className="sub">
            {r.kickoff}
            {r.venue ? ` · ${r.venue}` : ""}. {r.conditions}
          </p>
        </div>
      </div>
      <p className="sub">
        <b>Clear for touchdown parlays:</b> {clear.length ? clear.map((x) => `${x.name} ${pct(x.p)}`).join(", ") : "no scorer in this game"}.
      </p>
      <details open={open}>
        <summary>Run and pass defence, play-calling and every scorer&apos;s mark</summary>
      <ul className="why">
        {r.defences.map((d) => (
          <li key={d.team}>
            <b>{d.team} defence.</b> Run: {d.run}. Pass: {d.wr}; {d.te}. Red zone: {d.red_zone.map((x) => x.replace(/^(\w+) in the red zone against /, "$1 against ")).join("; ")}.
          </li>
        ))}
        {r.calls.map((c) => (
          <li key={c}>
            <b>Play-calling.</b> {c}
          </li>
        ))}
      </ul>
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr>
              <th>Scorer</th>
              <th>Chance</th>
              <th>Mark</th>
              <th>Matchup</th>
              <th>Parlay</th>
            </tr>
          </thead>
          <tbody>
            {r.scorers.map((p) => (
              <tr key={p.name}>
                <td>
                  <b>{p.name}</b> <small>{p.team} {p.pos}</small>
                </td>
                <td className="num">{pct(p.p, 1)}</td>
                <td>{p.mark}</td>
                <td>{p.matchup}</td>
                <td>{p.clears ? "clears" : /matchup does not clear/.test(p.why) ? "matchup does not clear: single only" : p.why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </details>
    </section>
  );
}

function GameCard({ s, game }: { s: GSlip; game: string }) {
  return (
    <Slip
      badge={s.longshot ? "Longshot" : "Algo pick"}
      pick
      title={`${game}: ${s.title.replace("Anytime TD ", "TD ")}`}
      meta={`${s.legs.length} scorers from this game`}
      legs={s.legs.map((l) => ({ text: l.text, sub: l.listed ? `listed ${l.listed}` : undefined, value: pct(l.p) }))}
      why={{ legs: s.legs.map((l) => ({ text: l.text, why: l.why ?? [] })) }}
      stats={[
        { label: "Chance to hit", value: chance(s.p), tone: "red" },
        { label: "Chance to miss", value: chance(1 - s.p) },
        { label: "Books' leg prices combined", value: s.listedMultiplied == null ? "Check the app" : american(s.listedMultiplied) },
      ]}
      note={s.note}
    />
  );
}

export function NflAtd() {
  const sizes = [...new Set(A.slips.map((s) => s.size))];
  return (
    <>
      {A.games.length === 0 && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Anytime TD</h2>
              <p className="sub">No game on the board right now. The last slate is finished, and the next slate&apos;s slips appear here when the algorithm builds it.</p>
            </div>
          </div>
        </section>
      )}
      <section className="panel" hidden={A.games.length === 0}>
        <div className="section-head">
          <div>
            <h2>Anytime TD: {A.games.length > 3 ? "the full slate" : "today's games"}</h2>
            <p className="sub">
              {A.games.join(" · ")}. Touchdown-only slips, ground and air. Prices from {A.listings.source}, pulled {et(A.listings.pulled_at)} ET. The slip outlined in red at each size is the
              algorithm&apos;s pick.
            </p>
          </div>
        </div>
        <ul className="why">
          {A.rules.map((r) => (
            <li key={r}>{r}</li>
          ))}
          {T.games.some((g) => g.atd.more?.length) && (
            <li>
              Asked for by name: the touchdown triple and quadruple for {T.games.filter((g) => g.atd.more?.length).map((g) => g.game).join(", ")}, and the carry-over
              slips. They are built on request and are the exception to the doubles-only rule; one the algorithm gives under 5% is labelled Longshot.
            </li>
          )}
          <li>&ldquo;Books&apos; leg prices combined&rdquo; multiplies each leg&apos;s listed price. Confirm every player is active before kick-off.</li>
        </ul>
      </section>
      {sizes.map((n) => {
        const xs = A.slips.filter((s) => s.size === n);
        return (
          <section className="panel" key={n}>
            <div className="section-head">
              <div>
                <h2>{xs[0].title}</h2>
                {xs.length > 1 && <p className="sub">The algorithm&apos;s pick, and its best slip that mixes ground and air.</p>}
              </div>
            </div>
            <div className="gs-slips ge-set">
              {xs.map((s, i) => (
                <CrossCard s={s} key={i} />
              ))}
            </div>
          </section>
        );
      })}
      {!!A.locked?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Locked: touchdown slips across games</h2>
              <p className="sub">Their first game has kicked off, so these can no longer be placed. They are shown as issued.</p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {A.locked.map((s, i) => (
              <CrossCard s={{ ...s, title: `${s.title} · locked` }} key={i} />
            ))}
          </div>
        </section>
      )}
      {!!E.slips?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>{(E as { label?: string }).label || "Early window"}: anytime TD</h2>
              <p className="sub">{(E.games ?? []).join(" · ")}. Touchdown slips and lotto across these games only.</p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {[...(E.slips ?? []), ...(E.lotto ?? [])].map((s, i) => (
              <CrossCard s={s} key={i} />
            ))}
          </div>
        </section>
      )}
      {!!A.lotto?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Lotto TDs</h2>
              <p className="sub">Longshots across the slate, built around the mismatches: at least half the legs are strong matchups. The algorithm&apos;s most likely slip at each size.</p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {A.lotto.map((s, i) => (
              <CrossCard s={s} key={i} />
            ))}
          </div>
        </section>
      )}
      {[...new Set((A.perGame ?? []).map((s) => s.game_id as string))].map((gid) => {
        const xs = (A.perGame ?? []).filter((s) => s.game_id === gid);
        const g = { game: xs[0].title.split(":")[0], game_id: gid };
        return xs.length ? (
          <section className="panel" key={`pg-${gid}`}>
            <div className="section-head">
              <div>
                <h2>{g.game}: touchdown slips</h2>
                <p className="sub">Several scorers from this game. The algorithm&apos;s pick at each size, and its next best.</p>
              </div>
            </div>
            <div className="gs-slips ge-set">
              {xs.map((s, i) => (
                <CrossCard s={s} key={i} />
              ))}
            </div>
          </section>
        ) : null;
      })}
      {T.games.map((g) => (
        <section className="panel" key={g.game_id}>
          <div className="section-head">
            <div>
              <h2>{g.game}: touchdown board</h2>
              <p className="sub">{g.kickoff}. The algorithm&apos;s top scorers for this game.</p>
            </div>
          </div>
          <div className="scroll">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Player</th>
                  <th>Chance</th>
                  <th>Listed</th>
                  <th>Touchdown mark</th>
                  <th>Note</th>
                </tr>
              </thead>
              <tbody>
                {g.atd.singles.map((p) => (
                  <tr key={p.name}>
                    <td>
                      <b>{p.name}</b> <small>{p.team} {p.pos}</small>
                    </td>
                    <td className="num">{pct(p.p, 1)}</td>
                    <td className="num">{p.listed || "–"}</td>
                    <td>{p.mark ?? ""}</td>
                    <td>{p.flag || (p.clears ? "clears for parlays" : "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!!g.atd.more?.length && (
            <p className="sub">
              The double is the standing touchdown parlay. The longer slips were asked for by name for this game: they are built on request, and one the algorithm
              gives under 5% is labelled Longshot.
            </p>
          )}
          {[g.atd.double, ...(g.atd.more ?? [])].some(Boolean) && (
            <div className="gs-slips ge-set">
              {[g.atd.double, ...(g.atd.more ?? [])].filter((x): x is GSlip => !!x).map((x) => (
                <GameCard s={x} game={g.game} key={x.title} />
              ))}
            </div>
          )}
        </section>
      ))}
      {(A.reads ?? []).map((r) => (
        <ReadPanel r={r} open key={`today-${r.game_id}`} />
      ))}
      {(!!C.slips?.length || !!C.stopped?.length) && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>{C.label || "Carry-over"}: touchdown slips</h2>
              <p className="sub">
                Each slip starts with a scorer who clears in {(C.anchor ?? []).join(", ")} and carries into the later games. It locks at the first kick-off. The later
                legs are on today&apos;s injury reports: confirm them before their games.
              </p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {(C.slips ?? []).map((x, i) => (
              <CrossCard s={x} key={i} />
            ))}
          </div>
          {!!C.stopped?.length && (
            <ul className="why">
              {C.stopped.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      {!!W.games?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>{W.label || "The rest of the week"}: touchdown doubles</h2>
              <p className="sub">
                {(W.games ?? []).length} games still to come. An early look on today&apos;s injury reports: these are built again on each game day. The algorithm&apos;s
                pick, and its best slip that mixes ground and air.
              </p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {(W.slips ?? []).map((x, i) => (
              <CrossCard s={x} key={i} />
            ))}
          </div>
        </section>
      )}
      {(W.reads ?? []).map((r) => (
        <ReadPanel r={r} key={`week-${r.game_id}`} />
      ))}
      <section className="panel" hidden={A.left.length === 0}>
        <div className="section-head">
          <div>
            <h2>Left off touchdown slips</h2>
            <p className="sub">Players the algorithm rates 20% or better who do not go on a touchdown parlay today, and why.</p>
          </div>
        </div>
        <ul className="why">
          {A.left.map((h) => (
            <li key={h.name}>
              {h.name} ({h.team}): {h.why}.
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
