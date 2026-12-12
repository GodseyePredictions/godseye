"""Slips: the four-step rule and the ticket rules, applied to simulated legs.

The four steps (platform rule, every sport):
1. Matchups first: how far tonight's opponent, venue and game script move each player's own baseline.
2. Mark each strong, neutral or weak from that, with the reason.
3. Set the rung by the mark: weak comes off, neutral takes the floor rung (the highest listed rung the model puts at
   or above the floor), strong may take one listed rung higher if the model still gives it enough.
4. Price from a book: every leg is a rung a book lists, at its price. A rung no book lists is not used.

Ticket rules (owner, 1 December 2026, carried from the NFL algorithm): floor rungs at 70% or better; at most one leg
under 65%; the best legs from either team; a 4-leg and a 6-leg slip per match (8-leg optional); a scorer leg joins an
SGP only if it clears the floor and lifts the slip, otherwise it goes on its own slip. Slips are ranked by the model's
simulated chance alone, never by value against a price. One slip is one book.
"""
from itertools import combinations

import numpy as np

from common.odds_math import to_decimal
from common.tickets import joint
from soccer import min_price

RESULT_FAMILY = {"ml", "double_chance"}


def mark(ratio: float | None, cfg) -> str:
    """strong, neutral or weak from tonight's expected volume over the player's own baseline."""
    t = cfg["slips"]["matchup"]
    if ratio is None or ratio != ratio:
        return "neutral"
    return "strong" if ratio >= 1 + t["strong"] else "weak" if ratio <= 1 - t["weak"] else "neutral"


def choose_rung(ladder: list[dict], probs: dict, the_mark: str, floor: float, cfg) -> tuple[dict | None, str]:
    """The rung for one player in one market. `ladder`: listed rungs [{rung, price, book}] of ONE book; `probs`:
    {rung: model chance}. Returns (the chosen rung with `p` and `why`, or None, and the reason)."""
    s = cfg["slips"]
    if the_mark == "weak":
        return None, "weak matchup: off the slip"
    listed = sorted((r for r in ladder if r["rung"] in probs), key=lambda r: r["rung"])
    ok = [r for r in listed if probs[r["rung"]] >= floor]
    if not ok:
        return None, f"no listed rung at or above the {floor:.0%} floor"
    pick = ok[-1]                                                    # the highest listed rung that clears the floor
    why = "floor rung"
    if the_mark == "strong":
        above = [r for r in listed if r["rung"] > pick["rung"]]
        if above and probs[above[0]["rung"]] >= s["strong_rung_min_prob"]:
            pick, why = above[0], "strong matchup: one listed rung above the floor rung"
    return pick | {"p": probs[pick["rung"]], "why": why}, why


def allowed(combo, size: int, cfg) -> bool:
    s = cfg["slips"]
    per_player, per_team, families, books = {}, {}, {}, set()
    for l in combo:
        books.add(l["book"])
        if l["kind"] == "prop":
            per_player.setdefault(l["player_id"], []).append(l["market"])
            per_team[l["club_id"]] = per_team.get(l["club_id"], 0) + 1
        else:
            fam = "result" if l["market"] in RESULT_FAMILY else l["market"]
            families[fam] = families.get(fam, 0) + 1
    if s["one_book_per_slip"] and len(books) > 1:
        return False
    if any(len(m) > s["max_legs_per_player"] or len(set(m)) < len(m) for m in per_player.values()):
        return False                                                 # too many legs on one player, or two rungs of one market
    if per_team and max(per_team.values()) > s["max_legs_per_team_by_size"].get(size, size):
        return False
    if any(v > 1 for v in families.values()):                        # one result leg, one total, one of each match market
        return False
    if sum(1 for l in combo if l["p"] < s["soft_leg_below"]) > s["max_soft_legs"]:
        return False
    return True


def best_slip(pool: list[dict], size: int, cfg, must: list[dict] | None = None, fell: list | None = None) -> dict | None:
    """The `size`-leg slip with the highest simulated chance among combinations the rules allow. With a same-game
    minimum price on (`min_price.py`), among those that reach it; the likeliest one that falls short is put in `fell`."""
    s = cfg["slips"]
    m = min_price.setting(cfg, same_game=True)
    pool = sorted(pool, key=lambda l: -l["p"])[:s["candidate_pool"]]
    need = size - len(must or [])
    best, best_p = None, -1.0
    short, short_p = None, -1.0
    if need < 0 or len(pool) < need:
        return None
    for combo in combinations(pool, need):
        legs = list(must or []) + list(combo)
        if not allowed(legs, size, cfg):
            continue
        p = joint(legs)
        if m is not None and not min_price.reaches(legs, m):
            if p > short_p:
                short, short_p = legs, p
            continue
        if p > best_p:
            best, best_p = legs, p
    if m is not None and fell is not None and short is not None and (best is None or best_p < s["min_slip_chance"].get(size, 0.0)) \
            and short_p >= s["min_slip_chance"].get(size, 0.0):
        fell.append({"chance": short_p, "price_decimal": min_price.price(short)})
    if best is None or best_p < s["min_slip_chance"].get(size, 0.0):
        return None
    return {"legs": best, "chance": best_p, "size": size, "book": best[0]["book"], "price_decimal": product_decimal(best)}


def product_decimal(legs: list[dict]) -> float | None:
    """The legs' listed prices multiplied. The book's own same-game price will differ; this is said on the slip."""
    if any(l.get("price") is None for l in legs):
        return None
    d = 1.0
    for l in legs:
        d *= to_decimal(l["price"])
    return round(d, 3)


def with_scorer(slip: dict | None, scorer: dict | None, floor: float, cfg) -> tuple[dict | None, str]:
    """Owner's rule: a scorer leg joins the SGP only when it clears the floor and the simulation shows it lifts the
    slip's chance against the leg it would replace; otherwise it goes on its own slip."""
    if scorer is None:
        return None, "no scorer priced"
    if scorer["p"] < floor:
        return None, f"scorer leg at {scorer['p']:.0%} is under the {floor:.0%} floor: on its own slip"
    if slip is None:
        return None, "no slip to join"
    weakest = min(slip["legs"], key=lambda l: l["p"])
    swapped = [l for l in slip["legs"] if l is not weakest] + [scorer]
    m = min_price.setting(cfg, same_game=True)
    if m is not None and not min_price.reaches(swapped, m):
        return None, f"with the scorer leg the slip would be under the {min_price.american(m)} minimum price: on its own slip"
    if allowed(swapped, slip["size"], cfg) and joint(swapped) > slip["chance"]:
        return {**slip, "legs": swapped, "chance": joint(swapped), "price_decimal": product_decimal(swapped)}, "scorer leg lifts the slip: joined"
    return None, "scorer leg does not lift the slip: on its own slip"


def multi_game(per_match: list[dict], games: int, legs_each: int, cfg) -> dict | None:
    """A slip across matches: the `legs_each` likeliest allowed legs from each of the `games` matches the model reads
    best, all from one book. Matches are independent, so the chance is the product of each match's own joint chance
    (within a match the legs are still counted together from that match's simulation)."""
    parts = []
    for m in per_match:
        for book in sorted({l["book"] for l in m["pool"]}):
            sub = best_slip([l for l in m["pool"] if l["book"] == book], legs_each, cfg | {"slips": cfg["slips"] | {"min_slip_chance": {}, "min_price_same_game": None}})
            if sub:
                parts.append({"match": m["label"], "match_id": m["match_id"], "confirmed": bool(m.get("lineups_confirmed")), "book": book, **sub})
    best = None
    for book in sorted({p["book"] for p in parts}):
        mine = sorted([p for p in parts if p["book"] == book], key=lambda p: -p["chance"])
        seen, chosen = set(), []
        for p in mine:
            if p["match_id"] not in seen:
                seen.add(p["match_id"])
                chosen.append(p)
        if len(chosen) < games:
            continue
        chosen = chosen[:games]
        chance = float(np.prod([p["chance"] for p in chosen]))
        if best is None or chance > best["chance"]:
            legs = [l | {"match": p["match"], "lineup_confirmed": p["confirmed"]} for p in chosen for l in p["legs"]]
            best = {"legs": legs, "chance": chance, "size": len(legs), "book": book, "games": [p["match"] for p in chosen],
                    "price_decimal": product_decimal(legs)}
    mp = min_price.setting(cfg)
    if mp is None or best is None or min_price.reaches(best["legs"], mp):
        return best
    fell, best = best, None                              # the minimum is on and the likeliest set falls short of it
    for book in sorted({p["book"] for p in parts}):
        seen = {}
        for p in parts:
            if p["book"] == book:
                seen.setdefault(p["match_id"], []).append(p)
        chosen = min_price.pick(list(seen.values()), games, mp)
        if chosen:
            chance = float(np.prod([p["chance"] for p in chosen]))
            if best is None or chance > best["chance"]:
                legs = [l | {"match": p["match"], "lineup_confirmed": p["confirmed"]} for p in chosen for l in p["legs"]]
                best = {"legs": legs, "chance": chance, "size": len(legs), "book": book, "games": [p["match"] for p in chosen],
                        "price_decimal": product_decimal(legs)}
    return best or {"legs": [], "short": min_price.short(f"{games}-match slip", mp, fell["chance"], min_price.price(fell["legs"]))}
