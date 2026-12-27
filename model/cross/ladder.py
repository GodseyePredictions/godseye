"""The GodsEye Ladder Challenge: tonight's rung options (owner, 3 December 2026).

    "I want you to create the ladder challenge for tonight's NFL games. Have an option for NHL. Option for NBA.
     Make 2 options per sport. Publish it. Create a tab that says "GodsEye Ladder Challenge"."

The ladder is $100 to $50,000, one rung at a time. Every rung is a play that pays +100 to +200, the first rung is split
into two $50 slips, and money comes off on a fixed schedule (PLAN below; the page draws its tables from PLAN with
src/lib/ladder.ts). This module finds tonight's options for a rung: two for each sport, the first the algorithm's pick.

Nothing here rates a leg and no sport's code is imported. A play is made only of what a sport's own algorithm has
already issued, read from that sport's site output:

  - an exact-price play: one to four legs, each from a different game, all listed at one book. The legs are the legs on
    the sport's issued standing-rule slips, its game lines that clear its bar, and (NFL) the anytime TD board's singles
    that are not held. Games do not affect each other, so the chance is the legs' own chances multiplied, and a book pays
    a parlay across different games at the listed prices multiplied: the price shown is what the slip pays;
  - a same-game play, only when a sport has too few exact-price plays: a join of its issued slips and lines, at most one
    a game, with a same-game slip among them. Its price is the listed prices multiplied, and an app prices a same-game
    slip shorter (owner, 25 November 2026: a ladder slip that multiplied past +100 priced -225 in the app). So only a
    join that multiplies to +150 or longer is used, and the page says it is a rung only when the app shows +100 to +200.

A sport's pick is its highest-chance play in the range. Odds never make a pick: the price only keeps a rung inside the
range. Option 2 is the next-highest-chance play that shares no player with the pick.

When the feed carries no price for a sport's legs (the NFL, while DraftKings' rungs are read from ESPN), the range is
checked by the algorithm's chance instead: +100 breaks even at 50% and +200 at 33.3%. No price is shown for such a play.

Only games that have not started are used. An option locks at its first start and is kept as issued; until then every
run of the builder rebuilds it. Every option issued is recorded in the private cross-sport ledger. Results are never
written to the site file.

Refills (owner, 3 December 2026, after the 7:00 pm ET games had started: "Update cash out ladder challenge"). A locked
option cannot be placed any more, so once one of a sport's options has locked, the next run issues that sport's next two
options from its games still to start. A refill uses only games that start `refill_lead_min` or more after the run, so
there is time to place it. It keeps clear of the players on that night's locked options when a play in the range does;
when none does it may carry them, and the slip says so. Locked options stay in the ledger as issued; the page carries
the open options and the latest `show_locked` locked ones.
"""
import re
from datetime import datetime, timedelta

from common.odds_math import decimal_to_american, to_decimal
from cross.build import ET, NBA_NAMES, _book, _filled, _iso, _listed, _nfl_start, _utc

# The plan the page draws. Set by the owner on 25 November 2026 ("$100 ladder challenge ... to reach 50k", "SGPs that
# ring at say +100 - +150 or +200", "split $100 to two 50$ slips", "a cash out ladder plan").
PLAN = {
    "start": 100, "goal": 50_000,
    "band": [100, 200],            # a rung pays inside this listed price range
    "plan_price": 125,             # the price the rung-by-rung table is drawn at
    "split": 2,                    # the first rung is this many equal slips, in different games
    "stake_back_after_rung": 3,    # the starting stake comes off the ladder after this rung
    "bank_from_rung": 5,           # from this rung on, a share of every win is banked
    "bank_share": 0.2,
    "same_game_min": 150,          # a same-game play's listed prices must multiply to this or longer
}
SETTINGS = {
    "options": 2,                  # options per sport; the first is the algorithm's pick
    "next": 3,                     # plays listed after the options, "next in line"
    "max_legs": 4,                 # a rung is a single or a small parlay
    "window_hours": 24,            # a game must start within this long of the run
    "show_locked_hours": 12,       # a locked option stays on the page this long after its first start
    "show_locked": 2,              # locked options a sport shows beside its open ones: the latest issued
    "refill_lead_min": 15,         # a refill uses only games that start this many minutes or more after the run
    "why_lines": 3,                # lines of the engine's own breakdown carried with a leg
    # Owner, 15 December 2026: "Use nhl goal scorers for godseye ladder". On a date listed here a sport's options are
    # made only of its issued anytime goal scorer legs; no same-game join stands in. By date, on request.
    "scorers_only": {"NHL": ["2026-12-15", "2026-12-22", "2026-12-27"]},
    # Owner, 18 December 2026: "publish for Godseye Ladder challenge / Goal Scorer or Point getter". On a date listed here a
    # sport's options are made only of its issued anytime goal scorer and 1+ point legs; no same-game join stands in.
    # Owner, 26 December 2026: "Use Godseye ladder as a single or double for nhl points or goal scorer".
    "scorers_points": {"NHL": ["2026-12-18", "2026-12-26"]},
    # Owner, 26 December 2026: "Use NFL TD scorers as well". On a date listed here a sport's options are made only of its
    # anytime TD board's singles that are not held; no same-game join stands in.
    "td_scorers": {"NFL": ["2026-12-26", "2026-12-27"]},
    # Owner, 26 December 2026: "a single or double". On a date listed here a sport's play carries at most this many legs.
    "max_legs_by_date": {"NHL": {"2026-12-26": 2}, "NFL": {"2026-12-26": 2}},
    # Owner, 16 December 2026: "Gods Eye Ladder challenge options as well. ( GO DEEP )". On a date listed here the list of
    # plays next in line is this long instead of `next`. The two options a sport and every rule stay as they are.
    # Owner, 18 December 2026: "go deep on the ladder options and publish".
    # Owner, 20 December 2026: "Go deep and refresh the afternoon slate" (master session's reading, as on 16 December).
    "next_by_date": {"2026-12-16": 8, "2026-12-18": 8, "2026-12-20": 8},
}
SCORER = re.compile(r" anytime goal scorer$")
SCORER_NOTE = "Made on the owner's request from anytime goal scorers only: each option is the most likely listed scorer play in the range."
POINTS = re.compile(r" 1\+ points$")
TD = re.compile(r" anytime TD$")
TD_NOTE = "Made on the owner's request from anytime touchdown scorers only: each option is the most likely listed scorer play in the range."
SCORER_POINTS_NOTE = ("Made on the owner's request from anytime goal scorers and 1+ point getters only: each option is the most likely "
                      "listed play of those legs in the range.")
SPORTS = ("NFL", "NHL", "NBA")
LINE_MARKETS = {"ml", "spread", "total"}
TEST_SPORTS = {"NHL": "NHL slips are test slips: the NHL engine has not yet been checked against closing prices. Weigh that before putting a rung on one."}


def _who(label: str) -> str:
    """The player (or the team's line) a leg is on: 'Tye Kartye 1+ shots on goal' -> 'Tye Kartye'."""
    m = re.match(r"^(.*?) (?:\d+(?:\.\d+)?\+ .*|anytime (?:goal scorer|TD))$", label)
    return m.group(1) if m else label


def _leg(sport, game, game_id, start, label, p, price, book, who=None, mark=None, source=None, why=(), early=False, line=False, flag=""):
    why = [why] if isinstance(why, str) else list(why or [])
    return {"sport": sport, "game": game, "game_id": str(game_id), "start_utc": _iso(start), "label": label, "who": who or _who(label),
            "p": round(float(p), 5), "price": None if price is None else float(price), "book": book, "mark": mark or None, "from": source,
            "why": [str(x) for x in why if x][:SETTINGS["why_lines"]], "early": bool(early), "line": bool(line), "flag": flag or ""}


# ---------------------------------------------------------------- each sport's issued legs, in one shape
def nhl_legs(site: dict) -> list[dict]:
    """Every priced leg on the NHL's issued slips: each game's own slips, then the night's scorer and points slips. The
    lotto's legs are longshot rungs and are left out. A game line needs both starting goalies confirmed."""
    out, games = {}, {g["label"]: g for g in site.get("games", [])}

    def add(g, l, source):
        if l.get("price") is None or l.get("rung_verified") is False:
            return
        line = l.get("market") in LINE_MARKETS
        if line and not all(v.get("ok") for v in (g.get("goalies") or {}).values()):
            return
        out.setdefault((g["label"], l["label"]), _leg("NHL", g["label"], g["id"], _utc(g["start_utc"]), l["label"], l["prob"], l["price"], _book(l.get("book")),
                                                      mark=l.get("matchup"), source=source, why=l.get("why"), early=g.get("early", False), line=line))

    for g in games.values():
        for t in g.get("tickets", []):
            if not _filled(t):
                for l in t["legs"]:
                    add(g, l, t.get("title", t["kind"]))
    for t in site.get("multi", []):
        if t.get("kind") == "lotto":
            continue
        for l in t["legs"]:
            if l.get("game") in games:
                add(games[l["game"]], l, t.get("title") or t.get("label") or t["kind"])
    return list(out.values())


def nba_legs(site: dict) -> list[dict]:
    """Every priced leg on the NBA's issued standing-rule slips (a slip filled on request is left out), moneyline picks included."""
    out, book = {}, _book(site.get("book"))
    for g in site.get("games", []):
        label, start = f"{g['away']} @ {g['home']}", _utc(g["tip_utc"])
        for t in g.get("tickets", []):
            if _filled(t):
                continue
            for l in t["legs"]:
                if l.get("price") is None:
                    continue
                m = re.match(r"^matchup (strong|neutral|weak)", str(l.get("reason") or ""))
                out.setdefault((label, l["label"]), _leg("NBA", label, g["id"], start, l["label"], l["p"], l["price"], book, who=l.get("name"), mark=m.group(1) if m else None,
                                                         source=NBA_NAMES.get(t["type"], t["type"]), why=l.get("reason"), line=t["type"] == "moneyline"))
    return list(out.values())


def nfl_legs(today: dict) -> list[dict]:
    """The NFL day's legs: the anytime TD board's singles (a player held out of parlays is never offered) and the legs on
    its standing-rule slips. A leg must be a rung the book lists; its price is None when the feed carries none."""
    out = {}
    for g in today.get("games", []):
        start = _nfl_start(g)
        if not start:
            continue

        def add(label, p, listed, **kw):
            price, book = _listed(listed or "")
            if book:
                out.setdefault((g["game"], label), _leg("NFL", g["game"], g["game_id"], start, label, p, price, book, **kw))

        for s in (g.get("atd") or {}).get("singles") or []:
            flag = str(s.get("flag") or "")
            if not flag.startswith("held"):
                add(f"{s['name']} anytime TD", s["p"], s.get("listed"), who=s["name"], mark=s.get("mark"), source="Anytime TD board", why=s.get("why"), flag=flag)
        for group in ("sgps", "hybrids", "rush"):
            for s in g.get(group) or []:
                if s.get("relaxed"):
                    continue
                for l in s["legs"]:
                    if not l.get("fill"):
                        add(l["text"], l["p"], l.get("listed"), source=s["title"], why=l.get("why"))
    return list(out.values())


LEGS = {"NFL": nfl_legs, "NHL": nhl_legs, "NBA": nba_legs}


# ---------------------------------------------------------------- the plays
def in_band(price_decimal: float, plan: dict = PLAN) -> bool:
    return to_decimal(plan["band"][0]) - 1e-9 <= price_decimal <= to_decimal(plan["band"][1]) + 1e-9


def chance_band(plan: dict = PLAN) -> tuple[float, float]:
    """The chances at which the band's two prices break even: (33.3%, 50%) for +100 to +200."""
    return 1 / to_decimal(plan["band"][1]), 1 / to_decimal(plan["band"][0])


def best_exact(legs: list[dict], banned: set = frozenset(), c: dict = SETTINGS, plan: dict = PLAN) -> dict | None:
    """The highest-chance exact-price play: one to `max_legs` legs, each from a different game, all listed at one book,
    whose listed prices multiplied land in the band. Legs with no listed price are searched apart, by the band's
    break-even chances. `banned`: players a play may not carry. Ties go to the play with fewer legs."""
    lo_p, hi_p = chance_band(plan)
    hi_d = to_decimal(plan["band"][1]) * (1 + 1e-9)
    best = None

    def better(chance, sel):
        if best is None or abs(chance - best[0]) > 1e-12:
            return best is None or chance > best[0]
        if len(sel) != len(best[2]):
            return len(sel) < len(best[2])
        return sorted(l["label"] for l in sel) < sorted(l["label"] for l in best[2])

    pools = {}
    for l in legs:
        if l["who"] not in banned:
            pools.setdefault((l["book"], l["price"] is not None), {}).setdefault(l["game_id"], []).append(l)
    for (_, priced), by_game in sorted(pools.items(), key=lambda kv: (str(kv[0][0]), not kv[0][1])):
        groups = sorted((sorted(v, key=lambda l: (-l["p"], l["label"])) for v in by_game.values()), key=lambda v: (-v[0]["p"], v[0]["label"]))

        def walk(i, chance, d, sel):
            nonlocal best
            if sel and (in_band(d, plan) if priced else lo_p - 1e-9 <= chance <= hi_p + 1e-9) and better(chance, sel):
                best = (chance, d if priced else None, tuple(sel))
            if len(sel) == c["max_legs"]:
                return
            for j in range(i, len(groups)):
                for l in groups[j]:
                    nc = chance * l["p"]
                    if (best is not None and nc < best[0] - 1e-12) or (not priced and nc < lo_p - 1e-9):
                        continue                    # more legs only lower the chance: this branch cannot beat the best
                    nd = d * to_decimal(l["price"]) if priced else d
                    if priced and nd > hi_d:
                        continue
                    walk(j + 1, nc, nd, sel + [l])

        walk(0, 1.0, 1.0, [])
    if best is None:
        return None
    chance, d, sel = best
    # prices multiplied can land a hair under the band's edge (2.0 as 1.9999999999999998), which would read -100 for +100
    return {"exact": True, "priced": d is not None, "chance": chance, "price": decimal_to_american(round(d, 9)) if d is not None else None,
            "legs": sorted(sel, key=lambda l: (l["start_utc"], l["label"])), "parts": []}


def _part_name(p: dict) -> str:
    return p["legs"][0]["label"] if len(p["legs"]) == 1 else f"{p['game']} {p['title']}"


def best_same_game(parts: list[dict], banned: set = frozenset(), plan: dict = PLAN) -> dict | None:
    """The highest-chance join of a sport's issued slips and lines, at most one a game and all at one book, that carries a
    same-game slip and whose listed prices multiply to `same_game_min` or longer."""
    from cross import parlays as P
    pool = [p for p in parts if p.get("price") is not None and len(p.get("books") or []) == 1 and not ({_who(l["label"]) for l in p["legs"]} & banned)]
    best = None
    for book in sorted({p["books"][0] for p in pool}):
        at_book = [p for p in pool if p["books"][0] == book]
        for start in (p for p in at_book if len(p["legs"]) > 1):
            f = P.search(at_book, plan["same_game_min"], None, min_parts=1, start=start)
            if f and (best is None or f["chance"] > best["chance"] + 1e-12
                      or (abs(f["chance"] - best["chance"]) <= 1e-12 and sorted(map(_part_name, f["parts"])) < sorted(map(_part_name, best["parts"])))):
                best = f
    if best is None:
        return None
    parts = sorted(best["parts"], key=lambda p: (p["start_utc"], p["game"]))
    legs = [_leg(p["sport"], p["game"], p["game_id"], _utc(p["start_utc"]), l["label"], l["p"], l["price"], l.get("book"), source=p["title"], early=p.get("early", False),
                 line=p["kind"] == "line") for p in parts for l in p["legs"]]
    return {"exact": False, "priced": True, "chance": best["chance"], "price": best["book_price"], "legs": legs,
            "parts": [{"title": _part_name(p), "game": p["game"], "chance": p["chance"], "price": p["price"], "legs": len(p["legs"])} for p in parts]}


def _title(play: dict) -> str:
    if not play["exact"]:
        return " + ".join(p["title"] for p in play["parts"])
    n = len(play["legs"])
    return play["legs"][0]["label"] if n == 1 else f"{n}-leg parlay across {n} games"


def _american(a: int) -> str:
    return f"+{a}" if a > 0 else f"−{abs(a)}"


def _note(play: dict, plan: dict = PLAN) -> str:
    lo, hi = (_american(x) for x in plan["band"])
    legs, book = play["legs"], play["legs"][0]["book"] or "the book"
    flags = [f"{l['who']}: {l['flag']}." for l in legs if l.get("flag")]
    if not play["exact"]:
        return (f"A join of same-game slips: {_american(play['price'])} is the listed prices multiplied, and an app prices a same-game slip shorter. "
                f"It is a rung only if your app shows {lo} to {hi}.")
    if not play["priced"]:
        what = "A straight single" if len(legs) == 1 else f"Legs from {len(legs)} different games"
        return " ".join([f"{what}. {book} lists it; no price is in today's feed, so it is a rung only if your app shows {lo} to {hi}."] + flags)
    if len(legs) == 1:
        return " ".join([f"A straight single at {book}: the listed price is exact."] + flags)
    return " ".join([f"Legs from {len(legs)} different games at {book}: the book pays the listed prices multiplied, so the price is exact."] + flags)


def _option(sport: str, slot: int, play: dict, date: str, made: str, pick: bool) -> dict:
    legs = play["legs"]
    kind = "same_game" if not play["exact"] else "single" if len(legs) == 1 else "parlay"
    return {"id": f"{date}-ladder-{sport.lower()}-{slot}", "sport": sport, "date": date, "slot": slot, "pick": pick, "kind": kind, "title": _title(play),
            "chance": round(play["chance"], 5), "miss": round(1 - play["chance"], 5), "price": play["price"], "priced": play["priced"], "exact": play["exact"],
            "book": legs[0]["book"], "start_utc": min(l["start_utc"] for l in legs), "games": sorted({l["game"] for l in legs}, key=lambda g: (min(l["start_utc"] for l in legs if l["game"] == g), g)),
            "early": any(l["early"] for l in legs), "who": sorted({l["who"] for l in legs}), "note": _note(play), "parts": play["parts"], "made_at": made,
            "legs": [{k: l[k] for k in ("label", "p", "price", "book", "game", "start_utc", "mark", "from", "why", "early")} for l in legs]}


def sport_options(sport: str, legs: list[dict], parts: list[dict], held: dict, date: str, made: str, c: dict = SETTINGS, plan: dict = PLAN) -> tuple[list[dict], list[dict], list[str]]:
    """(options, next in line, notes) for one sport. `legs` and `parts` are from games that have not started; `held` is
    {slot: option} for the options already locked today, which keep their slots. The sport's open options take the
    lowest slots no locked option holds: with nothing locked they are slots 1 and 2, and once an option has locked the
    sport is refilled with its next two. The first open option is the algorithm's pick."""
    notes, options, banned = [], dict(held), set()
    was_locked = {w for o in held.values() for w in o.get("who", [])}
    lo, hi = (_american(x) for x in plan["band"])
    open_slots = [s for s in range(1, len(held) + c["options"] + 1) if s not in held][:c["options"]]

    def find(may_share=True):
        # a refill keeps clear of the players on tonight's locked options when it can; when no play in the range does, an option may carry them, and says so
        for ban in ([banned | was_locked, banned] if was_locked and may_share else [banned | was_locked]):
            play = best_exact(legs, ban, c, plan) or best_same_game(parts, ban, plan)
            if play:
                return play
        return None

    for slot in open_slots:
        play = find()
        if not play:
            break
        options[slot] = _option(sport, slot, play, date, made, pick=slot == open_slots[0])
        again = sorted(set(options[slot]["who"]) & was_locked)
        if again:
            options[slot]["shares_locked"] = again
            options[slot]["note"] += (f" No play in the range keeps clear of tonight's locked {sport} options. This one carries {', '.join(again)} from a locked option, "
                                      f"so it does not go beside that slip.")
        banned |= set(options[slot]["who"])
    fresh = [options[s] for s in open_slots if s in options]
    after = []
    while len(after) < c["next"] and len(fresh) == c["options"]:
        play = find(may_share=False)                 # the next in line carry no note, so they never share a player with a locked option
        if not play:
            break
        after.append({"title": _title(play), "chance": round(play["chance"], 5), "price": play["price"], "priced": play["priced"], "exact": play["exact"],
                      "legs": [l["label"] for l in play["legs"]] if play["exact"] else [], "book": play["legs"][0]["book"]})
        banned |= {l["who"] for l in play["legs"]}
    out = [options[k] for k in sorted(options)]
    if not legs and not parts and not held:
        return out, after, [f"No {sport} game tonight that has not started."]
    if not fresh and not held:
        notes.append(f"No {sport} option tonight: no single, parlay across different games or join of its slips lands in the {lo} to {hi} range.")
    elif not fresh and (legs or parts):
        notes.append(f"No new {sport} option from the games still to start: no single, parlay across different games or join of its slips lands in the {lo} to {hi} range.")
    elif len(fresh) == 1:
        notes.append(f"One {'new ' if held else ''}{sport} option{'' if held else ' tonight'}: no other play in the range shares no player with it.")
    if held and fresh:
        clear = not any(o.get("shares_locked") for o in fresh)
        notes.append(f"Tonight's earlier {sport} option{'s' if len(held) > 1 else ''} locked when {'their' if len(held) > 1 else 'its'} first game started. "
                     f"{'These are' if len(fresh) > 1 else 'This is'} the next from the games still to start"
                     + (", sharing no player with a locked option." if clear else ". A slip that shares a player or line with a locked option says so: it does not go beside that one."))
    if any(not o["priced"] for o in fresh):
        lo_p, hi_p = chance_band(plan)
        notes.append(f"No {sport} price is in today's feed, so the range is checked by the algorithm's chance: a slip that pays {lo} breaks even at {hi_p:.0%} "
                     f"and one that pays {hi} at {lo_p:.1%}. Each option is a rung only when your app shows {lo} to {hi}.")
        over = [l for l in legs if l["price"] is None and l["p"] > hi_p and l["from"] == "Anytime TD board"]
        if over:
            top = max(over, key=lambda l: l["p"])
            notes.append(f"{top['label']} ({top['p']:.1%}{', ' + top['flag'] if top['flag'] else ''}) sits above that range by the algorithm's chance, "
                         f"so a book would normally price it shorter than {lo}: it is a rung only if your app lists it at {lo} or longer.")
    if any(not o["exact"] for o in fresh):
        notes.append(f"No {sport} single or parlay across different games reaches {lo} tonight from the legs on its slips, so these options join its same-game slips. "
                     f"Only joins whose listed prices multiply to {_american(plan['same_game_min'])} or longer are used, because an app prices a same-game slip shorter than its legs multiplied.")
    if len(fresh) > 1 and len({g for o in fresh for g in o["games"]}) == 1:
        notes.append(f"Both options are in {fresh[0]['games'][0]}: a split rung needs its second slip from another game.")
    if sport in TEST_SPORTS and out:
        notes.append(TEST_SPORTS[sport])
    if any(o["early"] for o in fresh):
        notes.append(f"Built on the {sport} early card: goalies and lines were not all confirmed. These options are rebuilt after they are, until the first game starts.")
    return out, after, notes


def build(sources: dict, now: datetime, ledger: dict, slip_parts: list[dict] = (), line_parts: list[dict] = (), c: dict = SETTINGS, plan: dict = PLAN) -> dict:
    """Tonight's rung options for every sport, for the site file's `ladder`. Reads each sport's site output; `slip_parts`
    and `line_parts` are the cross builder's open parts (build.open_parts). Updates `ledger["ladder"]` in place: a locked
    option stays as issued, an option that has not locked is replaced by this run's, and a sport with a locked option
    is refilled from its games still to start."""
    import json
    from pathlib import Path

    made, date = _iso(now), now.astimezone(ET).date().isoformat()
    opens = lambda t: now < _utc(t) <= now + timedelta(hours=c["window_hours"])                                       # noqa: E731
    lead = now + timedelta(minutes=c["refill_lead_min"])
    locked = [o for o in ledger.get("ladder", []) if _utc(o["start_utc"]) <= now]
    shown = [{**o, "locked": True} for o in locked if now - _utc(o["start_utc"]) <= timedelta(hours=c["show_locked_hours"])]
    sports, issued = [], []
    for sport in SPORTS:
        path = Path(sources[sport]) if sources.get(sport) else None
        legs = [l for l in LEGS[sport](json.loads(path.read_text())) if opens(l["start_utc"])] if path and path.exists() else []
        legs += [_leg(sport, p["game"], p["game_id"], _utc(p["start_utc"]), l["label"], l["p"], l["price"], l.get("book"), source="Game line", line=True)
                 for p in line_parts if p["sport"] == sport for l in p["legs"] if (p["game"], l["label"]) not in {(x["game"], x["label"]) for x in legs}]
        parts = [p for p in list(slip_parts) + list(line_parts) if p["sport"] == sport and not (p["kind"] == "slip" and p["title"] == "Moneyline")]
        held = {o["slot"]: o for o in shown if o["sport"] == sport and o["date"] == date}
        scorers = date in (c.get("scorers_only") or {}).get(sport, [])
        points = not scorers and date in (c.get("scorers_points") or {}).get(sport, [])
        c_day = {**c, "next": (c.get("next_by_date") or {}).get(date, c["next"]),
                 "max_legs": ((c.get("max_legs_by_date") or {}).get(sport) or {}).get(date, c["max_legs"])}
        tds = date in (c.get("td_scorers") or {}).get(sport, [])
        if tds:                  # on request: anytime TD legs only, and no same-game join in their place
            legs, parts = [l for l in legs if TD.search(l["label"])], []
        if scorers:              # on request: anytime goal scorer legs only, and no same-game join in their place
            legs, parts = [l for l in legs if SCORER.search(l["label"])], []
        if points:               # on request: anytime goal scorer and 1+ point legs only, and no same-game join in their place
            legs, parts = [l for l in legs if SCORER.search(l["label"]) or POINTS.search(l["label"])], []
        games = sorted({l["game"] for l in legs}, key=lambda g: (min(l["start_utc"] for l in legs if l["game"] == g), g))
        if held:                 # a refill: only games far enough off that there is time to place it
            legs, parts = [l for l in legs if _utc(l["start_utc"]) >= lead], [p for p in parts if _utc(p["start_utc"]) >= lead]
        options, after, notes = sport_options(sport, legs, parts, held, date, made, c_day, plan)
        if scorers:
            notes = [SCORER_NOTE] + notes
        if points:
            notes = [SCORER_POINTS_NOTE] + notes
        if tds:
            notes = [TD_NOTE] + notes
        if c_day["max_legs"] != c["max_legs"]:
            notes = notes + [f"On the owner's request each option today is a single or a play of at most {c_day['max_legs']} legs."]
        issued += [o for o in options if not o.get("locked")]
        options = sorted([o for o in options if not o.get("locked")] + [o for o in options if o.get("locked")][-c["show_locked"]:], key=lambda o: o["slot"])
        if not options:          # nothing for today yet: last night's locked options stay up until they age out
            options = sorted((o for o in shown if o["sport"] == sport), key=lambda o: (o["date"], o["slot"]))[-c["options"]:]
            if options:      # the notes on a night with nothing to build do not describe them; a test sport's note still does
                notes = [TEST_SPORTS[sport]] if sport in TEST_SPORTS else []
        sports.append({"sport": sport, "games": games, "options": [{k: v for k, v in o.items() if k != "who"} for o in options], "next": after, "notes": notes})
    ledger["ladder"] = locked + issued
    # The page heads the options with one day. After midnight ET, until a sport issues an option for the new day, every
    # option shown is last night's, so the day is theirs.
    days = {o["date"] for s in sports for o in s["options"]}
    return {"date": date if date in days or not days else max(days), "made_at": made, "plan": plan, "sports": sports}
