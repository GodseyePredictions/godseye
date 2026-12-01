"""Prices from ESPN's odds API, for the daily price log. No key, no credits.

Host: sports.core.api.espn.com. Per match it lists two books:
- bet365 (provider 2000): the match result, double chance and the goal line. No player props.
- DraftKings (provider 100): the match result, total and both teams to score, and its prop board: milestone ladders for shots, shots on
  target, assists, offsides, fouls, tackles and saves, anytime scorer, to be carded, corners.

Every row is a price the book listed, in decimal odds, with the time it was read. A milestone rung "2+" is stored as
over 1.5. Nothing is invented: a rung the book did not list has no row. These rows feed the price archive only;
they are never an input to a probability.
"""
import json
from datetime import datetime, timezone

from common.http import get
from soccer.store import price_row

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues"
SOURCE = "espn"


def _json(url, root, cfg, max_age=None, tag=""):
    host = url.split("/")[2]
    body, _ = get(url, root, min_interval=cfg["sources"]["min_interval"].get(host, 0.5), retries=cfg["sources"]["retries"],
                  max_age=max_age, tag=tag)
    return json.loads(body)


def fraction(v) -> float | None:
    """A price as decimal odds, from '4/7', 'EVS' or a number already decimal."""
    try:
        s = str(v).strip().upper()
        if s in ("EVS", "EVEN", "EVENS"):
            return 2.0
        if "/" in s:
            a, b = s.split("/")
            return round(1 + float(a) / float(b), 4)
        d = float(s)
        return d if d > 1 else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _ref_id(obj: dict, kind: str) -> int | None:
    ref = (obj or {}).get("$ref", "")
    return int(ref.split(f"/{kind}/")[1].split("?")[0]) if f"/{kind}/" in ref else None


def _row(known_at, book, match_id, market, selection, side, line, price, player_id=None):
    return price_row(known_at, SOURCE, book, match_id, market, selection, side, line, price, player_id)


def parse_main(doc: dict, match_id: int, known_at: str, books: dict) -> list[dict]:
    """Match result, double chance and total rows from a match's odds document, one set per book."""
    rows = []
    for it in doc.get("items", []):
        book = books.get(str((it.get("provider") or {}).get("id")))
        if not book:
            continue

        def add(market, selection, side, line, price):
            if price is not None and price > 1 and line is not None:
                rows.append(_row(known_at, book, match_id, market, selection, side, line, price))

        if "bettingOdds" in it:   # bet365's shape: fractional prices by name
            for sel, o in (("home", (it.get("homeTeamOdds") or {}).get("odds")), ("away", (it.get("awayTeamOdds") or {}).get("odds")),
                           ("draw", it.get("drawOdds"))):
                o = o or {}
                add("ml", sel, "win", 0, fraction(o.get("summary")) or fraction(o.get("value")))   # the fraction is exact
            t = (it["bettingOdds"] or {}).get("teamOdds") or {}
            for name, sel in (("preMatchDoubleChanceHomeOrDraw", "home_draw"), ("preMatchDoubleChanceDrawOrAway", "draw_away"),
                              ("preMatchDoubleChanceHomeOrAway", "home_away")):
                add("dc", sel, "yes", 0, fraction((t.get(name) or {}).get("value")))
            try:
                line = float((t.get("preMatchOverUnderHandicap") or {}).get("value"))
            except (TypeError, ValueError):
                line = None
            add("total", "match", "over", line, fraction((t.get("preMatchGoalLineOver") or {}).get("value")))
            add("total", "match", "under", line, fraction((t.get("preMatchGoalLineUnder") or {}).get("value")))
        else:                     # DraftKings' shape
            cur = it.get("current") or {}
            for sel in ("home", "away"):
                ml = (((it.get(f"{sel}TeamOdds") or {}).get("current") or {}).get("moneyLine") or {})
                add("ml", sel, "win", 0, ml.get("decimal"))
            add("ml", "draw", "win", 0, (cur.get("draw") or {}).get("decimal"))
            try:
                line = float((cur.get("total") or {}).get("american"))
            except (TypeError, ValueError):
                line = None
            add("total", "match", "over", line, (cur.get("over") or {}).get("decimal"))
            add("total", "match", "under", line, (cur.get("under") or {}).get("decimal"))
    return rows


def parse_props(doc: dict, match_id: int, known_at: str, names: dict, teams: dict, pcfg: dict, book="draftkings") -> tuple[list[dict], list[str]]:
    """Rows from one page of a book's prop bets. `names` is {athlete id: name}, `teams` {team id: name}.
    Returns (rows, what was skipped and why). Markets not named in the config are not read."""
    rows, skipped = [], []
    for it in doc.get("items", []):
        kind = (it.get("type") or {}).get("name")
        cur = it.get("current") or {}
        price = (cur.get("over") or {}).get("decimal")
        target = (cur.get("target") or {}).get("value")
        if kind in pcfg["milestones"] or kind in pcfg["yes_markets"]:
            pid = _ref_id(it.get("athlete"), "athletes")
            name = names.get(pid)
            if not name or not price or price <= 1:
                skipped.append(f"{kind}: athlete {pid} {'is on neither squad list' if not name else 'has no price'}")
                continue
            if kind in pcfg["yes_markets"]:
                rows.append(_row(known_at, book, match_id, pcfg["yes_markets"][kind], name, "yes", 0.5, price, pid))
            elif target is None or float(target) != int(target) or target < 1:
                skipped.append(f"{kind}: {name} rung {target!r} is not a milestone")
            else:
                rows.append(_row(known_at, book, match_id, pcfg["milestones"][kind], name, "over", int(target) - 0.5, price, pid))
        elif kind in pcfg.get("yes_no", {}):
            for side, key in (("yes", "over"), ("no", "under")):   # ESPN files the yes price as "over", the no as "under"
                p = (cur.get(key) or {}).get("decimal")
                if p and p > 1:
                    rows.append(_row(known_at, book, match_id, pcfg["yes_no"][kind], "match", side, 0, p))
        elif kind in pcfg["totals"]:
            tid = _ref_id(it.get("team"), "teams")
            sel = teams.get(tid) if tid else "match"
            if not sel or target is None or not price or price <= 1:
                skipped.append(f"{kind}: no team, line or price")
                continue
            rows.append(_row(known_at, book, match_id, pcfg["totals"][kind], sel, "over", float(target), price))
    return rows, skipped


def squad_names(doc: dict) -> dict:
    """{ESPN athlete id: name} from a team roster document."""
    out = {}
    for grp in doc.get("athletes", []):
        for a in (grp.get("items", []) if isinstance(grp, dict) and "items" in grp else [grp]):
            if isinstance(a, dict) and a.get("id") and (a.get("displayName") or a.get("fullName")):
                out[int(a["id"])] = a.get("displayName") or a["fullName"]
    return out


def match_rows(comp_id: str, fixture: dict, team_names: dict, root, cfg, tag: str) -> tuple[list[dict], list[str]]:
    """Every row both books list for one match right now."""
    pcfg, mid = cfg["pricelog"], fixture["match_id"]
    known_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    base = f"{CORE}/{comp_id}/events/{mid}/competitions/{mid}/odds"
    rows = parse_main(_json(f"{base}?limit=50", root, cfg, tag=tag), mid, known_at, pcfg["espn_books"])
    names, notes = {}, []
    for tid in (fixture["home_id"], fixture["away_id"]):
        names.update(squad_names(_json(f"{SITE}/{comp_id}/teams/{tid}/roster", root, cfg, max_age=12 * 3600)))
    page, pages = 1, 1
    while page <= pages:
        try:
            doc = _json(f"{base}/100/propBets?lang=en&region=us&limit=1000&page={page}", root, cfg, tag=tag)
        except Exception as e:   # no prop board posted yet for this match
            notes.append(f"no DraftKings prop board ({e})")
            break
        pages = int(doc.get("pageCount") or 1)
        r, s = parse_props(doc, mid, known_at, names, {fixture["home_id"]: team_names.get(fixture["home_id"]),
                                                       fixture["away_id"]: team_names.get(fixture["away_id"])}, pcfg)
        rows += r
        notes += s
        page += 1
    return rows, notes
