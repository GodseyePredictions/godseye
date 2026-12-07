/* Two builds (owner, 1 December 2026: "two separate builds ... internal grading and internal things should never be
   published"). The public build is the one whose link is shared. It must never carry internal grading or anything else
   internal: records, counts of slips issued or lost, ledgers, corrections quoted from graded slips, decisions still
   pending, or operating notes. The internal build keeps all of it and is never published.

   This module is the one place that says what is internal. `scripts/build-preview.mjs` uses it to strip the public
   build's data and the NFL console's script, and then to check the finished page: a public page that still holds
   anything on the list below is refused, not written. */

type Json = null | boolean | number | string | Json[] | { [k: string]: Json };

/** One line of text as the public page may show it, or null when the whole line is internal. */
export function publicLine(line: string): string | null {
  // slate notes that quote graded results outright
  if (/^Calibration from graded slates/.test(line) || /^Game-script check from \d+ graded games/.test(line)) return null;
  // a leg's correction: the public page says the chance was corrected, not what the graded legs did
  let m = line.match(/^Calibrated from graded legs: ([\d.]+% raw reads [\d.]+%)/);
  if (m) return `Self-corrected by the engine: ${m[1]}`;
  m = line.match(/^Self-learning: the algorithm's ([\d.]+%) reads ([\d.]+%) after \d+ graded slip legs/);
  if (m) return `Self-corrected by the engine: ${m[1]} raw reads ${m[2]}`;
  if (/^Self-learning: (each market's chances are corrected by what graded slip legs have shown|no market has enough graded)/.test(line))
    return "Self-learning: the engine corrects each market's chances from its own past slips.";
  // NFL notes that quote the private ledger
  return line
    .replace(/(?:; )?WRs on tickets ran ~[\d.]+ pts hot in the ledger, so take him only at the play-at price/, "")
    .replace(/^; /, "")
    .replace(/ \(detail in the ledger\)/g, "")
    .replace(/ \(\d+ of \d+ hit; ledger pattern\)/g, "");
}

/** Every string in a document passed through `publicLine`; a list drops the lines that are wholly internal. */
export function scrub<T extends Json>(value: T): T {
  if (typeof value === "string") return (publicLine(value) ?? "") as T;
  if (Array.isArray(value)) {
    const out: Json[] = [];
    for (const v of value) {
      if (typeof v === "string") {
        const line = publicLine(v);
        if (line !== null) out.push(line);
      } else out.push(scrub(v));
    }
    return out as T;
  }
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, scrub(v)])) as T;
  return value;
}

type Doc = { [k: string]: Json };
const without = (o: Doc, keys: string[]): Doc => Object.fromEntries(Object.entries(o).filter(([k]) => !keys.includes(k)));

/** A data file as the public build may bundle it. `name` is the file's base name. */
export function publicJson(name: string, data: Json): Json {
  const d = data as Doc;
  if (name === "nba_cashed.json") {
    // winners only: no counts of slips issued or lost, no private stakes or net, no stat lines
    const slips = ((d.slips as Doc[]) ?? []).map((s) => ({
      ...without(s, ["stake", "returned", "profit"]),
      legs: ((s.legs as Doc[]) ?? []).map((l) => without(l, ["actual"])),
    }));
    return scrub({ made_at: d.made_at ?? null, from: d.from ?? null, to: d.to ?? null, slips } as Json);
  }
  if (name === "nba_track.json") return { made_at: null, slates: [], totals: {} };
  if (name === "locks.json") return scrub(without(d, ["record"]) as Json);
  if (name === "nhl_site.json") {
    const cashed = ((d.cashed as Doc[]) ?? []).map((c) => ({ ...c, legs: ((c.legs as Doc[]) ?? []).map((l) => without(l, ["actual"])) }));
    return scrub({ ...d, cashed } as Json);
  }
  if (name === "nfl_intel.json") {
    // results only (owner, 7 December 2026): the sheet says who has the edge and what it means, never a metric
    const shown = metricsShown(JSON.stringify(data));
    if (shown.length) throw new Error(`nfl_intel.json is results only and shows ${shown[0]}`);
  }
  return scrub(data);
}

/** What a results-only intel sheet may not show: [what it is, how to recognise it]. */
export const METRIC_MARKS: [string, RegExp][] = [
  ["a percentage", /\d\s?%/],
  ["a decimal figure", /\d\.\d/],
  ["a league rank", /\bof 32\b|\b\d+(st|nd|rd|th) (of|in|fewest|most|best|worst)\b/i],
  ["a rate", /\b(yards|yds|catches|targets|carries|sacks|touchdowns|TDs) (a|per) (carry|target|attempt|catch|game|dropback|play)\b/i],
  ["one of the algorithm's own indexes", /matchup index|run-lane number/i],
];

/** Every metric found in a results-only sheet's text: empty when it is fit to show. */
export function metricsShown(text: string): string[] {
  const found: string[] = [];
  for (const [what, pattern] of METRIC_MARKS) {
    const m = text.match(pattern);
    if (m) found.push(`${what}: "...${text.slice(Math.max(0, (m.index ?? 0) - 40), (m.index ?? 0) + m[0].length + 20)}..."`);
  }
  return found;
}

/** The NFL console's data (public/console/data.js, `const D = {...};`) as the public build may carry it. */
export function publicConsoleData(src: string): string {
  const a = src.indexOf("{"), b = src.lastIndexOf("}");
  const D = JSON.parse(src.slice(a, b + 1)) as Doc;
  const meta = without((D.meta as Doc) ?? {}, ["record", "weekly"]);
  const rules = { ...((D.rules as Doc) ?? {}), pending: [], stats: [] };
  const cashed = D.cashed ? { ...(D.cashed as Doc), slips: (((D.cashed as Doc).slips as Doc[]) ?? []).map((s) => without(s, ["src"])) } : D.cashed;
  return src.slice(0, a) + JSON.stringify(scrub({ ...D, meta, rules, cashed } as Json)) + src.slice(b + 1);
}

/** The NFL console's script (public/console/app.js) without its internal panels. Each cut must match exactly once:
    if a new console export changes the text, the build fails here instead of publishing the panel. */
export function publicConsoleApp(src: string): string {
  const cuts: [string, RegExp, string][] = [
    ["the track record panel on the home view",
      /<section class="panel"><div class="section-head"><div><h2>Track record<\/h2>[\s\S]*?\$\{chartSVG\(wk\)\}<\/section>/, ""],
    ["the decisions pending with the owner", /<section class="panel"><h3>Pending your call<\/h3>[\s\S]*?<\/section>/, ""],
    ["the tested-and-graded table", /<section class="panel"><h3>How it has tested<\/h3>[\s\S]*?<\/section>/, ""],
    ["the model view's introduction",
      /What every ATD and props number on this platform considers, the standing rules from your ledger, and how the model has tested\./,
      "What every ATD and props number on this platform considers, and the standing rules."],
  ];
  let out = src;
  for (const [what, pattern, to] of cuts) {
    const found = out.match(new RegExp(pattern.source, "g")) ?? [];
    if (found.length !== 1) throw new Error(`The public build cannot cut ${what} from the NFL console: found ${found.length} times, expected once`);
    out = out.replace(pattern, to);
  }
  return out;
}

/** What may never be in the public page: [what it is, how to recognise it]. */
export const INTERNAL_MARKS: [string, RegExp][] = [
  ["the internal build's marker", /godseye-build" content="internal"/],
  ["the internal grading view", /GE_INTERNAL_VIEW/],
  ["a count of slips issued", /\bissued:\d|"issued":\s*\d/],
  ["private stakes and net", /\ball_net\b|\ball_staked\b/],
  ["the NFL season record", /"record":\{"tickets"|\blegs_exp\b|\blegs_hit\b/],
  ["weekly results", /"weekly":\[\{"week"|weekly:\[\{week:/],
  ["a track record panel", /Track record/],
  ["decisions pending with the owner", /Pending your call|"pending":\["/],
  ["the tested-and-graded table", /How it has tested|grade-card|"stats":\[\[/],
  ["notes quoting graded results", /graded legs hit (under|over)|graded samples\)|Game-script check from \d+ graded|after \d+ graded slip legs|\(\d+ graded\)/],
  ["a reference to a private ledger", /in the ledger|ledger pattern|slip_ledger|cross_sport_ledger|nhl_ledger|"src":"ledger"/],
  ["a goalie check or report card", /goalie_check|report_card/],
];

/** Everything internal found in a built page: empty when the page is fit to publish. */
export function leaks(html: string): string[] {
  const found: string[] = [];
  for (const [what, pattern] of INTERNAL_MARKS) {
    const m = html.match(pattern);
    if (m) found.push(`${what}: "...${html.slice(Math.max(0, (m.index ?? 0) - 40), (m.index ?? 0) + m[0].length + 40).replace(/\s+/g, " ")}..."`);
  }
  return found;
}
