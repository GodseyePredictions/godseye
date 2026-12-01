"""SQLite storage for the soccer engine (soccer/data/soccer.sqlite), with point-in-time reads.

Phase 1 tables: competitions, teams, players, venues, fixtures, lineups, events, player-match stats, team-match
stats, referees, odds, and the bet365 settlements the bake-off checks feeds against.

Two rules shape every table:
- `source` is part of the key wherever a stats feed supplies the row, so two feeds can sit side by side for the
  bake-off and the engine reads only the one named in `sources.stats_feed`.
- `known_at` (UTC) is the moment a row could first have been used. `before()` hands back only rows known strictly
  before a time, so nothing built for a match can see that match or anything after it.

Ids: a match, team and player are known by ESPN's ids (the feed that covers every competition in the fixture
graph). `source_ids` maps another feed's ids onto them. Prices are stored as decimal odds, as the books quote soccer.
"""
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
  comp_id TEXT PRIMARY KEY, name TEXT, country TEXT, kind TEXT, clubs INTEGER, tickets INTEGER,
  understat_key TEXT, odds_api_key TEXT);
CREATE TABLE IF NOT EXISTS teams (team_id INTEGER PRIMARY KEY, name TEXT, short TEXT, abbrev TEXT);
CREATE TABLE IF NOT EXISTS players (player_id INTEGER PRIMARY KEY, name TEXT, team_id INTEGER, last_seen TEXT);
CREATE TABLE IF NOT EXISTS venues (venue_id INTEGER PRIMARY KEY, name TEXT, city TEXT, country TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS source_ids (
  kind TEXT, source TEXT, source_id TEXT, id INTEGER, PRIMARY KEY (kind, source, source_id));
CREATE TABLE IF NOT EXISTS fixtures (
  match_id INTEGER PRIMARY KEY, comp_id TEXT, season INTEGER, kickoff_utc TEXT, home_id INTEGER, away_id INTEGER,
  venue_id INTEGER, neutral INTEGER, state TEXT, home_goals INTEGER, away_goals INTEGER, known_at TEXT);
CREATE INDEX IF NOT EXISTS fixtures_kickoff ON fixtures(kickoff_utc);
CREATE TABLE IF NOT EXISTS lineups (
  match_id INTEGER, team_id INTEGER, player_id INTEGER, source TEXT, status TEXT, starter INTEGER, formation TEXT,
  position TEXT, formation_place INTEGER, jersey TEXT, known_at TEXT,
  PRIMARY KEY (match_id, player_id, source, status));
CREATE TABLE IF NOT EXISTS events (
  match_id INTEGER, source TEXT, event_id TEXT, period INTEGER, second INTEGER, minute REAL, team_id INTEGER,
  type TEXT, detail TEXT, player_id INTEGER, player2_id INTEGER, x REAL, y REAL, xg REAL, known_at TEXT,
  PRIMARY KEY (match_id, source, event_id));
CREATE TABLE IF NOT EXISTS player_match (
  match_id INTEGER, player_id INTEGER, source TEXT, team_id INTEGER, starter INTEGER, minute_on REAL, minute_off REAL,
  minutes REAL, shots INTEGER, sot INTEGER, goals INTEGER, assists INTEGER, fouls INTEGER, fouled INTEGER,
  offsides INTEGER, yellow INTEGER, red INTEGER, saves INTEGER, xg REAL, xa REAL, key_passes INTEGER, known_at TEXT,
  PRIMARY KEY (match_id, player_id, source));
CREATE INDEX IF NOT EXISTS player_match_player ON player_match(player_id);
CREATE TABLE IF NOT EXISTS team_match (
  match_id INTEGER, team_id INTEGER, source TEXT, is_home INTEGER, goals INTEGER, shots INTEGER, sot INTEGER,
  blocks INTEGER, corners INTEGER, offsides INTEGER, fouls INTEGER, yellow INTEGER, red INTEGER, saves INTEGER,
  possession REAL, xg REAL, known_at TEXT, PRIMARY KEY (match_id, team_id, source));
CREATE TABLE IF NOT EXISTS referees (referee_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, country TEXT);
CREATE TABLE IF NOT EXISTS referee_assignments (
  match_id INTEGER, referee_id INTEGER, role TEXT, source TEXT, known_at TEXT,
  PRIMARY KEY (match_id, referee_id, role));
CREATE TABLE IF NOT EXISTS odds (
  known_at TEXT, source TEXT, book TEXT, match_id INTEGER, market TEXT, selection TEXT, player_id INTEGER,
  side TEXT, line REAL, price REAL, is_close INTEGER DEFAULT 0,
  PRIMARY KEY (known_at, source, book, match_id, market, selection, side, line));
CREATE INDEX IF NOT EXISTS odds_match ON odds(match_id);
CREATE TABLE IF NOT EXISTS settlements (
  match_id INTEGER, book TEXT, market TEXT, player TEXT, player_id INTEGER, line REAL, result TEXT, stat REAL,
  entered_at TEXT, PRIMARY KEY (match_id, book, market, player, line));
"""

# What each table is for; `python3 -m soccer.run_daily status` prints the row counts beside these.
TABLES = {
    "competitions": "the five leagues plus the cups and European competitions that feed context",
    "teams": "clubs, by ESPN team id",
    "players": "players, by ESPN athlete id",
    "venues": "stadiums; coordinates are filled when the travel table is built (phase 2)",
    "source_ids": "another feed's match, team and player ids mapped onto the engine's",
    "fixtures": "every match: competition, kick-off, sides, state and score",
    "lineups": "who started and who was on the bench, per feed; status is predicted or confirmed",
    "events": "shots, goals, cards, fouls, corners, offsides and substitutions with the minute, per feed",
    "player_match": "one row per player per match per feed: minutes and every counted stat",
    "team_match": "one row per team per match per feed",
    "referees": "referee names",
    "referee_assignments": "which referee has which match",
    "odds": "every price seen, with the time it was seen; a milestone rung N+ is stored as over N-0.5",
    "settlements": "how bet365 settled a leg, entered by hand, for the bake-off",
}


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


def seed_competitions(con, cfg: dict) -> int:
    rows = [{"comp_id": k, "name": v["name"], "country": v["country"], "kind": "league", "clubs": v["clubs"], "tickets": 1,
             "understat_key": v.get("understat"), "odds_api_key": v.get("odds_api")} for k, v in cfg["leagues"].items()]
    rows += [{"comp_id": k, "name": v["name"], "country": v["country"], "kind": v["kind"], "clubs": None, "tickets": 0,
              "understat_key": None, "odds_api_key": None} for k, v in cfg["intel_competitions"].items()]
    return write(con, "competitions", rows)


def referee_id(con, name: str) -> int:
    con.execute("INSERT OR IGNORE INTO referees (name) VALUES (?)", [name.strip()])
    con.commit()
    return con.execute("SELECT referee_id FROM referees WHERE name = ?", [name.strip()]).fetchone()[0]
