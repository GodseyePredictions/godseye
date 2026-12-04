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
from itertools import product

import numpy as np

from common.tickets import joint
from soccer import tickets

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
    for slot in rp["slots"]:
        per_book = {b: sorted(filter(None, (match_best(g, slot, b) for g in live)), key=lambda m: -m["chance"]) for b in books}
        pick, shown, two = None, None, None
        for n in range(min(rp["max_matches"], max((len(v) for v in per_book.values()), default=0)), rp["min_matches"] - 1, -1):
            cands = [{"book": b, "parts": v[:n], "chance": float(np.prod([m["chance"] for m in v[:n]]))} for b, v in per_book.items() if len(v) >= n]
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
                if top and top["chance"] >= rp["min_chance"]:
                    pick, spread = top, True
                    every = f"{shown['chance']:.1%}" if shown else None
                    break
        if pick is None:
            if shown is None:
                why = "; ".join(f"{names.get(b, b)}: {len(v)} match{'es' if len(v) != 1 else ''} with a listed set of this shape" for b, v in per_book.items())
                notes.append(f"Slip {slot} ({SHAPES[slot]}): not issued. It needs {rp['min_matches']} match{'es' if rp['min_matches'] != 1 else ''} at one book ({why})."
                             + (" The feed has double chance from bet365 only, and bet365's goal lines here are whole or quarter lines (2.75, 3.25, 4.25), "
                                "which settle as split or returned bets and are not rated as a single hit." if slot == 3 else ""))
            else:
                notes.append(f"Slip {slot} ({SHAPES[slot]}): not issued. Its likeliest {len(shown['parts'])}-match set is at {shown['chance']:.1%}, "
                             f"under the {rp['min_chance']:.0%} bar.")
            continue
        legs = [l | {"match": m["match"], "lineup_confirmed": m["confirmed"]} for m in pick["parts"] for l in m["legs"]]
        used = {m["match"] for m in pick["parts"]}
        left = [] if spread else [f"{g['label']} ({missing(g, slot, [pick['book']], names)})" for g in live
                if g["label"] not in used and match_best(g, slot, pick["book"]) is None]
        out.append({"slot": slot, "kind": f"req{slot}", "shape": SHAPES[slot], "title": f"Slip {slot}: {SHAPES[slot]}", "book": pick["book"],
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
        weak = [l["label"] for l in p["legs"] if l.get("mark") == "weak"]
        if weak:
            p["how_chosen"] += f" Relaxed on request: {', '.join(weak)} {'is' if len(weak) == 1 else 'are'} marked a weak matchup, which the slate's own slips leave off."
    return out, notes
