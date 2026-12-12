"""The candidate inputs' fitting (soccer/candidates.py): a known effect is recovered, and no input means no change."""
import numpy as np
import pandas as pd

from soccer.candidates import fit_poisson, long_form


def test_fit_recovers_a_known_multiplier():
    rng = np.random.default_rng(7)
    n = 20000
    lam = rng.uniform(0.6, 2.2, n)
    x = (rng.random((n, 1)) < 0.3).astype(float)
    y = rng.poisson(lam * np.exp(x[:, 0] * np.log(0.85)))
    beta = fit_poisson(x, y, np.log(lam), l2=0.0)
    assert abs(np.exp(beta[0]) - 0.85) < 0.03


def test_no_effect_fits_near_zero():
    rng = np.random.default_rng(3)
    n = 20000
    lam = rng.uniform(0.6, 2.2, n)
    x = (rng.random((n, 2)) < 0.4).astype(float)
    beta = fit_poisson(x, rng.poisson(lam), np.log(lam))
    assert np.abs(beta).max() < 0.04


def test_long_form_gives_each_side_its_own_and_its_opponents_inputs():
    pred = pd.DataFrame([{"match_id": "m1", "home_id": "A", "away_id": "B", "lam_home": 1.5, "lam_away": 1.0, "goals_home": 2, "goals_away": 0}])
    feats = pd.DataFrame([{"match_id": "m1", "club_id": "A", "short_rest": 1.0}, {"match_id": "m1", "club_id": "B", "short_rest": 0.0}])
    lf, cols = long_form(pred, feats, ["short_rest"], ["short_rest"], [])
    assert cols == ["own_short_rest", "opp_short_rest"]
    home = lf[lf.side == "home"].iloc[0]
    away = lf[lf.side == "away"].iloc[0]
    assert (home.own_short_rest, home.opp_short_rest, home.goals) == (1.0, 0.0, 2)
    assert (away.own_short_rest, away.opp_short_rest, away.lam) == (0.0, 1.0, 1.0)
