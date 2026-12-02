"""SQLite storage for the soccer engine (soccer/data/soccer.sqlite), with point-in-time reads.

Every per-match table carries `known_at` (UTC): the moment its rows could first have been used.
`before(con, table, as_of)` hands back only rows known strictly before `as_of`, so nothing built for
a match ever sees that match or anything after it. Raw responses are kept in soccer/data/raw.

The two price tables (`odds_main`, `odds_props`) are the price archive: `known_at` is part of the key
and rows are only ever inserted, never replaced, so every price ever imported stays on file.
Prices are never a model input (platform rule, 25 November 2026). They confirm a rung is listed,
keep a slip in its price range, say what a slip pays, and are logged for after-the-fact checks.
"""
import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
DB = HERE / "data" / "soccer.sqlite"
RAW = HERE / "data" / "raw"
MANUAL = HERE / "data" / "manual"
STATIC = HERE / "data"

PRICE_TABLES = ("odds_main", "odds_props")

SCHEMA = """
CREATE TABLE IF NOT EXISTS competitions (
  comp TEXT PRIMARY KEY, name TEXT, kind TEXT, league TEXT, tickets INTEGER);
CREATE TABLE IF NOT EXISTS seasons (
  league TEXT, season INTEGER, clubs INTEGER, matches INTEGER, PRIMARY KEY (league, season));
CREATE TABLE IF NOT EXISTS clubs (
  club_id TEXT PRIMARY KEY, name TEXT, short TEXT, league TEXT, season INTEGER, venue TEXT);
CREATE TABLE IF NOT EXISTS club_aliases (
  source TEXT, name TEXT, club_id TEXT, PRIMARY KEY (source, name));
CREATE TABLE IF NOT EXISTS stadiums (
  venue TEXT PRIMARY KEY, city TEXT, country TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS managers (
  club_id TEXT, name TEXT, from_date TEXT, to_date TEXT, known_at TEXT, PRIMARY KEY (club_id, name, from_date));
CREATE TABLE IF NOT EXISTS players (
  player_id TEXT PRIMARY KEY, name TEXT, pos TEXT, club_id TEXT, last_date TEXT, understat_id TEXT);
CREATE TABLE IF NOT EXISTS referees (
  name TEXT PRIMARY KEY, league TEXT, last_date TEXT);
CREATE TABLE IF NOT EXISTS fixtures (
  match_id TEXT PRIMARY KEY, comp TEXT, league TEXT, season INTEGER, date_utc TEXT, home_id TEXT, away_id TEXT,
  home TEXT, away TEXT, venue TEXT, state TEXT, home_goals INTEGER, away_goals INTEGER, decided TEXT, known_at TEXT);
CREATE INDEX IF NOT EXISTS fixtures_date ON fixtures(date_utc);
CREATE INDEX IF NOT EXISTS fixtures_home ON fixtures(home_id);
CREATE INDEX IF NOT EXISTS fixtures_away ON fixtures(away_id);
CREATE TABLE IF NOT EXISTS lineups (
  match_id TEXT, club_id TEXT, player_id TEXT, name TEXT, pos TEXT, formation_place INTEGER, starter INTEGER,
  formation TEXT, captain INTEGER, date_utc TEXT, known_at TEXT, PRIMARY KEY (match_id, player_id));
CREATE TABLE IF NOT EXISTS substitutions (
  match_id TEXT, club_id TEXT, minute INTEGER, player_on TEXT, player_off TEXT, date_utc TEXT, known_at TEXT,
  PRIMARY KEY (match_id, club_id, minute, player_on));
CREATE TABLE IF NOT EXISTS match_events (
  match_id TEXT, seq INTEGER, minute INTEGER, kind TEXT, club_id TEXT, player_id TEXT, player2_id TEXT, detail TEXT,
  date_utc TEXT, known_at TEXT, PRIMARY KEY (match_id, seq));
CREATE TABLE IF NOT EXISTS player_match_stats (
  match_id TEXT, player_id TEXT, club_id TEXT, comp TEXT, date_utc TEXT, known_at TEXT, started INTEGER,
  min_on INTEGER, min_off INTEGER, minutes INTEGER, goals INTEGER, assists INTEGER, shots INTEGER, sot INTEGER,
  offsides INTEGER, fouls INTEGER, fouled INTEGER, yellow INTEGER, red INTEGER, saves INTEGER,
  xg REAL, xa REAL, key_passes INTEGER, source TEXT, PRIMARY KEY (match_id, player_id, source));
CREATE INDEX IF NOT EXISTS pms_player ON player_match_stats(player_id);
CREATE TABLE IF NOT EXISTS team_match_stats (
  match_id TEXT, club_id TEXT, is_home INTEGER, comp TEXT, date_utc TEXT, known_at TEXT, goals INTEGER,
  shots INTEGER, sot INTEGER, corners INTEGER, offsides INTEGER, fouls INTEGER, yellow INTEGER, red INTEGER,
  saves INTEGER, possession REAL, xg REAL, source TEXT, PRIMARY KEY (match_id, club_id, source));
CREATE TABLE IF NOT EXISTS officials (
  match_id TEXT, name TEXT, role TEXT, date_utc TEXT, known_at TEXT, source TEXT, PRIMARY KEY (match_id, name, role));
CREATE TABLE IF NOT EXISTS shots (
  match_id TEXT, understat_match TEXT, shot_id TEXT PRIMARY KEY, minute INTEGER, is_home INTEGER, player TEXT,
  understat_player TEXT, xg REAL, result TEXT, situation TEXT, shot_type TEXT, x REAL, y REAL, assisted_by TEXT,
  date_utc TEXT, known_at TEXT);
CREATE INDEX IF NOT EXISTS shots_match ON shots(understat_match);
CREATE TABLE IF NOT EXISTS plays (
  match_id TEXT, play_id TEXT, comp TEXT, period INTEGER, second INTEGER, minute REAL, kind TEXT, club_id TEXT,
  player_id TEXT, player2_id TEXT, x REAL, y REAL, result TEXT, body TEXT, situation TEXT, assist TEXT,
  date_utc TEXT, known_at TEXT, PRIMARY KEY (match_id, play_id));
CREATE INDEX IF NOT EXISTS plays_kind ON plays(kind, date_utc);
CREATE TABLE IF NOT EXISTS plays_none (match_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS suspensions (
  player_id TEXT, club_id TEXT, comp TEXT, reason TEXT, from_date TEXT, matches INTEGER, known_at TEXT,
  PRIMARY KEY (player_id, comp, from_date));
CREATE TABLE IF NOT EXISTS elo (
  club TEXT, country TEXT, level INTEGER, elo REAL, from_date TEXT, to_date TEXT, known_at TEXT,
  PRIMARY KEY (club, from_date));
CREATE TABLE IF NOT EXISTS odds_main (
  known_at TEXT, source TEXT, book TEXT, match_id TEXT, home TEXT, away TEXT, market TEXT, side TEXT, line REAL,
  price REAL, is_close INTEGER DEFAULT 0,
  PRIMARY KEY (known_at, source, book, home, away, market, side, line));
CREATE TABLE IF NOT EXISTS odds_props (
  known_at TEXT, source TEXT, book TEXT, match_id TEXT, home TEXT, away TEXT, market TEXT, player TEXT,
  player_id TEXT, side TEXT, line REAL, rung INTEGER, price REAL, is_close INTEGER DEFAULT 0,
  PRIMARY KEY (known_at, source, book, home, away, market, player, side, line));
CREATE TABLE IF NOT EXISTS settlement (
  match_id TEXT, date TEXT, home TEXT, away TEXT, player TEXT, stat TEXT, value REAL, source TEXT, known_at TEXT,
  PRIMARY KEY (date, home, away, player, stat, source));
CREATE TABLE IF NOT EXISTS league_config (
  league TEXT PRIMARY KEY, data TEXT, known_at TEXT);
"""

TABLES = ("competitions", "seasons", "clubs", "club_aliases", "stadiums", "managers", "players", "referees", "fixtures",
          "lineups", "substitutions", "match_events", "plays", "player_match_stats", "team_match_stats", "officials", "shots",
          "suspensions", "elo", "odds_main", "odds_props", "settlement", "league_config")


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or DB)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript(SCHEMA)
    return con


def write(con, table: str, rows: list[dict], *, replace: bool = True) -> int:
    """Insert rows (dicts sharing one set of keys). Price tables never replace: the archive keeps every row."""
    if not rows:
        return 0
    if table in PRICE_TABLES:
        replace = False
    cols = [c for c in rows[0] if not c.startswith("_")]     # a key that starts with an underscore is a working field, not a column
    sql = f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    before_n = con.total_changes
    con.executemany(sql, [[r.get(c) for c in cols] for r in rows])
    con.commit()
    return con.total_changes - before_n


def read(con, sql: str, params=()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)


def before(con, table: str, as_of: str, where: str = "1=1", params=()) -> pd.DataFrame:
    """Rows of a per-match table that were known strictly before `as_of` (UTC ISO time)."""
    return read(con, f"SELECT * FROM {table} WHERE known_at < ? AND {where}", [as_of, *params])


def counts_and_nulls(con) -> list[dict]:
    """One row per table: its row count and, per column, the share of empty values."""
    out = []
    for t in TABLES:
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
        nulls = {}
        if n:
            for c in cols:
                k = con.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} IS NULL OR {c} = ''").fetchone()[0]
                nulls[c] = round(k / n, 3)
        out.append({"table": t, "rows": n, "null_rate": nulls})
    return out
