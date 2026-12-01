"""ClubElo: free cross-league club ratings (one CSV per date). Needed to rate a Bundesliga side against a Serie A side
in Europe, and a top-flight side against a lower-division cup opponent.

URL: http://api.clubelo.com/{YYYY-MM-DD}   columns Rank, Club, Country, Level, Elo, From, To.
Not run live from this project yet (no network route during the build, 1 December 2026).
"""
import csv
import io

from common.http import get

URL = "http://api.clubelo.com/{day}"


def ratings(day: str, root, cfg) -> list[dict]:
    body, _ = get(URL.format(day=day), root, min_interval=cfg["sources"]["min_interval"]["api.clubelo.com"],
                  retries=cfg["sources"]["retries"])
    return parse(body.decode("utf-8", "replace"), day)


def parse(text: str, day: str) -> list[dict]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        try:
            elo = float(r["Elo"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append({"club": r["Club"], "country": r.get("Country"), "level": int(r["Level"]) if str(r.get("Level", "")).isdigit() else None,
                    "elo": elo, "from_date": r.get("From"), "to_date": r.get("To"), "known_at": f"{day}T00:00:00+00:00"})
    return out
