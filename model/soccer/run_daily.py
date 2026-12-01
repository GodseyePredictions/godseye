"""The soccer engine's commands. Phase 1: data in, the feed bake-off and the price log. No model, no picks.

Run from `model/`:

    python3 -m soccer.run_daily fixtures [FROM TO]   # fixtures of the five leagues (default: 7 days back, 14 ahead)
    python3 -m soccer.run_daily results [DAYS]       # lineups, events and stats for matches finished in the last DAYS (default 3)
    python3 -m soccer.run_daily pricelog [--odds-api]  # log every listed price for matches in the next few days
    python3 -m soccer.run_daily sheets               # read hand-entered bet365 price sheets into the price log
    python3 -m soccer.run_daily bakeoff              # compare the stats feeds on 20 matches; writes docs/soccer_bakeoff.md
    python3 -m soccer.run_daily rebuild-prices       # reload the odds table from the committed price archive
    python3 -m soccer.run_daily status
"""
import csv
import gzip
import io
import json
import sys
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from soccer import bakeoff, store
from soccer.config import CONFIG
from soccer.ingest import espn, espn_odds, sheets

ODDS_COLS = ["known_at", "source", "book", "match_id", "market", "selection", "player_id", "side", "line", "price", "is_close"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def fixtures(con, cfg, first: str | None = None, last: str | None = None, root=None) -> dict:
    today = _now().date()
    first = first or (today - timedelta(days=7)).isoformat()
    last = last or (today + timedelta(days=14)).isoformat()
    store.seed_competitions(con, cfg)
    n = Counter()
    for comp in cfg["leagues"]:
        got = espn.fixtures_between(comp, first, last, root or store.RAW, cfg)
        store.write(con, "teams", got["teams"])
        store.write(con, "venues", [v | {"lat": None, "lon": None} for v in got["venues"]], replace=False)
        n[comp] = store.write(con, "fixtures", got["fixtures"])
    return dict(n)


def save_match(con, parsed: dict) -> None:
    store.write(con, "teams", parsed["teams"])
    store.write(con, "players", parsed["players"])
    for table in ("lineups", "events", "player_match", "team_match"):
        store.write(con, table, parsed[table])
    store.write(con, "fixtures", [parsed["fixture"]])
    for name in parsed["officials"]:
        store.write(con, "referee_assignments", [{"match_id": parsed["fixture"]["match_id"], "referee_id": store.referee_id(con, name),
                                                  "role": "referee", "source": espn.SOURCE, "known_at": parsed["fixture"]["known_at"]}])


def results(con, cfg, days: int = 3, root=None) -> dict:
    """Read every match of the five leagues that finished in the last `days` days from the feed in use."""
    if cfg["sources"]["stats_feed"] != "espn":
        raise SystemExit(f"stats feed '{cfg['sources']['stats_feed']}' has no reader yet")
    since = (_now() - timedelta(days=days)).isoformat()
    todo = store.read(con, "SELECT match_id, comp_id FROM fixtures WHERE state = 'final' AND kickoff_utc >= ? AND comp_id IN (%s)"
                      % ",".join("?" * len(cfg["leagues"])), [since[:10], *cfg["leagues"]])
    notes = []
    for r in todo.itertuples():
        parsed = espn.match(r.comp_id, int(r.match_id), root or store.RAW, cfg)
        save_match(con, parsed)
        notes += parsed["notes"]
    return {"matches": len(todo), "notes": dict(Counter(notes))}


# ------------------------------------------------------------------ the price log
def archive(rows: list[dict], stamp: str, folder=None) -> str | None:
    """Write one snapshot of prices to the committed archive (gzip CSV, one file per run). Returns the file name."""
    if not rows:
        return None
    folder = folder or store.PRICES
    folder.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ODDS_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows({c: r.get(c) for c in ODDS_COLS} for r in rows)
    path = folder / f"{stamp}.csv.gz"
    path.write_bytes(gzip.compress(buf.getvalue().encode(), 9, mtime=0))
    return path.name


def read_archive(folder=None) -> list[dict]:
    rows = []
    for f in sorted((folder or store.PRICES).glob("*.csv.gz")):
        for r in csv.DictReader(io.StringIO(gzip.decompress(f.read_bytes()).decode())):
            r["match_id"] = int(r["match_id"])
            r["player_id"] = int(r["player_id"]) if r["player_id"] else None
            r["line"], r["price"], r["is_close"] = float(r["line"]), float(r["price"]), int(r["is_close"] or 0)
            rows.append(r)
    return rows


def odds_api_rows(con, cfg, comps: list[str]) -> tuple[list[dict], list[str]]:
    """Match result and totals from every book The Odds API lists, for leagues with a match coming up. Costs credits
    (regions x markets per league), so it stops when the key would drop under `min_credits_left`."""
    ocfg, rows, notes = cfg["pricelog"]["odds_api"], [], []
    key = __import__("os").environ.get("ODDS_API_KEY")
    auth = f"&apiKey={key}" if key else ""          # in a cloud session the proxy adds the key itself

    def call(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "godseye/soccer"}), timeout=40) as r:
            return json.loads(r.read()), int(float(r.headers.get("x-requests-remaining") or 0))
    _, left = call(f"https://api.the-odds-api.com/v4/sports/?all=false{auth}")       # free call: reads the balance
    cost = len(ocfg["markets"]) * len(ocfg["regions"].split(","))
    names = {r.team_id: r.name for r in store.read(con, "SELECT team_id, name FROM teams").itertuples()}
    for comp in comps:
        if left - cost < ocfg["min_credits_left"]:
            notes.append(f"odds api: stopped before {comp}, {left} credits left and {ocfg['min_credits_left']} are kept back")
            break
        data, left = call(f"https://api.the-odds-api.com/v4/sports/{cfg['leagues'][comp]['odds_api']}/odds"
                          f"?regions={ocfg['regions']}&markets={','.join(ocfg['markets'])}&oddsFormat=decimal{auth}")
        known_at = _now().isoformat(timespec="seconds")
        fx = store.read(con, "SELECT * FROM fixtures WHERE comp_id = ?", [comp]).to_dict("records")
        for ev in data:
            mid = next((f["match_id"] for f in fx if f["kickoff_utc"][:10] == ev["commence_time"][:10]
                        and espn.norm(names.get(f["home_id"], "")) == espn.norm(ev["home_team"])), None)
            if mid is None:
                notes.append(f"odds api: no fixture for {ev['home_team']} v {ev['away_team']} on {ev['commence_time'][:10]}")
                continue
            for bk in ev.get("bookmakers", []):
                for mk in bk.get("markets", []):
                    for o in mk.get("outcomes", []):
                        if mk["key"] == "h2h":
                            sel = "home" if o["name"] == ev["home_team"] else "away" if o["name"] == ev["away_team"] else "draw"
                            market, side, line = "ml", "win", 0.0
                        elif mk["key"] == "totals":
                            market, sel, side, line = "total", "match", o["name"].lower(), float(o["point"])
                        else:
                            continue
                        rows.append({"known_at": known_at, "source": "oddsapi", "book": bk["key"], "match_id": mid, "market": market,
                                     "selection": sel, "player_id": None, "side": side, "line": line, "price": float(o["price"]), "is_close": 0})
    notes.append(f"odds api: {left} credits left")
    return rows, notes


def pricelog(con, cfg, use_odds_api: bool = False, root=None) -> dict:
    """Log every price listed now for matches kicking off within `days_ahead` days, and archive the snapshot."""
    fixtures(con, cfg, _now().date().isoformat(), (_now().date() + timedelta(days=cfg["pricelog"]["days_ahead"])).isoformat(), root)
    now, until = _now(), _now() + timedelta(days=cfg["pricelog"]["days_ahead"])
    fx = [f for f in store.read(con, "SELECT * FROM fixtures WHERE state = 'scheduled'").to_dict("records")
          if f["comp_id"] in cfg["leagues"] and now.isoformat() < f["kickoff_utc"].replace("Z", "+00:00") <= until.isoformat()]
    names = {r.team_id: r.name for r in store.read(con, "SELECT team_id, name FROM teams").itertuples()}
    stamp = now.strftime("%Y-%m-%dT%H%MZ")
    rows, notes = [], Counter()
    for f in sorted(fx, key=lambda f: f["kickoff_utc"]):
        r, n = espn_odds.match_rows(f["comp_id"], f, names, root or store.RAW, cfg, tag=stamp)
        rows += r
        notes.update(x.split(":")[0] for x in n)
    extra = []
    if use_odds_api:
        r, extra = odds_api_rows(con, cfg, sorted({f["comp_id"] for f in fx}))
        rows += r
    rows = list({(r["known_at"], r["source"], r["book"], r["match_id"], r["market"], r["selection"], r["side"], r["line"]): r for r in rows}.values())
    store.write(con, "odds", rows)
    name = archive(rows, stamp)
    return {"matches": len(fx), "rows": len(rows), "file": name, "by_book": dict(Counter(r["book"] for r in rows)),
            "by_market": dict(Counter(f"{r['book']} {r['market']}" for r in rows)), "skipped": dict(notes), "notes": extra}


def read_sheets(con, cfg) -> dict:
    fx = store.read(con, "SELECT * FROM fixtures").to_dict("records")
    teams = {t["team_id"]: t for t in store.read(con, "SELECT * FROM teams").to_dict("records")}
    rows, bad = [], []
    for f in sorted((store.MANUAL / "bet365").glob("*.csv")):
        stamp = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        r, b = sheets.read_prices(f.read_text(), fx, teams, known_at=stamp)
        rows += r
        bad += [f"{f.name} {x}" for x in b]
    store.write(con, "odds", rows)
    name = archive(rows, _now().strftime("%Y-%m-%dT%H%MZ") + "-bet365-sheet") if rows else None
    return {"rows": len(rows), "file": name, "rejected": bad}


def status(con) -> dict:
    out = {t: int(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in store.TABLES}
    out["price snapshots archived"] = len(list(store.PRICES.glob("*.csv.gz")))
    return out


def main(argv: list[str]) -> None:
    cmd, args = (argv[0] if argv else "status"), argv[1:]
    con = store.connect()
    if cmd == "fixtures":
        out = fixtures(con, CONFIG, *args[:2])
    elif cmd == "results":
        fixtures(con, CONFIG)
        out = results(con, CONFIG, int(args[0]) if args else 3)
    elif cmd == "pricelog":
        out = pricelog(con, CONFIG, use_odds_api="--odds-api" in args)
    elif cmd == "sheets":
        out = read_sheets(con, CONFIG)
    elif cmd == "rebuild-prices":
        out = {"rows": store.write(con, "odds", read_archive())}
    elif cmd == "bakeoff":
        report = bakeoff.run(CONFIG)
        bakeoff.write(report, CONFIG)
        out = {"matches": len(report["matches"]), "feeds": report["feeds"], "internal": report["internal"],
               "between": "run" if report["between"] else "not run", "bet365": "run" if report["bet365"] else "not run",
               "report": str(bakeoff.DOC)}
    elif cmd == "status":
        out = status(con)
    else:
        raise SystemExit(__doc__)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
