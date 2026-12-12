"""A minimum price on soccer slips (master session, 12 December 2026): built switched off, for the owner to turn on.

Settings, American odds, in `slips` in config.yaml: `min_price` for a slip across matches and `min_price_same_game` for
a slip inside one match. `None`, the default, is off: then no builder takes any new branch and every slip comes out as
before.

With a minimum on, every slip issued pays the minimum or longer at its listed prices multiplied, at one book. Each slip
is still the highest-chance set its rules allow, among the sets that reach the minimum. The price picks no leg; it only
sets the range. A slip or size with no set that reaches it is not issued, and says why, with the chance and price of
the likeliest one that fell short. A slip with a leg whose price is in the app has no joined price, so it cannot be
shown to reach the minimum and is not issued while it is on. Singles and the Algo Locks board are not slips and are
not touched; the Algo Locks parlay is a slip.
"""
from math import log

from common.odds_math import to_decimal

EPS = 1e-9


def setting(cfg, same_game: bool = False) -> float | None:
    """The minimum as a decimal price, or None when it is off."""
    v = cfg["slips"].get("min_price_same_game" if same_game else "min_price")
    return None if v is None else float(to_decimal(v))


def price(legs: list[dict]) -> float | None:
    """The legs' listed prices multiplied, or None when a leg has no listed price."""
    d = 1.0
    for l in legs:
        if l.get("price") is None or l["price"] != l["price"]:
            return None
        d *= to_decimal(l["price"])
    return d


def reaches(legs: list[dict], m: float | None) -> bool:
    if m is None:
        return True
    d = price(legs)
    return d is not None and d >= m - EPS


def american(d: float) -> str:
    return f"+{(d - 1) * 100:.0f}" if d >= 2 else f"-{100 / (d - 1):.0f}"


def short(what: str, m: float, chance: float | None = None, d: float | None = None) -> str:
    """The note for a slip or size not issued under the minimum."""
    text = f"{what}: not issued while the {american(m)} minimum price is on."
    if chance is None:
        return text + " No set of its shape reaches it."
    return text + (f" The likeliest one comes to {chance:.1%} at {american(d)}." if d else
                   f" The likeliest one comes to {chance:.1%} with a leg priced in the app, so it has no joined price.")


def _chance(p: dict) -> float:
    return float(p["chance"] if "chance" in p else p["p"])


def _price(p: dict) -> float | None:
    if "legs" in p:
        return price(p["legs"])
    if p.get("price_decimal") is not None:
        return float(p["price_decimal"])
    return price([p])


def _prune(front: list[tuple]) -> list[tuple]:
    """Keep the sets no other set beats on both chance and (capped) price."""
    front.sort(key=lambda e: (-e[0], -e[1]))
    keep, top = [], -1.0
    for e in front:
        if e[1] > top + EPS:
            keep.append(e)
            top = e[1]
    return keep


def pick(groups: list[list[dict]], size: int, m: float, weight=None, cover=None, need=frozenset()) -> list[dict] | None:
    """The highest-chance choice of parts, at most one from each group (a group is one match's alternatives), whose
    weights (1 a part unless `weight` says) add up to `size` and whose prices multiplied reach `m`. Parts in different
    matches are independent, so a choice's chance is its parts' chances multiplied. `cover` names what a part covers
    and `need` what the whole choice must cover (the leagues of the long parlays). Exact: a dynamic programme over the
    groups that keeps, for each weight and cover, every choice no other beats on both chance and price, with the price
    capped at the minimum (a choice that reaches it can only stay there, since every listed price is above evens).
    Returns None when no choice reaches the minimum."""
    cap = log(m)
    state = {(0, frozenset()): [(0.0, 0.0, ())]}
    for grp in groups:
        parts = [(p, _chance(p), _price(p)) for p in grp]
        parts = [(p, c, d) for p, c, d in parts if c > 0 and d is not None and d > 1]
        if not parts:
            continue
        nxt = {k: list(v) for k, v in state.items()}
        for (n, cov), front in state.items():
            for p, c, d in parts:
                w = weight(p) if weight else 1
                if n + w > size:
                    continue
                key = (n + w, cov | {cover(p)} if cover else cov)
                lc, ld = log(c), log(d)
                nxt.setdefault(key, []).extend((a + lc, min(cap, b + ld), picks + (p,)) for a, b, picks in front)
        state = {k: _prune(v) for k, v in nxt.items()}
    hits = [e for (n, cov), v in state.items() if n == size and need <= cov for e in v if e[1] >= cap - EPS]
    if not hits:
        return None
    return list(max(hits, key=lambda e: e[0])[2])
