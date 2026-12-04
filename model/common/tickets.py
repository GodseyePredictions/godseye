"""Ticket builder shared by sports: choose legs for a same-game parlay from simulated outcomes.

A leg carries the true/false result of every simulated game (`hits`). A ticket's chance is the share of
simulated games in which all its legs are true. Probabilities are never multiplied together.
Slip legs come out in the site's shape (src/lib/bets.ts: description, odds, game) so the tracker can take them.
"""
import math
from itertools import combinations

import numpy as np

from common.odds_math import expected_value, fair_american, kelly_stake, to_decimal

COMBO_PARTS = {"pra": {"pts", "reb", "ast"}, "pr": {"pts", "reb"}, "pa": {"pts", "ast"}}


def joint(legs) -> float:
    """Share of simulated games in which every leg hits, among games where every leg's player plays
    (a leg on a player who does not play is void, so those games are not part of the bet)."""
    allhit = np.logical_and.reduce([l["hits"] for l in legs])
    acts = [l["active"] for l in legs if l.get("active") is not None]
    if acts:
        a = np.logical_and.reduce(acts)
        j = float(allhit[a].mean()) if a.any() else 0.0
    else:
        j = float(allhit.mean())
    # Calibrated legs: the counted chance is scaled by each leg's calibrated/raw ratio (an approximation,
    # since the simulations themselves are not re-weighted) and can never exceed the weakest leg.
    ratio = float(np.prod([l.get("cal_ratio", 1.0) for l in legs]))
    return j if ratio == 1.0 else min(j * ratio, min(l["p"] for l in legs))


def product_price(legs) -> float | None:
    """Decimal price if the legs were unrelated. This is NOT the book's same-game price."""
    if any(l.get("price") is None for l in legs):
        return None
    d = 1.0
    for l in legs:
        d *= to_decimal(l["price"])
    return d


def allowed(combo, cfg, allow_combo_component=False, size: int | None = None) -> bool:
    per_player, scripts = {}, {}
    for l in combo:
        if l.get("player_id") is not None and l["kind"] == "prop":
            per_player.setdefault(l["player_id"], []).append(l["market"])
        if l.get("script"):
            scripts[l["script"]] = scripts.get(l["script"], 0) + 1
    cap = cfg.get("max_legs_per_player_by_size", {}).get(size, cfg["max_legs_per_player"])
    tcap = cfg.get("max_legs_per_team_by_size", {}).get(size)
    if tcap is not None:
        teams = {}
        for l in combo:
            if l.get("team_id") is not None and l["kind"] == "prop":
                teams[l["team_id"]] = teams.get(l["team_id"], 0) + 1
        if teams and max(teams.values()) > tcap:
            return False
    mcap = {**cfg.get("max_legs_per_market", {}), **cfg.get("max_legs_per_market_by_size", {}).get(size, {})}
    if mcap:
        counts = {}
        for l in combo:
            if l["kind"] == "prop":
                counts[l["market"]] = counts.get(l["market"], 0) + 1
        if any(counts.get(m, 0) > k for m, k in mcap.items()):
            return False
    if any(len(v) > cap for v in per_player.values()):
        return False
    if any(len(set(v)) < len(v) for v in per_player.values()):          # two rungs of one market for one player
        return False
    if scripts and max(scripts.values()) > cfg["max_legs_same_script"]:
        return False
    for mk in per_player.values():
        if len([m for m in mk if m in COMBO_PARTS]) > 1:               # two combo legs on one player are the same bet twice
            return False
        if not allow_combo_component and any(m in COMBO_PARTS and COMBO_PARTS[m] & set(mk) for m in mk):
            return False
    return True


def score(combo, sgp_price_decimal=None) -> dict:
    p = joint(combo)
    price = sgp_price_decimal or product_price(combo)
    return {"joint": p, "decimal": price, "ev": (p * price - 1) if price else None,
            "price_is_estimate": sgp_price_decimal is None}


def min_decimal(legs: list, cfg: dict) -> float | None:
    """The shortest decimal price a slip may pay under an optional range limit (`slip_min_price`, American; a slip with
    two or more legs from one game uses `slip_min_price_same_game`, because a book prices same-game legs together and
    shorter). None when no limit is set. The price only limits the range; it never chooses a leg."""
    lo = cfg.get("slip_min_price")
    if lo is None:
        return None
    games = [l.get("game_id") or str(l.get("id", "")).split("|")[0] for l in legs]
    same = len(games) != len(set(games))
    am = cfg.get("slip_min_price_same_game", lo) if same else lo
    return to_decimal(am)


def best_ticket(pool: list, size: int, cfg: dict, require_price: bool = True, extra: list | None = None) -> dict | None:
    """Best `size`-leg ticket from the pool: highest expected value among combinations whose joint chance
    clears the configured minimum. With no prices (backtest only) the highest joint chance wins."""
    limited = cfg.get("slip_min_price") is not None and require_price
    if cfg.get("ticket_rank") == "joint":            # odds never choose a leg: the candidates are the most likely legs
        n = cfg.get("sgp_candidate_pool_min_price", cfg["sgp_candidate_pool"]) if limited else cfg["sgp_candidate_pool"]
        pool = sorted(pool, key=lambda l: -l["p"])[:n]
    else:
        pool = sorted(pool, key=lambda l: -(l["p"] * to_decimal(l["price"]) if l.get("price") else l["p"]))[:cfg["sgp_candidate_pool"]]
    floor = cfg["ticket_min_joint"].get(size + (1 if extra else 0), 0.0)
    best, best_key = None, None
    # a combo may sit with its own component only when prices show it adds value; without prices it never does
    has_combo = any(l.get("market") in COMBO_PARTS for l in pool + (extra or []))
    for allow in ((False, True) if require_price and has_combo else (False,)):   # without combo legs the second pass is the same
        if limited:
            dec = [to_decimal(l["price"]) if l.get("price") is not None else 0.0 for l in pool]
            ext = product_price(extra) if extra else 1.0
            lo_any = to_decimal(min(cfg["slip_min_price"], cfg.get("slip_min_price_same_game", cfg["slip_min_price"])))
        for idx in combinations(range(len(pool)), size):
            if limited:                                  # the range limit: a slip that pays less is not a candidate
                d = math.prod(dec[i] for i in idx) * (ext or 0.0)
                if d < lo_any - 1e-9:                   # cheap first check at the shorter of the two minimums
                    continue
            legs = [pool[i] for i in idx] + (extra or [])
            if limited and d < min_decimal(legs, cfg) - 1e-9:
                continue
            if not allowed(legs, cfg, allow, size):
                continue
            s = score(legs)
            if s["joint"] < floor or (require_price and s["ev"] is None):
                continue
            key = s["joint"] if cfg.get("ticket_rank") == "joint" or s["ev"] is None else s["ev"]
            bar = best_key if not allow or best_key is None else best_key + cfg["combo_component_ev_gain"]
            if best_key is None or key > bar:
                best, best_key = {"legs": legs, **s}, key
    return best


def singles(legs: list, cfg: dict) -> list:
    """Edge rungs: any offered price with positive expected value, with a quarter-Kelly stake."""
    out = []
    for l in legs:
        if l.get("price") is None or l["p"] < cfg.get("single_min_prob", 0.0):
            continue
        ev = expected_value(l["p"], l["price"])
        if ev >= cfg["single_min_ev"]:
            stake = min(kelly_stake(l["p"], l["price"], cfg["kelly_fraction"]), cfg["kelly_cap"])
            out.append({**{k: v for k, v in l.items() if k != "hits"}, "ev": ev, "kelly_stake": stake,
                        "fair_price": fair_american(l["p"])})
    return sorted(out, key=lambda x: -x["ev"])


def slip_legs(ticket: dict, game_label: str) -> list:
    """The site's Leg shape: {description, odds, game}."""
    return [{"description": l["label"], "odds": l.get("price"), "game": game_label} for l in ticket["legs"]]
