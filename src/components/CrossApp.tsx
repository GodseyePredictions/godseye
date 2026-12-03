import { Logo } from "@/components/Logo";
import { Slip, american, pct } from "@/components/Slip";
import raw from "../../model/output/cross_sport.json";

/* The cross-sport page (owner, 1 December 2026: "cross sport multi sgp and cross sport ML"). It reads the slips written
   by `python3 -m cross.build` (model/output/cross_sport.json). A cross-sport slip joins slips each sport's own algorithm
   has issued, so it has its own page: a pick shown under a sport comes only from that sport's algorithm. */

type Leg = { label: string; p: number; price: number | null; book: string | null };
export type Part = {
  sport: string; game: string; start_utc: string; kind: string; title: string; chance: number; price: number | null; books: string[]; early?: boolean;
  legs: Leg[];
};
export type CrossSlip = {
  id: string; kind: string; title: string; lotto?: boolean; date: string; sports: string[]; chance: number; miss: number; book_price: number | null;
  start_utc: string; how_chosen: string; locked?: boolean; made_at?: string; parts: Part[]; scope?: string; tier?: number; sport?: string; legs_n?: number;
  /** Said under the slip: for the lotto, that it is one, and what its NFL part relaxed when that part was filled on request. */
  note?: string;
};
/** One sport's tiered Algo Picks (model/cross/tiers.py): the tip windows, each set's games and why a tier has no pick. */
export type AlgoMeta = {
  tiers: number[]; labels: string[]; first: string | null; early_until: string | null;
  windows: { key: string; from_utc: string; to_utc: string | null; game_ids: string[] }[];
  games: { id: string; label: string; start_utc: string }[];
  scopes: { key: string; title: string; games: string[]; notes: string[] }[];
  lines_notes: string[];
};
export const X = raw as unknown as { made_at: string; slips: CrossSlip[]; notes: string[]; algo?: Record<string, AlgoMeta>; cross_lines_notes?: string[] };

export const et = (iso: string) => new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const builtAt = (iso: string) =>
  new Date(iso).toLocaleString("en-CA", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" }) + " ET";
const legSub = (p: Part, l: Leg) =>
  `${p.sport} · ${p.game}` + (l.price != null ? ` · ${l.book ?? "book"} ${american(l.price)}` : l.book ? ` · ${l.book} · price in app` : " · no listed price");

export function CrossCard({ s, title }: { s: CrossSlip; title?: string }) {
  const legs = s.parts.flatMap((p) => p.legs.map((l) => ({ p, l })));
  const books = s.parts.map((p) => `${p.sport} legs at ${p.books.join(" and ") || "no book"}`).join("; ");
  const nhl = s.parts.some((p) => p.sport === "NHL");
  const early = s.parts.filter((p) => p.early).map((p) => p.game);
  return (
    <Slip
      title={title ?? (s.kind === "sgp" ? `Multi-SGP · ${s.sports.join(" + ")}` : s.kind === "ml" ? `Moneyline · ${s.sports.join(" + ")}` : s.title)}
      meta={`${s.parts.length} ${s.parts.length === 1 ? "part" : "parts"} · ${legs.length} legs · ${et(s.start_utc)}`}
      legs={legs.map(({ p, l }) => ({ text: l.label, sub: legSub(p, l), value: pct(l.p) }))}
      stats={[
        { label: "Chance to hit", value: pct(s.chance, 1), tone: "red" },
        { label: "Chance to miss", value: pct(s.miss, 1) },
        { label: "Listed prices multiplied", value: s.book_price == null ? "Check the app" : american(s.book_price) },
      ]}
      why={{
        intel: [
          `How it was chosen: ${s.how_chosen}.`,
          ...s.parts.map((p) => `${p.sport}, ${p.game} (${et(p.start_utc)}): ${p.title}, ${pct(p.chance, 1)} by the ${p.sport} algorithm` + (p.price != null ? `, listed ${american(p.price)}` : "") + "."),
          new Set(s.parts.map((p) => p.sport)).size > 1
            ? "Games in different sports do not affect each other, so the chance is each part's own chance multiplied."
            : "Every part is from a different game, and games do not affect each other, so the chance is each part's own chance multiplied.",
          `Prices: ${books}. To place this as one bet, every leg has to be at one book that joins same-game parlays across games; its combined price will differ from the figure here.`,
        ],
      }}
      warn={
        s.lotto
          ? "A longshot: the algorithm gives it under 5%. It misses far more often than it hits."
          : early.length
          ? `Carries an NHL early slip (${early.join(", ")}): goalies or lines were not all confirmed when it was made, and it is re-run before puck drop. NHL slips are test slips; no stake is suggested.`
          : nhl
            ? "Carries an NHL part. NHL slips are test slips: the NHL model has not yet been checked against closing lines, and no stake is suggested."
            : undefined
      }
      badge={s.lotto ? "Lotto" : undefined}
      note={[s.note, s.locked ? "Locked: its first game has started, so it stays as it was issued." : ""].filter(Boolean).join(" ") || undefined}
    />
  );
}

function Group({ title, sub, kind, empty, match, notes }: { title: string; sub: string; kind?: string; empty: string; match?: (s: CrossSlip) => boolean; notes?: string[] }) {
  const slips = X.slips.filter(match ?? ((s) => s.kind === kind));
  const note = kind ? X.notes.find((n) => n.toLowerCase().includes(kind === "sgp" ? "multi-sgp" : "moneyline slip")) : undefined;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{title}</h2>
          <p className="sub">{sub}</p>
        </div>
      </div>
      {slips.length ? (
        <div className="gs-slips ge-set">
          {slips.map((s) => (
            <CrossCard s={s} key={s.id} />
          ))}
        </div>
      ) : (
        <p className="empty">{note ?? empty}</p>
      )}
      {!!notes?.length && (
        <ul className="why" style={{ marginTop: 12 }}>
          {notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function CrossApp() {
  return (
    <div className="wrap">
      <header className="mast">
        <div className="brand">
          <Logo />
          <p id="meta">Algo parlays · built {builtAt(X.made_at)}</p>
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
            <a href="/cross" aria-current="page">
              Parlays
            </a>
            <a href="/ladder" className="ladder-tab">GodsEye Ladder Challenge</a>
          </nav>
          <span className="livechip">
            <i></i> Model-only, no media picks
          </span>
        </div>
      </header>
      <section className="panel" style={{ marginTop: 16 }}>
        <div className="section-head">
          <div>
            <h2>Algo parlays</h2>
            <p className="sub">
              Parlays that join tonight&apos;s algorithm picks across games and sports. Each part is a slip or a line that sport&apos;s own algorithm has already rated; nothing is rated again here.
            </p>
          </div>
        </div>
        <ul className="why">
          <li>Parts are chosen by the algorithms&apos; chance alone. Odds never choose a part; the prices only say what it pays.</li>
          <li>Only games that have not started are used. A slip locks at its first start and stays as issued.</li>
          <li>The price shown is each part&apos;s listed prices multiplied. Each sport prices its legs at its own book, so check the combined price at yours.</li>
          <li>No parlay under 5% is issued, except one labelled lotto in each sport and, on an NFL night, the one cross-sport lotto below.</li>
          <li>Moneyline and spread legs clear their sport&apos;s own bar: NHL 70% (a plus puck line 80%) with both starting goalies confirmed, NBA 75%.</li>
        </ul>
      </section>
      <Group
        title="Moneyline & spread parlays"
        sub="Each sport's most likely moneylines and spreads that clear its own bar, one per game: three parlays in the NBA, three in the NHL, and two across both when a line clears in each."
        match={(s) => /-lines(-\d+)?$/.test(s.kind)}
        empty="No moneyline & spread parlay right now: too few lines clear their sport's bar."
        notes={[...(X.algo?.NBA?.lines_notes ?? []), ...(X.algo?.NHL?.lines_notes ?? []), ...(X.cross_lines_notes ?? [])]}
      />
      {["NBA", "NHL"].map((sport) => (
        <Group
          key={sport}
          title={`${sport} parlays by price`}
          sub={`The highest-chance set of tonight's ${sport} algorithm slips and game lines, one per game, in each price range. Only the range is set by price; the parts are chosen by the algorithm's chance.`}
          match={(s) => s.kind.startsWith(`${sport.toLowerCase()}-band-`)}
          empty={`No ${sport} parlay in these ranges right now.`}
        />
      ))}
      <Group
        title="Cross-sport multi-SGP"
        sub="Each sport's highest-chance core slip, its best 4-leg, joined into one slip."
        kind="sgp"
        empty="No cross-sport multi-SGP right now."
      />
      <Group
        title="Cross-sport moneyline"
        sub="Each sport's highest-chance moneyline pick, joined. A pick has already cleared its own sport's bar."
        kind="ml"
        empty="No cross-sport moneyline slip right now."
      />
      {(X.slips.some((s) => s.kind === "lotto") || X.notes.some((n) => n.startsWith("No cross-sport lotto"))) && (
        <Group
          title="Cross-sport lotto"
          sub="Tonight's NFL anytime touchdown double joined with the NHL's most likely anytime goal scorer double. A longshot on purpose: one a day, and the only slip on this page under 5%."
          match={(s) => s.kind === "lotto"}
          empty={X.notes.find((n) => n.startsWith("No cross-sport lotto")) ?? "No cross-sport lotto right now."}
        />
      )}
      <footer className="foot">
        For adults of legal betting age in their province. Model output is information, not a promise: most bettors lose over time. If
        gambling is causing you harm, free and confidential help is available in every province:{" "}
        <a href="/responsible-gambling">where to get help</a>. <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
      </footer>
    </div>
  );
}
