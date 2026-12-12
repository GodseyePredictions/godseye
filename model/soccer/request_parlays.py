"""The four parlays the owner asked for by shape (4 December 2026), built across a day's matches.

    1  anytime scorer + double chance or match result + total match goals
    2  match result + total match goals
    3  double chance + total match goals
    4  a hybrid: a match-market leg with a player leg (shots, shots on target or scorer)

Each match offers, per book, its highest-chance set of legs of the slip's shape: the legs of one match are counted
together from that match's simulations (never multiplied). A slip joins the likeliest such matches at one book, most
matches first (`slips.request_parlays.max_matches`), dropping the least likely until the slip clears the bar
(`min_chance`), down to one match (a same-game slip); matches are independent, so their chances multiply. Every leg is a line the book lists, at its price.
Nothing here reads a price to choose a leg. These slips are made on the owner's request: their legs are not held to
the slate's leg floor, and each slip says so.
"""
from itertools import combinations, product

import numpy as np

from common.odds_math import to_decimal
from common.tickets import joint
from soccer import min_price, tickets

SHAPES = {1: "Scorer + double chance or match result + total goals", 2: "Match result + total goals",
          3: "Double chance + total goals", 4: "Hybrid: a match market with a player leg"}


def _groups(game: dict, slot: int, book: str) -> list[list[dict]]:
    """The leg groups one match must fill for this slot at this book: one leg from each group."""
    m = [l for l in game.get("match_legs", []) if l["book"] == book]
    ml = [l for l in m if l["market"] == "ml"]
    dc = [l for l in m if l["market"] == "double_chance"]
    tg = [l for l in m if l["market"] == "total_goals"]
    sc = [l for l in game.get("scorers_all", []) if l["book"] == book]
    if slot == 1:
        return [sc, ml + dc, tg]
    if slot == 2:
        return [ml, tg]
    if slot == 3:
        return [dc, tg]
    return [ml + dc + tg, [l for l in game.get("pool", []) if l["book"] == book and l.get("kind") == "prop"] + sc]


def match_best(game: dict, slot: int, book: str) -> dict | None:
    """The match's highest-chance set of the slot's shape at one book, or None when a group has no listed leg."""
    groups = _groups(game, slot, book)
    if any(not g for g in groups):
        return None
    best = None
    for combo in product(*groups):
        c = joint(list(combo))
        if best is None or c > best["chance"]:
            best = {"chance": c, "legs": list(combo)}
    return best | {"match": game["label"], "confirmed": bool(game.get("lineups_confirmed"))}


def spread_best(games: list[dict], book: str, n: int) -> dict | None:
    """Slip 1 with its three parts (scorer, result or double chance, total goals) spread over `n` matches instead of
    all three in every match: each match carries one part (n = 3), or one match carries two and another one (n = 2).
    The highest-chance such set at one book. Used only when the every-match shape cannot clear the bar."""
    from itertools import permutations
    per = []
    for g in games:
        gr = _groups(g, 1, book)
        one = [max(x, key=lambda l: l["p"]) if x else None for x in gr]
        two = {}
        for i, j in ((0, 1), (0, 2), (1, 2)):
            if gr[i] and gr[j]:
                c = max(product(gr[i], gr[j]), key=lambda c: joint(list(c)))
                two[(i, j)] = (joint(list(c)), list(c))
        per.append({"g": g, "one": one, "two": two})
    best = None
    def take(chance, parts):
        nonlocal best
        if best is None or chance > best["chance"]:
            best = {"chance": chance, "parts": parts}
    part = lambda m, c, legs: {"match": m["g"]["label"], "confirmed": bool(m["g"].get("lineups_confirmed")), "chance": c, "legs": legs}
    if n == 3:
        for a, b, c in permutations(per, 3):
            if a["one"][0] and b["one"][1] and c["one"][2]:
                la, lb, lc = a["one"][0], b["one"][1], c["one"][2]
                take(la["p"] * lb["p"] * lc["p"], [part(a, la["p"], [la]), part(b, lb["p"], [lb]), part(c, lc["p"], [lc])])
    elif n == 2:
        for a, b in permutations(per, 2):
            for (i, j), (c2, legs2) in a["two"].items():
                k = 3 - i - j
                if b["one"][k]:
                    lk = b["one"][k]
                    take(c2 * lk["p"], [part(a, c2, legs2), part(b, lk["p"], [lk])])
    return best


def _gap_names(slot: int) -> list[str]:
    return {1: ["scorer", "result or double chance", "total-goals line"], 2: ["match result", "total-goals line"],
            3: ["double chance", "total-goals line"], 4: ["match market", "player leg"]}[slot]


def missing(game: dict, slot: int, books: list[str], names: dict) -> str:
    what = _gap_names(slot)
    parts = []
    for b in books:
        gaps = [w for w, g in zip(what, _groups(game, slot, b)) if not g]
        parts.append(f"{names.get(b, b)} lists no {' or '.join(gaps)}" if gaps else f"{names.get(b, b)} lists it")
    return "; ".join(parts)


def build(games: list[dict], cfg) -> tuple[list[dict], list[str]]:
    rp = cfg["slips"]["request_parlays"]
    books, names = cfg["slips"]["book_priority"], cfg["slips"]["book_names"]
    live = [g for g in games if g.get("match_legs")]
    out, notes = [], []
    mp, sg = min_price.setting(cfg), min_price.setting(cfg, same_game=True)
    for slot in rp["slots"]:
        per_book = {b: sorted(filter(None, (match_best(g, slot, b) for g in live)), key=lambda m: -m["chance"]) for b in books}
        pick, shown, two, fell = None, None, None, None
        for n in range(min(rp["max_matches"], max((len(v) for v in per_book.values()), default=0)), rp["min_matches"] - 1, -1):
            mm = sg if n == 1 else mp
            cands = []
            for b, v in per_book.items():
                if len(v) < n:
                    continue
                parts, by_min = v[:n], False
                if mm is not None and not min_price.reaches([l for x in parts for l in x["legs"]], mm):     # a minimum price is on
                    ch0 = float(np.prod([x["chance"] for x in parts]))
                    if fell is None or ch0 > fell[0]:
                        fell = (ch0, min_price.price([l for x in parts for l in x["legs"]]), mm)
                    parts = min_price.pick([[x] for x in v], n, mm)
                    if not parts:
                        continue
                    parts, by_min = sorted(parts, key=lambda x: -x["chance"]), True
                cands.append({"book": b, "parts": parts, "chance": float(np.prod([m["chance"] for m in parts]))} | ({"by_min": mm} if by_min else {}))
            if not cands:
                continue
            top = max(cands, key=lambda c: c["chance"])
            shown = top
            if n == 2:
                two = top["chance"]
            if top["chance"] >= rp["min_chance"]:
                pick = top
                break
        spread = False
        if pick is None and slot == 1:
            for n in (3, 2):
                cands = [c | {"book": b} for b in books if (c := spread_best(live, b, n))]
                top = max(cands, key=lambda c: c["chance"], default=None)
                if top and top["chance"] >= rp["min_chance"] and min_price.reaches([l for x in top["parts"] for l in x["legs"]], mp):
                    pick, spread = top, True
                    every = f"{shown['chance']:.1%}" if shown else None
                    break
        if pick is None:
            if shown is None and fell is not None:                     # a minimum price is on and no set of this shape reaches it
                notes.append(min_price.short(f"Slip {slot} ({SHAPES[slot]})", fell[2], fell[0], fell[1]))
            elif shown is None:
                why = "; ".join(f"{names.get(b, b)}: {len(v)} match{'es' if len(v) != 1 else ''} with a listed set of this shape" for b, v in per_book.items())
                only365 = not any(l["market"] == "double_chance" and l["book"] != "bet365" for g in live for l in g["match_legs"])
                notes.append(f"Slip {slot} ({SHAPES[slot]}): not issued. It needs {rp['min_matches']} match{'es' if rp['min_matches'] != 1 else ''} at one book ({why})."
                             + (" The feed has double chance from bet365 only today, and bet365's goal lines here are whole or quarter lines (2.75, 3.25, 4.25), "
                                "which settle as split or returned bets and are not rated as a single hit." if slot == 3 and only365 else ""))
            else:
                notes.append(f"Slip {slot} ({SHAPES[slot]}): not issued. Its likeliest {len(shown['parts'])}-match set is at {shown['chance']:.1%}, "
                             f"under the {rp['min_chance']:.0%} bar.")
            continue
        legs = [l | {"match": m["match"], "lineup_confirmed": m["confirmed"]} for m in pick["parts"] for l in m["legs"]]
        used = {m["match"] for m in pick["parts"]}
        left = [] if spread else [f"{g['label']} ({missing(g, slot, [pick['book']], names)})" for g in live
                if g["label"] not in used and match_best(g, slot, pick["book"]) is None]
        out.append(({"by_min": pick["by_min"]} if pick.get("by_min") else {}) | {"slot": slot, "kind": f"req{slot}", "shape": SHAPES[slot], "title": f"Slip {slot}: {SHAPES[slot]}", "book": pick["book"],
                    "chance": pick["chance"], "price_decimal": tickets.product_decimal(legs), "legs": legs, "matches": sorted(used),
                    "per_match": [{"match": m["match"], "chance": round(m["chance"], 4)} for m in pick["parts"]], "relaxed": True,
                    "how_chosen": (f"Made on the owner's request. A scorer, a result or double chance and a total-goals line in every match "
                                   + (f"comes to {every} at best over two matches, under the {rp['min_chance']:.0%} bar" if every else "cannot be built from the listed lines")
                                   + f", so the three parts are spread over {len(pick['parts'])} matches at {names.get(pick['book'], pick['book'])}: the set the simulation "
                                   f"gives the highest chance. Legs in one match are counted together from its simulations; matches multiply. Legs are not held to the slate's "
                                   f"{cfg['props']['floor']['default']:.0%} leg floor. The price is the legs' listed prices multiplied; a book prices legs from one match "
                                   f"together and will show a different price. A scorer leg is void if he does not start.") if spread else
                                  (f"Made on the owner's request. From this match, the set of this shape the simulation gives the highest chance at "
                                   f"{names.get(pick['book'], pick['book'])}, its legs counted together from the match's simulations." if len(pick["parts"]) == 1 else
                                   f"Made on the owner's request. From each match, the set of this shape the simulation gives the highest chance at "
                                   f"{names.get(pick['book'], pick['book'])}, its legs counted together from that match's simulations; then the "
                                   f"{len(pick['parts'])} likeliest matches joined, their chances multiplied.") + f" Legs are not held to the slate's "
                                  f"{cfg['props']['floor']['default']:.0%} leg floor. The price is the legs' listed prices multiplied; a book prices legs "
                                  f"from one match together and will show a different price."
                                  + (" A scorer leg is void if he does not start." if any(l["market"] == "goals" for l in legs) else "")
                                  + ((" It is one match: a same-game slip. " + (f"The likeliest two-match set comes to {two:.1%}, under the {rp['min_chance']:.0%} bar."
                                                                             if two is not None else "No second match has a listed set of this shape."))
                                     if len(pick["parts"]) == 1 and not spread else "")
                                  + ("" if not left else f" Left out, no listed set of this shape: {'; '.join(left)}." if len(left) <= 3 else
                                     f" {len(left)} matches are left out: {names.get(pick['book'], pick['book'])} lists no "
                                     f"{' or no '.join(_gap_names(slot))} for them.")})
    for p in out:
        if p.get("by_min"):
            p["how_chosen"] += f" Among the sets that pay {min_price.american(p.pop('by_min'))} or longer at their listed prices multiplied, the likeliest."
        weak = [l["label"] for l in p["legs"] if l.get("mark") == "weak"]
        if weak:
            p["how_chosen"] += f" Relaxed on request: {', '.join(weak)} {'is' if len(weak) == 1 else 'are'} marked a weak matchup, which the slate's own slips leave off."
    return out, notes


# ------------------------------------------------------------------ Champions League request (owner, 8 December 2026)
EU_MARKETS = "shots on target, match result, double chance, score or assist, anytime scorer, total goals, both teams to score"
PLAYER_PLACES = ("shots on target", "anytime scorer")
BTTS = "both teams to score"


def _weak(l: dict) -> bool:
    return l.get("mark") == "weak"


def _eu_groups(game: dict, book: str, bar: float, fill: bool = False) -> tuple[list[tuple[str, list[dict]]], list[str]]:
    """The places of a game's slip at one book, each with its name, and the names of the places with no leg. Result:
    the moneyline of the simulation's favourite when its win chance clears `bar`, otherwise its double chance. With
    `fill` (a game the request's own rules give no slip), a book that lists no double chance for the favourite gives
    its moneyline under the bar. Both teams to score (owner, 8 December 2026) is its own place: yes or no."""
    m = [l for l in game.get("match_legs", []) if l["book"] == book]
    sim = game.get("sim") or {}
    fav = "home" if sim.get("home_win", 0) >= sim.get("away_win", 0) else "away"
    ml = [l for l in m if l["market"] == "ml" and l["side"] == fav]
    if sim.get(f"{fav}_win", 0) >= bar:
        res, what = ml, "moneyline"
    else:
        res, what = [l for l in m if l["market"] == "double_chance" and l["side"] == ("1X" if fav == "home" else "X2")], "double chance"
        if fill and not res and ml:
            res, what = ml, "moneyline"
    tg = [l for l in m if l["market"] == "total_goals"]
    bt = [l for l in game.get("btts_legs", []) if l["book"] == book]
    sot = [l for l in game.get("sot_all", []) if l["book"] == book and l.get("market") == "sot" and not _weak(l)]
    sc = [l for l in game.get("scorers_all", []) if l["book"] == book and not _weak(l)]
    groups, missing = [], []
    for g, name in ((res, what), (tg, "total goals"), (bt, BTTS), (sot, "shots on target"), (sc, "anytime scorer")):
        if g:
            groups.append((name, g))
        else:
            missing.append(name)
    return groups, missing


def _btts_note(legs: list[dict], book: str) -> str:
    """What a slip says when it carries a both-teams-to-score leg: where its price comes from, and that the market
    is not yet validated."""
    bt = [l for l in legs if l["market"] == "btts"]
    if not bt:
        return ""
    many = len(bt) > 1
    note = (" Both teams to score is the simulation's read of the score. That market has not passed the engine's own backtest check, and nothing has been "
            f"checked for it in Europe, so treat {'these legs' if many else 'the leg'} as untested.")
    if any(l.get("price_in_app") for l in bt):
        note += (f" {book} lists both teams to score, but the feed gives its two prices without saying which is yes, so that leg shows no price and the slip shows none: "
                 f"check the app.")
    elif any(l.get("price_by_order") for l in bt):
        note += (f" The both-teams-to-score price at {book} is read from the feed's row order (yes first), checked on {'each' if many else 'the'} match's own first-half "
                 f"and second-half rows.")
    return note


def _eu_pool(g: dict, book: str | None = None) -> list[dict]:
    """A game's listed legs among the markets the request names, at one book or at every book. A player whose matchup
    is marked weak gives none."""
    cand = [l for l in g.get("match_legs", []) if l["market"] in ("ml", "double_chance", "total_goals")]
    cand += list(g.get("btts_legs", []))
    cand += [l for l in g.get("sot_all", []) if l.get("market") == "sot" and not _weak(l)]
    cand += [l for l in g.get("scorers_all", []) if not _weak(l)]
    return [l for l in cand if book is None or l["book"] == book]


def _best(groups: list[list[dict]]) -> dict | None:
    best = None
    for combo in product(*groups):
        legs = list(combo)
        if len({l.get("player_id") for l in legs if l.get("player_id")}) < len([l for l in legs if l.get("player_id")]):
            continue
        c = joint(legs)
        if best is None or c > best["chance"]:
            best = {"chance": c, "legs": legs}
    return best


def europe(games: list[dict], cfg, unrated: list[str]) -> tuple[list[dict], list[str]]:
    """Per rated game, one same-game slip; then one slip across the day's rated games. Returns (multi slips, notes);
    each game's own slip is put on the game as `europe_tickets`."""
    spec = cfg["slips"]["europe_request"]
    books, names, bar = cfg["slips"]["book_priority"], cfg["slips"]["book_names"], cfg["slips"]["min_chance"]
    ml_bar = spec["moneyline_min_prob"]
    notes, out = [], []
    soa = "Score or assist is not listed by any book in the feed for these games, so no such leg is used."
    def search(g, fill):
        """The game's slip at each book, and the one kept: most places that clear the bar, then the highest chance."""
        tries = []
        for b in books:
            groups, missing = _eu_groups(g, b, ml_bar, fill)
            if len(groups) < 2:
                continue
            best, dropped = None, []
            for k in range(len(groups), 1, -1):              # every place first; drop places only when needed
                for keep in combinations(range(len(groups)), k):
                    b2 = _best([groups[i][1] for i in keep])
                    if b2 and (best is None or (b2["chance"] >= bar, len(b2["legs"]), b2["chance"]) > (best["chance"] >= bar, len(best["legs"]), best["chance"])):
                        best, dropped = b2, [groups[i][0] for i in range(len(groups)) if i not in keep]
            if best:
                tries.append((len(best["legs"]), best["chance"], b, best, missing, dropped))
        return max(tries, key=lambda t: (t[1] >= bar, t[0], t[1])) if tries else None

    for g in games:
        g["europe_tickets"] = []
        found, filled = search(g, False), False
        if not found or found[1] < bar:                      # the fill step: only for a game the request's own rules give no slip
            again = search(g, True)
            if again and again[1] >= bar:
                found, filled = again, True
        if not found:
            g["notes"].append("No same-game slip: no book lists two of the asked-for markets for this game.")
            continue
        n, ch, b, best, missing, dropped = found
        if ch < bar:
            g["notes"].append(f"No same-game slip: the likeliest set is at {ch:.1%}, under the {bar:.0%} bar.")
            continue
        legs = [l | {"match": g["label"], "lineup_confirmed": bool(g.get("lineups_confirmed"))} for l in best["legs"]]
        why = (f"Made on the owner's request: a same-game slip from {EU_MARKETS}. One leg from each place (result, total goals, both teams to score, shots on target at "
               f"the lowest rung the book lists for a player whose matchup is not weak, scorer) at {names.get(b, b)}; the set the simulation gives the highest chance, its legs "
               f"counted together from this match's "
               f"simulations. The result leg is the moneyline when the favourite's win chance is {spec['moneyline_min_prob']:.0%} or more, "
               f"otherwise its double chance. Legs are not held to the {cfg['props']['floor']['default']:.0%} leg floor. Rated by the "
               f"cross-league model: each club's own league rating joined by the league gap. {soa}")
        if filled:
            under = next(l for l in legs if l["market"] == "ml")
            why += (f" Filled so that this game has a slip: the request's own rules build none, and {names.get(b, b)} lists no double chance "
                    f"for this game, so the result leg is the favourite's moneyline at {under['p']:.0%}, under that {ml_bar:.0%} bar.")
        lines, players = [m for m in missing if m not in PLAYER_PLACES and m != BTTS], [m for m in missing if m in PLAYER_PLACES]
        if lines:                                            # a market line the book does not list for this game
            why += f" {names.get(b, b)} lists no {', no '.join(lines)} for this game, so that place is empty."
        if BTTS in missing:                                  # the feed's gap, not the book's: say only what was read
            why += f" The feed has no both-teams-to-score price from {names.get(b, b)} for this game, so that place is empty."
        if players:                                          # a player place: listed players may all be held off the slip
            why += (f" No {' or '.join(players)} leg is used: the feed has none at {names.get(b, b)} for a player who clears the rules "
                    f"(expected to start, matchup not weak).")
        if dropped:
            why += f" Left off to clear the {bar:.0%} bar, or because the only candidates were the same player: {', '.join(dropped)}."
        if any(l["market"] == "goals" for l in legs):
            why += " A scorer leg is void if he does not start."
        why += _btts_note(legs, names.get(b, b))
        g["europe_tickets"].append({"kind": "ucl_sgp", "title": f"{len(legs)}-leg same-game slip", "size": len(legs), "chance": ch, "book": b,
                                    "price_decimal": tickets.product_decimal(legs), "games": [g["label"]], "legs": legs, "how_chosen": why, "relaxed": True,
                                    **({"filled": True} if filled else {})})
    # across the day's rated games: each game's most likely leg among the six markets, at one book
    per_book = {}
    for b in books:
        rows = []
        for g in games:
            cand = _eu_pool(g, b)
            if cand:
                top = max(cand, key=lambda l: l["p"])
                rows.append(top | {"match": g["label"], "lineup_confirmed": bool(g.get("lineups_confirmed"))})
        per_book[b] = sorted(rows, key=lambda l: -l["p"])
    b = max(per_book, key=lambda k: (len(per_book[k]), float(np.prod([l["p"] for l in per_book[k]])) if per_book[k] else 0))
    rows = per_book[b]
    off = [g["label"] for g in games if g["label"] not in {l["match"] for l in rows}]
    tail = (" All games means all the games the engine rates." + (f" Not rated: {'; '.join(unrated)}." if unrated else "")
            + (f" No listed leg at {names.get(b, b)}: {', '.join(off)}." if off else ""))
    base = (f"Made on the owner's request: one leg from every rated game, each game's most likely leg among {EU_MARKETS} "
            f"at a line {names.get(b, b)} lists. Games are independent, so the chance is the games' chances multiplied. "
            f"Legs are not held to the {cfg['props']['floor']['default']:.0%} leg floor. {soa}")
    if len(rows) < 2:
        notes.append(f"Slip across all games: not issued, only {len(rows)} rated game{'s' if len(rows) != 1 else ''} with a listed leg." + tail)
        return out, notes
    ch = float(np.prod([l["p"] for l in rows]))
    mk = lambda legs, kind, title, how, extra=None: {"slot": len(out) + 1, "kind": kind, "shape": "One leg from every rated game", "title": title, "book": b,
                                                       "chance": float(np.prod([l["p"] for l in legs])), "price_decimal": tickets.product_decimal(legs), "legs": legs,
                                                       "matches": [l["match"] for l in legs], "relaxed": True, "how_chosen": how + _btts_note(legs, names.get(b, b)),
                                                       **(extra or {})}
    if ch >= bar:
        out.append(mk(rows, "ucl_all", f"All {len(rows)} rated games", base + tail))
    else:
        out.append(mk(rows, "ucl_all", f"All {len(rows)} rated games (longshot)", base + f" Under {bar:.0%}: the day's one labelled longshot." + tail, {"longshot": True}))
        part = list(rows)
        while len(part) > 2 and float(np.prod([l["p"] for l in part])) < bar:
            part.pop()
        if float(np.prod([l["p"] for l in part])) >= bar:
            left = [l["match"] for l in rows if l not in part]
            out.append(mk(part, "ucl_most", f"{len(part)} of the rated games", base + f" The most games that still clear {bar:.0%}, least likely dropped first; left off: {', '.join(left)}." + tail))
        else:
            notes.append(f"No set of two or more rated games clears {bar:.0%}.")
    return out, notes


# ------------------------------------------------------------------ Algo Locks and the both-teams-to-score parlay (owner, 8 December 2026)
LOCK_MARKETS = "the match result, double chance, total goals, both teams to score, shots on target and anytime scorer"


def _priced(l: dict) -> bool:
    """Whether the leg carries a listed price (the feed can list a leg with none)."""
    price = l.get("price")
    return price is not None and price == price and price != 0


def _longer(price: float, floor: float) -> bool:
    """Whether a listed price is `floor` or longer (-280 is longer than -300)."""
    return to_decimal(price) >= to_decimal(floor) - 1e-9


def _prod(legs: list[dict]) -> float:
    return float(np.prod([l["p"] for l in legs])) if legs else 0.0


def europe_extras(games: list[dict], cfg, slots: int = 0) -> tuple[dict, list[dict], list[str]]:
    """Owner, 8 December 2026: "Add a BTTS as a prop to consider for the parlay", "Establish Algo locks", "Get pricing".

    Algo Locks: every listed leg, among the markets the request names, that the simulation gives `locks.min_prob` or
    better at a price of `locks.min_price` or longer (the owner's choice: the surest legs, nothing shorter than -300,
    as the NBA's locks of the evening). The price takes no part in the chance; it only keeps very short legs off.
    The locks parlay joins each match's surest lock at one book. Both teams to score is a candidate like any other
    leg, and it also gets its own parlay across the rated games (the owner's choice): each game's leg, yes or no,
    whichever the simulation gives the higher chance. One leg a game on both parlays, so the chances multiply and
    the listed prices multiplied are the parlay's price.

    Returns (the locks board, the slips issued, notes on what was not issued). `slots` is how many request slips the
    day already has: these follow them."""
    spec = cfg["slips"]["europe_request"]
    lk = spec["locks"]
    books, names, bar = cfg["slips"]["book_priority"], cfg["slips"]["book_names"], cfg["slips"]["min_chance"]
    p_min, floor, need = lk["min_prob"], lk["min_price"], lk["parlay_min_legs"]
    rank = {b: i for i, b in enumerate(books)}
    tag = lambda g, l: l | {"match": g["label"], "lineup_confirmed": bool(g.get("lineups_confirmed"))}
    key = lambda g, l: (g["label"], l["market"], l.get("side"), l.get("line"), l.get("player_id"), l.get("rung"))
    found, short, unpriced = {}, set(), set()
    for g in games:
        for l in _eu_pool(g):
            if l["p"] < p_min:
                continue
            if not _priced(l):
                unpriced.add(key(g, l))
            elif _longer(l["price"], floor):
                found.setdefault(key(g, l), []).append(tag(g, l))
            else:
                short.add(key(g, l))
    legs = []
    for rows in found.values():
        rows = sorted(rows, key=lambda l: rank.get(l["book"], len(rank)))
        listed = []
        for l in rows:
            if l["book_name"] not in {x["book"] for x in listed}:
                listed.append({"book": l["book_name"], "price": l["price"]})
        legs.append(rows[0] | {"listed": listed})
    legs.sort(key=lambda l: (-l["p"], l["match"], l["label"]))
    short, unpriced = short - set(found), unpriced - set(found) - short
    board_notes = [f"A lock is a listed leg the simulation gives {p_min:.0%} or better, at a price of {floor:+.0f} or longer, among {LOCK_MARKETS}. "
                   f"The price only keeps very short legs off: it takes no part in the chance and chooses no leg."]
    if short:
        one = len(short) == 1
        board_notes.append(f"{len(short)} more leg{'' if one else 's'} clear{'s' if one else ''} {p_min:.0%} but {'is' if one else 'are'} priced shorter than {floor:+.0f}, "
                           f"so {'it is' if one else 'they are'} left off.")
    if unpriced:
        one = len(unpriced) == 1
        board_notes.append(f"{len(unpriced)} more leg{'' if one else 's'} clear{'s' if one else ''} {p_min:.0%} but the feed has no price for {'it' if one else 'them'}, "
                           f"so {'it is' if one else 'they are'} left off.")
    bt = [max(l["p"] for l in g["btts_legs"]) for g in games if g.get("btts_legs")]
    bt_locks = sum(1 for l in legs if l["market"] == "btts")
    if bt_locks:
        board_notes.append(f"Both teams to score is a lock in {bt_locks} match{'' if bt_locks == 1 else 'es'}. That market has not passed the engine's own backtest check, "
                           f"so treat {'it' if bt_locks == 1 else 'them'} as untested.")
    elif bt:
        board_notes.append(f"Both teams to score was considered in {len(bt)} match{'' if len(bt) == 1 else 'es'}: its likeliest call is {max(bt):.0%}, under the {p_min:.0%} a lock needs.")
    elif games:
        board_notes.append("The feed has no both-teams-to-score price for these matches, so none could be considered.")
    none = [g["label"] for g in games if g["label"] not in {l["match"] for l in legs}]
    if legs and none:
        board_notes.append(f"No lock in: {', '.join(none)}.")
    board = {"min_prob": p_min, "min_price": floor, "legs": legs, "notes": board_notes}

    slips, notes = [], []
    tail = " Only the games the engine rates are used."
    mk = lambda rows, b, kind, title, shape, how, relaxed: {
        "slot": slots + len(slips) + 1, "kind": kind, "shape": shape, "title": title, "book": b, "chance": _prod(rows), "price_decimal": tickets.product_decimal(rows),
        "legs": rows, "matches": [l["match"] for l in rows], "relaxed": relaxed, "how_chosen": how + _btts_note(rows, names.get(b, b))}

    # the locks parlay: each match's surest lock, at one book
    per = {}
    for b in books:
        best = {}
        for rows in found.values():
            for l in rows:
                if l["book"] == b and (l["match"] not in best or l["p"] > best[l["match"]]["p"]):
                    best[l["match"]] = l
        per[b] = sorted(best.values(), key=lambda l: (-l["p"], l["match"]))
    b = max(books, key=lambda k: (len(per[k]), _prod(per[k])))
    rows = list(per[b])
    while len(rows) > need and _prod(rows) < bar:
        rows.pop()
    if len(per[b]) < need:
        notes.append(f"Algo Locks parlay: not issued. It joins each match's surest lock at one book and needs {need}; "
                     f"{'no book has a lock' if not per[b] else f'{names.get(b, b)} has {len(per[b])}'} today.")
    elif _prod(rows) < bar:
        notes.append(f"Algo Locks parlay: not issued. Its likeliest {need} locks give {_prod(rows):.1%}, under the {bar:.0%} bar.")
    else:
        off = [g["label"] for g in games if g["label"] not in {l["match"] for l in rows}]
        how = (f"Made on the owner's request: the day's Algo Locks joined, one a match. A lock is a listed leg the simulation gives {p_min:.0%} or better at a price of "
               f"{floor:+.0f} or longer; each match gives its surest one at {names.get(b, b)}. Matches are independent, so the chance is the legs' chances multiplied, and "
               f"with one leg a match the listed prices multiplied are the parlay's price. The price only keeps very short legs off: it chooses no leg."
               + (f" No lock at {names.get(b, b)} in: {', '.join(off)}." if off else "") + tail)
        slips.append(mk(rows, b, "ucl_locks", "Algo Locks parlay", "Each match's surest lock", how, any(l["market"] == "btts" for l in rows)))

    # both teams to score: its own parlay across the rated games
    if spec.get("btts_parlay"):
        per = {}
        for b in books:
            per[b] = sorted([tag(g, max(own, key=lambda l: l["p"])) for g in games if (own := [l for l in g.get("btts_legs", []) if l["book"] == b])],
                            key=lambda l: (-l["p"], l["match"]))
        b = max(books, key=lambda k: (len(per[k]), _prod(per[k])))
        rows = list(per[b])
        while len(rows) > 2 and _prod(rows) < bar:
            rows.pop()
        if len(per[b]) < 2:
            notes.append(f"Both teams to score parlay: not issued. The feed has a both-teams-to-score price for {len(per[b])} rated game{'' if len(per[b]) == 1 else 's'}, "
                         f"and a parlay needs two.")
        elif _prod(rows) < bar:
            notes.append(f"Both teams to score parlay: not issued. Its likeliest two games give {_prod(rows):.1%}, under the {bar:.0%} bar.")
        else:
            left = [l["match"] for l in per[b] if l["match"] not in {r["match"] for r in rows}]
            off = [g["label"] for g in games if g["label"] not in {l["match"] for l in per[b]}]
            how = (f"Made on the owner's request: each rated game's both-teams-to-score leg, yes or no, whichever the simulation gives the higher chance, at "
                   f"{names.get(b, b)}. Games are independent, so the chance is the games' chances multiplied, and with one leg a game the listed prices multiplied are "
                   f"the parlay's price. Legs are not held to the {cfg['props']['floor']['default']:.0%} leg floor."
                   + (f" Left off to clear the {bar:.0%} bar, least likely first: {', '.join(left)}." if left else "")
                   + (f" No both-teams-to-score price at {names.get(b, b)} in the feed for: {', '.join(off)}." if off else "") + tail)
            slips.append(mk(rows, b, "ucl_btts", f"Both teams to score: {len(rows)} games", "Each rated game's both-teams-to-score leg", how, True))
    return board, slips, notes
