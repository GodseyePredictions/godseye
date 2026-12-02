"""Stadium latitude and longitude from OpenStreetMap's Nominatim, for the travel features.

Host: nominatim.openstreetmap.org (free; its usage policy allows one request a second, which the shared fetcher
keeps to). Looked up once per venue: the answer is cached with the raw responses and written to the committed
table `data/stadiums.csv` (one row per venue, keyed by ESPN's venue name), which is what the store loads. A stadium Nominatim cannot place is left without
coordinates and listed; nothing is guessed.
"""
import csv
import json
import urllib.parse
from pathlib import Path

from common.http import FetchError, get

BASE = "https://nominatim.openstreetmap.org/search"
TABLE = Path(__file__).resolve().parents[1] / "data" / "stadiums.csv"
COLS = ["venue", "city", "country", "lat", "lon", "geocoded_as"]


def parse(body: bytes) -> tuple[float, float, str] | None:
    """(lat, lon, what was matched) from a search response, or None when nothing was found. A sports ground is
    preferred over anything else of the same name; when the best match is not one (a road or a district named
    after the ground), the note starts "check:" so the row can be looked over."""
    hits = json.loads(body)
    if not hits:
        return None
    ground = [h for h in hits if h.get("category") == "leisure" or h.get("type") in ("stadium", "sports_centre", "pitch")]
    h = (ground or hits)[0]
    note = f"{h.get('category')}/{h.get('type')}: {h.get('display_name', '')}"[:140]
    return round(float(h["lat"]), 5), round(float(h["lon"]), 5), note if ground else "check: " + note


def locate(name: str, city: str | None, country: str | None, root, cfg) -> tuple[float, float, str] | None:
    """Try the stadium with its city and country, then with the word "stadium"; a sports ground from either wins.
    The stadium's name alone is never searched: the same name exists in other countries. When neither finds a
    ground, the city itself is used and the note says so ("check: city only"), which is close enough for travel
    distance and is marked for a look."""
    place = ", ".join(x for x in (city, country) if x)
    if not place:
        return None

    def search(q):
        url = f"{BASE}?format=jsonv2&limit=8&q={urllib.parse.quote(q)}"
        try:
            body, _ = get(url, root, min_interval=cfg["sources"]["min_interval"]["nominatim.openstreetmap.org"], retries=cfg["sources"]["retries"])
        except FetchError:
            return None
        return parse(body)

    doubtful = None
    for q in (f"{name}, {place}", f"{name} stadium, {place}"):
        got = search(q)
        if got and not got[2].startswith("check:"):
            return got
        doubtful = doubtful or got
    if doubtful:
        return doubtful
    got = search(place) if city else None
    return (got[0], got[1], "check: city only: " + got[2].replace("check: ", "")[:110]) if got else None


def read_table(path: Path | None = None) -> dict:
    """{venue name: row} from the committed table."""
    path = path or TABLE
    if not path.exists():
        return {}
    return {r["venue"]: r for r in csv.DictReader(path.open(encoding="utf-8"))}


def write_table(rows: list[dict], path: Path | None = None) -> None:
    with (path or TABLE).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows({c: r.get(c) for c in COLS} for r in sorted(rows, key=lambda r: r["venue"]))
