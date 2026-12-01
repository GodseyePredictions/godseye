"""The soccer daily runner. Phase 1: the data foundation. Later phases add context, team strength, lineups and
minutes, market models, the match simulator and tickets after these stages.

Run from model/:

    python3 -m soccer.run_daily nightly            # fixtures (every competition), finished matches, Understat xG,
                                                   # football-data.co.uk team stats, ClubElo
    python3 -m soccer.run_daily nightly --league epl   # one league (and its cups and Europe)
    python3 -m soccer.run_daily sheet [DATE]       # import the day's hand-entered bet365 board(s) into the price archive
    python3 -m soccer.run_daily check              # the phase 1 report: bake-off, fixture coverage, row counts, empty columns
    python3 -m soccer.run_daily status
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from common.http import FetchError
from soccer import checks, store
from soccer.config import CONFIG, all_slugs, league_of_slug
from soccer.ingest import bet365_sheet, clubelo, espn, football_data, understat


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def log(*a):
    print(*a, flush=True)


def seasons(cfg) -> list[int]:
    return list(cfg["seasons"]["history"]) + [cfg["seasons"]["current"]]


def setup(con, cfg):
    """Competitions, seasons and the league config rows."""
    leagues = league_of_slug(cfg)
    rows = []
    for slug in all_slugs(cfg):
        kind = "league" if slug in leagues else ("europe" if slug in cfg["competitions"]["europe"] else "cup")
        owner = leagues.get(slug) or next((k for k, v in cfg["competitions"]["cups"].items() if slug in v), None)
        rows.append({"comp": slug, "name": cfg["leagues"][leagues[slug]]["name"] if slug in leagues else slug, "kind": kind,
                     "league": owner, "tickets": int(slug in cfg["competitions"]["ticket_competitions"])})
    store.write(con, "competitions", rows)
    store.write(con, "seasons", [{"league": k, "season": s, "clubs": v["clubs"], "matches": v["matches"]}
                                 for k, v in cfg["leagues"].items() for s in seasons(cfg)])
    now = now_utc().isoformat(timespec="seconds")
    store.write(con, "league_config", [{"league": k, "data": json.dumps(v), "known_at": now} for k, v in cfg["leagues"].items()])


def wanted_slugs(cfg, only: str | None) -> list[str]:
    if not only:
        return all_slugs(cfg)
    return [cfg["leagues"][only]["espn"], *cfg["competitions"]["cups"][only], *cfg["competitions"]["europe"]]


def ingest_fixtures(con, cfg, only=None) -> int:
    leagues = league_of_slug(cfg)
    total = 0
    for slug in wanted_slugs(cfg, only):
        for s in seasons(cfg):
            try:
                rows = espn.fixtures(slug, leagues.get(slug), s, store.RAW, cfg, current=(s == cfg["seasons"]["current"]))
            except FetchError as e:
                log(f"fixtures {slug} {s}: {e}")
                continue
            store.write(con, "fixtures", rows)
            if slug in leagues:
                store.write(con, "clubs", [{"club_id": r[f"{h}_id"], "name": r[h], "short": None, "league": leagues[slug],
                                            "season": s, "venue": r["venue"] if h == "home" else None}
                                           for r in rows for h in ("home", "away")])
            store.write(con, "stadiums", [{"venue": r["venue"], "city": None, "country": None, "lat": None, "lon": None}
                                          for r in rows if r["venue"]], replace=False)
            total += len(rows)
            log(f"fixtures {slug} {s}: {len(rows)}")
    return total


def ingest_matches(con, cfg, workers=4, only=None) -> int:
    """Every finished fixture not yet built, plus the last two days (ESPN may still correct them)."""
    slugs = set(wanted_slugs(cfg, only))
    built = set(store.read(con, "SELECT DISTINCT match_id FROM lineups").match_id)
    recent = (now_utc() - timedelta(days=2)).isoformat()
    fx = store.read(con, "SELECT * FROM fixtures WHERE state='final'")
    todo = [r for r in fx.to_dict("records") if r["comp"] in slugs and (r["match_id"] not in built or r["date_utc"] >= recent)]
    log(f"matches to build: {len(todo)}")

    def pull(r):
        try:
            return r, espn.summary(r["comp"], r["match_id"].split(":")[1], store.RAW, cfg, recent=r["date_utc"] >= recent)
        except FetchError as e:
            return r, e

    n = 0
    with ThreadPoolExecutor(workers) as ex:
        for r, doc in ex.map(pull, todo):
            if isinstance(doc, Exception):
                log(f"match {r['match_id']}: {doc}")
                continue
            out = espn.parse_summary(doc, r)
            for t in ("lineups", "substitutions", "match_events", "player_match_stats", "team_match_stats", "officials"):
                con.execute(f"DELETE FROM {t} WHERE match_id=?" + (" AND source='espn'" if t in ("player_match_stats", "team_match_stats", "officials") else ""),
                            [r["match_id"]])
                store.write(con, t, out[t])
            store.write(con, "players", out["players"])
            if r["league"]:
                store.write(con, "referees", [{"name": o["name"], "league": r["league"], "last_date": r["date_utc"][:10]}
                                              for o in out["officials"] if o["role"] in ("referee", "main referee")])
            n += 1
            if n % 250 == 0:
                log(f"  built {n}")
    return n


def ingest_understat(con, cfg, only=None) -> int:
    have = set(store.read(con, "SELECT DISTINCT understat_match FROM shots").understat_match)
    n = 0
    for key, lg in cfg["leagues"].items():
        if only and key != only:
            continue
        for s in seasons(cfg):
            try:
                ms = understat.league_matches(lg["understat"], s, store.RAW, cfg, current=(s == cfg["seasons"]["current"]))
            except FetchError as e:
                log(f"understat {key} {s}: {e}")
                continue
            for m in ms:
                if not m["done"] or m["understat_match"] in have:
                    continue
                try:
                    doc = understat.match(m["understat_match"], store.RAW, cfg)
                except FetchError as e:
                    log(f"understat match {m['understat_match']}: {e}")
                    continue
                when = (m["datetime"] or "").replace(" ", "T") + "Z"
                out = understat.parse_match(doc, m, espn.known_at(when, cfg))
                for t in ("shots", "player_match_stats", "team_match_stats"):
                    store.write(con, t, [{**x, "comp": lg["espn"]} if "comp" in x else x for x in out[t]])
                n += 1
            log(f"understat {key} {s}: {len(ms)} matches listed")
    return n


def ingest_football_data(con, cfg, only=None) -> int:
    n = 0
    for key, lg in cfg["leagues"].items():
        if only and key != only:
            continue
        for s in seasons(cfg):
            try:
                text = football_data.season_csv(lg["football_data"], s, store.RAW, cfg, current=(s == cfg["seasons"]["current"]))
            except FetchError as e:
                log(f"football-data {key} {s}: {e}")
                continue
            out = football_data.parse(text, key, s)
            for row in out["team_match_stats"] + out["officials"]:
                row["known_at"] = espn.known_at(row["date_utc"], cfg)
            store.write(con, "team_match_stats", out["team_match_stats"])
            store.write(con, "officials", out["officials"])
            store.write(con, "odds_main", out["odds_main"])
            n += len(out["matches"])
            log(f"football-data {key} {s}: {len(out['matches'])} matches")
    return n


def ingest_elo(con, cfg) -> int:
    try:
        rows = clubelo.ratings(now_utc().date().isoformat(), store.RAW, cfg)
    except FetchError as e:
        log(f"clubelo: {e}")
        return 0
    store.write(con, "elo", rows)
    log(f"clubelo: {len(rows)} clubs")
    return len(rows)


def nightly(con, cfg, only=None):
    setup(con, cfg)
    ingest_fixtures(con, cfg, only)
    ingest_matches(con, cfg, only=only)
    ingest_understat(con, cfg, only)
    ingest_football_data(con, cfg, only)
    ingest_elo(con, cfg)


def import_sheets(con, cfg, day: str) -> dict:
    """Every data/manual/bet365/{day}*.csv into the price archive. Insert-only: re-importing a sheet adds nothing."""
    folder = store.MANUAL / "bet365"
    files = sorted(folder.glob(f"{day}*.csv")) if folder.exists() else []
    out = {"files": [], "rejected": []}
    for p in files:
        rows, bad = bet365_sheet.read_csv(p.read_text(), known_at=datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
                                          .isoformat(timespec="seconds"))
        added = store.write(con, "odds_props", rows["odds_props"]) + store.write(con, "odds_main", rows["odds_main"])
        out["files"].append({"file": p.name, "rows": len(rows["odds_props"]) + len(rows["odds_main"]), "added": added})
        out["rejected"] += [f"{p.name} {b}" for b in bad]
    return out


def status(con):
    for t in store.counts_and_nulls(con):
        log(f"{t['table']:20s} {t['rows']}")


def main(argv):
    cmd = argv[0] if argv else "nightly"
    only = argv[argv.index("--league") + 1] if "--league" in argv else None
    con = store.connect()
    if cmd == "nightly":
        nightly(con, CONFIG, only)
    elif cmd == "sheet":
        day = argv[1] if len(argv) > 1 else now_utc().date().isoformat()
        out = import_sheets(con, CONFIG, day)
        for f in out["files"]:
            log(f"{f['file']}: {f['rows']} rows, {f['added']} new")
        for b in out["rejected"]:
            log(f"rejected: {b}")
        if not out["files"]:
            log(f"no sheets for {day} in {store.MANUAL / 'bet365'}")
    elif cmd == "check":
        log(checks.summary(checks.run(con, CONFIG)))
    elif cmd == "status":
        status(con)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
