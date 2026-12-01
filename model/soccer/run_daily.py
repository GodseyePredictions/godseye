"""The soccer engine's commands. Phase 1: the data foundation. No model, no picks.

Run from `model/`:

    python3 -m soccer.run_daily season            # every fixture of the season in every competition; clubs, stadiums, seasons
    python3 -m soccer.run_daily results [DAYS|all]  # lineups, subs, events and stats of finished league matches (default: last 3 days)
    python3 -m soccer.run_daily stadiums          # look up coordinates for stadiums that have none; writes data/stadiums.csv
    python3 -m soccer.run_daily suspensions       # work out bans from cards and each league's rules
    python3 -m soccer.run_daily check             # is every club's fixture list complete in every competition?
    python3 -m soccer.run_daily pricelog          # the daily price log: every listed price for the next few days' matches
    python3 -m soccer.run_daily sheets            # hand-entered bet365 prop prices into the price log
    python3 -m soccer.run_daily bakeoff           # compare the stats feeds on 20 matches; writes docs/soccer_bakeoff.md
    python3 -m soccer.run_daily rebuild-prices    # reload the odds tables from the committed price archive
    python3 -m soccer.run_daily site              # write output/soccer_site.json (the site contract; no slips until there is a model)
    python3 -m soccer.run_daily status            # row counts and null rates for every table
"""
import csv
import gzip
import io
import json
import os
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

from soccer import bakeoff, store, suspensions
from soccer.config import CONFIG, all_competitions
from soccer.ingest import espn, espn_odds, geocode, sheets

ARCHIVE_COLS = ["known_at", "source", "book", "match_id", "market", "selection", "player_id", "format", "rung", "side", "line", "price", "is_close"]
# ESPN rows whose side cannot be known (see config: totals). Kept in old archive files, never loaded.
AMBIGUOUS = {("espn", "corners"), ("espn", "team_corners"), ("espn", "team_goals")}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp() -> str:
    return _now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ fixtures, clubs, stadiums
def save_clubs(con, rows: list[dict], kind: str = "club") -> None:
    for r in rows:
        con.execute("INSERT OR IGNORE INTO clubs (club_id, kind) VALUES (?, ?)", [r["club_id"], kind])
        con.execute("UPDATE clubs SET name = ?, short = ?, abbrev = ? WHERE club_id = ?", [r["name"], r["short"], r["abbrev"], r["club_id"]])
    con.commit()


def save_stadiums(con, rows: list[dict]) -> None:
    for r in rows:
        con.execute("INSERT OR IGNORE INTO stadiums (stadium_id) VALUES (?)", [r["stadium_id"]])
        con.execute("UPDATE stadiums SET name = ?, city = ?, country = ? WHERE stadium_id = ?", [r["name"], r["city"], r["country"], r["stadium_id"]])
    for sid, r in geocode.read_table().items():
        if r.get("lat"):
            con.execute("UPDATE stadiums SET lat = ?, lon = ?, geocoded_as = ? WHERE stadium_id = ?", [float(r["lat"]), float(r["lon"]), r["geocoded_as"], sid])
    con.commit()


def link_clubs(con, cfg) -> None:
    """Each league club's league, and its home stadium: where most of its home league matches are played."""
    for comp in cfg["leagues"]:
        con.execute("UPDATE clubs SET league_id = ? WHERE club_id IN (SELECT home_id FROM fixtures WHERE comp_id = ? AND season = ?)",
                    [comp, comp, cfg["season"]])
        for club, stadium in con.execute(
                "SELECT home_id, stadium_id FROM (SELECT home_id, stadium_id, COUNT(*) n FROM fixtures WHERE comp_id = ? AND season = ? "
                "AND stadium_id IS NOT NULL GROUP BY home_id, stadium_id ORDER BY n) GROUP BY home_id", [comp, cfg["season"]]).fetchall():
            con.execute("UPDATE clubs SET stadium_id = ? WHERE club_id = ?", [stadium, club])
    con.commit()


def keep_referees(con, fixtures: list[dict]) -> list[dict]:
    """A refreshed fixture row must not wipe a referee already assigned."""
    have = dict(con.execute("SELECT match_id, referee_id FROM fixtures WHERE referee_id IS NOT NULL").fetchall())
    return [f | {"referee_id": have.get(f["match_id"])} for f in fixtures]


def season(con, cfg, root=None) -> dict:
    """Load the whole season's fixtures for every competition in the fixture graph."""
    store.seed(con, cfg)
    n = {}
    for comp, kind in all_competitions(cfg).items():
        got = espn.season_fixtures(comp, cfg, root or store.RAW)
        save_clubs(con, got["clubs"], "national" if kind == "international" else "club")
        save_stadiums(con, got["stadiums"])
        n[comp] = store.write(con, "fixtures", keep_referees(con, got["fixtures"]))
        if got["season"]:
            store.write(con, "seasons", [got["season"]])
    link_clubs(con, cfg)
    return n


def refresh_window(con, cfg, first: str, last: str, root=None) -> None:
    """Refresh the five leagues' fixtures between two dates (kick-off changes, results) without a full season load."""
    store.seed(con, cfg)
    for comp in cfg["leagues"]:
        got = espn.fixtures_between(comp, first, last, root or store.RAW, cfg)
        save_clubs(con, got["clubs"])
        save_stadiums(con, got["stadiums"])
        store.write(con, "fixtures", keep_referees(con, got["fixtures"]))


def save_match(con, parsed: dict) -> None:
    save_clubs(con, parsed["clubs"])
    store.write(con, "players", parsed["players"])
    for table in ("lineups", "substitutions", "match_events", "player_match_stats", "team_match_stats"):
        store.write(con, table, parsed[table])
    store.write(con, "fixtures", keep_referees(con, [parsed["fixture"]]))
    for name in parsed["officials"]:
        con.execute("UPDATE fixtures SET referee_id = ? WHERE match_id = ?", [store.referee_id(con, name), parsed["fixture"]["match_id"]])
    con.commit()


def results(con, cfg, days: int | None = 3, root=None) -> dict:
    """Read finished league matches from the feed in use: those of the last `days` days, or with days None every
    finished match of the season not read yet."""
    if cfg["sources"]["stats_feed"] != "espn":
        raise SystemExit(f"stats feed '{cfg['sources']['stats_feed']}' has no reader yet")
    marks = ",".join("?" * len(cfg["leagues"]))
    if days is None:
        todo = con.execute(f"SELECT match_id, comp_id FROM fixtures WHERE state = 'final' AND season = ? AND comp_id IN ({marks}) "
                           "AND match_id NOT IN (SELECT DISTINCT match_id FROM team_match_stats WHERE source = 'espn')",
                           [cfg["season"], *cfg["leagues"]]).fetchall()
    else:
        todo = con.execute(f"SELECT match_id, comp_id FROM fixtures WHERE state = 'final' AND kickoff_utc >= ? AND comp_id IN ({marks})",
                           [(_now() - timedelta(days=days)).date().isoformat(), *cfg["leagues"]]).fetchall()
    notes = Counter()
    for match_id, comp in todo:
        parsed = espn.match(comp, int(match_id), root or store.RAW, cfg)
        save_match(con, parsed)
        notes.update(n.split(" at ")[0] for n in parsed["notes"])
    return {"matches": len(todo), "notes": dict(notes)}


def stadiums(con, cfg, root=None) -> dict:
    """Look up coordinates for every stadium a league club plays at this season (home or away, any competition)
    that has none yet. International matches are left out: national-team travel is a phase 2 feature."""
    table = geocode.read_table()
    want = con.execute(
        "SELECT DISTINCT s.stadium_id, s.name, s.city, s.country FROM stadiums s JOIN fixtures f ON f.stadium_id = s.stadium_id "
        "JOIN competitions c ON c.comp_id = f.comp_id WHERE c.kind != 'international' AND s.name IS NOT NULL AND "
        "(f.home_id IN (SELECT club_id FROM clubs WHERE league_id IS NOT NULL) OR f.away_id IN (SELECT club_id FROM clubs WHERE league_id IS NOT NULL))").fetchall()
    found = missed = 0
    for sid, name, city, country in want:
        if table.get(sid, {}).get("lat"):
            continue
        got = geocode.locate(name, city, country, root or store.RAW, cfg)
        table[sid] = {"stadium_id": sid, "name": name, "city": city, "country": country, "lat": got[0] if got else None,
                      "lon": got[1] if got else None, "geocoded_as": got[2] if got else "not found"}
        found, missed = found + bool(got), missed + (not got)
    geocode.write_table(list(table.values()))
    save_stadiums(con, [])
    doubtful = sum(1 for r in table.values() if str(r.get("geocoded_as", "")).startswith("check:"))
    return {"wanted": len(want), "looked_up_now": found + missed, "not_found_now": missed,
            "in_table": len(table), "with_coordinates": sum(1 for r in table.values() if r.get("lat")), "to_look_over": doubtful}


def derive_suspensions(con, cfg) -> dict:
    con.execute("DELETE FROM suspensions")
    n = {}
    for comp, lg in cfg["leagues"].items():
        rows = store.read(con, "SELECT p.match_id, p.club_id, p.player_id, p.yellow, p.red, f.kickoff_utc FROM player_match_stats p "
                               "JOIN fixtures f ON f.match_id = p.match_id WHERE f.comp_id = ? AND f.season = ? AND p.source = ? AND p.minutes > 0 "
                               "ORDER BY f.kickoff_utc, p.match_id", [comp, lg["season"], cfg["sources"]["stats_feed"]]).to_dict("records")
        order: dict[int, list[int]] = {}
        for r in rows:
            seen = order.setdefault(r["club_id"], [])
            if r["match_id"] not in seen:
                seen.append(r["match_id"])
            r["club_match"] = seen.index(r["match_id"]) + 1
        n[comp] = store.write(con, "suspensions", suspensions.derive(rows, lg["suspensions"], comp, lg["season"],
                                                                     "suspensions" not in (lg.get("unverified") or []), _stamp()))
    return n


def check(con, cfg, root=None) -> dict:
    """Two checks on every league club: it has all its league matches, home and away; and every match ESPN lists
    for the club this season, in any competition, is in the fixtures table."""
    kinds = all_competitions(cfg)
    out = {"clubs": 0, "league_short": [], "missing": [], "outside_graph": Counter(), "by_competition": {}}
    for comp, lg in cfg["leagues"].items():
        clubs = con.execute("SELECT club_id, name FROM clubs WHERE league_id = ? ORDER BY name", [comp]).fetchall()
        if len(clubs) != lg["clubs"]:
            out["league_short"].append(f"{lg['name']}: {len(clubs)} clubs found, {lg['clubs']} expected")
        for club, name in clubs:
            out["clubs"] += 1
            mine = dict(con.execute("SELECT match_id, comp_id FROM fixtures WHERE season = ? AND (home_id = ? OR away_id = ?)", [cfg["season"], club, club]).fetchall())
            per = Counter(mine.values())
            home = con.execute("SELECT COUNT(*) FROM fixtures WHERE comp_id = ? AND season = ? AND home_id = ?", [comp, cfg["season"], club]).fetchone()[0]
            if per[comp] != lg["matches_per_club"] or home * 2 != lg["matches_per_club"]:
                out["league_short"].append(f"{name}: {per[comp]} league fixtures ({home} at home), {lg['matches_per_club']} expected")
            for mid, slug in espn.club_schedule_ids(club, cfg["season"], root or store.RAW, cfg).items():
                if mid in mine:
                    continue
                if slug in kinds:
                    out["missing"].append(f"{name}: {slug} match {mid} is on the club's schedule but not in fixtures")
                else:
                    out["outside_graph"][slug or "unknown"] += 1
            for c, k in per.items():
                out["by_competition"].setdefault(c, Counter())["clubs"] += 1
                out["by_competition"][c]["fixtures"] += k
    out["outside_graph"] = dict(out["outside_graph"])
    out["by_competition"] = {c: {"clubs_with_fixtures": v["clubs"], "club_fixtures": v["fixtures"]} for c, v in sorted(out["by_competition"].items())}
    unlisted = {k: v for k, v in out["outside_graph"].items() if k not in cfg["ignored_competitions"]}
    out["left_out_on_purpose"] = {k: v for k, v in out["outside_graph"].items() if k in cfg["ignored_competitions"]}
    out["outside_graph"] = unlisted
    out["complete"] = not out["league_short"] and not out["missing"] and not unlisted
    store.OUTPUT.mkdir(parents=True, exist_ok=True)
    (store.OUTPUT / "fixture_check.json").write_text(json.dumps(out | {"run_at": _stamp()}, indent=1))
    return out


# ------------------------------------------------------------------ the price log
def archive(rows: list[dict], stamp: str, folder=None) -> str | None:
    """Write one snapshot of prices to the committed archive (gzip CSV, one file per run). A file is never
    overwritten: a second run in the same minute gets its own name. Returns the file name."""
    if not rows:
        return None
    folder = folder or store.PRICES
    folder.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ARCHIVE_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows({c: r.get(c) for c in ARCHIVE_COLS} for r in rows)
    path, n = folder / f"{stamp}.csv.gz", 1
    while path.exists():
        n += 1
        path = folder / f"{stamp}-{n}.csv.gz"
    path.write_bytes(gzip.compress(buf.getvalue().encode(), 9, mtime=0))
    return path.name


def read_archive(folder=None) -> list[dict]:
    """Every archived price, as rows for store.write_odds. Files written before the format and rung columns
    existed are read the same way; rows whose side could not be known are left out."""
    rows = []
    for f in sorted((folder or store.PRICES).glob("*.csv.gz")):
        for r in csv.DictReader(io.StringIO(gzip.decompress(f.read_bytes()).decode())):
            if (r["source"], r["market"]) in AMBIGUOUS:
                continue
            row = store.price_row(r["known_at"], r["source"], r["book"], r["match_id"], r["market"], r["selection"], r["side"], r["line"],
                                  r["price"], int(r["player_id"]) if r["player_id"] else None, fmt=r.get("format") or None)
            row["is_close"] = int(r["is_close"] or 0)
            rows.append(row)
    return rows


def odds_api_rows(con, cfg, comps: list[str]) -> tuple[list[dict], list[str]]:
    """Match result and totals from every book The Odds API lists, for leagues with a match coming up. Costs credits
    (regions x markets per league), so it stops when the key would drop under `min_credits_left`."""
    ocfg, rows, notes = cfg["pricelog"]["odds_api"], [], []
    key = os.environ.get("ODDS_API_KEY")
    auth = f"&apiKey={key}" if key else ""          # in a cloud session the proxy adds the key itself

    def call(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "godseye/soccer"}), timeout=40) as r:
            return json.loads(r.read()), int(float(r.headers.get("x-requests-remaining") or 0))
    try:
        _, left = call(f"https://api.the-odds-api.com/v4/sports/?all=false{auth}")       # free call: reads the balance
    except Exception as e:
        return [], [f"odds api: not read ({e})"]
    cost = len(ocfg["markets"]) * len(ocfg["regions"].split(","))
    names = dict(con.execute("SELECT club_id, name FROM clubs").fetchall())
    for comp in comps:
        if left - cost < ocfg["min_credits_left"]:
            notes.append(f"odds api: stopped before {comp}, {left} credits left and {ocfg['min_credits_left']} are kept back")
            break
        data, left = call(f"https://api.the-odds-api.com/v4/sports/{cfg['leagues'][comp]['odds_api']}/odds"
                          f"?regions={ocfg['regions']}&markets={','.join(ocfg['markets'])}&oddsFormat=decimal{auth}")
        known_at = _stamp()
        fx = store.read(con, "SELECT * FROM fixtures WHERE comp_id = ? AND season = ?", [comp, cfg["season"]]).to_dict("records")
        for ev in data:
            mid = espn.find_fixture(fx, names, ev["commence_time"], ev["home_team"], ev["away_team"])
            if mid is None:
                notes.append(f"odds api: no fixture for {ev['home_team']} v {ev['away_team']} on {ev['commence_time'][:10]}")
                continue
            for bk in ev.get("bookmakers", []):
                for mk in bk.get("markets", []):
                    for o in mk.get("outcomes", []):
                        if mk["key"] == "h2h":
                            sel = "home" if o["name"] == ev["home_team"] else "away" if o["name"] == ev["away_team"] else "draw"
                            rows.append(store.price_row(known_at, "oddsapi", bk["key"], mid, "ml", sel, "win", 0, o["price"]))
                        elif mk["key"] == "totals":
                            rows.append(store.price_row(known_at, "oddsapi", bk["key"], mid, "total", "match", o["name"].lower(), o["point"], o["price"]))
    notes.append(f"odds api: {left} credits left")
    return rows, notes


def pricelog(con, cfg, root=None) -> dict:
    """Log every price listed now for matches kicking off within `days_ahead` days, and archive the snapshot."""
    now, until = _now(), _now() + timedelta(days=cfg["pricelog"]["days_ahead"])
    refresh_window(con, cfg, now.date().isoformat(), until.date().isoformat(), root)
    fx = [f for f in store.read(con, "SELECT * FROM fixtures WHERE state = 'scheduled'").to_dict("records")
          if f["comp_id"] in cfg["leagues"] and now.isoformat() < f["kickoff_utc"].replace("Z", "+00:00") <= until.isoformat()]
    names = dict(con.execute("SELECT club_id, name FROM clubs").fetchall())
    stamp = now.strftime("%Y-%m-%dT%H%MZ")
    rows, notes, extra = [], Counter(), []
    for f in sorted(fx, key=lambda f: f["kickoff_utc"]):
        r, n = espn_odds.match_rows(f["comp_id"], f, names, root or store.RAW, cfg, tag=stamp)
        rows += r
        notes.update(x.split(":")[0] for x in n)
    if cfg["pricelog"]["odds_api"]["enabled"] and fx:
        r, extra = odds_api_rows(con, cfg, sorted({f["comp_id"] for f in fx}))
        rows += r
    rows = list({(r["known_at"], r["source"], r["book"], r["match_id"], r["market"], r["selection"], r["format"], r["side"], r["line"]): r
                 for r in rows}.values())
    store.write_odds(con, rows)
    name = archive(rows, stamp)
    b365 = [r for r in rows if r["book"].startswith("bet365")]
    return {"matches": len(fx), "rows": len(rows), "file": name, "bet365_rows": len(b365), "books": len({r["book"] for r in rows}),
            "by_market": dict(Counter(("main " if r["format"] is None else "prop ") + r["market"] for r in rows)),
            "skipped": dict(notes), "notes": extra}


def read_sheets(con, cfg) -> dict:
    """Hand-entered bet365 prices. Each sheet is archived once, under its own name; a sheet already archived is skipped."""
    fx = store.read(con, "SELECT * FROM fixtures").to_dict("records")
    clubs = {t["club_id"]: t for t in store.read(con, "SELECT * FROM clubs").to_dict("records")}
    out = {"rows": 0, "files": [], "rejected": []}
    for f in sorted((store.MANUAL / "bet365").glob("*.csv")):
        stamp = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc)
        name = f"{stamp.strftime('%Y-%m-%dT%H%MZ')}-bet365-sheet-{f.stem}"
        if (store.PRICES / f"{name}.csv.gz").exists():
            continue
        rows, bad = sheets.read_prices(f.read_text(), fx, clubs, known_at=stamp.isoformat(timespec="seconds"))
        out["rejected"] += [f"{f.name} {x}" for x in bad]
        if rows:
            store.write_odds(con, rows)
            out["files"].append(archive(rows, name))
            out["rows"] += len(rows)
    return out


def site(con, cfg) -> dict:
    """output/soccer_site.json, in the shape the NHL engine's site file has (date, made_at, status, games, multi,
    cashed, skipped), so the site can read soccer the same way. Until there is a model it lists the coming matches
    and no slips."""
    now = _now()
    until = (now + timedelta(days=cfg["pricelog"]["days_ahead"])).isoformat()
    rows = store.read(con, "SELECT f.*, h.name home, a.name away, h.abbrev home_abbrev, a.abbrev away_abbrev, s.name venue, c.name league "
                           "FROM fixtures f JOIN clubs h ON h.club_id = f.home_id JOIN clubs a ON a.club_id = f.away_id "
                           "LEFT JOIN stadiums s ON s.stadium_id = f.stadium_id JOIN competitions c ON c.comp_id = f.comp_id "
                           "WHERE c.tickets = 1 AND f.state = 'scheduled' ORDER BY f.kickoff_utc").to_dict("records")
    games = []
    for r in rows:
        if not now.isoformat() < r["kickoff_utc"].replace("Z", "+00:00") <= until:
            continue
        priced = con.execute("SELECT COUNT(*) FROM odds_props WHERE match_id = ?", [r["match_id"]]).fetchone()[0]
        games.append({"id": str(r["match_id"]), "label": f"{r['home']} v {r['away']}", "league": r["league"], "home": r["home_abbrev"],
                      "away": r["away_abbrev"], "start_utc": r["kickoff_utc"], "venue": r["venue"], "lineups_confirmed": False,
                      "referees": [], "prop_prices": bool(priced), "notes": ["No slips: the soccer engine has no model yet (phase 1 of 8)."]})
    doc = {"date": now.date().isoformat(), "made_at": _stamp(), "status": "data only", "preview": False, "games": games,
           "multi": [], "cashed": [], "skipped": []}
    store.OUTPUT.mkdir(parents=True, exist_ok=True)
    (store.OUTPUT / "soccer_site.json").write_text(json.dumps(doc, indent=1))
    return {"games": len(games), "slips": 0, "file": "output/soccer_site.json"}


def status(con) -> dict:
    out = store.null_rates(con)
    out["price snapshots archived"] = len(list(store.PRICES.glob("*.csv.gz")))
    store.OUTPUT.mkdir(parents=True, exist_ok=True)
    (store.OUTPUT / "data_health.json").write_text(json.dumps(out | {"run_at": _stamp()}, indent=1))
    return out


def print_status(out: dict) -> None:
    print(f"{'table':<20}{'rows':>8}  null rate by column (columns with no nulls are not listed)")
    for t in store.TABLES:
        nulls = ", ".join(f"{c} {v:.0%}" if v >= 0.005 else f"{c} <1%" for c, v in out[t]["nulls"].items()) or "none"
        print(f"{t:<20}{out[t]['rows']:>8}  {nulls if out[t]['rows'] else 'empty'}")
    print(f"price snapshots archived: {out['price snapshots archived']}")


def main(argv: list[str]) -> None:
    cmd, args = (argv[0] if argv else "status"), argv[1:]
    con = store.connect()
    if cmd == "season":
        out = season(con, CONFIG)
    elif cmd == "results":
        out = results(con, CONFIG, None if args[:1] == ["all"] else int(args[0]) if args else 3)
    elif cmd == "stadiums":
        out = stadiums(con, CONFIG)
    elif cmd == "suspensions":
        out = derive_suspensions(con, CONFIG)
    elif cmd == "check":
        out = check(con, CONFIG)
    elif cmd == "pricelog":
        out = pricelog(con, CONFIG)
    elif cmd == "sheets":
        out = read_sheets(con, CONFIG)
    elif cmd == "rebuild-prices":
        out = store.write_odds(con, read_archive())
    elif cmd == "site":
        out = site(con, CONFIG)
    elif cmd == "bakeoff":
        report = bakeoff.run(CONFIG)
        bakeoff.write(report, CONFIG)
        out = {"matches": len(report["matches"]), "feeds": report["feeds"], "internal": report["internal"],
               "between": "run" if report["between"] else "not run", "bet365": "run" if report["bet365"] else "not run",
               "report": str(bakeoff.DOC)}
    elif cmd == "status":
        return print_status(status(con))
    else:
        raise SystemExit(__doc__)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
