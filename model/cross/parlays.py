"""Price-range parlays and moneyline/spread parlays (owner, 1 December 2026).

    "create slips for +100 to +160, +180 to +250, +300 to +500, +600 to +1000, +1200 and beyond"
    "Issue money line or spread parlays for nba and nhl. Then do 1 cross sport parlay for money line and spreads."

Parts are what each sport's own algorithm has already rated: its issued slips (each with the chance the engine counted
for it) and its listed moneyline and spread lines, alternates included, with the engine's own chance for each line. A
parlay takes at most one part from a game, so its chance is the parts' chances multiplied (games do not affect each
other). Nothing here rates a leg.

Choosing: the highest-chance combination whose listed prices, multiplied, land inside the range. Odds never choose a
part; the price only keeps the parlay inside its range (CLAUDE.md, "Odds never make a pick").

Game-line bars are each sport's own: NHL 70% (a plus puck line 80%), both starting goalies confirmed; NBA 75%, its
moneyline bar. A line priced shorter than -1000 is left off (it adds nothing to a parlay's price).
"""
import math
from itertools import groupby

from common.odds_math import decimal_to_american, to_decimal

BANDS = [("100-160", 100, 160), ("180-250", 180, 250), ("300-500", 300, 500), ("600-1000", 600, 1000), ("1200+", 1200, None)]
LINES = {"NHL": {"bar": 0.70, "plus_spread_bar": 0.80}, "NBA": {"bar": 0.75, "plus_spread_bar": 0.75}}
PRICE_FLOOR = -1000
MAX_PARTS = 6
MIN_CHANCE = 0.05
MIN_PRICE = None                   # no slip pays less than this at its listed prices multiplied (owner, 4 December 2026); None is off; it was 100 for 4 December only
LINES_WINDOW = (100, 250)          # a moneyline/spread parlay is priced +100 to +250


def dec(american: float) -> float:
    return to_decimal(float(american))


def under_min_price(d: float) -> bool:
    """True when listed prices that multiply to the decimal price `d` pay less than MIN_PRICE."""
    return MIN_PRICE is not None and d < dec(MIN_PRICE) - 1e-9


def line_label(market: str, side: str, line: float) -> str:
    return f"{side} moneyline" if market == "ml" else f"{side} {line:+g} {'puck line' if abs(line) < 50 else 'spread'}"


def nhl_lines(slate: dict, now_iso: str) -> list[dict]:
    """Every NHL moneyline and puck line (alternates included) the engine put in a game's pool: each has passed the NHL
    gates (both starting goalies confirmed, a listed price, the 70% floor, 80% for a plus puck line). One part each."""
    out = []
    for g in slate.get("games", []):
        if g["start_utc"].replace("Z", "+00:00") <= now_iso:
            continue
        for x in g.get("pool", []):
            if x.get("kind") != "game" or x["market"] not in ("ml", "spread") or x.get("price") is None or x["price"] < PRICE_FLOOR:
                continue
            need = LINES["NHL"]["plus_spread_bar"] if x["market"] == "spread" and x["line"] > 0 else LINES["NHL"]["bar"]
            if x["prob"] < need:
                continue
            out.append({"sport": "NHL", "game": g["label"], "game_id": str(g["game_id"]), "start_utc": g["start_utc"], "kind": "line",
                        "title": x["label"], "chance": round(float(x["prob"]), 4), "price": float(x["price"]), "books": [x.get("book")],
                        "legs": [{"label": x["label"], "p": round(float(x["prob"]), 4), "price": float(x["price"]), "book": x.get("book")}]})
    return out


def nba_lines(site: dict, now_iso: str) -> list[dict]:
    """Every listed NBA moneyline and spread (alternates when exported) that clears the NBA bar, one part each."""
    out = []
    for g in site.get("games", []):
        if g["tip_utc"].replace("Z", "+00:00") <= now_iso:
            continue
        rows = g.get("game_lines") or ([{**g["moneyline"], "market": "ml", "line": 0}] if g.get("moneyline") else [])
        for x in rows:
            if x.get("market") not in ("ml", "spread") or x.get("price") is None or x["price"] < PRICE_FLOOR or x["p"] < LINES["NBA"]["bar"]:
                continue
            label = line_label(x["market"], x["side"], float(x.get("line") or 0))
            out.append({"sport": "NBA", "game": f"{g['away']} @ {g['home']}", "game_id": str(g["id"]), "start_utc": g["tip_utc"], "kind": "line",
                        "title": label, "chance": round(float(x["p"]), 4), "price": float(x["price"]), "books": [x.get("book") or "draftkings"],
                        "legs": [{"label": label, "p": round(float(x["p"]), 4), "price": float(x["price"]), "book": x.get("book") or "draftkings"}]})
    return out


def search(parts: list[dict], lo: int, hi: int | None, min_parts: int = 2, need_sports: set | None = None, keep: int = 40,
           start: dict | None = None) -> dict | None:
    """The highest-chance set of parts, at most one per game, whose prices multiplied land in [lo, hi] (American).
    A beam over games keeps the best partial sets in each price bucket, so long prices are searched as well as short.
    `start`: a part the set must carry (its game is then left out of the search)."""
    lo_d = dec(lo)
    hi_d = dec(hi) if hi is not None else 1e9
    parts = [p for p in parts if p.get("price") is not None and (start is None or p["game_id"] != start["game_id"])]
    by_game = [list(v) for _, v in groupby(sorted(parts, key=lambda p: p["game_id"]), key=lambda p: p["game_id"])]
    states = [(start["chance"], dec(start["price"]), (start,))] if start else [(1.0, 1.0, ())]
    for opts in by_game:
        nxt = list(states)
        for chance, d, sel in states:
            if len(sel) >= MAX_PARTS:
                continue
            for p in opts:
                nd = d * dec(p["price"])
                if nd > hi_d * 1.0001:
                    continue
                nxt.append((chance * p["chance"], nd, sel + (p,)))
        buckets = {}
        for s in nxt:
            buckets.setdefault((round(math.log(s[1]) * 8), len(s[2]) >= min_parts), []).append(s)
        states = [s for b in buckets.values() for s in sorted(b, key=lambda s: -s[0])[:keep]]
    ok = [s for s in states if len(s[2]) >= min_parts and lo_d <= s[1] <= hi_d
          and (not need_sports or need_sports <= {p["sport"] for p in s[2]})]
    if not ok:
        return None
    chance, d, sel = max(ok, key=lambda s: s[0])
    return {"chance": round(chance, 5), "book_price": decimal_to_american(d), "parts": sorted(sel, key=lambda p: p["start_utc"])}


def slip(kind: str, title: str, found: dict, how: str, date: str, lotto: bool = False) -> dict:
    sports = sorted({p["sport"] for p in found["parts"]})
    return {"id": f"{date}-{kind}", "kind": kind, "title": title, "date": date, "sports": sports, "chance": found["chance"],
            "miss": round(1 - found["chance"], 5), "book_price": found["book_price"], "start_utc": min(p["start_utc"] for p in found["parts"]),
            "how_chosen": how, "lotto": lotto, "parts": found["parts"]}


def build(slip_parts: list[dict], line_parts: list[dict], date: str, with_lines: bool = True) -> tuple[list[dict], list[str]]:
    """The price-range parlays per sport, the moneyline/spread parlay per sport, and the cross-sport one.
    `with_lines` False leaves the moneyline & spread parlays to cross/tiers.py (owner, 2 December: three a sport, two across)."""
    out, notes = [], []
    for sport in ("NBA", "NHL"):
        pool = [p for p in slip_parts + line_parts if p["sport"] == sport]
        for name, lo, hi in BANDS:
            f = search(pool, lo, hi)
            label = f"+{lo} to +{hi}" if hi else f"+{lo} and longer"
            if not f:
                notes.append(f"No {sport} parlay at {label}: no set of tonight's {sport} slips and lines from different games lands there.")
                continue
            lotto = f["chance"] < MIN_CHANCE
            out.append(slip(f"{sport.lower()}-band-{name}", f"{sport} parlay · {label}" + (" · lotto" if lotto else ""), f,
                            f"the highest-chance set of tonight's {sport} algorithm slips and game lines, one per game, priced {label}", date, lotto))
        if not with_lines:
            continue
        lines = [p for p in line_parts if p["sport"] == sport]
        f = search(lines, *LINES_WINDOW)
        if f:
            out.append(slip(f"{sport.lower()}-lines", f"{sport} moneyline & spread parlay", f,
                            f"the highest-chance set of {sport} moneylines and spreads (alternates included) that clear the {sport} bar, one per game, priced +{LINES_WINDOW[0]} to +{LINES_WINDOW[1]}", date))
        else:
            notes.append(f"No {sport} moneyline & spread parlay: fewer than two games have a line that clears the {sport} bar and fits +{LINES_WINDOW[0]} to +{LINES_WINDOW[1]}.")
    if not with_lines:
        return [s for s in out if s["chance"] >= MIN_CHANCE or s.get("lotto")], notes
    f = search(line_parts, *LINES_WINDOW, need_sports={"NBA", "NHL"})
    if f:
        out.append(slip("cross-lines", "Cross-sport moneyline & spread parlay", f,
                        f"the highest-chance set of moneylines and spreads from both sports, one per game, priced +{LINES_WINDOW[0]} to +{LINES_WINDOW[1]}", date))
    else:
        notes.append("No cross-sport moneyline & spread parlay: it needs a qualifying line in both the NBA and the NHL.")
    return [s for s in out if s["chance"] >= MIN_CHANCE or s.get("lotto")], notes
