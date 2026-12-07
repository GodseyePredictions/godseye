import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { leaks, metricsShown, publicConsoleApp, publicConsoleData, publicJson, publicLine, scrub } from "./public-build.ts";

test("publicLine: notes that quote graded results are dropped or reworded", () => {
  assert.equal(publicLine("Calibration from graded slates (fitted on legs that made issued slips): assists 75% reads 76% (199 graded samples)"), null);
  assert.equal(publicLine("Game-script check from 80 graded games (2026-11-18 to 2026-11-30): totals -3.0 points, home margin -0.7"), null);
  assert.equal(
    publicLine("Calibrated from graded legs: 88.9% raw reads 87.8% (this market's graded legs hit under the model's call)"),
    "Self-corrected by the engine: 88.9% raw reads 87.8%",
  );
  assert.equal(
    publicLine("Self-learning: the algorithm's 84.6% reads 85.9% after 74 graded slip legs in receptions."),
    "Self-corrected by the engine: 84.6% raw reads 85.9%",
  );
  assert.equal(
    publicLine("Self-learning: each market's chances are corrected by what graded slip legs have shown: receptions 75% reads 76.9% (74 graded). The shift is shrunk by sample size and capped."),
    "Self-learning: the engine corrects each market's chances from its own past slips.",
  );
});

test("publicLine: a ledger reference is cut out of a note and the rest of the note stays", () => {
  assert.equal(publicLine("snap share only 61%; WRs on tickets ran ~3 pts hot in the ledger, so take him only at the play-at price; weather can cut passing."), "snap share only 61%; weather can cut passing.");
  assert.equal(publicLine("WRs on tickets ran ~3 pts hot in the ledger, so take him only at the play-at price."), ".");
  assert.equal(publicLine("WRs on tickets ran ~2.5 pts hot in the ledger, so take him only at the play-at price; weather can cut passing."), "weather can cut passing.");
  assert.equal(publicLine("leg 3 (detail in the ledger)"), "leg 3");
  assert.equal(publicLine("WR/TE anytime TDs are singles under the Week 9 rule (1 of 8 hit; ledger pattern), not ticket legs."), "WR/TE anytime TDs are singles under the Week 9 rule, not ticket legs.");
  assert.equal(publicLine("Strong matchup: soft against the run; floor rung."), "Strong matchup: soft against the run; floor rung.");
});

test("scrub: every string in a document is cleaned and internal lines leave their list", () => {
  const doc = { notes: ["Game lines: CLE 63%", "Calibration from graded slates: points 75% reads 75% (439 graded samples)"], leg: { why: ["Hit in 88.9% of 20,000 simulated games", "Calibrated from graded legs: 88.9% raw reads 87.8% (this market's graded legs hit under the model's call)"], p: 0.878 } };
  assert.deepEqual(scrub(doc), { notes: ["Game lines: CLE 63%"], leg: { why: ["Hit in 88.9% of 20,000 simulated games", "Self-corrected by the engine: 88.9% raw reads 87.8%"], p: 0.878 } });
});

test("publicJson: the NBA cashed file keeps the winning slips and nothing else", () => {
  const full = { made_at: "t", from: "2026-11-11", to: "2026-11-30", issued: 460, cashed: 158, nights: [{ date: "2026-11-30", issued: 28, cashed: 10 }], all_staked: 33920, all_net: 2825.22, stake_rule: 3,
    slips: [{ id: "a", date: "2026-11-30", game: "OKC @ BKN", type: "star_8", n_legs: 8, price: 194, chance: 0.32, stake: 85, returned: 249.9, profit: 164.9, legs: [{ label: "X 10+ Points", actual: 14 }] }] };
  assert.deepEqual(publicJson("nba_cashed.json", full), { made_at: "t", from: "2026-11-11", to: "2026-11-30",
    slips: [{ id: "a", date: "2026-11-30", game: "OKC @ BKN", type: "star_8", n_legs: 8, price: 194, chance: 0.32, legs: [{ label: "X 10+ Points" }] }] });
  assert.deepEqual(publicJson("nba_track.json", { made_at: "t", slates: [{ date: "d", tickets: [1] }], totals: { props_4: { tickets: 9 } } }), { made_at: null, slates: [], totals: {} });
  assert.deepEqual(publicJson("locks.json", { week: 13, record: { tickets: 64, cashed: 18 }, locks: [] }), { week: 13, locks: [] });
  const nhl = publicJson("nhl_site.json", { games: [], cashed: [{ id: "x", legs: [{ label: "A 1+ shots on goal", prob: 0.88, actual: 3, price: -900 }] }] }) as { cashed: { legs: object[] }[] };
  assert.deepEqual(nhl.cashed[0].legs, [{ label: "A 1+ shots on goal", prob: 0.88, price: -900 }]);
});

const DATA = `const D = ${JSON.stringify({
  meta: { season: 2026, week: 13, record: { tickets: 64, cashed: 18, legs_hit: 73, legs_exp: 71 }, weekly: [{ week: 1, hits: 11, expected: 7.8 }] },
  players: [{ name: "A", risk: "snap share only 61%; WRs on tickets ran ~3 pts hot in the ledger, so take him only at the play-at price." }],
  rules: { factors: [["f", "how"]], standing: ["Props parlays never contain TD legs."], pending: ["Backup-QB downgrade: not yet repriced."], stats: [["ATD vs your old engine, 223 shipped legs", "0.646 vs 0.652"]] },
  cashed: { note: "n", slips: [{ title: "t", legs: [{ t: "leg 1 (detail in the ledger)", r: "hit" }], src: "ledger", wager: 60 }] },
})};\n`;

test("publicConsoleData: the NFL console loses its record, weekly results, pending calls, tested table and ledger references", () => {
  const out = publicConsoleData(DATA);
  assert.ok(out.startsWith("const D = {") && out.endsWith("};\n"));
  const D = JSON.parse(out.slice(out.indexOf("{"), out.lastIndexOf("}") + 1));
  assert.deepEqual(D.meta, { season: 2026, week: 13 });
  assert.deepEqual(D.rules, { factors: [["f", "how"]], standing: ["Props parlays never contain TD legs."], pending: [], stats: [] });
  assert.equal(D.players[0].risk, "snap share only 61%.");
  assert.deepEqual(D.cashed.slips, [{ title: "t", legs: [{ t: "leg 1", r: "hit" }], wager: 60 }]);
  assert.deepEqual(leaks(out), []);
  const raw = leaks(DATA).join(" | ");
  for (const what of ["the NFL season record", "weekly results", "decisions pending with the owner", "the tested-and-graded table", "a reference to a private ledger"]) assert.ok(raw.includes(what), what);
});

const APP = [
  "function renderHome(){return `${renderKPIs()}",
  '    <section class="panel"><div class="section-head"><div><h2>Track record</h2><p class="sub">Season: ${tot}</p></div></div>',
  "      ${chartSVG(wk)}</section>",
  '    <div class="grid2">featured</div>`}',
  'function renderModel(){return `<p class="sub">What every ATD and props number on this platform considers, the standing rules from your ledger, and how the model has tested. Data only.</p>',
  '  <section class="panel"><h3>Standing rules</h3></section>',
  '  <section class="panel"><h3>Pending your call</h3>${x}</section>',
  '  <section class="panel"><h3>How it has tested</h3><table></table>',
  '    <p class="sub">Grading is as shipped. After each week: <code>python run.py grade-card</code>.</p></section>',
  '  <section class="panel"><h3>How the numbers are built</h3></section>`}',
].join("\n");

test("publicConsoleApp: the internal panels are cut and everything else is left as it was", () => {
  const out = publicConsoleApp(APP);
  assert.deepEqual(leaks(out), []);
  assert.ok(out.includes("${renderKPIs()}") && out.includes('<div class="grid2">featured</div>'));
  assert.ok(out.includes("<h3>Standing rules</h3>") && out.includes("<h3>How the numbers are built</h3>"));
  assert.ok(out.includes("considers, and the standing rules. Data only."));
});

test("publicConsoleApp: a console whose text has changed fails the build instead of publishing the panel", () => {
  assert.throws(() => publicConsoleApp(APP.replace("Pending your call", "Awaiting the owner")), /cannot cut the decisions pending with the owner/);
  assert.throws(() => publicConsoleApp(APP + APP), /found 2 times, expected once/);
});

test("leaks: a clean page passes and each kind of internal content is named", () => {
  assert.deepEqual(leaks("<div>Lock · 4-leg props SGP, chance to hit 56.0%. Slips are issued before tip-off.</div>"), []);
  const found = leaks('x={issued:460,cashed:158,all_net:2825.22} <meta name="godseye-build" content="internal"> <h2>Track record</h2>').join(" | ");
  for (const what of ["a count of slips issued", "private stakes and net", "the internal build's marker", "a track record panel"]) assert.ok(found.includes(what), what);
});

test("the NFL intel sheet is results only: a metric stops the build", () => {
  const sheet = (headline: string) => ({ made_at: "2026-12-07T23:00:00Z", games: [{ game_id: "g", game: "DAL @ SEA", title: "Dallas @ Seattle", as_of: "", sections: [{ title: "The read", lines: [{ label: "Dallas running vs Seattle's front", tag: "Seattle", headline }] }] }] });
  const ok = sheet("Seattle's front gives up little on the ground. Kickoff is 7:15 pm on its body clock, about 50°F, wind near 12 mph.");
  assert.deepEqual(publicJson("nfl_intel.json", ok), ok);
  for (const line of ["Backs get 3.3 a carry against Seattle.", "Stopped for no gain on 19% of runs.", "2nd of 32 against the run.", "Allows 98 yards a game to receivers.", "The 2nd fewest rushing yards to backs.", "Matchup index +1: strong."])
    assert.throws(() => publicJson("nfl_intel.json", sheet(line)), /results only/, line);
  // the same words are fine in any other file: the rule is this sheet's
  assert.doesNotThrow(() => publicJson("nfl_today.json", sheet("Stopped for no gain on 19% of runs.")));
});

test("the NFL intel sheet in the repository shows no metric", () => {
  assert.deepEqual(metricsShown(readFileSync(new URL("../../model/output/nfl_intel.json", import.meta.url), "utf8")), []);
});
