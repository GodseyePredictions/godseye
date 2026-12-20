"""What "Build Your SGP" needs to score a slip a member makes (owner, 18 December 2026).

Per game: every rated rung a book lists in the SGP markets, with the engine's calibrated chance, the raw chance, the
listed price and book, the matchup mark and the engine's own breakdown; and how each pair of those legs moves
together, measured in the game's own simulations (the columns the engine counts its slips from).

The site scores a slip with a Gaussian copula (src/lib/advisor/joint.ts). So a pair's number is the correlation
that copula needs to give back the pair's simulated chance of both hitting: for two legs at chances a and b that
both hit in c of the simulated games, the r for which a two-normal draw clears both thresholds c of the time.
Nothing is fitted to a price and nothing here picks a leg: the engine's own slips are built before this runs.
"""
import json
import math
from pathlib import Path

import numpy as np
from statistics import NormalDist

AUDIT = Path(__file__).parent / "output" / "nhl_audit.json"

# Gauss-Legendre points for the integral in Plackett's identity
_X, _W = np.polynomial.legendre.leggauss(24)
# the normal curve from the standard library, so the engine needs nothing beyond numpy
_erf = np.vectorize(math.erf, otypes=[float])
_inv = np.vectorize(NormalDist().inv_cdf, otypes=[float])


def _cdf(x):
    return 0.5 * (1 + _erf(np.asarray(x, float) / math.sqrt(2)))


def _ppf(p):
    return _inv(np.clip(np.asarray(p, float), 1e-12, 1 - 1e-12))


def both_normal(h: np.ndarray, k: np.ndarray, r: np.ndarray) -> np.ndarray:
    """P(X < h, Y < k) for standard normals with correlation r (Plackett: the independent case plus the integral of
    the joint density over the correlation from 0 to r)."""
    h, k, r = (np.asarray(v, float)[..., None] for v in (h, k, r))
    t = 0.5 * r * (_X + 1.0)                                             # 0..r
    dens = np.exp(-(h * h - 2 * h * k * t + k * k) / (2 * (1 - t * t))) / (2 * np.pi * np.sqrt(1 - t * t))
    return _cdf(h[..., 0]) * _cdf(k[..., 0]) + 0.5 * r[..., 0] * (dens * _W).sum(-1)


def copula_corr(pa: np.ndarray, pb: np.ndarray, pab: np.ndarray, cap: float = 0.95) -> np.ndarray:
    """The correlation at which two legs with chances pa and pb both hit pab of the time. Bisection; capped."""
    pa, pb, pab = (np.asarray(v, float) for v in (pa, pb, pab))
    h, k = _ppf(pa), _ppf(pb)                                    # a leg hits when its draw is under its threshold
    lo, hi = np.full(pa.shape, -cap), np.full(pa.shape, cap)
    for _ in range(40):
        mid = (lo + hi) / 2
        up = both_normal(h, k, mid) < pab
        lo, hi = np.where(up, mid, lo), np.where(up, hi, mid)
    return (lo + hi) / 2


def leg_key(l: dict) -> str:
    return f"{l['player_id']}:{l['market']}:{l['rung']}"


def offered(legs: list, cfg) -> list:
    """The legs the builder may offer: props in the SGP markets at a rung a book lists, with its price. With no book
    ladder in hand and paper mode on, the paper rungs are kept and marked not verified; they carry no price."""
    c = cfg["tickets"]
    markets = set(c.get("sgp_markets") or [])
    paper = not cfg["gates"].get("require_book_rung")
    out = []
    for l in legs:
        if l.get("kind") != "prop" or l["market"] not in markets or l.get("hits") is None or l.get("player_id") is None:
            continue
        listed = bool(l.get("rung_verified")) and l.get("price") is not None
        if listed or (paper and not l.get("rung_verified")):
            out.append(l)
    return out


def game_audit(game: dict, legs: list, cfg, explain=None) -> dict:
    """One game's entry. `legs` are the engine's candidate legs with their simulated hit columns."""
    a = cfg.get("audit_export") or {}
    min_corr, places, pair_min = a.get("min_corr", 0.05), a.get("corr_places", 2), a.get("pair_min_prob", 0.0)
    skip = tuple(a.get("skip_lines") or [])
    use = sorted(offered(legs, cfg), key=lambda l: (l["team"], l["player"], l["market"], l["rung"]))
    lines, index = [], {}

    def why(l):
        out = []
        for s in (explain(l) if explain else []):
            if skip and s.startswith(skip):
                continue                                                # said by the leg's own numbers; left out to keep the file small
            s = s.removesuffix("; floor rung")                          # the breakdown is read for any rung here, not only the floor rung
            if s not in index:
                index[s] = len(lines)
                lines.append(s)
            out.append(index[s])
        return out

    rows = [{"player_id": int(l["player_id"]), "player": l["player"], "team": l["team"], "market": l["market"], "rung": int(l["rung"]),
             "p": round(float(l["p"]), 4), "p_raw": round(float(l.get("p_raw", l["p"])), 4), "price": l.get("price"), "book": l.get("book"),
             "matchup": l.get("matchup"), "verified": bool(l.get("rung_verified")), "why": why(l)} for l in use]
    corr = {}
    if len(use) > 1:
        H = np.column_stack([np.asarray(l["hits"], bool) for l in use]).astype(np.float32)
        p = H.mean(0)
        both = (H.T @ H) / len(H)
        i, j = np.triu_indices(len(use), 1)
        same = np.array([use[x]["player_id"] == use[y]["player_id"] and use[x]["market"] == use[y]["market"] for x, y in zip(i, j)])
        lo, hi = max(pair_min, 1e-9), 1 - 1e-9                           # a pair with a leg rarer than pair_min is too thinly sampled to measure
        ok = ~same & (p[i] >= lo) & (p[i] <= hi) & (p[j] >= lo) & (p[j] <= hi)   # two rungs of one market are nested: the site knows that
        i, j = i[ok], j[ok]
        r = copula_corr(p[i], p[j], both[i, j])
        for x, y, v in zip(i, j, r):
            if abs(v) >= min_corr:
                ka, kb = sorted([leg_key(use[x]), leg_key(use[y])])
                corr[f"{ka}|{kb}"] = round(float(v), places)
    G = game.get("gates") or {}
    return {"id": str(game["game_id"]), "label": game["label"], "home": game["home"], "away": game["away"], "start_utc": game["start_utc"],
            "early": bool(game.get("early")), "sims": int(game.get("sims") or 0),
            "goalies": {t: {"name": v.get("goalie"), "status": v.get("status"), "ok": bool(v.get("ok"))} for t, v in (G.get("goalies") or {}).items()},
            "lines_ok": {t: bool(v.get("ok")) for t, v in (G.get("lines") or {}).items()},
            "lines": lines, "legs": rows, "corr": corr}


def export(slate: dict, audits: dict, prev: dict | None = None) -> dict:
    """The file for the site: one entry a game on the slate. A game kept as issued after its puck drop keeps the entry
    it had (its legs can no longer be added, and the page says started)."""
    old = {g["id"]: g for g in (prev or {}).get("games", [])} if (prev or {}).get("date") == slate["date"] else {}
    games = []
    for g in slate["games"]:
        e = audits.get(g["game_id"]) or old.get(str(g["game_id"]))
        if e:
            games.append(e)
    return {"date": slate["date"], "made_at": slate["made_at"], "games": games}


def write(slate: dict, audits: dict, path: Path = AUDIT) -> dict:
    prev = json.loads(path.read_text()) if path.exists() else None
    out = export(slate, audits, prev)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, separators=(",", ":"), default=str))
    return out
