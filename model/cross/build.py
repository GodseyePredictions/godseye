"""Cross-sport slips (owner, 1 December 2026: "cross sport multi sgp and cross sport ML").

    cd model && python3 -m cross.build          writes model/output/cross_sport.json and the private ledger beside it

A cross-sport slip joins slips that each sport's own algorithm has already issued, read from that sport's site output.
Nothing here rates a leg or a game, and no sport's code is imported:

  - cross-sport multi-SGP: each sport's highest-chance core slip (its best 4-leg) joined, two sports and then three;
  - cross-sport moneyline: each sport's highest-chance moneyline pick joined (a pick has already cleared its sport's bar);
  - cross-sport lotto (owner, 3 December 2026: "a Lotto Parlay - NFL ATDs tonight + NHL goal scorers for tonight"): the NFL
    game's anytime TD double joined with the NHL's most likely anytime scorer double. One a day, labelled a lotto: it is
    the one cross-sport slip issued under the 5% bar, and the one that may carry a part its sport filled on request.
    It is built on request only: `CROSS_LOTTO=1 python3 -m cross.build` asks for it, and once it is issued every later
    run keeps it up to date until it locks, whichever session runs the builder.

Games in different sports do not affect each other, so the joined chance is each part's own chance multiplied: the same
rule the NHL multi-game slips and the NFL combos use inside a sport. The price shown is the parts' listed prices
multiplied; each sport prices its legs at its own book, so the slip says which, and a book's combined price will differ.
Odds never choose a part: parts are ranked by the algorithms' chance alone.

Only games that have not started and start within one betting day of the run are used. A slip locks at its first start:
later runs keep it as issued. No slip under the 5% bar is issued (platform rule). Every slip issued is recorded, with its
timestamp, in the private ledger; results are never written to the site file.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from common.odds_math import decimal_to_american, to_decimal

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "output" / "cross_sport.json"
LEDGER = ROOT / "output" / "cross_sport_ledger.json"
SOURCES = {"NBA": ROOT / "nba" / "output" / "nba_site.json", "NHL": ROOT / "nhl" / "output" / "nhl_site.json",
           "NFL": ROOT / "output" / "nfl_today.json"}
SETTINGS = {
    "window_hours": 24,     # a part must start within this long of the run: one betting day
    "min_chance": 0.05,     # no slip under 5% is issued (CLAUDE.md, "Which slips are issued")
    "min_price": None,      # no slip pays less than this at its listed prices multiplied (owner, 4 December 2026); None is off; it was 100 for 4 December only
    "min_sports": 2,        # a cross-sport slip spans at least two sports
    "show_locked_hours": 12,  # a locked slip stays on the page this long after its first start
}
ET = ZoneInfo("America/New_York")
BOOKS = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "bet365": "bet365"}


def _utc(s: str) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _book(b) -> str | None:
    return BOOKS.get(str(b).lower(), str(b)) if b else None


def multiplied(prices: list) -> int | None:
    """American prices multiplied as one parlay; None when any part has no listed price."""
    if not prices or any(p is None for p in prices):
        return None
    d = 1.0
    for p in prices:
        d *= to_decimal(float(p))
    return decimal_to_american(d)


def _short(price, c: dict) -> bool:
    """True when a slip's joined listed price is under the minimum a slip needs. A slip with no joined price is not judged."""
    return c.get("min_price") is not None and price is not None and to_decimal(float(price)) < to_decimal(float(c["min_price"])) - 1e-9


# ---------------------------------------------------------------- each sport's issued slips, in one shape
def _part(sport, game, game_id, start, kind, slip_id, title, chance, price, legs, early=False):
    """`early`: the sport issued this slip before its game's personnel was confirmed (an NHL early slip); the page says so."""
    return {"sport": sport, "game": game, "game_id": str(game_id), "start_utc": _iso(start), "kind": kind, "id": slip_id, "title": title,
            "chance": round(float(chance), 5), "price": price, "books": sorted({l["book"] for l in legs if l.get("book")}), "early": bool(early),
            "legs": legs}


NBA_NAMES = {"props_4": "Lock · 4-leg props SGP", "props_4b": "Second 4-leg props SGP", "props_6": "6-leg props SGP", "props_8": "8-leg props SGP", "band_up6": "Upside 6-leg SGP",
             "star_6": "Star 6-leg SGP", "star_8": "Star 8-leg SGP", "moneyline": "Moneyline"}


def _filled(t: dict) -> bool:
    """A slip its sport built under relaxed rules so that the game carries every size (the NBA fill ladder, 2 December
    2026; the slip's own note says what was relaxed). It is shown on its game's tab. It is never a part here: cross-game
    and cross-sport slips join standing-rule slips only."""
    return bool(t.get("filled")) or str(t.get("note") or "").startswith("Filled on the owner's request")


def all_slip_parts(sources: dict = SOURCES) -> list[dict]:
    """Every issued single-game slip in the NBA and NHL (not only the core), as parts for the price-range parlays."""
    out = []
    p = Path(sources["NBA"]) if sources.get("NBA") else None
    if p and p.exists():
        site = json.loads(p.read_text()); book = _book(site.get("book"))
        for g in site.get("games", []):
            for t in g.get("tickets", []):
                if t.get("book_price") is None or _filled(t):
                    continue
                legs = [{"label": l["label"], "p": round(float(l["p"]), 4), "price": l.get("price"), "book": book} for l in t["legs"]]
                out.append(_part("NBA", f"{g['away']} @ {g['home']}", g["id"], _utc(g["tip_utc"]), "slip", t["id"], NBA_NAMES.get(t["type"], t["type"]), t["joint"], t["book_price"], legs))
    p = Path(sources["NHL"]) if sources.get("NHL") else None
    if p and p.exists():
        for g in json.loads(p.read_text()).get("games", []):
            for t in g.get("tickets", []):
                if t.get("book_price") is None or _filled(t):
                    continue
                legs = [{"label": l["label"], "p": round(float(l["prob"]), 4), "price": l.get("price"), "book": _book(l.get("book"))} for l in t["legs"]]
                out.append(_part("NHL", g["label"], g["id"], _utc(g["start_utc"]), "slip", t["id"], t.get("title", t["kind"]), t["chance"], t["book_price"], legs, early=g.get("early", False)))
    return out


def nba_parts(site: dict) -> list[dict]:
    """Each game's Lock (its highest-chance 4-leg) and its moneyline pick, from model/nba/output/nba_site.json."""
    book = _book(site.get("book"))
    out = []
    for g in site.get("games", []):
        label, start = f"{g['away']} @ {g['home']}", _utc(g["tip_utc"])
        legs = lambda t: [{"label": l["label"], "p": round(float(l["p"]), 4), "price": l.get("price"), "book": book if l.get("price") is not None else None}  # noqa: E731
                          for l in t["legs"]]
        fours = [t for t in g.get("tickets", []) if t["type"] in ("props_4", "props_4b") and not _filled(t)]
        if fours:
            t = max(fours, key=lambda t: t["joint"])
            out.append(_part("NBA", label, g["id"], start, "core", t["id"], "Lock · 4-leg props SGP", t["joint"], t.get("book_price"), legs(t)))
        for t in g.get("tickets", []):
            if t["type"] == "moneyline":
                out.append(_part("NBA", label, g["id"], start, "ml", t["id"], "Moneyline", t["joint"], t.get("book_price"), legs(t)))
    return out


def nhl_parts(site: dict) -> list[dict]:
    """Each game's 4-leg slip and its moneyline pick, from model/nhl/output/nhl_site.json."""
    out = []
    for g in site.get("games", []):
        start = _utc(g["start_utc"])
        for t in g.get("tickets", []):
            kind = {"sgp4": "core", "ml": "ml"}.get(t["kind"])
            if not kind:
                continue
            legs = [{"label": l["label"], "p": round(float(l["prob"]), 4), "price": l.get("price"), "book": _book(l.get("book"))} for l in t["legs"]]
            out.append(_part("NHL", g["label"], g["id"], start, kind, t["id"], "4-leg slip" if kind == "core" else "Moneyline",
                             t["chance"], t.get("book_price"), legs, early=g.get("early", False)))
    return out


def _listed(text: str) -> tuple[float | None, str | None]:
    """'DraftKings -115' -> (-115.0, 'DraftKings'); 'DraftKings · price in app' -> (None, 'DraftKings')."""
    m = re.match(r"^(\w+) ([+-]\d+)$", text or "")
    if m:
        return float(m.group(2)), m.group(1)
    return None, (text.split(" ")[0] if text else None)


def nfl_parts(today: dict) -> list[dict]:
    """Each game's 4-leg SGP pick, from model/output/nfl_today.json. The NFL algorithm issues no moneyline pick."""
    out = []
    for g in today.get("games", []):
        start = _nfl_start(g)
        if not start:
            continue
        pick = next((s for s in g.get("sgps", []) if s["title"] == "4-leg SGP" and s.get("pick") and not s.get("relaxed")), None)
        if pick:
            legs = []
            for l in pick["legs"]:
                price, book = _listed(l.get("listed", ""))
                legs.append({"label": l["text"], "p": round(float(l["p"]), 4), "price": price, "book": book})
            out.append(_part("NFL", g["game"], g["game_id"], start, "core", f"{g['game_id']}-sgp4", "4-leg SGP", pick["p"],
                             pick.get("listedMultiplied"), legs))
    return out


def _nfl_start(g: dict) -> datetime | None:
    m = re.search(r"(\d+):(\d+) (am|pm)", g.get("kickoff", ""))
    if not m or not g.get("day"):
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
    return datetime.fromisoformat(g["day"]).replace(hour=hour, minute=int(m.group(2)), tzinfo=ET)


def nfl_td_parts(today: dict) -> list[dict]:
    """Each game's anytime TD double (scripts/nfl-today.ts), for the cross-sport lotto. `filled` and `note` say when the
    double was filled on request: a scorer on it does not clear the NFL engine's matchup rule."""
    out = []
    for g in today.get("games", []):
        start, s = _nfl_start(g), (g.get("atd") or {}).get("double")
        if not start or not s:
            continue
        legs = []
        for l in s["legs"]:
            price, book = _listed(l.get("listed", ""))
            legs.append({"label": l["text"], "p": round(float(l["p"]), 4), "price": price, "book": book})
        part = _part("NFL", g["game"], g["game_id"], start, "td2", f"{g['game_id']}-td2", "Anytime TD double", s["p"], s.get("listedMultiplied"), legs)
        out.append({**part, "filled": bool(s.get("relaxed")), "note": s.get("note") or ""})
    return out


def nhl_scorer_parts(site: dict) -> list[dict]:
    """The NHL's anytime goal scorer doubles across the night's games (kinds sc2-…, model/nhl tickets.scorer_props)."""
    out = []
    for t in site.get("multi", []):
        if not str(t.get("kind", "")).startswith("sc2-"):
            continue
        legs = [{"label": l["label"], "p": round(float(l["prob"]), 4), "price": l.get("price"), "book": _book(l.get("book"))} for l in t["legs"]]
        early = bool(t.get("includes_early")) or bool(site.get("early"))
        out.append(_part("NHL", "tonight's games", t.get("id", t["kind"]), _utc(t["start_utc"]), "sc2", t.get("id", t["kind"]), "Anytime scorer double",
                         t["chance"], t.get("book_price"), legs, early=early))
    return out


def lotto(sources: dict, now: datetime, settings: dict = SETTINGS) -> tuple[dict | None, list[str]]:
    """The day's one cross-sport lotto: the NFL game's anytime TD double and the NHL's most likely anytime scorer double,
    joined. (slip or None, notes). With no NFL game inside the window there is no lotto and nothing is said."""
    def read(key):
        p = Path(sources.get(key, ""))
        return json.loads(p.read_text()) if sources.get(key) and p.exists() else {}
    live = lambda ps: [p for p in ps if now < _utc(p["start_utc"]) <= now + timedelta(hours=settings["window_hours"])]  # noqa: E731
    today = read("NFL")
    games_on = [g for g in today.get("games", []) if (st := _nfl_start(g)) and now < st.astimezone(timezone.utc) <= now + timedelta(hours=settings["window_hours"])]
    if not games_on:
        return None, []
    tds, scorers = live(nfl_td_parts(today)), live(nhl_scorer_parts(read("NHL")))
    if not tds or not scorers:
        missing = "the NFL game has no anytime TD double" if not tds else "the NHL has no anytime scorer double that has not started"
        return None, [f"No cross-sport lotto: it joins the NFL game's anytime TD double with the NHL's most likely anytime scorer double, and {missing}."]
    td, sc = max(tds, key=lambda p: p["chance"]), max(scorers, key=lambda p: p["chance"])
    s = _slip("lotto", "Cross-sport lotto · NFL + NHL", [td, sc],
              "the NFL game's anytime TD double and the NHL's most likely anytime scorer double, joined; chosen by the algorithms' chance alone")
    s["lotto"] = True
    s["note"] = " ".join(x for x in ["The day's one cross-sport lotto: a longshot on purpose, and the one slip on this page under 5%.",
                                     f"NFL part: {td['note']}" if td.get("filled") and td.get("note") else ""] if x)
    return s, []


def lotto_asked(ledger: dict, now: datetime) -> bool:
    """The cross-sport lotto is built on request (owner, 3 December 2026), not on every NFL day. CROSS_LOTTO=1 asks for it;
    a lotto already issued that has not locked keeps being rebuilt, so another session's run does not withdraw it."""
    return os.environ.get("CROSS_LOTTO") == "1" or any(s.get("kind") == "lotto" and _utc(s["start_utc"]) > now for s in ledger.get("slips", []))


READERS = {"NBA": nba_parts, "NHL": nhl_parts, "NFL": nfl_parts}


def read_parts(sources: dict = SOURCES) -> list[dict]:
    parts = []
    for sport, path in sources.items():
        if Path(path).exists():
            parts += READERS[sport](json.loads(Path(path).read_text()))
    return parts


# ---------------------------------------------------------------- the slips
def _slip(kind: str, title: str, parts: list[dict], how: str) -> dict:
    chance = 1.0
    for p in parts:
        chance *= p["chance"]
    first = min(p["start_utc"] for p in parts)
    day = _utc(first).astimezone(ET).date().isoformat()
    sports = [p["sport"] for p in parts]
    return {"id": f"{day}-cross-{kind}-{'-'.join(s.lower() for s in sports)}", "kind": kind, "title": title, "date": day, "sports": sports,
            "chance": round(chance, 5), "miss": round(1 - chance, 5), "book_price": multiplied([p["price"] for p in parts]),
            "start_utc": first, "how_chosen": how, "parts": parts}


def best_per_sport(parts: list[dict], kind: str) -> list[dict]:
    """Each sport's highest-chance part of one kind, most likely first."""
    best = {}
    for p in parts:
        if p["kind"] == kind and (p["sport"] not in best or p["chance"] > best[p["sport"]]["chance"]):
            best[p["sport"]] = p
    return sorted(best.values(), key=lambda p: -p["chance"])


def build(parts: list[dict], now: datetime, settings: dict = SETTINGS) -> dict:
    """{"slips": [...], "notes": [...]} from the sports' issued slips. Only games not yet started, inside the window."""
    c = settings
    live = [p for p in parts if now < _utc(p["start_utc"]) <= now + timedelta(hours=c["window_hours"])]
    slips, notes = [], []
    cores = best_per_sport(live, "core")
    if len(cores) < c["min_sports"]:
        have = ", ".join(p["sport"] for p in cores) or "no sport"
        notes.append(f"No cross-sport multi-SGP: it needs a core slip in at least {c['min_sports']} sports that have not started, and {have} has one.")
    for k in range(c["min_sports"], len(cores) + 1):
        s = _slip("sgp", f"Cross-sport multi-SGP · {' + '.join(p['sport'] for p in cores[:k])}", cores[:k],
                  "each sport's highest-chance core slip (its best 4-leg), joined; chosen by the algorithms' chance alone")
        if s["chance"] < c["min_chance"]:
            notes.append(f"{s['title']} not issued: {s['chance']:.1%} is under the {c['min_chance']:.0%} a slip needs.")
        elif _short(s["book_price"], c):
            notes.append(f"{s['title']} not issued: its listed prices multiply to {s['book_price']:+d}, shorter than the {c['min_price']:+d} a slip needs.")
        else:
            slips.append(s)
    mls = best_per_sport(live, "ml")
    if len(mls) >= c["min_sports"]:
        s = _slip("ml", f"Cross-sport moneyline · {' + '.join(p['sport'] for p in mls)}", mls,
                  "each sport's highest-chance moneyline pick, joined; every pick has already cleared its own sport's bar")
        if _short(s["book_price"], c):
            notes.append(f"No cross-sport moneyline slip: its listed prices multiply to {s['book_price']:+d}, shorter than the {c['min_price']:+d} a slip needs.")
        elif s["chance"] >= c["min_chance"]:
            slips.append(s)
    else:
        have = ", ".join(p["sport"] for p in mls)
        notes.append("No cross-sport moneyline slip: it needs a moneyline pick in at least two sports, and "
                     + (f"only {have} has one that has not started." if have else "no sport has one that has not started.")
                     + (f" A moneyline single is issued only when it pays {c['min_price']:+d} or longer; the lines that clear the bar are joined in the "
                        "moneyline & spread parlays." if c.get("min_price") is not None else ""))
    return {"slips": slips, "notes": notes}


REFILL_KINDS = ("nba-band-", "nhl-band-", "nba-tier-", "nhl-tier-", "nba-lines-", "nhl-lines-")


def merge_locked(new: dict, ledger: dict, now: datetime, settings: dict = SETTINGS) -> dict:
    """A slip locks at its first start. A locked slip is kept as issued and a new slip with its id is not built over it; it
    stays on the page for `show_locked_hours`. A slip of the same kind and day that was issued earlier and has not locked is
    replaced by the new one (or withdrawn when the new run no longer issues it).

    Refills (owner, 12 December 2026: "update the 1:30 NHL Parlay sections"). Once a slip of a kind has locked, the build
    still issues that kind from the games still to start: it goes beside the locked one, with its own id (`-r2`, `-r3`, ...)
    and `refill_of`, and is replaced run by run until it locks in turn. Only a sport's own parlays are refilled (its price
    ranges, Algo Pick tiers and moneyline & spread parlays), and never one labelled lotto: a sport's one slip under 5% a day
    is not issued twice. The cross-sport slips and the lotto keep one a kind a day."""
    locked = [s for s in ledger.get("slips", []) if _utc(s["start_utc"]) <= now]
    shown = [s for s in locked if now - _utc(s["start_utc"]) <= timedelta(hours=settings["show_locked_hours"])]
    held: dict = {}
    for s in shown:
        key = (s["kind"], s["date"], len(s["sports"]))
        held[key] = held.get(key, 0) + 1
    fresh = []
    for s in new["slips"]:
        n = held.get((s["kind"], s["date"], len(s["sports"])), 0)
        if not n:
            fresh.append(s)
        elif s["kind"].startswith(REFILL_KINDS) and not s.get("lotto"):
            fresh.append({**s, "id": f"{s['id']}-r{n + 1}", "refill_of": s["id"], "title": f"{s['title']} · games still to start"})
        elif s["kind"].startswith(REFILL_KINDS):
            name = s["title"].replace(" · lotto", "")
            new["notes"] = new["notes"] + [f"No new {name}: from the games still to start the most likely is {s['chance'] * 100:.1f}%, under the 5% a slip needs."]
    made = _iso(now)
    ledger["slips"] = locked + [{**s, "made_at": made} for s in fresh]
    ledger["note"] = "private: every cross-sport slip issued, with the time it was made; never shown on the site"
    return {"made_at": made, "slips": sorted([{**s, "locked": True} for s in shown] + [{**s, "made_at": made} for s in fresh],
                                             key=lambda s: (s["kind"] == "lotto", s["kind"] != "sgp", len(s["sports"]))),
            "notes": new["notes"]}


def say_new(out: dict) -> dict:
    """The moneyline & spread parlay notes speak for the games still open. While a locked parlay of that kind is still on
    the page, a note that says none is issued says "No new ...", so the page does not read as if the locked ones were
    not there."""
    held = [s["kind"] for s in out["slips"] if s.get("locked")]

    def reword(notes: list, stem: str, kinds: str) -> list:
        if not any(k.startswith(kinds) for k in held):
            return notes
        return [f"No new {n[3:]}" if n.startswith(f"No {stem}") else n for n in notes]

    for sport, meta in (out.get("algo") or {}).items():
        meta["lines_notes"] = reword(meta.get("lines_notes", []), f"{sport} moneyline & spread parlay", f"{sport.lower()}-lines-")
        out["notes"] = reword(out.get("notes", []), f"{sport} parlay at", f"{sport.lower()}-band-")
    out["cross_lines_notes"] = reword(out.get("cross_lines_notes", []), "NBA + NHL moneyline & spread parlay", "cross-lines-")
    return out


def _night_games(sources: dict, now: datetime) -> dict:
    """Each sport's games of the night (started ones too), for the tip windows: {"NBA": [{id, label, start_utc}], "NHL": [...]}."""
    out = {"NBA": [], "NHL": []}
    near = lambda t: now - timedelta(hours=SETTINGS["show_locked_hours"]) <= _utc(t) <= now + timedelta(hours=SETTINGS["window_hours"])  # noqa: E731
    if Path(sources["NBA"]).exists():
        out["NBA"] = [{"id": str(g["id"]), "label": f"{g['away']} @ {g['home']}", "start_utc": _iso(_utc(g["tip_utc"]))}
                      for g in json.loads(Path(sources["NBA"]).read_text()).get("games", []) if near(g["tip_utc"])]
    if Path(sources["NHL"]).exists():
        out["NHL"] = [{"id": str(g["id"]), "label": g["label"], "start_utc": _iso(_utc(g["start_utc"]))}
                      for g in json.loads(Path(sources["NHL"]).read_text()).get("games", []) if near(g["start_utc"])]
    return out


def open_parts(now: datetime, sources: dict = SOURCES) -> tuple[list[dict], list[dict]]:
    """(slip parts, line parts) from NBA and NHL games that have not started and start inside the window: every issued
    standing-rule slip with a listed price, and every game line that clears its sport's bar."""
    from cross import parlays as P
    iso = _iso(now)
    live = lambda ps: [p for p in ps if p["start_utc"] > iso and _utc(p["start_utc"]) <= now + timedelta(hours=SETTINGS["window_hours"])]  # noqa: E731
    lines = []
    nhl, nba = Path(sources["NHL"]) if sources.get("NHL") else None, Path(sources["NBA"]) if sources.get("NBA") else None
    slate = nhl.with_name("nhl_slate.json") if nhl else None
    if slate and slate.exists() and nhl.exists():
        # an NHL game line needs both starting goalies confirmed, even where an early slip carries the game
        site = json.loads(nhl.read_text())
        confirmed = {str(g["id"]) for g in site.get("games", []) if all(v.get("ok") for v in g.get("goalies", {}).values())}
        lines += [l for l in P.nhl_lines(json.loads(slate.read_text()), iso) if l["game_id"] in confirmed]
    if nba and nba.exists():
        lines += P.nba_lines(json.loads(nba.read_text()), iso)
    for l in lines:
        l["books"] = [_book(b) for b in l["books"] if b]
        for leg in l["legs"]:
            leg["book"] = _book(leg.get("book"))
    return live(all_slip_parts(sources)), live(lines)


def parlays(now: datetime, sources: dict = SOURCES) -> dict:
    """The price-range parlays (cross/parlays.py), the tiered Algo Picks and the moneyline & spread parlays
    (cross/tiers.py), from games that have not started."""
    from cross import parlays as P, tiers as T
    date = now.astimezone(ET).date().isoformat()
    slip_parts, line_parts = open_parts(now, sources)
    slips, notes = P.build(slip_parts, line_parts, date, with_lines=False)
    night, algo = _night_games(sources, now), {}
    for sport in ("NBA", "NHL"):
        # a moneyline pick is among the lines already, so its single slip is not offered twice
        pool = [p for p in slip_parts + line_parts if p["sport"] == sport and not (p["kind"] == "slip" and p["title"] == "Moneyline")]
        tiered, meta = T.algo_picks(sport, pool, night[sport], date, _iso(now))
        sets, why = T.line_sets(sport, line_parts, date)
        slips += tiered + sets
        algo[sport] = {**meta, "lines_notes": why}
    across, why = T.cross_line_sets(line_parts, date)
    return {"slips": slips + across, "notes": notes, "algo": algo, "cross_lines_notes": why}


def run(now: datetime | None = None, sources: dict = SOURCES, site: Path = SITE, ledger_path: Path = LEDGER) -> dict:
    now = now or datetime.now(timezone.utc)
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {"slips": []}
    base = build(read_parts(sources), now)
    lot, lot_notes = lotto(sources, now) if lotto_asked(ledger, now) else (None, [])
    base = {"slips": base["slips"] + ([lot] if lot else []), "notes": base["notes"] + lot_notes}
    extra = parlays(now, sources) if all(Path(sources[k]).exists() for k in ("NBA", "NHL")) else {"slips": [], "notes": []}
    out = merge_locked({"slips": base["slips"] + extra["slips"], "notes": base["notes"] + extra["notes"]}, ledger, now)
    out["algo"], out["cross_lines_notes"] = extra.get("algo", {}), extra.get("cross_lines_notes", [])
    say_new(out)
    from cross import ladder                # the GodsEye Ladder Challenge: tonight's rung options, two a sport
    out["ladder"] = ladder.build(sources, now, ledger, *open_parts(now, sources))
    site.parent.mkdir(exist_ok=True)
    site.write_text(json.dumps(out, indent=1))
    ledger_path.write_text(json.dumps(ledger, indent=1))
    return out


if __name__ == "__main__":
    doc = run()
    for s in doc["slips"]:
        print(f"{s['title']}: {s['chance']:.1%}, listed prices multiplied {s['book_price']}, " + "; ".join(f"{p['sport']} {p['game']} {p['title']} {p['chance']:.1%}" for p in s["parts"]))
    for n in doc["notes"]:
        print(n)
