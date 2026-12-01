"""Hand-entered bet365 sheets: the prop prices the feed does not carry, and how bet365 settled a leg.

`data/manual/bet365/*.csv`          prices.      Columns: date, match, player, market, rung or line, price; optional side, seen_at.
`data/manual/bet365_settled/*.csv`  settlements. Columns: date, match, player, market, rung or line, result (won, lost or void).

`match` is "Home v Away". A rung is "2+" and is stored as a milestone;
a line is "o2.5" or "u2.5" and is stored as an over/under (offsides are listed both ways). Prices may be decimal, fractional or American.
A row that does not validate is rejected and listed, never repaired.
"""
import csv
import io
import re
from datetime import datetime, timezone

from common.odds_math import parse_price, to_decimal
from soccer.ingest.espn import norm
from soccer.store import MAIN_MARKETS, price_row

MARKETS = {"shots": "shots", "player shots": "shots", "shots on target": "sot", "player shots on target": "sot", "sot": "sot",
           "assists": "assists", "offsides": "offsides", "fouls": "fouls", "fouls committed": "fouls", "tackles": "tackles",
           "anytime scorer": "scorer", "anytime goalscorer": "scorer", "to score": "scorer", "scorer": "scorer", "goals": "scorer",
           "to be carded": "card", "to be booked": "card", "card": "card", "cards": "card", "score or assist": "score_or_assist",
           "corners": "corners", "total goals": "total", "match total goals": "total", "double chance": "dc", "match result": "ml",
           "btts": "btts", "both teams to score": "btts", "total cards": "cards", "match cards": "cards"}
YES_MARKETS = {"scorer", "card", "score_or_assist"}
# the player_match stat that settles each market; a card is a yellow or a red
SETTLE_STAT = {"shots": ("shots",), "sot": ("sot",), "assists": ("assists",), "offsides": ("offsides",), "fouls": ("fouls",),
               "scorer": ("goals",), "card": ("yellow", "red")}
RUNG = re.compile(r"^(\d+)\s*\+$")
LINE = re.compile(r"^(o|over|u|under)\s*(\d+(?:\.\d+)?)$", re.I)
SPLIT = re.compile(r"\s+(?:v|vs|v\.|vs\.)\s+", re.I)


def find_match(fixtures: list[dict], teams: dict, day: str, text: str) -> int | None:
    """The fixture on `day` whose sides are named in `text` ("Home v Away"). Names must match a club's name, short
    name or abbreviation exactly once accents and case are dropped."""
    parts = SPLIT.split(text.strip())
    if len(parts) != 2:
        return None

    def ids(name):
        n = norm(name)
        return {tid for tid, t in teams.items() if n in {norm(t.get("name") or ""), norm(t.get("short") or ""), norm(t.get("abbrev") or "")}}   # teams: {club id: club row}
    home, away = ids(parts[0]), ids(parts[1])
    hits = [f["match_id"] for f in fixtures if f["kickoff_utc"][:10] == day and f["home_id"] in home and f["away_id"] in away]
    return hits[0] if len(hits) == 1 else None


def _rows(text: str, need: list[str]):
    rd = csv.DictReader(io.StringIO(text.strip()))
    cols = {c.strip().lower(): c for c in (rd.fieldnames or [])}
    line_col = next((cols[c] for c in ("rung or line", "rung", "line") if c in cols), None)
    missing = [c for c in need if c not in cols] + ([] if line_col else ["rung or line"])
    return rd, cols, line_col, missing


def _leg(r, cols, line_col, n, fixtures, teams):
    """(match_id, market, player, side, line) for one sheet row, or an error message."""
    mk_raw = (r[cols["market"]] or "").strip()
    market = MARKETS.get(re.sub(r"\s+", " ", mk_raw.lower()))
    if not market:
        return f"row {n}: market '{mk_raw}' is not one the soccer engine handles"
    day = (r[cols["date"]] or "").strip()
    mid = find_match(fixtures, teams, day, r[cols["match"]] or "")
    if mid is None:
        return f"row {n}: no single fixture on {day} matches '{r[cols['match']]}'"
    player = (r[cols["player"]] or "").strip()
    raw = (r[line_col] or "").strip()
    if market in YES_MARKETS:
        side, line = "yes", 0.5
    elif RUNG.match(raw) and int(RUNG.match(raw).group(1)) >= 1:
        side, line = "over", int(RUNG.match(raw).group(1)) - 0.5
    elif LINE.match(raw):
        m = LINE.match(raw)
        side, line = ("over" if m.group(1).lower().startswith("o") else "under"), float(m.group(2))
    else:
        return f"row {n}: '{raw}' is not a rung such as 2+ or a line such as o2.5"
    if market not in MAIN_MARKETS and not player:
        return f"row {n}: player is blank"
    return mid, market, player or "match", side, line


def read_prices(text: str, fixtures: list[dict], teams: dict, known_at: str | None = None) -> tuple[list[dict], list[str]]:
    """Validate a bet365 price sheet into odds rows. Returns (rows, rejections)."""
    rd, cols, line_col, missing = _rows(text, ["date", "match", "player", "market", "price"])
    if missing:
        return [], [f"sheet rejected: missing column(s) {', '.join(missing)}"]
    stamp = known_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    good, bad = [], []
    for n, r in enumerate(rd, start=2):
        leg = _leg(r, cols, line_col, n, fixtures, teams)
        if isinstance(leg, str):
            bad.append(leg); continue
        try:
            price = round(to_decimal(parse_price(r[cols["price"]])), 4)
        except (ValueError, ZeroDivisionError, TypeError):
            bad.append(f"row {n}: price '{r[cols['price']]}' is not a valid price"); continue
        mid, market, player, side, line = leg
        seen = (r.get(cols.get("seen_at", ""), "") or "").strip()
        raw = (r[line_col] or "").strip()
        good.append(price_row(seen or stamp, "sheet", "bet365", mid, market, player, side, line, price,
                              fmt="ou" if LINE.match(raw) else None))
    return good, bad


def read_settlements(text: str, fixtures: list[dict], teams: dict, entered_at: str | None = None) -> tuple[list[dict], list[str]]:
    """Validate a sheet of settled bet365 legs. Returns (rows, rejections)."""
    rd, cols, line_col, missing = _rows(text, ["date", "match", "player", "market", "result"])
    if missing:
        return [], [f"sheet rejected: missing column(s) {', '.join(missing)}"]
    stamp = entered_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    good, bad = [], []
    for n, r in enumerate(rd, start=2):
        leg = _leg(r, cols, line_col, n, fixtures, teams)
        if isinstance(leg, str):
            bad.append(leg); continue
        mid, market, player, side, line = leg
        result = (r[cols["result"]] or "").strip().lower()
        if result not in ("won", "lost", "void"):
            bad.append(f"row {n}: result '{result}' must be won, lost or void"); continue
        if market not in SETTLE_STAT or side == "under":
            bad.append(f"row {n}: {market} {side} is not a leg the bake-off can check against a player stat"); continue
        good.append({"match_id": mid, "book": "bet365", "market": market, "player": player, "player_id": None, "line": line,
                     "result": result, "stat": None, "entered_at": stamp})
    return good, bad
