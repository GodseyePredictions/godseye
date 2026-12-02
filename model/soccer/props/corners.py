"""Corners, for a team and for the match: a style matchup. The team's expected corners tonight come from the rating
machinery run on corners won (a side that attacks wide against a low block wins more). Negative binomial per team;
the match total is the two added (the simulator makes them react to the score; this is the pre-match form)."""
import numpy as np

from soccer.props import base

MARKET, DIST = "corners", "nb"


def team_over(line: float, mean: np.ndarray, r) -> np.ndarray:
    return base.nb_sf(int(np.floor(line)) + 1, mean, r)


def match_over(line: float, mean_home: float, mean_away: float, r, top: int = 30) -> float:
    a, b = base.nb_pmf(mean_home, r, top), base.nb_pmf(mean_away, r, top)
    total = np.convolve(a, b)
    return float(total[int(np.floor(line)) + 1:].sum() / total.sum())
