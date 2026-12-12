"""Listed prices from ESPN's odds API: bet365's match markets and DraftKings' match markets and prop ladders.

Host: sports.core.api.espn.com. No key, no credits. Per match it lists two books:
- bet365: the match result, double chance and the goal line. No player props.
- DraftKings: the match result and total, and on its prop board milestone ladders for shots, shots on target,
  offsides and assists, anytime scorer and to be carded, double chance and both teams to score.

What these rows are for: confirming a rung is listed, and saying what a slip pays (platform rule: odds never make a
pick). Every row is a price the book listed, stored American like the hand-entered sheet, with the time it was
read; the price tables are insert-only. A rung the book did not list has no row. A DraftKings price is never shown
as bet365's: every row carries its book.

A DraftKings price is its American price as the feed gives it. The feed also gives a decimal cut to two places
(-235 reads 1.42, which converts back to -238), so the decimal is used only when there is no American price.

Two markets come as rows that carry no label, and each is read only where the feed itself settles which row is which
(`parse_match_props`):
- Double chance: "home or draw" is tagged with the home club, "draw or away" with the away club, "home or away" with
  neither. The reading must agree with DraftKings' own three-way prices for the match, or no row is kept.
- Both teams to score: two untagged rows, "yes" first. That order is checked on the match's first-half and
  second-half rows, where "yes" can only be the longer price; and the full-time "yes" must be likelier than each
  half's "yes", because both teams scoring in one half means both score in the match. When a check fails the market
  is still stored as listed (sides `first` and `second`) and no price is tied to a side.

- Team goals and team corners (owner, 11 December 2026): each club's over and under come as two rows a line that both
  say "over". Each row also carries its series' opening price, so the rows split into two series. A series is read as
  the overs only when, across two or more lines, its price lengthens as the line rises while the other series' price
  shortens (a side can only be likelier to clear a lower line), and the two prices at every line imply between 100% and
  125% together. Otherwise the line is stored as listed with no side tied to a price (sides `<club>_row1`, `<club>_row2`
  in the feed's order), and a leg on it reads "price in app". DraftKings lists one team-corners line a club, so those
  sides are never read.

Not read: match corners by club, team shots (no book in the feed lists them).
"""
import json
from datetime import datetime, timezone

from common.http import FetchError, get
from common.odds_math import decimal_to_american

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues"
SOURCE = "espn"
BOOKS = {"2000": "bet365", "100": "draftkings"}
BOOKS_NAME = {"bet365": "bet365", "draftkings": "DraftKings"}
MILESTONES = {"Shots Milestones": "shots", "Shots on Target Milestones": "sot", "Offsides Milestones": "offsides", "Assists Milestones": "assists"}
YES = {"Anytime Goalscorer": "goals", "To Receive a Card": "cards"}
DOUBLE_CHANCE = "Double Chance"
BTTS, BTTS_HALVES = "Both Teams To Score", ("Both Teams to Score - 1st Half", "Both Teams to Score - 2nd Half")
TIE = 0.02          # two prices closer than this in implied chance are not ordered against each other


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


def listed(price: dict | None) -> float | None:
    """A DraftKings price as listed: its American price when the feed gives one, else its decimal converted."""
    price = price or {}
    a = str(price.get("american") or "").strip().upper()
    if a in ("EVEN", "EVENS", "EVS", "EV"):
        return 100.0
    try:
        v = float(a)
    except ValueError:
        v = None
    return v if v is not None and abs(v) >= 100 else american(price.get("decimal"))


def implied(price: float) -> float:
    """The chance an American price implies, the book's margin included. Used only to order two prices."""
    return 100 / (price + 100) if price > 0 else -price / (100 - price)


def parse_main(doc: dict, fx: dict, known_at: str) -> list[dict]:
    rows = []

    def add(book, market, side, line, dec=None, price=None):
        price = american(dec) if price is None else price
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
                add(book, "ml", side, 0, price=listed(((it.get(f"{side}TeamOdds") or {}).get("current") or {}).get("moneyLine")))
            add(book, "ml", "draw", 0, price=listed(cur.get("draw")))
            try:
                line = float((cur.get("total") or {}).get("american"))
            except (TypeError, ValueError):
                line = None
            add(book, "total_goals", "over", line, price=listed(cur.get("over")))
            add(book, "total_goals", "under", line, price=listed(cur.get("under")))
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
        name, price = names.get(aid), listed(cur.get("over"))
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


def team_id(item: dict) -> str | None:
    ref = (item.get("team") or {}).get("$ref", "")
    return ref.split("/teams/")[1].split("?")[0] if "/teams/" in ref else None


def parse_match_props(items: list[dict], fx: dict, known_at: str, main: list[dict], book: str = "draftkings", btts_by_order: bool = True) -> tuple[list[dict], list[str]]:
    """DraftKings' double chance and both teams to score, from every page of its prop board for one match.
    `main`: the match's rows from `parse_main`, for the book's own three-way prices. Returns (rows, notes)."""
    rows, notes = [], []
    name = BOOKS_NAME.get(book, book)
    by = {}
    for it in items:
        by.setdefault((it.get("type") or {}).get("name"), []).append(it)
    price = lambda it: listed((it.get("current") or {}).get("over"))

    def add(market, side, p):
        rows.append({"known_at": known_at, "source": SOURCE, "book": book, "match_id": fx["match_id"], "home": fx["home"], "away": fx["away"],
                     "market": market, "side": side, "line": 0.0, "price": p, "is_close": 0})

    dc = by.get(DOUBLE_CHANCE, [])
    if dc:
        home, away = str(fx.get("home_id", "")).split(":")[-1], str(fx.get("away_id", "")).split(":")[-1]
        tagged = {}
        for it in dc:
            tagged.setdefault({home: "1X", away: "X2", None: "12"}.get(team_id(it)), []).append(price(it))
        got = {k: v[0] for k, v in tagged.items() if k and len(v) == 1 and v[0] is not None}
        ml = {r["side"]: r["price"] for r in main if r["book"] == book and r["market"] == "ml"}
        if len(dc) != 3 or set(got) != {"1X", "X2", "12"}:
            notes.append(f"{name} double chance not read: its rows are not one for each club and one for neither")
        elif set(ml) != {"home", "draw", "away"}:
            notes.append(f"{name} double chance not read: no three-way prices from {name} to check its rows against")
        else:
            # "home or draw" beats "draw or away" exactly when home beats away, and so on round the three: each pair shares one result
            pairs = (("1X", "X2", "home", "away"), ("12", "1X", "away", "draw"), ("12", "X2", "home", "draw"))
            gap = lambda a, b: implied(a) - implied(b)
            wrong = [f"{a} against {b}" for a, b, x, y in pairs
                     if abs(gap(got[a], got[b])) > TIE and abs(gap(ml[x], ml[y])) > TIE and (gap(got[a], got[b]) > 0) != (gap(ml[x], ml[y]) > 0)]
            if wrong:
                notes.append(f"{name} double chance not read: its rows disagree with the book's own three-way prices ({', '.join(wrong)})")
            else:
                for side in ("1X", "X2", "12"):
                    add("double_chance", side, got[side])
    bt = [price(it) for it in by.get(BTTS, [])]
    if len(bt) == 2 and None not in bt:
        halves = [[price(it) for it in by.get(h, [])] for h in BTTS_HALVES]
        yes_first = all(len(h) == 2 and None not in h and implied(h[1]) - implied(h[0]) > TIE for h in halves)
        # both teams scoring in one half means both score in the match: the full-time yes is likelier than each half's yes
        yes_first = yes_first and all(implied(bt[0]) > implied(h[0]) for h in halves)
        if btts_by_order and yes_first:
            add("btts", "yes", bt[0]), add("btts", "no", bt[1])
        else:
            add("btts", "first", bt[0]), add("btts", "second", bt[1])
            notes.append(f"{name} lists both teams to score; its two prices are stored without a side"
                         + ("" if not btts_by_order else ": the match's first-half and second-half rows do not confirm which is yes"))
    elif bt:
        notes.append(f"{name} both teams to score not read: {len(bt)} row{'s' if len(bt) != 1 else ''} where two are expected")
    for kind, market in TEAM_TOTALS.items():
        items_k = by.get(kind, [])
        if not items_k:
            continue
        home, away = str(fx.get("home_id", "")).split(":")[-1], str(fx.get("away_id", "")).split(":")[-1]
        for club, side in ((home, "home"), (away, "away")):
            mine = [it for it in items_k if team_id(it) == club]
            if not mine:
                continue
            got, why = team_ladder(mine)
            if got:
                for (s_, line), p in sorted(got.items()):
                    rows.append({"known_at": known_at, "source": SOURCE, "book": book, "match_id": fx["match_id"], "home": fx["home"], "away": fx["away"],
                                 "market": market, "side": f"{side}_{s_}", "line": line, "price": p, "is_close": 0})
            else:
                seen = {}
                for it in mine:
                    line, p = target(it), price(it)
                    if line is None or p is None:
                        continue
                    seen[line] = seen.get(line, 0) + 1
                    if seen[line] <= 2:
                        rows.append({"known_at": known_at, "source": SOURCE, "book": book, "match_id": fx["match_id"], "home": fx["home"], "away": fx["away"],
                                     "market": market, "side": f"{side}_row{seen[line]}", "line": line, "price": p, "is_close": 0})
                notes.append(f"{name} {kind.lower()} for {fx[side]}: listed, but no price is tied to a side ({why})")
    return rows, notes


TEAM_TOTALS = {"Team Total Goals": "team_goals", "Team Total Corners": "team_corners"}


def target(it: dict) -> float | None:
    try:
        return float(((it.get("current") or {}).get("target") or {}).get("value"))
    except (TypeError, ValueError):
        return None


def team_ladder(items: list[dict]) -> tuple[dict, str]:
    """{("over"|"under", line): price} for one club's team-total rows, or ({}, why not). See the module notes: the rows
    split into two series by their opening price; the overs are the series whose price lengthens as the line rises."""
    series = {}
    for it in items:
        op = (it.get("open") or {})
        key = (str((op.get("over") or {}).get("american") or (op.get("over") or {}).get("value")), str((op.get("target") or {}).get("value")))
        line, p = target(it), listed((it.get("current") or {}).get("over"))
        if line is None or p is None or key == ("None", "None"):
            return {}, "a row without a line, a price or an opening price"
        series.setdefault(key, {})
        if line in series[key]:
            return {}, "two rows of one series at one line"
        series[key][line] = p
    if len(series) != 2:
        return {}, f"{len(series)} series where two are expected"
    a, b = series.values()
    lines = sorted(a)
    if sorted(b) != lines or len(lines) < 2:
        return {}, "one line only" if len(lines) < 2 else "the two series list different lines"
    falls = lambda s: all(implied(s[x]) > implied(s[y]) for x, y in zip(lines, lines[1:]))      # likelier at the lower line: the overs
    rises = lambda s: all(implied(s[x]) < implied(s[y]) for x, y in zip(lines, lines[1:]))
    if falls(a) and rises(b):
        over, under = a, b
    elif falls(b) and rises(a):
        over, under = b, a
    else:
        return {}, "neither series moves with the line the way an over does"
    if not all(1.0 <= implied(over[x]) + implied(under[x]) <= 1.25 for x in lines):
        return {}, "the over and under at a line do not add up to a book's margin"
    return {**{("over", x): over[x] for x in lines}, **{("under", x): under[x] for x in lines}}, ""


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
    page, pages, board = 1, 1, []
    while page <= pages:
        try:
            doc = _json(f"{base}/100/propBets?lang=en&region=us&limit=1000&page={page}", root, cfg, tag=tag)
        except FetchError as e:
            out["notes"].append(f"no DraftKings prop board ({e})")
            board = None                                          # a board read in part is not searched for two-row markets
            break
        pages = int(doc.get("pageCount") or 1)
        rows, skipped = parse_props(doc, fx, names, known_at)
        out["odds_props"] += rows
        out["notes"] += skipped
        board += doc.get("items", [])
        page += 1
    if board:
        rows, notes = parse_match_props(board, fx, known_at, out["odds_main"], btts_by_order=bool(cfg["sources"].get("espn_btts_by_order", True)))
        out["odds_main"] += rows
        out["notes"] += notes
    return out
