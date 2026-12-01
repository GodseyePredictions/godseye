"""Phase 1 bake-off: the same matches pulled from two stats feeds, compared stat by stat, and against bet365.

Three checks, each written to output/bakeoff.json and docs/soccer_bakeoff.md:

1. Inside one feed: does a player's box-score line equal what the feed's own event stream adds up to? This is what
   shows how the feed defines a shot (is a blocked shot a shot?) and whether its lines can be trusted.
2. Feed against feed: for every player in both, how often each stat agrees, and how many milestone legs (2+ shots,
   1+ shot on target ...) would settle differently on one feed than on the other.
3. Feed against bet365: for every settled leg entered in data/manual/bet365_settled/, which feed would have settled
   it the way bet365 did.

A check that cannot run (a feed that is down, no settlements entered) is reported as not run. It is never filled in.
"""
import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

from soccer import store
from soccer.ingest import espn, sheets, understat

DOC = store.HERE.parents[1] / "docs" / "soccer_bakeoff.md"

# What the spec's data stack asks one stats feed for, and what each feed supplies (read from the feeds themselves).
NEEDS = ["shots", "shots on target", "goals and assists", "fouls", "offsides", "cards", "corners (team)", "minutes",
         "lineups and formation", "substitutions with time", "referee", "shot-level xG", "cups and Europe"]
SUPPLIES = {
    "espn": {"shots": "yes", "shots on target": "yes", "goals and assists": "yes", "fouls": "yes", "offsides": "yes",
             "cards": "yes", "corners (team)": "yes", "minutes": "worked out from substitutions, added time not counted",
             "lineups and formation": "yes", "substitutions with time": "yes",
             "referee": "only weeks after the match, never before kick-off", "shot-level xG": "no",
             "cups and Europe": "yes"},
    "understat": {"shots": "yes", "shots on target": "yes, from shot outcomes", "goals and assists": "yes", "fouls": "no",
                  "offsides": "no", "cards": "yes", "corners (team)": "no", "minutes": "yes", "lineups and formation": "positions only",
                  "substitutions with time": "who replaced whom, no minute", "referee": "no", "shot-level xG": "yes",
                  "cups and Europe": "no, five leagues only"},
}


def pick_matches(cfg, root, today: str | None = None) -> list[dict]:
    """The most recent finished matches of each league: `matches_per_league` each, newest first."""
    today = today or espn.today_utc()
    first = (date.fromisoformat(today) - timedelta(days=24)).isoformat()
    out = []
    for comp in cfg["leagues"]:
        got = espn.fixtures_between(comp, first, today, root, cfg)
        names = {t["club_id"]: t["name"] for t in got["clubs"]}
        done = sorted((f for f in got["fixtures"] if f["state"] == "final"), key=lambda f: (f["kickoff_utc"], f["match_id"]))
        for f in done[-cfg["bakeoff"]["matches_per_league"]:]:
            out.append(f | {"home": names[f["home_id"]], "away": names[f["away_id"]]})
    return out


# ------------------------------------------------------------------ check 1: a feed against its own events
def event_counts(events: list[dict]) -> dict:
    """{player_id: {shots, sot, goals, fouls, offsides, yellow, red}} added up from an event stream.
    A shot is any attempt: on target, off target, against the woodwork or blocked."""
    out: dict[int, Counter] = {}
    for e in events:
        if e["player_id"] is None:
            continue
        c = out.setdefault(e["player_id"], Counter())
        t = e["type"]
        if t in ("goal", "shot_on_target", "shot_off_target", "shot_blocked"):
            c["shots"] += 1
            c["shots_unblocked"] += int(t != "shot_blocked")
        if t in ("goal", "shot_on_target"):
            c["sot"] += 1
        if t == "goal":
            c["goals"] += 1
        if t == "foul":
            c["fouls"] += 1
        if t == "offside":
            c["offsides"] += 1
        if t in ("yellow", "red"):
            c[t] += 1
    return out


def internal_check(parsed: dict) -> dict:
    """Box score against events for one match: per stat, players checked and players that differ."""
    ev = event_counts(parsed["match_events"])
    res = {s: {"players": 0, "differ": 0} for s in ("shots", "shots_unblocked", "sot", "goals", "fouls", "offsides", "yellow")}
    for r in parsed["player_match_stats"]:
        c = ev.get(r["player_id"], Counter())
        for s in res:
            box = r["shots" if s == "shots_unblocked" else s]
            if box is None:
                continue
            res[s]["players"] += 1
            res[s]["differ"] += int(box != c[s])
    return res


# ------------------------------------------------------------------ check 2: feed against feed
def espn_lines(parsed: dict) -> dict:
    """{(side, normalised name): stat line} for every player who played."""
    home = parsed["fixture"]["home_id"]
    return {("h" if r["club_id"] == home else "a", espn.norm(parsed["names"][r["player_id"]])):
            r | {"name": parsed["names"][r["player_id"]]} for r in parsed["player_match_stats"] if r["minutes"]}


def understat_lines(parsed: dict) -> dict:
    return {(p["side"], espn.norm(p["name"])): p for p in parsed["players"] if p["minutes"]}


def pair_players(a: dict, b: dict) -> tuple[list[tuple], list[str]]:
    """Players in both feeds, matched within a side by name, then by a surname only one player on that side has.
    Returns (pairs, names left unmatched)."""
    pairs, left_b = [], dict(b)
    unmatched = []
    for key, ra in a.items():
        if key in left_b:
            pairs.append((ra, left_b.pop(key))); continue
        side, name = key
        last = name.split()[-1] if name else ""
        cands = [k for k in left_b if k[0] == side and (k[1].split()[-1:] == [last] or k[1] in name or name in k[1])]
        if len(cands) == 1:
            pairs.append((ra, left_b.pop(cands[0])))
        else:
            unmatched.append(f"{ra.get('name', name)} (first feed only)")
    unmatched += [f"{r.get('name', k[1])} (second feed only)" for k, r in left_b.items()]
    return pairs, unmatched


def compare(pairs: list[tuple], stats: list[str], flip_markets: dict, label: str) -> dict:
    """Agreement per stat and flipped milestone legs over matched players. A stat one feed lacks is skipped."""
    res = {"stats": {}, "flips": {}, "examples": []}
    for s in stats:
        both = [(x, y) for x, y in pairs if x.get(s) is not None and y.get(s) is not None]
        if not both:
            continue
        diff = [(x, y) for x, y in both if int(x[s]) != int(y[s])]
        res["stats"][s] = {"players": len(both), "differ": len(diff), "abs_diff": sum(abs(int(x[s]) - int(y[s])) for x, y in diff)}
        res["examples"] += [f"{label}: {x['name']} {s} {int(x[s])} against {int(y[s])}" for x, y in diff]
        for rung in flip_markets.get(s, []):
            legs = [(x, y) for x, y in both if max(int(x[s]), int(y[s])) >= rung]    # a leg someone could have held
            flipped = sum(1 for x, y in legs if (int(x[s]) >= rung) != (int(y[s]) >= rung))
            res["flips"][f"{s} {rung}+"] = {"legs": len(legs), "flipped": flipped}
    return res


def add(total: dict, part: dict) -> dict:
    """Sum nested count dicts in place."""
    for k, v in part.items():
        if isinstance(v, dict):
            add(total.setdefault(k, {}), v)
        elif isinstance(v, list):
            total.setdefault(k, []).extend(v)
        else:
            total[k] = total.get(k, 0) + v
    return total


def map_understat(match: dict, listing: list[dict]) -> str | None:
    """The Understat match id for an ESPN fixture: same day, both club names close enough."""
    best, score = None, 0.0
    for m in listing:
        if abs((datetime.fromisoformat(m["kickoff_utc"].replace("Z", "+00:00"))
                - datetime.fromisoformat(match["kickoff_utc"].replace("Z", "+00:00"))).total_seconds()) > 36 * 3600:
            continue
        r = min(SequenceMatcher(None, espn.norm(m["home"]), espn.norm(match["home"])).ratio(),
                SequenceMatcher(None, espn.norm(m["away"]), espn.norm(match["away"])).ratio())
        if r > score:
            best, score = m["source_id"], r
    return best if score >= 0.6 else None


# ------------------------------------------------------------------ check 3: feed against bet365
def settle(lines: dict, leg: dict) -> str | None:
    """How one feed's numbers settle a leg: won, lost, or None when the player or the stat is not in the feed."""
    name = espn.norm(leg["player"])
    rows = [r for (side, n), r in lines.items() if n == name]
    if len(rows) != 1:
        last = name.split()[-1] if name else ""
        rows = [r for (side, n), r in lines.items() if n.split()[-1:] == [last]]
    if len(rows) != 1:
        return None
    vals = [rows[0].get(s) for s in sheets.SETTLE_STAT[leg["market"]]]
    if any(v is None for v in vals):
        return None
    return "won" if sum(int(v) for v in vals) > leg["line"] else "lost"


def settlement_check(lines_by_match: dict, legs: list[dict]) -> dict:
    """{agree, disagree, not_covered, void, examples} for one feed over the entered bet365 legs."""
    res = {"legs": 0, "agree": 0, "disagree": 0, "not_covered": 0, "void": 0, "examples": []}
    for leg in legs:
        res["legs"] += 1
        if leg["result"] == "void":
            res["void"] += 1; continue
        got = settle(lines_by_match.get(leg["match_id"], {}), leg)
        if got is None:
            res["not_covered"] += 1
        elif got == leg["result"]:
            res["agree"] += 1
        else:
            res["disagree"] += 1
            res["examples"].append(f"{leg['player']} {leg['market']} over {leg['line']}: bet365 {leg['result']}, feed says {got}")
    return res


def load_settlements(fixtures: list[dict], teams: dict, folder: Path | None = None) -> tuple[list[dict], list[str]]:
    rows, bad = [], []
    for f in sorted((folder or store.MANUAL / "bet365_settled").glob("*.csv")):
        r, b = sheets.read_settlements(f.read_text(), fixtures, teams)
        rows += r
        bad += [f"{f.name} {x}" for x in b]
    return rows, bad


# ------------------------------------------------------------------ the run
def run(cfg, root=None, today: str | None = None) -> dict:
    root = root or store.RAW
    matches = pick_matches(cfg, root, today)
    report = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "matches": [], "feeds": {},
              "internal": {"espn": {}}, "between": None, "bet365": None, "notes": [], "supplies": SUPPLIES, "needs": NEEDS}
    esp, teams = {}, {}
    for m in matches:
        parsed = espn.match(m["comp_id"], m["match_id"], root, cfg)
        esp[m["match_id"]] = parsed
        teams.update({t["club_id"]: t for t in parsed["clubs"]})
        add(report["internal"]["espn"], internal_check(parsed))
        report["notes"] += [f"espn {m['home']} v {m['away']}: {n}" for n in parsed["notes"]]
        report["matches"].append({"match_id": m["match_id"], "comp_id": m["comp_id"], "kickoff_utc": m["kickoff_utc"],
                                  "home": m["home"], "away": m["away"], "score": f"{m['home_goals']}-{m['away_goals']}", "understat_id": None})
    report["feeds"]["espn"] = {"available": True, "matches": len(esp)}
    lines = {"espn": {mid: espn_lines(p) for mid, p in esp.items()}}

    ok, why = understat.available(cfg, root)
    report["feeds"]["understat"] = {"available": ok, "matches": 0, "why": None if ok else why}
    if ok:
        lines["understat"], between, unmatched = {}, {}, []
        listings = {}
        for m, row in zip(matches, report["matches"]):
            key = cfg["leagues"][m["comp_id"]]["understat"]
            if key not in listings:
                listings[key] = understat.league(key, cfg["season"], root, cfg)
            uid = map_understat(m, listings[key])
            if uid is None:
                report["notes"].append(f"understat: no match found for {m['home']} v {m['away']}"); continue
            row["understat_id"] = uid
            parsed, _ = understat.match(uid, root, cfg)
            lines["understat"][m["match_id"]] = understat_lines(parsed)
            pairs, un = pair_players(lines["espn"][m["match_id"]], lines["understat"][m["match_id"]])
            unmatched += [f"{m['home']} v {m['away']}: {u}" for u in un]
            add(between, compare(pairs, cfg["bakeoff"]["stats"] + ["minutes"], cfg["bakeoff"]["flip_markets"], f"{m['home']} v {m['away']}"))
        report["feeds"]["understat"]["matches"] = len(lines["understat"])
        report["between"] = between | {"first": "espn", "second": "understat", "unmatched_players": unmatched}

    legs, bad = load_settlements([p["fixture"] for p in esp.values()], teams)
    report["notes"] += bad
    if legs:
        report["bet365"] = {feed: settlement_check(by_match, legs) for feed, by_match in lines.items()}
    return report


def pct(a: int, b: int) -> str:
    return "n/a" if not b else f"{100 * a / b:.1f}%"


def markdown(r: dict, cfg) -> str:
    """The report as a page. Every number comes from the run; a check that did not run says so."""
    L = ["# Soccer feed bake-off", "", f"Run {r['run_at']} UTC by `python3 -m soccer.run_daily bakeoff`. This page is written by the run; do not edit it by hand.", ""]
    un = r["feeds"]["understat"]
    L += ["## Result", ""]
    L.append(f"- **ESPN** was read for {r['feeds']['espn']['matches']} matches.")
    L.append(f"- **Understat** was read for {un['matches']} matches." if un["available"] else
             f"- **Understat was not read**: {un['why']}. The feed-against-feed check did not run.")
    L.append("- **bet365 settlements** were checked." if r["bet365"] else
             "- **No bet365 settlements are entered** (`model/soccer/data/manual/bet365_settled/`), so no feed has been checked against how bet365 settles.")
    done = un["available"] and r["bet365"]
    L += ["", f"**Feed in use: {cfg['sources']['stats_feed']}" + ("." if done else ", provisionally. The bake-off is not complete until both checks above have run.") + "**", ""]
    L += ["## The matches", "", "| League | Kick-off (UTC) | Match | Score | ESPN id | Understat id |", "| --- | --- | --- | --- | --- | --- |"]
    L += [f"| {cfg['leagues'][m['comp_id']]['name']} | {m['kickoff_utc'][:16].replace('T', ' ')} | {m['home']} v {m['away']} | {m['score']} | {m['match_id']} | {m['understat_id'] or 'not read'} |"
          for m in r["matches"]]
    L += ["", "## What each feed supplies", "", "| Needed | " + " | ".join(SUPPLIES) + " |", "| --- |" + " --- |" * len(SUPPLIES)]
    L += [f"| {n} | " + " | ".join(SUPPLIES[f][n] for f in SUPPLIES) + " |" for n in NEEDS]
    L += ["", "The Understat column is from its published format; it has not been confirmed on these matches." if not un["available"] else "", ""]
    L += ["## Check 1: ESPN's box score against its own events", "",
          "A player's box-score number against the count of his plays in ESPN's event stream.", "",
          "| Stat | Players checked | Players that differ | Agreement |", "| --- | --- | --- | --- |"]
    names = {"shots": "Shots, counting blocked shots", "shots_unblocked": "Shots, not counting blocked shots", "sot": "Shots on target",
             "goals": "Goals", "fouls": "Fouls", "offsides": "Offsides", "yellow": "Yellow cards"}
    for s, v in r["internal"]["espn"].items():
        L.append(f"| {names[s]} | {v['players']} | {v['differ']} | {pct(v['players'] - v['differ'], v['players'])} |")
    i = r["internal"]["espn"]
    L += ["", ("ESPN's shots number counts blocked shots: it equals the events with blocked shots included far more often than without."
               if i["shots"]["differ"] < i["shots_unblocked"]["differ"] else
               "ESPN's shots number does not line up with its events when blocked shots are counted."), ""]
    L += ["## Check 2: feed against feed", ""]
    b = r["between"]
    if not b:
        L += ["Not run: the second feed was not available.", ""]
    else:
        L += [f"{b['first']} against {b['second']}, players matched by name.", "", "| Stat | Players | Differ | Agreement |", "| --- | --- | --- | --- |"]
        L += [f"| {s} | {v['players']} | {v['differ']} | {pct(v['players'] - v['differ'], v['players'])} |" for s, v in b["stats"].items()]
        L += ["", "Milestone legs that settle differently on the two feeds:", "", "| Leg | Legs | Flipped | Share |", "| --- | --- | --- | --- |"]
        L += [f"| {k} | {v['legs']} | {v['flipped']} | {pct(v['flipped'], v['legs'])} |" for k, v in b["flips"].items()]
        L += ["", f"Players in one feed only: {len(b['unmatched_players'])}.", ""]
        L += ["Differences:", ""] + [f"- {x}" for x in b["examples"][:60]] + [""]
    L += ["## Check 3: against bet365's settlements", ""]
    if not r["bet365"]:
        L += ["Not run: no settled legs are entered.", ""]
    else:
        L += ["| Feed | Legs | Agree | Disagree | Not covered | Void |", "| --- | --- | --- | --- | --- | --- |"]
        L += [f"| {f} | {v['legs']} | {v['agree']} | {v['disagree']} | {v['not_covered']} | {v['void']} |" for f, v in r["bet365"].items()]
        L += [""] + [f"- {f}: {x}" for f, v in r["bet365"].items() for x in v["examples"]] + [""]
    if r["notes"]:
        tally = Counter(n.split(": ", 1)[-1] if n.startswith("espn ") else n for n in r["notes"])
        L += ["## Notes from the run", ""] + [f"- {n}" + (f" ({c} times)" if c > 1 else "") for n, c in tally.most_common(30)] + [""]
    return "\n".join(L)


def write(report: dict, cfg) -> None:
    store.OUTPUT.mkdir(parents=True, exist_ok=True)
    (store.OUTPUT / "bakeoff.json").write_text(json.dumps(report, indent=1))
    DOC.write_text(markdown(report, cfg))
