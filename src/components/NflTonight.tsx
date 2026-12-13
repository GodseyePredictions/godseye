/* Today's NFL slips (model/output/nfl_today.json, written by scripts/nfl-slate.sh): one pack per game, every leg a
   rung a sportsbook lists, every chance the NFL algorithm's. The algorithm's pick in each tier is outlined.
   The core card comes first (owner, 1 December 2026): each game's 4-leg SGP pick. */
import raw from "../../model/output/nfl_today.json";
import { Slip, american, pct } from "@/components/Slip";
import { GameStep, GameTabs, type GameTab } from "@/components/GameTabs";
import { NflIntel, intelGames } from "@/components/NflIntel";

type Leg = { text: string; p: number; record?: string; listed?: string; why?: string[] };
type S = { title: string; kind?: string; pick: boolean; p: number; fair: number; listedMultiplied?: number | null; legs: Leg[]; note?: string; longshot?: boolean };
type Qb = { name: string; team: string; mark: string; defence: string; needs: number; legs: { text: string; p: number; record?: string; listed?: string; note: string }[] };
type Single = { name: string; team: string; pos: string; p: number; fair: number; flag: string; listed: string; why: string[] };
type Game = {
  game: string; game_id: string; kickoff: string; venue: string; listings: { source: string; pulled_at: string };
  sgps: S[]; hybrids: S[]; lotto: S | null; rush?: S[]; qb?: Qb[]; unbuilt?: string[];
  weather?: { sky: string; temp: number; wind: number; bad: boolean; note: string } | null;
  atd: { singles: Single[]; double: S | null; held: { name: string; why: string }[] };
};
type Combo = { title: string; group: string; p: number; games: string[]; slips: { game: string; title: string; p: number }[]; legs: { text: string; p: number; listed?: string; game: string }[]; weather?: string[]; note?: string };
type Today = {
  made_at: string; built_from: string; rules: string[]; listings: { source: string; pulled_at: string }; games: Game[]; combos?: Combo[]; weather?: Combo[]; weather_notes?: string[]; cross?: (Combo & { type: string })[]; cross_notes?: string[]; cross_early?: (Combo & { type: string })[]; cross_early_notes?: string[]; cross_early_window?: string; algo?: Combo[]; algo_notes?: string[]; algo_window?: string;
};
const chanceText = (p: number) => (p > 0 && p < 0.001 ? `1 in ${Math.round(1 / p).toLocaleString("en-US")}` : pct(p, p < 0.01 ? 2 : 1));
const T = raw as unknown as Today;
const et = (iso: string) => new Date(iso).toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" });

function Card({ s, game }: { s: S; game: string }) {
  return (
    <Slip
      badge={s.longshot ? "Longshot" : s.pick ? "Algo pick" : "Godseye slip"}
      pick={s.pick}
      title={s.title}
      meta={game}
      legs={s.legs.map((l) => ({ text: l.text, sub: [l.record, l.listed ? `listed ${l.listed}` : ""].filter(Boolean).join(" · ") || undefined, value: pct(l.p) }))}
      why={{ legs: s.legs.map((l) => ({ text: l.text, why: l.why ?? [] })) }}
      stats={[
        { label: "Chance to hit", value: pct(s.p, 1), tone: "red" },
        { label: "Chance to miss", value: pct(1 - s.p, 1) },
        { label: "Books' leg prices combined", value: s.listedMultiplied == null ? "Check the app" : american(s.listedMultiplied) },
      ]}
      note={s.note}
    />
  );
}

function Tier({ title, sub, slips, game }: { title: string; sub?: string; slips: S[]; game: string }) {
  if (!slips.length) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>{title}</h2>
          {sub && <p className="sub">{sub}</p>}
        </div>
      </div>
      <div className="gs-slips ge-set">
        {slips.map((s, i) => (
          <Card s={s} game={game} key={i} />
        ))}
      </div>
    </section>
  );
}

const bySize = (list: S[]) => [...new Set(list.map((s) => s.title))].map((t) => list.filter((s) => s.title === t));
const CORE = "4-leg SGP";
const corePick = (g: Game) => g.sgps.find((s) => s.title === CORE && s.pick) ?? null;

/** One slip per game: its 4-leg SGP pick. Shown with one game on the day too: the view opens here, and the core slip comes first. */
function CoreCard() {
  const cores = T.games.map((g) => ({ g, s: corePick(g) }));
  const none = cores.filter((c) => !c.s).map((c) => c.g.game);
  if (!cores.some((c) => c.s)) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Core card</h2>
          <p className="sub">One slip per game: the algorithm&apos;s 4-leg props SGP pick. Each game&apos;s other slips are on its own tab.</p>
        </div>
      </div>
      <div className="gs-slips ge-set">{cores.map(({ g, s }) => s && <Card s={s} game={`${g.game} · ${g.kickoff}`} key={g.game_id} />)}</div>
      {none.length > 0 && <p className="sub">No 4-leg SGP cleared the rules in: {none.join(", ")}.</p>}
      <div className="gstep">
        <a className="btn sm primary" href="#mysgp">
          Build Your SGP: props &amp; milestones for every game
        </a>
        <a className="btn sm" href="#audit">
          Audit a slip
        </a>
      </div>
    </section>
  );
}

function GamePack({ g }: { g: Game }) {
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>{g.game}</h2>
            <p className="sub">
              {g.kickoff} · {g.venue}. Prices pulled {et(g.listings.pulled_at)} ET.
            </p>
            {g.weather?.bad && (
              <p className="sub">
                <b>Bad weather game:</b> {g.weather.note}.
              </p>
            )}
            <p className="sub">
              Build your own slip for this game from every player&apos;s milestone rungs, or check one you already have: the audit says which legs to swap or remove.
            </p>
            <div className="gstep">
              <a className="btn sm primary" href={`#mysgp.${g.game_id}`}>
                Build Your SGP: props &amp; milestones
              </a>
              <a className="btn sm" href="#audit">
                Audit a slip
              </a>
              <a className="btn sm" href="#sgp">
                Milestone SGPs
              </a>
            </div>
          </div>
        </div>
      </section>
      {/* The game's intel sheet comes before every pick (owner, 7 December 2026). */}
      <NflIntel gameId={g.game_id} />
      {bySize(g.rush ?? []).map((x) => (
        <Tier key={x[0].title} game={g.game} title={`${g.game}: ${x[0].title}`} sub={x[0].kind === "rush_td" ? "Rushing legs plus one anytime TD from a scorer whose matchup clears." : "Rushing legs only: the backs in the weather."} slips={x} />
      ))}
      {bySize(g.sgps).map((x) => (
        <Tier
          key={x[0].title}
          game={g.game}
          title={`${g.game}: ${x[0].title}${x[0].title === CORE ? " · core slip" : ""}`}
          sub={x[0].title === CORE ? "The game's core slip. Props only, no anytime-touchdown legs." : "Props only, no anytime-touchdown legs."}
          slips={x}
        />
      ))}
      {bySize(g.hybrids.filter((x) => x.kind !== "sgp_atd2" && x.kind !== "sgp_atd3")).map((x) => (
        <Tier key={x[0].title} game={g.game} title={`${g.game}: ${x[0].title}`} sub="The props legs plus one anytime touchdown, from a scorer whose matchup clears." slips={x} />
      ))}
      {bySize(g.hybrids.filter((x) => x.kind === "sgp_atd2")).map((x) => (
        <Tier
          key={x[0].title}
          game={g.game}
          title={`${g.game}: ${x[0].title}`}
          sub="The props legs plus two anytime touchdowns. Built on request: the standing rule is one touchdown leg on an SGP."
          slips={x}
        />
      ))}
      {bySize(g.hybrids.filter((x) => x.kind === "sgp_atd3")).map((x) => (
        <Tier
          key={x[0].title}
          game={g.game}
          title={`${g.game}: ${x[0].title}`}
          sub="The props legs plus three anytime touchdowns, where three of the game's scorers may share a slip. Built on request: the standing rule is one touchdown leg on an SGP."
          slips={x}
        />
      ))}
      {g.lotto && <Tier game={g.game} title={`${g.game}: lotto`} sub="A longshot: the algorithm makes it 1 in 16 or less likely, and the books' leg prices combine to +1500 or longer." slips={[g.lotto]} />}
      {!!g.unbuilt?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>{g.game}: sizes not built</h2>
            </div>
          </div>
          <ul className="why">
            {g.unbuilt.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </section>
      )}
      {(g.qb ?? []).filter((q) => q.legs.length > 0).length > 0 && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>{g.game}: quarterback props</h2>
              <p className="sub">
                Every quarterback rung the algorithm rates that DraftKings lists: passing yards, passing touchdowns, pass attempts and rushing yards. A rung goes on a
                slip only when it clears the bar its matchup sets; the rest are singles.
              </p>
            </div>
          </div>
          {(g.qb ?? []).filter((q) => q.legs.length > 0).map((q) => (
            <div key={q.name}>
              <p className="sub">
                <b>{q.name}</b> ({q.team}): {q.mark} matchup, {q.defence}. A slip leg needs {pct(q.needs)}.
              </p>
              <div className="scroll">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Leg</th>
                      <th>Chance</th>
                      <th>Listed</th>
                      <th>Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {q.legs.map((l) => (
                      <tr key={l.text}>
                        <td>
                          <b>{l.text.replace(`${q.name} `, "")}</b> {l.record && <small>{l.record}</small>}
                        </td>
                        <td className="num">{pct(l.p, 1)}</td>
                        <td className="num">{l.listed || "–"}</td>
                        <td>{l.note}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </section>
      )}
    </>
  );
}

const BASE = "tonight";
const wxFlag = (g: Game) => (g.weather?.bad ? ` · ⚠ ${g.weather.sky === "rain" || g.weather.sky === "snow" ? g.weather.sky : "wind"}` : "");
const TABS: GameTab[] = T.games.map((g) => ({ id: g.game_id, label: g.game, sub: `${g.kickoff.replace(" ET", "")}${wxFlag(g)}` }));
// Intel sheets for games on today's slate: the core page links to each one's tab.
const INTEL = intelGames().filter((x) => T.games.some((g) => g.game_id === x.id));

/** Each game has its own tab (owner, 6 December 2026); the first tab is the core card with the cross-game slips. */
export function NflTonight({ game = null }: { game?: string | null }) {
  const open = T.games.find((g) => g.game_id === game) ?? null;
  const bad = T.games.filter((g) => g.weather?.bad);
  const made = new Date(T.made_at).toLocaleString("en-CA", { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: "America/Toronto" });
  // a finished slate is left off the live views (src/lib/finished.ts): say so, and keep the builder and the audit one click away
  if (!T.games.length)
    return (
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Game Slips</h2>
            <p className="sub">No game on the board right now. The last slate is finished, and the next slate&apos;s slips appear here when the algorithm builds it.</p>
          </div>
        </div>
        <div className="gstep">
          <a className="btn sm primary" href="#mysgp">
            Build Your SGP: props &amp; milestones for every game
          </a>
          <a className="btn sm" href="#audit">
            Audit a slip
          </a>
        </div>
      </section>
    );
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Game Slips</h2>
            <p className="sub">
              Made {made} ET from the algorithm&apos;s build of {T.built_from}. Pick a game for its SGPs and game slips. Each leg is set by its matchup and carries the price a sportsbook
              lists for that rung. The slip outlined in red in each tier is the algorithm&apos;s pick.
            </p>
          </div>
        </div>
        <ul className="why">
          {T.rules.map((r) => (
            <li key={r}>{r}</li>
          ))}
          <li>Touchdown-only slips (singles, doubles and any longer size asked for) are on the Anytime TD tab.</li>
          <li>Prices from {T.listings.source}. &ldquo;Books&apos; leg prices combined&rdquo; multiplies each leg&apos;s listed price; a book prices the same legs as a same-game parlay shorter than that.</li>
        </ul>
      </section>
      <section className="panel">
        <GameTabs base={BASE} current={open ? open.game_id : null} coreSub={`${T.games.length} games · core slips and cross-game parlays`} games={TABS} />
        {bad.length > 0 && (
          <p className="sub">
            <b>⚠ Bad weather games:</b> {bad.map((g) => `${g.game} (${g.weather!.note.split(":")[0]})`).join(" · ")}. In these the passing game is stepped down and a
            back up when his run matchup is not weak. The forecast can change before kick-off.
          </p>
        )}
      </section>
      {open && (
        <>
          <GamePack g={open} />
          <section className="panel">
            <GameStep base={BASE} current={open.game_id} games={TABS} />
          </section>
        </>
      )}
      {!open && INTEL.length > 0 && (
        <section className="panel">
          <p className="sub">
            <b>GodsEye intel:</b> the algorithm&apos;s read of the game, shown before its picks.
          </p>
          <div className="gstep">
            {INTEL.map((g) => (
              <a className="btn sm primary" href={`#${BASE}.${g.id}`} key={g.id}>
                {g.game}: intel &amp; picks
              </a>
            ))}
          </div>
        </section>
      )}
      {!open && <NflAlgoParlays />}
      {!open && <CoreCard />}
      {!open && (!!T.weather?.length || !!T.weather_notes?.length) && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Weather games</h2>
              <p className="sub">
                Games the forecast gives rain, snow or wind of 15 mph or more outdoors. In those the algorithm steps the passing game down and a back up when
                his run matchup is not weak. Each slip joins the weather games&apos; rushing picks: backs&apos; listed rushing rungs, made on request for the
                weather. Games are independent, so the chance is each game&apos;s slip chance multiplied. The forecast can change before kick-off.
              </p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {(T.weather ?? []).map((c, i) => (
              <Slip
                key={c.title}
                badge={i === 0 ? "Algo pick" : "Godseye slip"}
                pick={i === 0}
                title={c.title}
                meta={`${c.games.length} games · ${c.legs.length} legs`}
                legs={c.legs.map((l) => ({ text: l.text, sub: [l.game, l.listed].filter(Boolean).join(" · "), value: pct(l.p) }))}
                stats={[
                  { label: "Chance to hit", value: chanceText(c.p), tone: "red" },
                  { label: "Chance to miss", value: pct(1 - c.p, 1) },
                ]}
                note={[c.slips.map((x) => `${x.game}: ${x.title} ${pct(x.p, 1)}`).join(" · "), (c.weather ?? []).join(" · "), c.note].filter(Boolean).join(" ")}
              />
            ))}
          </div>
          {!!T.weather_notes?.length && (
            <ul className="why">
              {T.weather_notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      {!open && (!!T.combos?.length || !!T.cross?.length) && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Cross Game Parlays</h2>
              <p className="sub">The games&apos; SGP picks joined across games, size by size, are on their own tab.</p>
            </div>
            <a className="btn sm" href="#xgame">
              Open Cross Game Parlays
            </a>
          </div>
        </section>
      )}
    </>
  );
}


const comboSlip = (c: Combo, pick: boolean) => (
  <Slip
    key={c.title}
    badge={pick ? "Algo pick" : "Godseye slip"}
    pick={pick}
    title={c.title}
    meta={`${c.games.length} games · ${c.legs.length} legs`}
    legs={c.legs.map((l) => ({ text: l.text, sub: [l.game, l.listed].filter(Boolean).join(" · "), value: pct(l.p) }))}
    stats={[
      { label: "Chance to hit", value: chanceText(c.p), tone: "red" },
      { label: "Chance to miss", value: pct(1 - c.p, 1) },
    ]}
    note={c.slips.map((x) => `${x.game}: ${x.title} ${pct(x.p, 1)}`).join(" · ")}
  />
);

/** Cross Game Parlays (owner, 6 December 2026): the games' own SGP picks joined across games, in the order of the sizes. */
export function NflCross() {
  const types = [...new Set((T.cross ?? []).map((c) => c.type))];
  return (
    <>
      <section className="panel">
        <div className="section-head">
          <div>
            <h2>Cross Game Parlays</h2>
            <p className="sub">
              Each parlay joins the algorithm&apos;s pick of one slip type from two or three games: the games it rates highest for that type. Props SGPs first (4,
              6, 8 and 10 legs), then each with one anytime TD, then each with two. Games are independent, so the chance is each game&apos;s slip chance multiplied.
              Only slips built under the standing rules are joined, and nothing under 5% is issued. ESPN carries no NFL prices, so check each price in the app.
            </p>
          </div>
        </div>
      </section>
      {types.map((t) => (
        <section className="panel" key={t}>
          <div className="section-head">
            <div>
              <h2>{t}: across games</h2>
            </div>
          </div>
          <div className="gs-slips ge-set">{(T.cross ?? []).filter((c) => c.type === t).map((c, i) => comboSlip(c, i === 0))}</div>
        </section>
      ))}
      {!!T.cross_early?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Early window{T.cross_early_window ? ` (${T.cross_early_window})` : ""}: across games</h2>
              <p className="sub">The same joins from the early-window games only: for each slip type, the two and then three early games the algorithm rates highest.</p>
            </div>
          </div>
          <div className="gs-slips ge-set">{T.cross_early.map((c, i) => comboSlip(c, i === 0 || c.type !== T.cross_early![i - 1].type))}</div>
        </section>
      )}
      {!!T.cross_early_notes?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Early window: not issued</h2>
            </div>
          </div>
          <ul className="why">
            {T.cross_early_notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </section>
      )}
      {!!T.cross_notes?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>Not issued</h2>
            </div>
          </div>
          <ul className="why">
            {T.cross_notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </section>
      )}
      {!!T.combos?.length && (
        <section className="panel">
          <div className="section-head">
            <div>
              <h2>By window: the best core slips</h2>
              <p className="sub">
                Each joins the SGP picks of two, three or four games: the full slate, the early window (the games at the day&apos;s first kick-off) and the later
                games. Games are independent, so the chance is each game&apos;s slip chance multiplied.
              </p>
            </div>
          </div>
          <div className="gs-slips ge-set">
            {T.combos.map((c) => (
              <Slip
                key={c.title}
                badge="Algo pick"
                pick
                title={c.title}
                meta={`${c.games.length} games · ${c.legs.length} legs`}
                legs={c.legs.map((l) => ({ text: l.text, sub: [l.game, l.listed].filter(Boolean).join(" · "), value: pct(l.p) }))}
                stats={[
                  { label: "Chance to hit", value: chanceText(c.p), tone: "red" },
                  { label: "Chance to miss", value: pct(1 - c.p, 1) },
                ]}
                note={c.slips.map((x) => `${x.game}: ${x.title} ${pct(x.p, 1)}`).join(" · ")}
              />
            ))}
          </div>
        </section>
      )}
    </>
  );
}

/** Algo Picks parlays (owner, 6 December 2026): 6, 8 and 10 props legs across the early games, each with one anytime TD. */
export function NflAlgoParlays() {
  if (!T.algo?.length && !T.algo_notes?.length) return null;
  return (
    <section className="panel">
      <div className="section-head">
        <div>
          <h2>Algo Picks parlays: {T.algo_window} games</h2>
          <p className="sub">
            Six, eight and ten props legs across the {T.algo_window} games, two a game, each with one anytime TD. Every part is the algorithm&apos;s own pick for
            its game, and the touchdown is counted with its game&apos;s legs. Games are independent, so the chance is the parts&apos; chances multiplied. ESPN
            carries no NFL prices, so check each price in the app.
          </p>
        </div>
      </div>
      <div className="gs-slips ge-set">{(T.algo ?? []).map((c) => comboSlip(c, true))}</div>
      {!!T.algo_notes?.length && (
        <ul className="why">
          {T.algo_notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
