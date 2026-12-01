"""SQLite storage for the soccer engine (soccer/data/soccer.sqlite), with point-in-time reads.

Phase 1 tables: competitions, seasons, league_config, clubs, stadiums, managers, players, referees, fixtures, lineups,
substitutions, match_events, player_match_stats, team_match_stats, suspensions, odds_main, odds_props, plus the
bet365 settlements the bake-off checks feeds against.

Two rules shape every table:
- `source` is part of the key wherever a stats feed supplies the row, so two feeds can sit side by side for the
  bake-off and the engine reads only the one named in `sources.stats_feed`.
- `known_at` (UTC) is the moment a row could first have been used. `before()` hands back only rows known strictly
  before a time, so nothing built for a match can see that match or anything after it.

Ids: a match, club and player are known by ESPN's ids (the feed that covers every competition in the fixture
graph). `source_ids` maps another feed's ids onto them. Prices are stored as decimal odds, as the books quote soccer.
"""
import json
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
DB = HERE / "data" / "soccer.sqlite"
RAW = HERE / "data" / "raw"
MANUAL = HERE / "data" / "manual"
PRICES = HERE / "data" / "prices"
OUTPUT = HERE / "output"

SCHEMA = """
CREATE TABLE IF NOT EXISTS competitions (
  comp_id TEXT PRIMARY KEY, name TEXT, country TEXT, kind TEXT, tickets INTEGER, understat_key TEXT, odds_api_key TEXT);
CREATE TABLE IF NOT EXISTS seasons (
  comp_id TEXT, season INTEGER, start_date TEXT, end_date TEXT, PRIMARY KEY (comp_id, season));
CREATE TABLE IF NOT EXISTS league_config (
  comp_id TEXT, season INTEGER, key TEXT, value TEXT, verified INTEGER, PRIMARY KEY (comp_id, season, key));
CREATE TABLE IF NOT EXISTS clubs (
  club_id INTEGER PRIMARY KEY, name TEXT, short TEXT, abbrev TEXT, kind TEXT, league_id TEXT, stadium_id INTEGER);
CREATE TABLE IF NOT EXISTS stadiums (
  stadium_id INTEGER PRIMARY KEY, name TEXT, city TEXT, country TEXT, lat REAL, lon REAL, geocoded_as TEXT);
CREATE TABLE IF NOT EXISTS managers (
  manager_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, club_id INTEGER, since TEXT, until TEXT, source TEXT,
  known_at TEXT, UNIQUE (name, club_id, since));
CREATE TABLE IF NOT EXISTS players (player_id INTEGER PRIMARY KEY, name TEXT, club_id INTEGER, position TEXT, last_seen TEXT);
CREATE TABLE IF NOT EXISTS referees (referee_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, country TEXT);
CREATE TABLE IF NOT EXISTS source_ids (
  kind TEXT, source TEXT, source_id TEXT, id INTEGER, PRIMARY KEY (kind, source, source_id));
CREATE TABLE IF NOT EXISTS fixtures (
  match_id INTEGER PRIMARY KEY, comp_id TEXT, season INTEGER, kickoff_utc TEXT, home_id INTEGER, away_id INTEGER,
  stadium_id INTEGER, neutral INTEGER, state TEXT, home_goals INTEGER, away_goals INTEGER, referee_id INTEGER, known_at TEXT);
CREATE INDEX IF NOT EXISTS fixtures_kickoff ON fixtures(kickoff_utc);
CREATE TABLE IF NOT EXISTS lineups (
  match_id INTEGER, club_id INTEGER, player_id INTEGER, source TEXT, status TEXT, starter INTEGER, formation TEXT,
  position TEXT, formation_place INTEGER, jersey TEXT, known_at TEXT,
  PRIMARY KEY (match_id, player_id, source, status));
CREATE TABLE IF NOT EXISTS substitutions (
  match_id INTEGER, source TEXT, event_id TEXT, club_id INTEGER, period INTEGER, minute REAL, player_on_id INTEGER,
  player_off_id INTEGER, known_at TEXT, PRIMARY KEY (match_id, source, event_id));
CREATE TABLE IF NOT EXISTS match_events (
  match_id INTEGER, source TEXT, event_id TEXT, period INTEGER, second INTEGER, minute REAL, club_id INTEGER,
  type TEXT, detail TEXT, player_id INTEGER, player2_id INTEGER, x REAL, y REAL, xg REAL, known_at TEXT,
  PRIMARY KEY (match_id, source, event_id));
CREATE TABLE IF NOT EXISTS player_match_stats (
  match_id INTEGER, player_id INTEGER, source TEXT, club_id INTEGER, starter INTEGER, minute_on REAL, minute_off REAL,
  minutes REAL, shots INTEGER, sot INTEGER, goals INTEGER, assists INTEGER, fouls INTEGER, fouled INTEGER,
  offsides INTEGER, yellow INTEGER, red INTEGER, saves INTEGER, xg REAL, xa REAL, key_passes INTEGER, known_at TEXT,
  PRIMARY KEY (match_id, player_id, source));
CREATE INDEX IF NOT EXISTS pms_player ON player_match_stats(player_id);
CREATE TABLE IF NOT EXISTS team_match_stats (
  match_id INTEGER, club_id INTEGER, source TEXT, is_home INTEGER, goals INTEGER, shots INTEGER, sot INTEGER,
  blocks INTEGER, corners INTEGER, offsides INTEGER, fouls INTEGER, yellow INTEGER, red INTEGER, saves INTEGER,
  possession REAL, xg REAL, known_at TEXT, PRIMARY KEY (match_id, club_id, source));
CREATE TABLE IF NOT EXISTS suspensions (
  player_id INTEGER, club_id INTEGER, comp_id TEXT, season INTEGER, reason TEXT, trigger_match_id INTEGER,
  matches INTEGER, basis TEXT, verified INTEGER, known_at TEXT, PRIMARY KEY (player_id, comp_id, trigger_match_id, reason));
CREATE TABLE IF NOT EXISTS odds_main (
  known_at TEXT, source TEXT, book TEXT, match_id INTEGER, market TEXT, selection TEXT, side TEXT, line REAL,
  price REAL, is_close INTEGER DEFAULT 0,
  PRIMARY KEY (known_at, source, book, match_id, market, selection, side, line));
CREATE INDEX IF NOT EXISTS odds_main_match ON odds_main(match_id);
CREATE TABLE IF NOT EXISTS odds_props (
  known_at TEXT, source TEXT, book TEXT, match_id INTEGER, market TEXT, player TEXT, player_id INTEGER, format TEXT,
  rung INTEGER, side TEXT, line REAL, price REAL, is_close INTEGER DEFAULT 0,
  PRIMARY KEY (known_at, source, book, match_id, market, player, format, side, line));
CREATE INDEX IF NOT EXISTS odds_props_match ON odds_props(match_id);
CREATE TABLE IF NOT EXISTS settlements (
  match_id INTEGER, book TEXT, market TEXT, player TEXT, player_id INTEGER, line REAL, result TEXT, stat REAL,
  entered_at TEXT, PRIMARY KEY (match_id, book, market, player, line));
"""

# What each table is for; `python3 -m soccer.run_daily status` prints row counts and null rates beside these.
TABLES = {
    "competitions": "the five leagues plus the cups, European competitions and internationals that feed context",
    "seasons": "each competition's season and its first and last date",
    "league_config": "each league-season's settings, loaded from soccer/leagues/*.yaml; verified says whether a rule was checked against the rulebook",
    "clubs": "clubs (and national teams, kind 'national'), by ESPN team id; league_id and stadium_id for the five leagues' clubs",
    "stadiums": "stadiums with latitude and longitude",
    "managers": "who manages which club and since when",
    "players": "players, by ESPN athlete id",
    "referees": "referee names",
    "source_ids": "another feed's match, club and player ids mapped onto the engine's",
    "fixtures": "every match in every competition: kick-off, sides, stadium, state, score, referee",
    "lineups": "who started and who was on the bench, per feed; status is predicted or confirmed",
    "substitutions": "every substitution: minute, player on, player off",
    "match_events": "shots, goals, cards, fouls, corners, offsides and substitutions with the minute, per feed",
    "player_match_stats": "one row per player per match per feed: minutes and every counted stat",
    "team_match_stats": "one row per team per match per feed",
    "suspensions": "bans worked out from cards and the league's rules; verified 0 until the rule is checked",
    "odds_main": "match markets: result (ml: home, draw, away), double chance, total goals at every line, BTTS, corners, cards",
    "odds_props": "player markets. A milestone rung N+ has format 'milestone', rung N and line N-0.5; an over/under has format 'ou'",
    "settlements": "how bet365 settled a leg, entered by hand, for the bake-off",
}
MAIN_MARKETS = {"ml", "dc", "total", "btts", "corners", "team_corners", "cards", "team_cards", "team_goals"}
MAIN_COLS = ["known_at", "source", "book", "match_id", "market", "selection", "side", "line", "price", "is_close"]
PROP_COLS = ["known_at", "source", "book", "match_id", "market", "player", "player_id", "format", "rung", "side", "line", "price", "is_close"]


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or DB)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(SCHEMA)
    return con


def write(con, table: str, rows: list[dict], *, replace: bool = True) -> int:
    """Insert rows (dicts sharing one set of keys). Rows with an existing primary key are replaced."""
    if not rows:
        return 0
    cols = list(rows[0])
    sql = f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    con.executemany(sql, [[r.get(c) for c in cols] for r in rows])
    con.commit()
    return len(rows)


def read(con, sql: str, params=()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)


def before(con, table: str, as_of: str, where: str = "1=1", params=()) -> pd.DataFrame:
    """Rows of a table that were known strictly before `as_of` (UTC ISO time)."""
    return read(con, f"SELECT * FROM {table} WHERE known_at < ? AND {where}", [as_of, *params])


def seed(con, cfg: dict) -> None:
    """Competitions and league_config from the engine config and the per-league files."""
    rows = []
    for lg in cfg["leagues"].values():
        rows.append({"comp_id": lg["id"], "name": lg["name"], "country": lg["country"], "kind": "league", "tickets": 1,
                     "understat_key": lg.get("understat"), "odds_api_key": lg.get("odds_api")})
        for cid, c in (lg.get("competitions") or {}).items():
            rows.append({"comp_id": cid, "name": c["name"], "country": lg["country"], "kind": c["kind"], "tickets": 0,
                         "understat_key": None, "odds_api_key": None})
        unverified = set(lg.get("unverified") or [])
        write(con, "league_config", [{"comp_id": lg["id"], "season": lg["season"], "key": k, "value": json.dumps(v),
                                      "verified": int(k not in unverified)} for k, v in lg.items() if k != "unverified"])
    rows += [{"comp_id": cid, "name": c["name"], "country": c["country"], "kind": c["kind"], "tickets": 0,
              "understat_key": None, "odds_api_key": None} for cid, c in cfg["shared_competitions"].items()]
    write(con, "competitions", rows)


def write_odds(con, rows: list[dict]) -> dict:
    """Price rows into odds_main or odds_props by market. A row is shaped as the archive is (see price_row)."""
    main = [{c: r.get(c) for c in MAIN_COLS} for r in rows if r["market"] in MAIN_MARKETS]
    props = [{c: (r["selection"] if c == "player" else r.get(c)) for c in PROP_COLS} for r in rows if r["market"] not in MAIN_MARKETS]
    return {"odds_main": write(con, "odds_main", main), "odds_props": write(con, "odds_props", props)}


def price_row(known_at, source, book, match_id, market, selection, side, line, price, player_id=None, fmt=None) -> dict:
    """One listed price. A player market has a format: 'yes' (anytime scorer, to be carded: rung 1), 'milestone'
    (the rung N+, stored as over N-0.5) or 'ou' (an over/under line, either side). Offsides are listed both ways, so
    a reader that saw an over/under passes fmt='ou'; otherwise an over at N-0.5 is taken as the milestone N+."""
    rung = None
    if market in MAIN_MARKETS:
        fmt = None
    elif side == "yes":
        fmt, rung = "yes", 1
    elif fmt != "ou" and side == "over" and float(line) % 1 == 0.5:
        fmt, rung = "milestone", int(float(line) + 0.5)
    else:
        fmt = "ou"
    return {"known_at": known_at, "source": source, "book": book, "match_id": int(match_id), "market": market,
            "selection": selection, "player_id": player_id, "format": fmt, "rung": rung, "side": side,
            "line": float(line), "price": float(price), "is_close": 0}


def null_rates(con) -> dict:
    """{table: {rows, nulls: {column: share of rows that are null}}} for every table; only columns with nulls are listed."""
    out = {}
    for t in TABLES:
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
        nulls = {}
        if n:
            got = con.execute("SELECT " + ",".join(f"SUM({c} IS NULL)" for c in cols) + f" FROM {t}").fetchone()
            nulls = {c: round(v / n, 4) for c, v in zip(cols, got) if v}
        out[t] = {"rows": n, "nulls": nulls}
    return out


def referee_id(con, name: str) -> int:
    con.execute("INSERT OR IGNORE INTO referees (name) VALUES (?)", [name.strip()])
    con.commit()
    return con.execute("SELECT referee_id FROM referees WHERE name = ?", [name.strip()]).fetchone()[0]
