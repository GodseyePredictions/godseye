"""Listed prices from ESPN's odds API: bet365's match markets and DraftKings' match markets and prop ladders.

Host: sports.core.api.espn.com. No key, no credits. Per match it lists two books:
- bet365: the match result, double chance and the goal line. No player props.
- DraftKings: the match result and total, and milestone ladders for shots, shots on target, offsides and assists,
  anytime scorer and to be carded.

What these rows are for: confirming a rung is listed, and saying what a slip pays (platform rule: odds never make a
pick). Every row is a price the book listed, stored American like the hand-entered sheet, with the time it was
read; the price tables are insert-only. A rung the book did not list has no row. A DraftKings price is never shown
as bet365's: every row carries its book.

Not read: corners, team goals and both teams to score. ESPN lists the over and the under (or the yes and the no) as
two rows that both say "over", so a price cannot be tied to its side.
"""
import json
from datetime import datetime, timezone

from common.http import FetchError, get
from common.odds_math import decimal_to_american

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues"
SOURCE = "espn"
BOOKS = {"2000": "bet365", "100": "draftkings"}
MILESTONES = {"Shots Milestones": "shots", "Shots on Target Milestones": "sot", "Offsides Milestones": "offsides", "Assists Milestones": "assists"}
YES = {"Anytime Goalscorer": "goals", "To Receive a Card": "cards"}


def _json(url, root, cfg, max_age=None, tag=""):
    host = url.split("/")[2]
    body, _ = get(url, root, min_interval=cfg["sources"]["min_interval"].get(host, 0.3), retries=cfg["sources"]["retries"], max_age=max_age, tag=tag)
    return json.loads(body)


def american(decimal) -> float | None:
    try:
        d = float(decimal)
    except (TypeError, ValueError):
        return None
    return float(decimal_to_american(d)) if d > 1 else None


def fraction(v) -> float | None:
    """A fractional price ('4/7', 'EVS') as decimal odds."""
    try:
        s = str(v).strip().upper()
        if s in ("EVS", "EVEN", "EVENS"):
            return 2.0
        if "/" in s:
            a, b = s.split("/")
            return 1 + float(a) / float(b)
        return float(s) if float(s) > 1 else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def parse_main(doc: dict, fx: dict, known_at: str) -> list[dict]:
    rows = []

    def add(book, market, side, line, dec):
        price = american(dec)
        if price is not None and line is not None:
            rows.append({"known_at": known_at, "source": SOURCE, "book": book, "match_id": fx["match_id"], "home": fx["home"], "away": fx["away"],
                         "market": market, "side": side, "line": float(line), "price": price, "is_close": 0})
    for it in doc.get("items", []):
        book = BOOKS.get(str((it.get("provider") or {}).get("id")))
        if not book:
            continue
        if "bettingOdds" in it:      # bet365's shape: fractional prices by name
            for side, o in (("home", (it.get("homeTeamOdds") or {}).get("odds")), ("away", (it.get("awayTeamOdds") or {}).get("odds")), ("draw", it.get("drawOdds"))):
                o = o or {}
                add(book, "ml", side, 0, fraction(o.get("summary")) or fraction(o.get("value")))
            t = (it["bettingOdds"] or {}).get("teamOdds") or {}
            for name, side in (("preMatchDoubleChanceHomeOrDraw", "1X"), ("preMatchDoubleChanceDrawOrAway", "X2"), ("preMatchDoubleChanceHomeOrAway", "12")):
                add(book, "double_chance", side, 0, fraction((t.get(name) or {}).get("value")))
            try:
                line = float((t.get("preMatchOverUnderHandicap") or {}).get("value"))
            except (TypeError, ValueError):
                line = None
            add(book, "total_goals", "over", line, fraction((t.get("preMatchGoalLineOver") or {}).get("value")))
            add(book, "total_goals", "under", line, fraction((t.get("preMatchGoalLineUnder") or {}).get("value")))
        else:                        # DraftKings' shape
            cur = it.get("current") or {}
            for side in ("home", "away"):
                add(book, "ml", side, 0, ((((it.get(f"{side}TeamOdds") or {}).get("current") or {}).get("moneyLine") or {}).get("decimal")))
            add(book, "ml", "draw", 0, (cur.get("draw") or {}).get("decimal"))
            try:
                line = float((cur.get("total") or {}).get("american"))
            except (TypeError, ValueError):
                line = None
            add(book, "total_goals", "over", line, (cur.get("over") or {}).get("decimal"))
            add(book, "total_goals", "under", line, (cur.get("under") or {}).get("decimal"))
    return rows


def athlete_id(item: dict) -> str | None:
    ref = (item.get("athlete") or {}).get("$ref", "")
    return ref.split("/athletes/")[1].split("?")[0] if "/athletes/" in ref else None


def parse_props(doc: dict, fx: dict, names: dict, known_at: str, book: str = "draftkings") -> tuple[list[dict], list[str]]:
    """Milestone rungs and yes-markets from one page of a book's prop bets. `names`: {ESPN athlete id: name}."""
    rows, skipped = [], []
    for it in doc.get("items", []):
        kind = (it.get("type") or {}).get("name")
        if kind not in MILESTONES and kind not in YES:
            continue
        cur = it.get("current") or {}
        aid = athlete_id(it)
        name, price = names.get(aid), american((cur.get("over") or {}).get("decimal"))
        if not name or price is None:
            skipped.append(f"{kind}: athlete {aid} {'is on neither squad list' if not name else 'has no price'}")
            continue
        if kind in YES:
            market, rung = YES[kind], 1
        else:
            target = (cur.get("target") or {}).get("value")
            if target is None or float(target) != int(target) or target < 1:
                skipped.append(f"{kind}: {name} rung {target!r} is not a milestone")
                continue
            market, rung = MILESTONES[kind], int(target)
        rows.append({"known_at": known_at, "source": SOURCE, "book": book, "match_id": fx["match_id"], "home": fx["home"], "away": fx["away"],
                     "market": market, "player": name, "player_id": f"espn:{aid}", "side": "over", "line": rung - 0.5, "rung": rung,
                     "price": price, "is_close": 0})
    return rows, skipped


def squad_names(doc: dict) -> dict:
    out = {}
    for grp in doc.get("athletes", []):
        for a in (grp.get("items", []) if isinstance(grp, dict) and "items" in grp else [grp]):
            if isinstance(a, dict) and a.get("id") and (a.get("displayName") or a.get("fullName")):
                out[str(a["id"])] = a.get("displayName") or a["fullName"]
    return out


def match_rows(fx: dict, root, cfg) -> dict:
    """Every price both books list for one match right now: {odds_main, odds_props, notes}."""
    known_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    eid = fx["match_id"].split(":")[1]
    base = f"{CORE}/{fx['comp']}/events/{eid}/competitions/{eid}/odds"
    out = {"odds_main": [], "odds_props": [], "notes": []}
    try:
        out["odds_main"] = parse_main(_json(f"{base}?limit=50", root, cfg, tag=tag), fx, known_at)
    except FetchError as e:
        out["notes"].append(f"no match prices ({e})")
    names = {}
    for club in (fx["home_id"], fx["away_id"]):
        try:
            names.update(squad_names(_json(f"{SITE}/{fx['comp']}/teams/{club.split(':')[1]}/roster", root, cfg, max_age=12 * 3600)))
        except FetchError as e:
            out["notes"].append(f"no squad list for {club} ({e})")
    page, pages = 1, 1
    while page <= pages:
        try:
            doc = _json(f"{base}/100/propBets?lang=en&region=us&limit=1000&page={page}", root, cfg, tag=tag)
        except FetchError as e:
            out["notes"].append(f"no DraftKings prop board ({e})")
            break
        pages = int(doc.get("pageCount") or 1)
        rows, skipped = parse_props(doc, fx, names, known_at)
        out["odds_props"] += rows
        out["notes"] += skipped
        page += 1
    return out
