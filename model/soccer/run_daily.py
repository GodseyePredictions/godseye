"""The soccer daily runner. Phase 1: the data foundation. Later phases add context, team strength, lineups and
minutes, market models, the match simulator and tickets after these stages.

Run from model/:

    python3 -m soccer.run_daily nightly            # fixtures (every competition), finished matches, Understat xG,
                                                   # football-data.co.uk team stats, ClubElo
    python3 -m soccer.run_daily nightly --league epl   # one league (and its cups and Europe)
    python3 -m soccer.run_daily sheet [DATE]       # import the day's hand-entered bet365 board(s) into the price archive
    python3 -m soccer.run_daily prices             # listed prices for the coming matches (bet365 match markets, DraftKings ladders, via ESPN)
    python3 -m soccer.run_daily slate [DATE]       # the day's slips: provisional until the official XI is posted, then final
    python3 -m soccer.run_daily check              # the phase 1 report: bake-off, fixture coverage, row counts, empty columns
    python3 -m soccer.run_daily team-check         # team goals and team corners scored like the Phase 3 check (output/team_markets_check.json)
    python3 -m soccer.run_daily stadiums           # coordinates for venues that have none (writes data/stadiums.csv)
    python3 -m soccer.run_daily context            # phase 2: rest and travel, player load, match importance, manager profiles
    python3 -m soccer.run_daily status
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from common.http import FetchError
from soccer import checks, store
from soccer.config import CONFIG, all_slugs, league_of_slug
from soccer.features import importance, load, managers, schedule
from soccer.ingest import bet365_sheet, clubelo, espn, espn_odds, espn_plays, football_data, geocode, understat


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
    store.write(con, "competitions", [{"comp": s, "name": s, "kind": "international", "league": None, "tickets": 0}
                                      for s in cfg["competitions"].get("international", [])])
    store.write(con, "club_aliases", [{"source": src, "name": name, "club_id": cid}
                                      for src, m in (cfg.get("club_aliases") or {}).items() for name, cid in (m or {}).items()])


def wanted_slugs(cfg, only: str | None) -> list[str]:
    if not only:
        return all_slugs(cfg) + list(cfg["competitions"].get("international", []))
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
            store.write(con, "stadiums", [v | {"lat": None, "lon": None} for v in espn.venues(rows)], replace=False)
            for v in espn.venues(rows):
                con.execute("UPDATE stadiums SET city = COALESCE(?, city), country = COALESCE(?, country) WHERE venue = ?", [v["city"], v["country"], v["venue"]])
            rows = espn.table_rows(rows)
            store.write(con, "fixtures", rows)
            if slug in leagues:
                store.write(con, "clubs", [{"club_id": r[f"{h}_id"], "name": r[h], "short": None, "league": leagues[slug],
                                            "season": s, "venue": r["venue"] if h == "home" else None}
                                           for r in rows for h in ("home", "away")])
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
            n += 1
            if n % 250 == 0:
                log(f"  built {n}")
    return n


def ingest_plays(con, cfg, workers=4) -> dict:
    """Shots (with pitch position), fouls, corners and offsides from the commentary of every match that has squads
    on file and no plays yet. Reads the summaries already fetched; a match ESPN wrote no commentary for adds nothing."""
    done = set(store.read(con, "SELECT DISTINCT match_id FROM plays").match_id) | \
        set(store.read(con, "SELECT match_id FROM plays_none").match_id)
    fx = store.read(con, "SELECT * FROM fixtures WHERE state='final' AND match_id IN (SELECT DISTINCT match_id FROM lineups)")
    todo = [r for r in fx.to_dict("records") if r["match_id"] not in done]
    log(f"plays to read: {len(todo)} matches")
    squads: dict = {}
    for mid, club, pid, name in con.execute("SELECT match_id, club_id, player_id, name FROM lineups"):
        squads.setdefault(mid, {}).setdefault(club, {})[espn_plays.norm(name)] = pid

    def pull(r):
        try:
            return r, espn.summary(r["comp"], r["match_id"].split(":")[1], store.RAW, cfg)
        except FetchError as e:
            return r, e

    notes, n_rows, n = {}, 0, 0
    with ThreadPoolExecutor(workers) as ex:
        for r, doc in ex.map(pull, todo):
            if isinstance(doc, Exception):
                continue
            rows, bad = espn_plays.parse(doc, r, squads.get(r["match_id"], {}))
            if rows:
                n_rows += store.write(con, "plays", rows)
            else:
                store.write(con, "plays_none", [{"match_id": r["match_id"]}])
            for k, v in bad.items():
                notes[k] = notes.get(k, 0) + v
            n += 1
            if n % 2000 == 0:
                log(f"  plays read for {n} matches")
    return {"matches": n, "plays": n_rows, **notes}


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
    if not cfg["sources"].get("clubelo_enabled"):
        log("clubelo: off (sources.clubelo_enabled)")
        return 0
    try:
        rows = clubelo.ratings(now_utc().date().isoformat(), store.RAW, cfg)
    except FetchError as e:
        log(f"clubelo: {e}")
        return 0
    store.write(con, "elo", rows)
    log(f"clubelo: {len(rows)} clubs")
    return len(rows)


def build_referees(con) -> int:
    """The referees table from the officials on file: each referee's league (where most of his league matches
    are) and the last match he took. ESPN names one official per match without a role; that one is the referee."""
    con.execute("DELETE FROM referees")
    rows = store.read(con, """SELECT o.name, f.league, COUNT(*) n, MAX(substr(o.date_utc, 1, 10)) last_date FROM officials o
                              LEFT JOIN fixtures f ON f.match_id = o.match_id
                              WHERE o.role IN ('referee', 'main referee', 'official') GROUP BY o.name, f.league""")
    out = {}
    for r in rows.sort_values("n").itertuples():
        cur = out.setdefault(r.name, {"name": r.name, "league": None, "last_date": r.last_date})
        cur["last_date"] = max(cur["last_date"], r.last_date)
        if isinstance(r.league, str):
            cur["league"] = r.league
    return store.write(con, "referees", list(out.values()))


def load_stadiums(con) -> None:
    """Coordinates from the committed table into the stadiums table."""
    for venue, r in geocode.read_table().items():
        if r.get("lat"):
            con.execute("UPDATE stadiums SET lat = ?, lon = ? WHERE venue = ?", [float(r["lat"]), float(r["lon"]), venue])
    con.commit()


def stadiums(con, cfg) -> dict:
    """Look up coordinates for every venue a five-league club plays at (home or away, any competition) that has
    none in data/stadiums.csv. Writes the table and loads it."""
    table = geocode.read_table()
    want = con.execute("""SELECT DISTINCT s.venue, s.city, s.country FROM stadiums s JOIN fixtures f ON f.venue = s.venue
                          JOIN competitions c ON c.comp = f.comp WHERE c.kind != 'international'
                          AND (f.home_id IN (SELECT club_id FROM clubs) OR f.away_id IN (SELECT club_id FROM clubs))""").fetchall()
    tried = 0
    for venue, city, country in want:
        if table.get(venue, {}).get("lat"):
            continue
        got = geocode.locate(venue, city, country, store.RAW, cfg)
        tried += 1
        table[venue] = {"venue": venue, "city": city, "country": country, "lat": got[0] if got else None,
                        "lon": got[1] if got else None, "geocoded_as": got[2] if got else "not found"}
    geocode.write_table(list(table.values()))
    load_stadiums(con)
    have = [r for r in table.values() if r.get("lat")]
    return {"venues_wanted": len(want), "looked_up_now": tried, "with_coordinates": len(have),
            "not_found": sorted(v for v, r in table.items() if not r.get("lat")),
            "to_look_over": sum(1 for r in have if str(r.get("geocoded_as", "")).startswith("check:"))}


def context(con, cfg) -> dict:
    """Phase 2: rebuild the context tables (schedule_spots, player_load, match_importance, manager_profile)."""
    load_stadiums(con)
    not_played = cfg["context"]["importance"]["states_not_played"]
    fx = store.read(con, "SELECT * FROM fixtures WHERE date_utc IS NOT NULL")
    fx = fx[~fx.state.isin(not_played)]
    intl = set(cfg["competitions"].get("international", []))
    club_fx = fx[~fx.comp.isin(intl)]
    where = {r.venue: {"lat": r.lat, "lon": r.lon} for r in store.read(con, "SELECT venue, lat, lon FROM stadiums WHERE lat IS NOT NULL").itertuples()}
    spots = schedule.build(club_fx, where, set(cfg["competitions"]["europe"]), cfg)
    imp, params = importance.build(club_fx, cfg)
    key = imp.set_index(["match_id", "club_id"]).importance.to_dict()
    spots["importance"] = [key.get((m, c)) for m, c in zip(spots.match_id, spots.club_id)]
    spots["prev_importance"] = [key.get((m, c)) for m, c in zip(spots.prev_match_id, spots.club_id)]
    spots["next_importance"] = [key.get((m, c)) for m, c in zip(spots.next_match_id, spots.club_id)]
    squads = store.read(con, "SELECT match_id, club_id, player_id, date_utc FROM lineups")
    squads = squads[squads.match_id.isin(set(club_fx.match_id))]
    played = store.read(con, "SELECT player_id, date_utc, minutes, started FROM player_match_stats WHERE source = 'espn'")
    pl = load.build(squads, played, cfg)
    names = dict(con.execute("SELECT home_id, home FROM fixtures").fetchall())
    lineups = store.read(con, "SELECT match_id, club_id, player_id, starter FROM lineups")
    changes = managers.xi_changes(lineups, spots)
    prof = managers.build(changes, store.read(con, "SELECT match_id, club_id, minute FROM substitutions"), names,
                          {v["espn"] for v in cfg["leagues"].values()}, managers.read_table(), cfg)
    stamp = now_utc().isoformat(timespec="seconds")
    for name, df in (("schedule_spots", spots), ("match_importance", imp), ("player_load", pl), ("manager_profile", prof)):
        df.assign(built_at=stamp).to_sql(name, con, if_exists="replace", index=False)
    con.execute("CREATE INDEX IF NOT EXISTS spots_match ON schedule_spots(match_id, club_id)")
    con.execute("CREATE INDEX IF NOT EXISTS load_match ON player_load(match_id, player_id)")
    con.commit()
    out = {"schedule_spots": len(spots), "match_importance": len(imp), "player_load": len(pl), "manager_profile": len(prof),
           "outcome_settings": params, "venues_without_coordinates": schedule.missing_venues(club_fx, where),
           "managers_on_file": len(managers.read_table())}
    (checks.OUT).mkdir(exist_ok=True)
    (checks.OUT / "context_report.json").write_text(json.dumps(out, indent=1, default=str))
    return out


def nightly(con, cfg, only=None):
    setup(con, cfg)
    ingest_fixtures(con, cfg, only)
    ingest_matches(con, cfg, only=only)
    log("plays: " + json.dumps(ingest_plays(con, cfg)))
    ingest_understat(con, cfg, only)
    ingest_football_data(con, cfg, only)
    ingest_elo(con, cfg)
    build_referees(con)
    load_stadiums(con)


def ingest_prices(con, cfg, days: int | None = None) -> dict:
    """Listed prices (bet365 match markets, DraftKings match markets and ladders, via ESPN) for every league match
    kicking off in the next `days` days, into the insert-only price tables."""
    days = cfg["slips"]["price_days_ahead"] if days is None else days
    now, until = now_utc(), now_utc() + timedelta(days=days)
    fx = store.read(con, "SELECT * FROM fixtures WHERE league IS NOT NULL AND state != 'final' ORDER BY date_utc")
    fx = fx[(fx.date_utc > now.isoformat()[:16]) & (fx.date_utc <= until.isoformat()[:16])]
    out = {"matches": 0, "odds_main": 0, "odds_props": 0, "no_prop_board": 0}
    for r in fx.to_dict("records"):
        got = espn_odds.match_rows(r, store.RAW, cfg)
        out["matches"] += 1
        out["odds_main"] += store.write(con, "odds_main", got["odds_main"])
        out["odds_props"] += store.write(con, "odds_props", got["odds_props"])
        out["no_prop_board"] += int(not got["odds_props"])
    return out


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
    elif cmd == "team-check":                  # owner, 11 December 2026: team goals and team corners checked before they go on a slip
        from soccer import backtest, backtest_props
        log(json.dumps({"team_goals": backtest.team_check(con, CONFIG)["team_goals"]["all_leagues"],
                        "team_corners": backtest_props.team_corner_check(con, CONFIG)["listed_style_team_lines"]}))
    elif cmd == "effects":
        from soccer import slate
        log(json.dumps(slate.fit_effects(con, CONFIG)["state"]))
    elif cmd == "slate":
        from soccer import slate
        day = next((x for x in argv[1:] if not x.startswith("--")), None)
        europe = "--europe" in argv                 # the owner's Champions League request (8 December 2026)
        if "--no-refresh" not in argv:
            ingest_fixtures(con, CONFIG)        # kick-off changes; cheap, the season lists are cached for six hours
            log(json.dumps(ingest_prices(con, CONFIG)))
            if europe:
                comp = CONFIG["slips"]["europe_request"]["comp"]
                fx = store.read(con, "SELECT * FROM fixtures WHERE comp = ? AND substr(date_utc, 1, 10) = ?", [comp, day])
                for r in fx.to_dict("records"):
                    got = espn_odds.match_rows(r, store.RAW, CONFIG)
                    store.write(con, "odds_main", got["odds_main"]), store.write(con, "odds_props", got["odds_props"])
        if europe:
            from soccer import cross_league
            log(json.dumps({k: v for k, v in cross_league.check(con, CONFIG).items() if k in ("log_loss", "passes", "matches")}))
        out = slate.run(con, CONFIG, day, europe=europe)
        for g in out["games"]:
            log(f"{g['label']} ({g.get('status')}): " + "; ".join(f"{t['title']} {t['chance']:.0%}" for t in g["tickets"]))
        log("sim against the Phase 5 models: " + json.dumps(out.get("sim_check", {})))
    elif cmd == "prices":
        log(json.dumps(ingest_prices(con, CONFIG)))
    elif cmd == "plays":
        log(json.dumps(ingest_plays(con, CONFIG)))
    elif cmd == "stadiums":
        out = stadiums(con, CONFIG)
        log(json.dumps({k: (v if k != "not_found" else v[:40]) for k, v in out.items()}, indent=1, ensure_ascii=False))
    elif cmd == "context":
        out = context(con, CONFIG)
        log(json.dumps({k: (v if k != "venues_without_coordinates" else f"{len(v)} venues") for k, v in out.items()}, indent=1))
    elif cmd == "status":
        status(con)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
