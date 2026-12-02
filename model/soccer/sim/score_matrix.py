"""The score matrix: the chance of every scoreline, and every match market read off it.

Two Poisson goal counts with the Dixon-Coles correction to the four low scores (0-0, 1-0, 0-1, 1-1), which plain
Poisson gets wrong. `rho` is the size of that correction, fitted per league on past results. From the matrix come
the match result, the draw, double chance, total goals at any line, and both teams to score. No market blend: the
only inputs are the two expected-goals numbers from the engine's own ratings.
"""
from math import exp, lgamma, log

import numpy as np


def poisson(lam: float, max_goals: int) -> np.ndarray:
    k = np.arange(max_goals + 1)
    return np.exp(k * log(max(lam, 1e-9)) - lam - np.array([lgamma(i + 1) for i in k]))


def matrix(lam_home: float, lam_away: float, rho: float, max_goals: int = 10) -> np.ndarray:
    """P[i, j] = chance the home side scores i and the away side j."""
    m = np.outer(poisson(lam_home, max_goals), poisson(lam_away, max_goals))
    m[0, 0] *= 1 - lam_home * lam_away * rho
    m[0, 1] *= 1 + lam_home * rho
    m[1, 0] *= 1 + lam_away * rho
    m[1, 1] *= 1 - rho
    m = np.clip(m, 0, None)
    return m / m.sum()


def markets(m: np.ndarray, lines=(0.5, 1.5, 2.5, 3.5, 4.5)) -> dict:
    """Every match market from a score matrix."""
    home, draw, away = float(np.tril(m, -1).sum()), float(np.trace(m)), float(np.triu(m, 1).sum())
    goals = np.add.outer(np.arange(m.shape[0]), np.arange(m.shape[1]))
    out = {"home": home, "draw": draw, "away": away, "home_or_draw": home + draw, "draw_or_away": draw + away, "home_or_away": home + away,
           "btts": float(m[1:, 1:].sum())}
    for line in lines:
        out[f"over_{line}"] = float(m[goals > line].sum())
    return out


def fit_rho(lams: np.ndarray, scores: np.ndarray, grid) -> float:
    """The rho that makes past low scores most likely. `lams`: [n, 2] expected goals; `scores`: [n, 2] real scores."""
    lh, la, h, a = lams[:, 0], lams[:, 1], scores[:, 0], scores[:, 1]
    best, best_ll = 0.0, -np.inf
    for rho in grid:
        tau = np.ones(len(h))
        tau = np.where((h == 0) & (a == 0), 1 - lh * la * rho, tau)
        tau = np.where((h == 0) & (a == 1), 1 + lh * rho, tau)
        tau = np.where((h == 1) & (a == 0), 1 + la * rho, tau)
        tau = np.where((h == 1) & (a == 1), 1 - rho, tau)
        if (tau <= 0).any():
            continue
        ll = float(np.log(tau).sum())
        if ll > best_ll:
            best, best_ll = float(rho), ll
    return best
