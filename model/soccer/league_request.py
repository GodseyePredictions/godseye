"""The owner's league-day request of 11 December 2026 (relayed by the master session), for the five leagues' matches
of 12 December:

  "Let's run the algo for all EPL Bundesliga La Liga Ligue 1 Serie A games tomorrow / SGPs ( shots on goal - team
  goals - team shots - team corners - double chance - money line - BTTS - total match goals ) / SGPs across multi
  matches / Money line parlays across multi leagues or multi matches / Double chance / Whatever isn't built build it.
  Optimize soccer parlays tomorrow."

Built here, for the dates in `slips.league_request.dates`:
- One same-game slip per match (`req_sgp`): the highest-chance set of `legs` legs (else `fallback_legs`) from different
  markets in `markets`, at one book. Every leg clears the engine's 70% leg floor; a weak-marked player is never a leg;
  a leg whose every simulated hit is also a hit of another leg on the slip adds nothing and is barred (a side's
  moneyline with its double chance, both teams to score with over 1.5 goals). The chance is counted from the match's
  own simulations.
- Same-game slips across matches (`req_x2` ...): the two, three and four matches whose slips rate highest at one book,
  joined. Matches multiply.
- Moneyline and double chance parlays (`req_ml2` ..., `req_dc2` ...): the side the simulation rates likeliest in each
  match, at the market's bar (`bars`), most likely first, one a match, at one book. A size no book reaches is named,
  never built by relaxing a bar.
Nothing under `min_chance`. "Optimize" is read as the highest chance for each shape: a price never chooses a leg; it
only confirms the line is listed and says what a slip pays. Team shots are rated by the simulation but no book in the
feed lists them, so they are on no slip and the day says so.
"""
from itertools import combinations, product

import numpy as np

from common.odds_math import to_decimal
from soccer import min_price
from soccer.correlation import slip_chance

MARKET_NAMES = {"sot": "player shots on target", "team_goals": "team goals", "team_shots": "team shots", "team_corners": "team corners",
                "double_chance": "double chance", "ml": "moneyline", "btts": "both teams to score", "total_goals": "total match goals"}


def _ok(l: dict, floor: float) -> bool:
    return l["p"] >= floor and l.get("mark") != "weak"


def place(l: dict, club_places: bool) -> str:
    """The slip place a leg takes: its market, or with `club_places` each club's team goals and team corners apart."""
    if club_places and l["market"] in ("team_goals", "team_corners"):
        return f"{l['market']}:{l['side'].split('_')[0]}"
    return l["market"]


def candidates(game: dict, book: str, floor: float, markets: list[str], club_places: bool = False) -> dict[str, list[dict]]:
    """{place: legs} for one match at one book: every listed leg the simulation gives `floor` or better."""
    pool = [l for l in game.get("pool", []) if l["market"] == "sot"]
    pool += [l for l in game.get("match_legs", []) if l["market"] in ("ml", "double_chance", "total_goals")]
    pool += game.get("btts_legs", []) + game.get("team_legs", [])
    out = {}
    for l in pool:
        if l["book"] == book and l["market"] in markets and _ok(l, floor):
            out.setdefault(place(l, club_places), []).append(l)
    return out


def _on(l: dict) -> np.ndarray:
    return l["active"] if l.get("active") is not None else np.ones(len(l["hits"]), bool)


def redundant(a: dict, b: dict) -> bool:
    """True when one leg hits in every simulated match the other hits (among matches where both legs stand): the
    first adds nothing to the slip's chance."""
    both = _on(a) & _on(b)
    if not both.any():
        return False
    ha, hb = a["hits"][both], b["hits"][both]
    return bool(not (hb & ~ha).any() or not (ha & ~hb).any())


def best_set(cands: dict[str, list[dict]], size: int, per_market: int = 4, minp: float | None = None, fell: list | None = None) -> dict | None:
    """The `size` legs from different markets with the highest chance counted together, no two redundant and no two on
    one player. With a minimum price `minp` (`min_price.py`), among the sets that reach it; the likeliest set that falls
    short goes in `fell`."""
    top = {m: sorted(v, key=lambda l: -l["p"])[:per_market] for m, v in cands.items() if v}
    best, best_p = None, -1.0
    short, short_p = None, -1.0
    for mks in combinations(sorted(top), size):
        for legs in product(*(top[m] for m in mks)):
            players = [l["player_id"] for l in legs if l.get("player_id")]
            if len(set(players)) < len(players):
                continue
            if any(redundant(a, b) for a, b in combinations(legs, 2)):
                continue
            p = slip_chance(list(legs))
            if minp is not None and not min_price.reaches(list(legs), minp):
                if p > short_p:
                    short, short_p = list(legs), p
                continue
            if p > best_p:
                best, best_p = list(legs), p
    if minp is not None and fell is not None and short is not None and best is None:
        fell.append({"chance": short_p, "price_decimal": min_price.price(short)})
    return None if best is None else {"legs": best, "chance": best_p}


def price_of(legs: list[dict]) -> float | None:
    """The legs' listed prices multiplied; None when a leg's price cannot be tied to its side (price in app)."""
    if any(l.get("price") is None for l in legs):
        return None
    d = 1.0
    for l in legs:
        d *= to_decimal(l["price"])
    return round(d, 3)


def untested_notes(legs: list[dict], checks: dict, league: str | None = None) -> list[str]:
    """What each market on the slip that has not passed the engine's backtest check says (master session's rule)."""
    out = []
    for mk in sorted({l["market"] for l in legs}):
        c = checks.get(mk)
        if not c:
            continue
        failed = c.get("failed_leagues")
        if failed is not None and league is not None and league not in failed:
            continue
        out.append(c["note"])
    return out


def _tag(legs: list[dict], game: dict) -> list[dict]:
    return [l | {"match": game["label"], "lineup_confirmed": bool(game.get("lineups_confirmed")), "league": game.get("league")} for l in legs]


def match_slip(game: dict, cfg, checks: dict) -> tuple[dict | None, str | None]:
    """One match's slip asked for by the owner, or (None, why not)."""
    spec = cfg["slips"]["league_request"]
    floor = cfg["props"]["floor"]["default"]
    books = cfg["slips"]["book_priority"]
    sg, fell = min_price.setting(cfg, same_game=True), []
    for size in (spec["legs"], spec["fallback_legs"]):
        found = []
        for book in books:
            got = best_set(candidates(game, book, floor, spec["markets"], spec.get("club_places", False)), size, minp=sg, fell=fell)
            if got:
                found.append((got["chance"], -books.index(book), book, got))
        if found:
            _, _, book, got = max(found, key=lambda x: (x[0], x[1]))
            legs = _tag(got["legs"], game)
            how = [spec["how"].format(size=size, floor=floor)]
            if spec.get("club_places"):
                how.append("Each club's team goals and team corners count as places of their own.")
            if size < spec["legs"]:
                how.append(f"No book lists {spec['legs']} legs from different markets that clear the floor here, so this slip has {size}.")
            if any(l.get("price") is None for l in legs):
                how.append("A leg reads \"price in app\": the feed lists the line but does not say which of its two prices is which side, so no price is shown for the slip.")
            how += untested_notes(legs, checks, game.get("league"))
            return {"kind": "req_sgp", "title": f"{size}-leg same-game slip (asked for)", "legs": legs, "chance": got["chance"], "size": size, "book": book,
                    "price_decimal": price_of(legs), "how_chosen": " ".join(how), "relaxed": False, "early": not game.get("lineups_confirmed")}, None
    if fell:                                                           # a minimum price is on and no set reaches it
        top = max(fell, key=lambda f: f["chance"])
        return None, f"{game['label']}: " + min_price.short("same-game slip asked for", sg, top["chance"], top["price_decimal"])
    have = {b: sorted({m.split(":")[0] for m in candidates(game, b, floor, spec["markets"])}) for b in books}
    said = "; ".join(f"{cfg['slips']['book_names'].get(b, b)}: {', '.join(MARKET_NAMES[m] for m in v) or 'none'}" for b, v in have.items())
    unit = "places" if spec.get("club_places") else "markets"
    return None, f"{game['label']}: no same-game slip asked for: fewer than {spec['fallback_legs']} {unit} have a listed leg that clears the {floor:.0%} floor at one book (markets that clear: {said})."


def across(slips: list[tuple[dict, dict]], cfg, checks: dict) -> tuple[list[dict], list[str]]:
    """The 2, 3 and 4 matches whose same-game slips rate highest at one book, joined."""
    spec = cfg["slips"]["league_request"]
    bar = spec["min_chance"]
    out, notes = [], []
    mp = min_price.setting(cfg)
    for n in spec["across_sizes"]:
        best, fell = None, None
        for book in cfg["slips"]["book_priority"]:
            at = [(t, g) for t, g in slips if t["book"] == book]
            mine = sorted(at, key=lambda x: -x[0]["chance"])[:n]
            if len(mine) < n:
                continue
            if mp is not None and not min_price.reaches([l for t, _ in mine for l in t["legs"]], mp):     # a minimum price is on
                ch0 = float(np.prod([t["chance"] for t, _ in mine]))
                if fell is None or ch0 > fell[0]:
                    fell = (ch0, min_price.price([l for t, _ in mine for l in t["legs"]]))
                got = min_price.pick([[{"chance": t["chance"], "legs": t["legs"], "i": i}] for i, (t, _) in enumerate(at)], n, mp)
                if not got:
                    continue
                mine = sorted([at[x["i"]] for x in got], key=lambda x: -x[0]["chance"])
            ch = float(np.prod([t["chance"] for t, _ in mine]))
            if best is None or ch > best[0]:
                best = (ch, book, mine)
        if best is None and fell is not None:
            notes.append(min_price.short(f"Same-game slips across {n} matches", mp, *fell))
            continue
        if best is None:
            notes.append(f"Same-game slips across {n} matches: not issued, fewer than {n} matches have a same-game slip at one book.")
            continue
        ch, book, mine = best
        if ch < bar:
            notes.append(f"Same-game slips across {n} matches: not issued, the best joins to {ch:.1%}, under {bar:.0%}.")
            continue
        legs = [l for t, _ in mine for l in t["legs"]]
        how = [f"Made on the owner's request: the {n} matches whose same-game slips (asked for) rate highest at {cfg['slips']['book_names'].get(book, book)}, joined. "
               "Each match's legs are counted together from its simulations; the matches' chances multiply."]
        if any(l.get("price") is None for l in legs):
            how.append("A leg reads \"price in app\", so no price is shown for the slip.")
        if mp is not None:
            how.append(f"Among the sets that pay {min_price.american(mp)} or longer at their listed prices multiplied, the likeliest.")
        how += sorted({x for t, g in mine for x in untested_notes(t["legs"], checks, g.get("league"))})
        out.append({"kind": f"req_x{n}", "title": f"Same-game slips across {n} matches", "legs": legs, "chance": ch, "size": len(legs), "book": book,
                    "price_decimal": price_of(legs), "games": [g["label"] for _, g in mine], "how_chosen": " ".join(how), "relaxed": False})
    return out, notes


SIDES = {"ml": ("home", "draw", "away"), "double_chance": ("1X", "X2", "12")}


def favoured(game: dict, market: str) -> list[dict]:
    """The side the simulation rates likeliest in one market, as listed at each book (one leg a book)."""
    legs = [l for l in game.get("match_legs", []) if l["market"] == market]
    if not legs:
        return []
    side = max(SIDES[market], key=lambda s: max([l["p"] for l in legs if l["side"] == s], default=-1.0))
    return [l for l in legs if l["side"] == side]


def side_parlays(games: list[dict], cfg, market: str, checks: dict) -> tuple[list[dict], list[str]]:
    """Moneyline or double chance parlays: one leg a match, the simulation's likeliest side at the market's bar, most
    likely first, at one book."""
    spec = cfg["slips"]["league_request"]
    bar, floor, short = spec["bars"][market], cfg["props"]["floor"]["default"], {"ml": "ml", "double_chance": "dc"}[market]
    name = {"ml": "Moneyline", "double_chance": "Double chance"}[market]
    books = cfg["slips"]["book_priority"]
    by_book = {b: [] for b in books}
    for g in games:
        for l in favoured(g, market):
            if l["p"] >= bar and l.get("price") is not None and l["book"] in by_book:
                by_book[l["book"]].append(_tag([l], g)[0])
    out, notes = [], []
    mp = min_price.setting(cfg)
    for n in spec["side_sizes"]:
        best, fell = None, None
        for b in books:
            mine = sorted(by_book[b], key=lambda l: -l["p"])[:n]
            if len(mine) < n:
                continue
            if mp is not None and not min_price.reaches(mine, mp):     # a minimum price is on: the likeliest set that reaches it
                ch0 = float(np.prod([l["p"] for l in mine]))
                if fell is None or ch0 > fell[0]:
                    fell = (ch0, min_price.price(mine))
                got = min_price.pick([[l] for l in by_book[b]], n, mp)
                if not got:
                    continue
                mine = sorted(got, key=lambda l: -l["p"])
            ch = float(np.prod([l["p"] for l in mine]))
            if best is None or ch > best[0]:
                best = (ch, b, mine)
        if best is None and fell is not None:
            notes.append(min_price.short(f"{name} parlay of {n}", mp, *fell))
            continue
        if best is None:
            most = max((len(v) for v in by_book.values()), default=0)
            notes.append(f"{name} parlay of {n}: not issued, only {most} matches have their likeliest {name.lower()} side at {bar:.0%} or better listed at one book; the bar is not lowered to reach a size.")
            continue
        ch, b, mine = best
        if ch < spec["min_chance"]:
            notes.append(f"{name} parlay of {n}: not issued, {ch:.1%}, under {spec['min_chance']:.0%}.")
            continue
        legs = [l | {"bar_cleared": "the 70% leg floor" if l["p"] >= floor else f"the {bar:.0%} result bar"} for l in mine]
        for l in legs:
            l["breakdown"] = list(l.get("breakdown", [])) + [f"Clears {l['bar_cleared']}."]
        how = [f"Made on the owner's request: in each match the {name.lower()} side the simulation rates likeliest, at {bar:.0%} or better, the {n} most likely across the day's leagues, "
               f"one a match, at {cfg['slips']['book_names'].get(b, b)}. Each leg says which bar it clears. One leg a match, so the chances multiply."]
        if mp is not None:
            how.append(f"Among the sets that pay {min_price.american(mp)} or longer at their listed prices multiplied, the likeliest.")
        how += sorted({x for l in legs for x in untested_notes([l], checks, l.get("league"))})
        out.append({"kind": f"req_{short}{n}", "title": f"{name} parlay: {n} matches", "legs": legs, "chance": ch, "size": n, "book": b,
                    "price_decimal": price_of(legs), "games": [l["match"] for l in legs], "how_chosen": " ".join(how), "relaxed": False})
    return out, notes


def _priced(l: dict) -> bool:
    price = l.get("price")
    return price is not None and price == price and price != 0


def lock_pool(g: dict, markets: list[str]) -> list[dict]:
    pool = [l for l in g.get("pool", []) if l["market"] == "sot"]
    pool += [l for l in g.get("match_legs", []) if l["market"] in ("ml", "double_chance", "total_goals")]
    pool += g.get("btts_legs", []) + g.get("team_legs", [])
    return [l for l in pool if l["market"] in markets and l.get("mark") != "weak"]


def locks(games: list[dict], cfg, checks: dict) -> tuple[dict, list[dict], list[str]]:
    """Algo Locks on the league day (owner, 11 December 2026: "Algo locks as well"), by the rule of 8 December:
    a listed leg the simulation gives `locks.min_prob` or better at a listed price of `locks.min_price` or longer,
    over the owner's markets that carry a price. The price takes no part in the chance and chooses no leg; it only
    keeps very short legs off. The parlay joins each match's surest lock at one book. Returns (board, slips, notes)."""
    lk = cfg["slips"]["europe_request"]["locks"]
    spec = cfg["slips"]["league_request"]
    books, names, bar = cfg["slips"]["book_priority"], cfg["slips"]["book_names"], spec["min_chance"]
    p_min, floor, need = lk["min_prob"], lk["min_price"], lk["parlay_min_legs"]
    longer = lambda price: to_decimal(price) >= to_decimal(floor) - 1e-9
    key = lambda g, l: (g["label"], l["market"], l.get("side"), l.get("line"), l.get("player_id"), l.get("rung"))
    found, short, unpriced = {}, set(), set()
    for g in games:
        for l in lock_pool(g, spec["markets"]):
            if l["p"] < p_min:
                continue
            if not _priced(l):
                unpriced.add(key(g, l))
            elif longer(l["price"]):
                found.setdefault(key(g, l), []).append(_tag([l], g)[0])
            else:
                short.add(key(g, l))
    rank = {b: i for i, b in enumerate(books)}
    board_legs = []
    for rows in found.values():
        rows = sorted(rows, key=lambda l: rank.get(l["book"], len(rank)))
        listed = []
        for l in rows:
            if l["book_name"] not in {x["book"] for x in listed}:
                listed.append({"book": l["book_name"], "price": l["price"]})
        board_legs.append(rows[0] | {"listed": listed})
    board_legs.sort(key=lambda l: (-l["p"], l["match"], l["label"]))
    short, unpriced = short - set(found), unpriced - set(found) - short
    said = ", ".join(MARKET_NAMES[m] for m in spec["markets"])
    notes = [f"A lock is a listed leg the simulation gives {p_min:.0%} or better, at a price of {floor:+.0f} or longer, among {said}. "
             "The price only keeps very short legs off: it takes no part in the chance and chooses no leg."]
    if short:
        notes.append(f"{len(short)} more legs clear {p_min:.0%} but are priced shorter than {floor:+.0f}, so they are left off." if len(short) > 1 else
                     f"1 more leg clears {p_min:.0%} but is priced shorter than {floor:+.0f}, so it is left off.")
    if unpriced:
        notes.append(f"{len(unpriced)} more legs clear {p_min:.0%} but the feed ties no price to their side (team corners, for one), so they are left off." if len(unpriced) > 1 else
                     f"1 more leg clears {p_min:.0%} but the feed ties no price to its side, so it is left off.")
    notes += sorted({x for l in board_legs for x in untested_notes([l], checks, l.get("league"))})
    none = [g["label"] for g in games if g["label"] not in {l["match"] for l in board_legs}]
    if board_legs and none:
        notes.append(f"No lock in: {', '.join(none)}.")
    board = {"min_prob": p_min, "min_price": floor, "legs": board_legs, "notes": notes}
    per = {}
    for b in books:
        best = {}
        for rows in found.values():
            for l in rows:
                if l["book"] == b and (l["match"] not in best or l["p"] > best[l["match"]]["p"]):
                    best[l["match"]] = l
        per[b] = sorted(best.values(), key=lambda l: (-l["p"], l["match"]))
    prod = lambda rows: float(np.prod([l["p"] for l in rows])) if rows else 0.0
    b = max(books, key=lambda k: (len(per[k]), prod(per[k])))
    rows = list(per[b])
    while len(rows) > need and prod(rows) < bar:
        rows.pop()
    slips, why = [], []
    if len(per[b]) < need:
        why.append(f"Algo Locks parlay: not issued. It joins each match's surest lock at one book and needs {need}; "
                   f"{'no book has a lock' if not per[b] else f'{names.get(b, b)} has {len(per[b])}'} today.")
    elif prod(rows) < bar:
        why.append(f"Algo Locks parlay: not issued. Its likeliest {need} locks give {prod(rows):.1%}, under the {bar:.0%} bar.")
    else:
        off = [l["match"] for l in per[b] if l["match"] not in {r["match"] for r in rows}]
        how = (f"Made on the owner's request: the day's Algo Locks joined, one a match. Each match gives its surest lock at {names.get(b, b)}. One leg a match, so the "
               f"chance is the legs' chances multiplied and the listed prices multiplied are the parlay's price. The price only keeps very short legs off: it chooses no leg."
               + (f" Left off to clear the {bar:.0%} bar, least likely first: {', '.join(off)}." if off else ""))
        how = " ".join([how] + sorted({x for l in rows for x in untested_notes([l], checks, l.get("league"))}))
        slips.append({"slot": 5, "kind": "ucl_locks", "shape": "Each match's surest lock", "title": "Algo Locks parlay", "book": b, "chance": prod(rows),
                      "price_decimal": price_of(rows), "legs": rows, "matches": [l["match"] for l in rows], "relaxed": False, "how_chosen": how})
    return board, slips, why


def probe(games: list[dict], cfg) -> dict:
    """Not issued, for the master session to put to the owner: how many matches would have a four-leg slip if the leg
    floor were lower. The floor is the owner's to lower."""
    spec = cfg["slips"]["league_request"]
    out = {}
    for floor in spec.get("probe_floors", []):
        n = 0
        for g in games:
            if any(best_set(candidates(g, b, floor, spec["markets"], spec.get("club_places", False)), spec["legs"]) for b in cfg["slips"]["book_priority"]):
                n += 1
        out[f"{floor:.0%}"] = n
    return out


def book_view(games: list[dict]) -> list[str]:
    """For the master session's message, not the page: where the engine's likeliest result differs from the book's
    favourite (the shortest listed moneyline), and where no result clears the moneyline bar."""
    out = []
    for g in games:
        legs = [l for l in g.get("match_legs", []) if l["market"] == "ml"]
        if not legs:
            continue
        mine = max(legs, key=lambda l: l["p"])
        book = [l for l in legs if l["book"] == "draftkings"] or [l for l in legs if l["book"] == mine["book"]]
        fav = min(book, key=lambda l: to_decimal(l["price"]))
        if fav["side"] != mine["side"]:
            out.append(f"{g['label']}: engine {mine['label']} {mine['p']:.0%}; book's favourite {fav['label']} {fav['price']:+.0f}")
    return out


def build(games: list[dict], cfg, checks: dict) -> dict:
    """Every slip the request asks for. Each match's own slip is put on the match (`req_sgp`); the rest are returned as
    sections for the day's Parlays view."""
    spec = cfg["slips"]["league_request"]
    slips, notes = [], []
    for g in games:
        t, why = match_slip(g, cfg, checks)
        if t:
            g.setdefault("request_tickets", []).append(t)
            slips.append((t, g))
        elif why:
            notes.append(why)
    xs, xnotes = across(slips, cfg, checks)
    ml, mlnotes = side_parlays(games, cfg, "ml", checks)
    dc, dcnotes = side_parlays(games, cfg, "double_chance", checks)
    board, lock_slips, lock_notes = locks(games, cfg, checks)
    bar = spec["bars"]["ml"]
    no_side = [g["label"] for g in games if not any(l["p"] >= bar for l in favoured(g, "ml"))]
    return {"title": spec["title"], "notes": list(spec["notes"]) + notes, "locks": board, "lock_slips": lock_slips, "lock_notes": lock_notes,
            "probe": {"four_leg_matches_at_floor": probe(games, cfg), "engine_not_book_favourite": book_view(games),
                      f"no_moneyline_side_at_{bar:.0%}": no_side},
            "sections": [
        {"id": "across", "title": "Same-game slips across matches", "sub": "The matches whose own slips rate highest, joined.", "slips": xs, "notes": xnotes},
        {"id": "ml", "title": "Moneyline parlays", "sub": f"One side a match, at {spec['bars']['ml']:.0%} or better, across the day's leagues.", "slips": ml, "notes": mlnotes},
        {"id": "dc", "title": "Double chance parlays", "sub": f"One double chance a match, at {spec['bars']['double_chance']:.0%} or better, across the day's leagues.",
         "slips": dc, "notes": dcnotes}]}
