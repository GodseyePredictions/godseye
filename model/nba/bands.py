"""Price-band slips, value locks and cross-game slips built from the same simulated games as the standard tickets
(owner, 24 November 2026).

- Band slips: for each configured price band, the 6-leg same-game slip with the highest counted chance whose
  listed price (leg prices multiplied) falls inside the band. Every leg clears the standing slip rules.
- Value locks: slip-eligible legs priced inside a configured range, strongest first.
- Cross-game slips: games do not affect each other, so the chance is each game's counted chance multiplied.
"""
from itertools import combinations

import numpy as np

from common import tickets as tk
from common.odds_math import decimal_to_american, fair_american, to_decimal

from nba import sgp
from nba.config import CONFIG


def _ticket(kind: str, legs: list, joint: float, decimal: float) -> dict:
    return {"type": kind, "legs": legs, "joint": joint, "decimal": decimal, "ev": joint * decimal - 1, "price_is_estimate": True,
            "fair_price": fair_american(joint), "book_price": decimal_to_american(decimal)}


def band_tickets(legs: list, cfg=CONFIG) -> tuple[list, list]:
    """One slip per price band, plus a note for every band no combination can reach."""
    bands, size = cfg.get("price_band_slips") or [], cfg["price_band_size"]
    if not bands:
        return [], []
    elig = [l for l in legs if sgp.sgp_eligible(l, cfg, True)[0] and (size < cfg["big_slip_size"] or sgp.big_slip_ok(l, cfg)[0])]
    pool = sorted(sgp.floor_rungs(elig, cfg), key=lambda l: -l["p"])[:cfg["price_band_pool"]]
    dec = np.array([to_decimal(l["price"]) for l in pool])
    lo = [to_decimal(b["min_price"]) for b in bands]
    hi = [to_decimal(b["max_price"]) for b in bands]
    best = [None] * len(bands)
    for idx in combinations(range(len(pool)), size):
        d = float(np.prod(dec[list(idx)]))
        i = next((i for i in range(len(bands)) if lo[i] <= d <= hi[i]), None)
        if i is None:
            continue
        combo = [pool[j] for j in idx]
        if not tk.allowed(combo, cfg, False, size):
            continue
        j = tk.joint(combo)
        if best[i] is None or j > best[i][0]:
            best[i] = (j, d, combo)
    out, notes = [], []
    for b, t in zip(bands, best):
        if t is None:
            notes.append(f"{b['key']}: no bet (no {size}-leg combination of qualifying legs is priced "
                         f"{b['min_price']:+d} to {b['max_price']:+d})")
        else:
            out.append(_ticket(b["key"], t[2], t[0], t[1]))
    return out, notes


def value_locks(legs: list, cfg=CONFIG) -> list:
    """Slip-eligible legs priced inside the value range, strongest first."""
    lo, hi = cfg["value_lock_price_range"]
    return sorted([l for l in legs if sgp.sgp_eligible(l, cfg, True)[0] and lo <= l["price"] <= hi], key=lambda l: -l["p"])


def _cross(kind: str, parts: list) -> dict:
    """parts: (game_id, matchup, legs). The slip's chance is the product of each game's counted chance."""
    done = [(gid, mu, ls, tk.joint(ls), float(np.prod([to_decimal(l["price"]) for l in ls]))) for gid, mu, ls in parts]
    joint = float(np.prod([p[3] for p in done]))
    dec = float(np.prod([p[4] for p in done]))
    return {"type": kind, "n_legs": sum(len(p[2]) for p in done), "joint": joint, "fair_price": fair_american(joint),
            "book_price": decimal_to_american(dec), "ev": joint * dec - 1, "price_is_estimate": True,
            "parts": [{"game_id": gid, "matchup": mu, "joint": j, "legs": [{k: v for k, v in l.items() if k not in ("hits", "active")} for l in ls]}
                      for gid, mu, ls, j, _ in done]}


def value_parlay(per_game: dict, cfg=CONFIG) -> dict | None:
    """The strongest value locks across the slate, one leg per player, within the per-slip rebound cap per game.
    per_game: {game_id: (matchup, value_locks)}."""
    n = cfg["value_parlay_legs"]
    reb_cap = cfg.get("max_legs_per_market", {}).get("reb")
    chosen, count = {}, 0
    for gid, mu, l in sorted(((g, mu, l) for g, (mu, ls) in per_game.items() for l in ls), key=lambda x: -x[2]["p"]):
        if count >= n:
            break
        cur = chosen.setdefault(gid, (mu, []))[1]
        if any(c["player_id"] == l["player_id"] for c in cur):
            continue
        if reb_cap is not None and l["market"] == "reb" and sum(c["market"] == "reb" for c in cur) >= reb_cap:
            continue
        cur.append(l)
        count += 1
    parts = [(gid, mu, ls) for gid, (mu, ls) in chosen.items() if ls]
    if count < cfg["value_parlay_min_legs"]:
        return None
    t = _cross("value_locks", parts)
    lo = tk.min_decimal([l for _, _, ls in parts for l in ls], cfg)
    return None if lo is not None and to_decimal(t["book_price"]) < lo - 1e-9 else t


def lotto(per_game: dict, cfg=CONFIG) -> dict | None:
    """Every game's longest-priced band slip joined into one. per_game: {game_id: (matchup, band tickets)}."""
    order = [b["key"] for b in (cfg.get("price_band_slips") or [])][::-1]
    cands = []
    for gid, (mu, ts) in per_game.items():
        t = next((t for k in order for t in ts if t["type"] == k), None)
        if t is not None:
            cands.append((t["joint"], gid, mu, t["legs"]))
    n = cfg.get("lotto_games", 3)
    if len(cands) < min(n, len(per_game)):
        return None                          # every game it draws from needs a band slip
    # the games whose longest band slip the model rates highest, so a big slate does not make a 50-leg slip
    parts = [(gid, mu, legs) for _, gid, mu, legs in sorted(cands, key=lambda c: -c[0])[:n]]
    return _cross("lotto", parts) if len(parts) >= 2 else None


def stars(players, cfg=CONFIG) -> dict:
    """{team_id: (player_id, name)}: each team's top player by the engine's own projection (`star_rank_by`)."""
    from nba import player_sim as ps
    if players is None:
        return {}
    S = ps.summary(players)
    out = {}
    for t, d in S.groupby("team_id"):
        r = d.sort_values(cfg["star_rank_by"], ascending=False).iloc[0]
        out[t] = (r.player_id, r["name"])
    return out


def star_tickets(legs: list, players, cfg=CONFIG, star_map: dict | None = None) -> tuple[list, list]:
    """Star slips (owner, 28 November): for each size, the highest-chance slip that carries at least one leg on each
    team's star whose leg clears every rule. A star with no qualifying leg is left off, and the note says why."""
    sizes = cfg.get("star_slip_sizes") or []
    if not sizes:
        return [], []
    st = star_map if star_map is not None else stars(players, cfg)
    big = lambda l: sgp.big_slip_ok(l, cfg)[0]
    elig = [l for l in legs if sgp.sgp_eligible(l, cfg, True)[0] and big(l)]
    pool_all = sgp.floor_rungs(elig, cfg)
    star_ids = {pid for pid, _ in st.values()}
    notes, need = [], []
    for t, (pid, name) in st.items():
        mine = [l for l in pool_all if l["player_id"] == pid]
        if mine:
            need.append(pid)
            continue
        cand = [l for l in legs if l.get("player_id") == pid and l["kind"] == "prop" and l["market"] in cfg.get("sgp_markets", [])]
        why = sorted({(sgp.sgp_eligible(l, cfg, True)[1] or sgp.big_slip_ok(l, cfg)[1]) for l in cand} - {""})
        notes.append(f"{name} (star) left off the star slips: " + (why[0] if why else "no listed leg on him tonight"))
    star_legs = [l for l in pool_all if l["player_id"] in star_ids]
    others = sorted((l for l in pool_all if l["player_id"] not in star_ids), key=lambda l: -l["p"])
    n_pool = cfg.get("sgp_candidate_pool_min_price", cfg["star_pool"]) if cfg.get("slip_min_price") is not None else cfg["star_pool"]
    pool = star_legs + others[:max(0, n_pool - len(star_legs))]          # a wider search when a price minimum is on
    out = []
    for n in sizes:
        best = None
        if len(pool) >= n:
            for combo in combinations(pool, n):
                if any(not any(l["player_id"] == pid for l in combo) for pid in need):
                    continue
                if not tk.allowed(list(combo), cfg, False, n):
                    continue
                lo = tk.min_decimal(list(combo), cfg)
                if lo is not None and float(np.prod([to_decimal(l["price"]) for l in combo])) < lo - 1e-9:
                    continue                 # the range limit: under the minimum price it is not a candidate
                j = tk.joint(list(combo))
                if j >= cfg["ticket_min_joint"].get(n, 0) and (best is None or j > best[0]):
                    best = (j, list(combo))
        if best is None:
            notes.append(f"star_{n}: no bet (no {n}-leg combination with the stars clears the rules"
                         + (f" at the {cfg['slip_min_price_same_game']:+d} minimum price" if cfg.get("slip_min_price") is not None else "") + ")")
            continue
        d = float(np.prod([to_decimal(l["price"]) for l in best[1]]))
        out.append(_ticket(f"star_{n}", best[1], best[0], d))
    return out, notes
