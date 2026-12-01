"""football-data.co.uk: one free CSV per league and season with every match's team stats (shots, shots on target,
corners, fouls, cards), the referee (Premier League file only) and opening and closing prices.

Used for three things: a second, independent count of team stats for the settlement check, referee history, and
closing prices kept as an after-the-fact diagnostic. Prices are never a model input (platform rule, 25 November 2026).

URL: https://football-data.co.uk/mmz4281/{yy}{yy+1}/{code}.csv   (2025-26 Premier League: mmz4281/2526/E0.csv)
First run live on 1 December 2026 (the www address redirects to the bare domain, which is the one read).
"""
import csv
import io
from datetime import datetime

from common.http import get

URL = "https://football-data.co.uk/mmz4281/{a:02d}{b:02d}/{code}.csv"
TEAM_COLS = {"shots": ("HS", "AS"), "sot": ("HST", "AST"), "corners": ("HC", "AC"), "fouls": ("HF", "AF"),
             "yellow": ("HY", "AY"), "red": ("HR", "AR"), "offsides": ("HO", "AO")}
# closing 1X2 and over/under 2.5 from bet365 and Pinnacle, when the file carries them
CLOSE = {("B365CH", "bet365", "ml", "home"), ("B365CD", "bet365", "ml", "draw"), ("B365CA", "bet365", "ml", "away"),
         ("PSCH", "pinnacle", "ml", "home"), ("PSCD", "pinnacle", "ml", "draw"), ("PSCA", "pinnacle", "ml", "away"),
         ("B365C>2.5", "bet365", "total_goals", "over"), ("B365C<2.5", "bet365", "total_goals", "under"),
         ("PC>2.5", "pinnacle", "total_goals", "over"), ("PC<2.5", "pinnacle", "total_goals", "under")}


def url(code: str, season: int) -> str:
    return URL.format(a=season % 100, b=(season + 1) % 100, code=code)


def season_csv(code: str, season: int, root, cfg, current: bool) -> str:
    body, _ = get(url(code, season), root, min_interval=cfg["sources"]["min_interval"]["football-data.co.uk"],
                  retries=cfg["sources"]["retries"], max_age=cfg["sources"]["schedule_max_age_sec"] if current else None)
    return body.decode("utf-8-sig", "replace")


def _date(d: str, t: str | None) -> str:
    fmt = "%d/%m/%Y" if len(d.split("/")[-1]) == 4 else "%d/%m/%y"
    day = datetime.strptime(d, fmt).date().isoformat()
    return f"{day}T{t}:00Z" if t else f"{day}T00:00:00Z"   # football-data times are UK local; kept as given


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def parse(text: str, league: str, season: int) -> dict:
    """Rows keyed by football-data's own team names. match_id is 'fd:{league}:{date}:{home}:{away}'."""
    teams, officials, odds, matches = [], [], [], []
    for r in csv.DictReader(io.StringIO(text)):
        if not r.get("HomeTeam") or not r.get("Date"):
            continue
        when = _date(r["Date"], r.get("Time") or None)
        home, away = r["HomeTeam"].strip(), r["AwayTeam"].strip()
        mid = f"fd:{league}:{when[:10]}:{home}:{away}"
        matches.append({"match_id": mid, "league": league, "season": season, "date_utc": when, "home": home, "away": away,
                        "home_goals": _int(r.get("FTHG")), "away_goals": _int(r.get("FTAG"))})
        for is_home, club in ((1, home), (0, away)):
            row = {"match_id": mid, "club_id": f"fd:{club}", "is_home": is_home, "comp": league, "date_utc": when,
                   "known_at": None, "goals": _int(r.get("FTHG" if is_home else "FTAG")), "saves": None, "possession": None,
                   "xg": None, "source": "football-data"}
            for col, (h, a) in TEAM_COLS.items():
                row[col] = _int(r.get(h if is_home else a))
            teams.append(row)
        if r.get("Referee"):
            officials.append({"match_id": mid, "name": r["Referee"].strip(), "role": "referee", "date_utc": when,
                              "known_at": None, "source": "football-data"})
        for col, book, market, side in CLOSE:
            v = r.get(col)
            try:
                dec = float(v)
            except (TypeError, ValueError):
                continue
            if dec <= 1.0:
                continue
            american = round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))
            odds.append({"known_at": f"{when[:10]}T23:59:59+00:00", "source": "football-data", "book": book, "match_id": mid,
                         "home": home, "away": away, "market": market, "side": side,
                         "line": 2.5 if market == "total_goals" else 0.0, "price": float(american), "is_close": 1})
    return {"matches": matches, "team_match_stats": teams, "officials": officials, "odds_main": odds}
