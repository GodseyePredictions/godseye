"""Tiered cross-game Algo Picks, by tip window, and the moneyline & spread parlays (owner, 2 December 2026).

    "Issue Algo Picks but only Cross Game picks from the Algo. Make this a tiered approach. Also issue earlier games
    combined vs the later games combined. +150 +250 + 350 + 450 + 600 +1000."
    "Do the exact same for NHL games today."
    "I also want Money Line and Spread metrics added today do 3 for NBA and 3 for NHL. Then do 2 between NBA and NHL"

An Algo Pick joins what one sport's own algorithm has already issued, across games: its issued slips (each with the
chance the engine counted for it) and its listed moneylines and spreads that clear the sport's bar, at most one part
from a game. The chance is the parts' chances multiplied, because games do not affect each other. Nothing here rates a
leg, and odds never choose a part: the listed price only says which tier a pick sits in.

Tiers: +150, +250, +350, +450, +600, +1000. A tier's pick pays at least its label and less than the next label
(+1000 has no top). Each is the highest-chance set that lands there. Nothing under 5% is issued.

Three sets per sport: every game, the early games and the later games. The early games tip within an hour of the
night's first tip, and an early pick carries at least one game from before the hour is up (the owner's "5pm with a few
6pm games"); the later games tip an hour or more after the first ("6pm to 7pm and 8:30pm"). A game that tips exactly on
the hour may be on both.

Moneyline & spread parlays: each sport's most likely lines that clear its bar (cross/parlays.py LINES), one per game,
joined as its three longest sets of two to five legs; and two across the NBA and the NHL, which need a line that clears
in each.
"""
from datetime import datetime, timedelta, timezone

from cross import parlays as P

TIERS = [150, 250, 350, 450, 600, 1000]
EARLY_MINUTES = 60                 # early games: tips within this long of the first tip; later games: from then on
WINDOW_MINUTES = [60, 150]         # the strategy's windows: the first hour, the next 90 minutes, the rest of the night
LINE_SETS = 3                      # moneyline & spread parlays per sport
LINE_MAX_LEGS = 5
SCOPES = [("all", "All games"), ("early", "Early games"), ("late", "Later games")]


def _t(iso: str) -> datetime:
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(timezone.utc)


def tier_label(i: int) -> str:
    return f"+{TIERS[i]}" + (" and longer" if i == len(TIERS) - 1 else f" to +{TIERS[i + 1] - 1}")


def windows(games: list[dict]) -> dict:
    """{"first", "early_until", "windows": [{"key", "from_utc", "to_utc", "game_ids"}]} from every game of the night
    (started ones too, so the windows do not move once the first game is under way)."""
    if not games:
        return {"first": None, "early_until": None, "windows": []}
    first = min(_t(g["start_utc"]) for g in games)
    edges = [first] + [first + timedelta(minutes=m) for m in WINDOW_MINUTES] + [None]
    out = []
    for i in range(len(edges) - 1):
        lo, hi = edges[i], edges[i + 1]
        ids = [str(g["id"]) for g in sorted(games, key=lambda g: g["start_utc"]) if _t(g["start_utc"]) >= lo and (hi is None or _t(g["start_utc"]) < hi)]
        if ids:
            out.append({"key": f"w{i + 1}", "from_utc": lo.isoformat(timespec="seconds"),
                        "to_utc": hi.isoformat(timespec="seconds") if hi else None, "game_ids": ids})
    return {"first": first.isoformat(timespec="seconds"), "early_until": (first + timedelta(minutes=EARLY_MINUTES)).isoformat(timespec="seconds"),
            "windows": out}


def _best(parts: list[dict], lo: int, hi: int | None, anchors: list[dict] | None) -> dict | None:
    """The highest-chance set in the range. With `anchors`, the set must carry one of them."""
    if anchors is None:
        return P.search(parts, lo, hi)
    found = [f for f in (P.search(parts, lo, hi, keep=12, start=a) for a in anchors if a.get("price") is not None) if f]
    return max(found, key=lambda f: f["chance"]) if found else None


def _why_none(key: str, name: str, pool: list[dict], anchors: list[dict] | None, games: list[dict], cut: datetime, now: str | None) -> str:
    """Why a scope has no pick: its games are under way, too few are still to start, or too few of those have a part
    (a game whose slips were all built under relaxed rules, with no line that clears the bar, has none)."""
    have = {p["game"] for p in pool}
    if now is None:                                    # no clock given: a game with no part is taken as started
        return ("the early games are under way" if key == "early" and not anchors else
                f"a cross-game pick needs two games that have not started, and {name.lower()} has {len(have)}")
    in_scope = lambda t: key == "all" or (t <= cut if key == "early" else t >= cut)  # noqa: E731
    still = sorted((g for g in games if in_scope(_t(g["start_utc"])) and _t(g["start_utc"]) > _t(now)), key=lambda g: g["start_utc"])
    first_hour = [g for g in still if _t(g["start_utc"]) < cut]
    if key == "early" and not first_hour:
        return "the early games are under way"
    if len(still) < 2:
        return f"a cross-game pick needs two games that have not started, and {name.lower()} has {len(still)}"
    said = lambda gs: " and ".join(g["label"] for g in gs) + (" has" if len(gs) == 1 else " have")  # noqa: E731
    if key == "early" and not anchors:
        return f"an early pick carries a game from the first hour, and {said(first_hour)} no standing-rule slip or line that clears the bar"
    return ("a cross-game pick needs a standing-rule slip or a line that clears the bar in two games, and "
            f"{said([g for g in still if g['label'] not in have])} neither")


def algo_picks(sport: str, parts: list[dict], games: list[dict], date: str, now: str | None = None) -> tuple[list[dict], dict]:
    """The tiered cross-game picks of one sport, for every game, the early games and the later games.
    parts: the sport's live parts (issued slips and qualifying lines of games not yet started).
    now: the run's time. With it, a scope with no pick says whether its games have started or have no part."""
    w = windows(games)
    meta = {"tiers": TIERS, "labels": [tier_label(i) for i in range(len(TIERS))], **w,
            "games": [{"id": str(g["id"]), "label": g["label"], "start_utc": g["start_utc"]} for g in sorted(games, key=lambda g: g["start_utc"])],
            "scopes": []}
    slips = []
    if not w["first"]:
        return slips, meta
    cut = _t(w["early_until"])
    for key, name in SCOPES:
        if key == "all":
            pool, anchors = parts, None
        elif key == "early":
            pool = [p for p in parts if _t(p["start_utc"]) <= cut]
            anchors = [p for p in pool if _t(p["start_utc"]) < cut]
        else:
            pool, anchors = [p for p in parts if _t(p["start_utc"]) >= cut], None
        notes, live_games = [], sorted({p["game"] for p in pool})
        if len({p["game_id"] for p in pool}) < 2 or (anchors is not None and not anchors):
            notes.append(f"No new {name.lower()} picks: {_why_none(key, name, pool, anchors, games, cut, now)}.")
        else:
            for i, lo in enumerate(TIERS):
                hi = TIERS[i + 1] - 1 if i + 1 < len(TIERS) else None
                f = _best(pool, lo, hi, anchors)
                if not f:
                    notes.append(f"No {tier_label(i)} pick: no set of tonight's {sport} slips and lines from different games lands there.")
                elif f["chance"] < P.MIN_CHANCE:
                    notes.append(f"No {tier_label(i)} pick: the most likely set there is {f['chance']:.1%}, under the {P.MIN_CHANCE:.0%} a slip needs.")
                else:
                    how = (f"the highest-chance set of tonight's {sport} algorithm slips and game lines, one per game, priced {tier_label(i)}"
                           + ("; it carries a game from the first hour" if key == "early" else ""))
                    slips.append({**P.slip(f"{sport.lower()}-tier-{key}-{lo}", f"{sport} Algo Pick · {name} · +{lo}", f, how, date),
                                  "scope": key, "tier": lo, "sport": sport})
        meta["scopes"].append({"key": key, "title": name, "games": live_games, "notes": notes})
    return slips, meta


def line_sets(sport: str, lines: list[dict], date: str) -> tuple[list[dict], list[str]]:
    """The sport's moneyline & spread parlays: its most likely lines that clear the bar, one per game, as its three
    longest sets of two to five legs."""
    best = {}
    for p in lines:
        if p["sport"] == sport and (p["game_id"] not in best or p["chance"] > best[p["game_id"]]["chance"]):
            best[p["game_id"]] = p
    ranked = sorted(best.values(), key=lambda p: -p["chance"])[:LINE_MAX_LEGS]
    bar = P.LINES[sport]
    if len(ranked) < 2:
        have = f"only {ranked[0]['title']} ({ranked[0]['chance']:.0%}) does" if ranked else "none does"
        return [], [f"No {sport} moneyline & spread parlay: it needs a line that clears the {sport} bar ({bar['bar']:.0%}"
                    + (f", a plus puck line {bar['plus_spread_bar']:.0%}, both goalies confirmed" if sport == "NHL" else "")
                    + f") in two games, and {have}."]
    out, notes, short = [], [], 0
    sizes = list(range(2, len(ranked) + 1))[-LINE_SETS:]
    for k in sizes:
        sel = ranked[:k]
        chance, d = 1.0, 1.0
        for p in sel:
            chance *= p["chance"]
            d *= P.dec(p["price"])
        f = {"chance": round(chance, 5), "book_price": P.decimal_to_american(d), "parts": sorted(sel, key=lambda p: p["start_utc"])}
        if chance < P.MIN_CHANCE:
            notes.append(f"No {k}-leg {sport} moneyline & spread parlay: {chance:.1%} is under the {P.MIN_CHANCE:.0%} a slip needs.")
            continue
        if P.under_min_price(d):                                     # the k most likely lines stay the set: the price picks no leg
            short += 1
            notes.append(f"No {k}-leg {sport} moneyline & spread parlay: its listed prices multiply to {P.decimal_to_american(d):+d}, "
                         f"shorter than the {P.MIN_PRICE:+d} a slip needs.")
            continue
        out.append({**P.slip(f"{sport.lower()}-lines-{k}", f"{sport} moneyline & spread parlay · {k}-leg", f,
                             f"the {k} most likely {sport} moneylines and spreads that clear the {sport} bar, one per game; chosen by the algorithm's chance alone", date),
                    "sport": sport, "legs_n": k})
    if len(out) < LINE_SETS and not short:
        notes.append(f"{len(ranked)} {sport} line{'s' if len(ranked) != 1 else ''} clear{'' if len(ranked) != 1 else 's'} the bar tonight, "
                     f"so {len(out)} moneyline & spread parlay{'s are' if len(out) != 1 else ' is'} issued, not {LINE_SETS}.")
    elif short and len(sizes) < LINE_SETS:
        notes.append(f"{len(ranked)} {sport} line{'s' if len(ranked) != 1 else ''} clear{'' if len(ranked) != 1 else 's'} the bar tonight, "
                     f"enough for {len(sizes)} moneyline & spread parlay{'s' if len(sizes) != 1 else ''}, not {LINE_SETS}.")
    return out, notes


def cross_line_sets(lines: list[dict], date: str) -> tuple[list[dict], list[str]]:
    """Two moneyline & spread parlays across the NBA and the NHL: each sport's most likely line that clears, joined;
    and each sport's two most likely."""
    by = {}
    for sport in ("NBA", "NHL"):
        best = {}
        for p in lines:
            if p["sport"] == sport and (p["game_id"] not in best or p["chance"] > best[p["game_id"]]["chance"]):
                best[p["game_id"]] = p
        by[sport] = sorted(best.values(), key=lambda p: -p["chance"])
    if not by["NBA"] or not by["NHL"]:
        missing = " or ".join(s for s in ("NBA", "NHL") if not by[s])
        return [], [f"No NBA + NHL moneyline & spread parlay: it needs a line that clears the bar in each sport, and no {missing} line does tonight."]
    out, notes = [], []
    for k in (1, 2):
        if len(by["NBA"]) < k or len(by["NHL"]) < k:
            notes.append(f"No {2 * k}-leg NBA + NHL moneyline & spread parlay: it needs {k} lines that clear in each sport.")
            continue
        sel = by["NBA"][:k] + by["NHL"][:k]
        chance, d = 1.0, 1.0
        for p in sel:
            chance *= p["chance"]
            d *= P.dec(p["price"])
        if chance < P.MIN_CHANCE:
            continue
        if P.under_min_price(d):
            notes.append(f"No {2 * k}-leg NBA + NHL moneyline & spread parlay: its listed prices multiply to {P.decimal_to_american(d):+d}, "
                         f"shorter than the {P.MIN_PRICE:+d} a slip needs.")
            continue
        f = {"chance": round(chance, 5), "book_price": P.decimal_to_american(d), "parts": sorted(sel, key=lambda p: p["start_utc"])}
        out.append({**P.slip(f"cross-lines-{2 * k}", f"NBA + NHL moneyline & spread parlay · {2 * k}-leg", f,
                             f"each sport's {'most likely line' if k == 1 else 'two most likely lines'} that clear its own bar, joined", date), "legs_n": 2 * k})
    return out, notes
