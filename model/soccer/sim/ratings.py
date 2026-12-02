"""Team strength: an attack and a defence rating for every club in a league, from chance quality (xG).

A club's attack rating is the xG it creates set against what its opponents usually concede; its defence rating is
the xG it concedes set against what its opponents usually create. 1.0 is the league average; a higher attack and a
lower defence are better. Recent matches weigh more (half-life in config, tuned by the backtest). Every club is
shrunk toward a prior as if it had played a few more matches at that level: the league average, or for a club new
to the league the level promoted clubs have shown before. Home advantage is the league's own, fitted from the same
matches.

Expected goals for a match: home = league home rate x home attack x away defence; away likewise. Only league
matches before the day being rated are used. No price is used anywhere (platform rule).
"""
import numpy as np
import pandas as pd


def weights(age_days: np.ndarray, half_life: float) -> np.ndarray:
    return 0.5 ** (np.maximum(age_days, 0.0) / half_life)


def fit(m: pd.DataFrame, as_of: pd.Timestamp, p: dict, priors: dict | None = None) -> dict:
    """Ratings from league matches before `as_of`. `m`: home_id, away_id, date (Timestamp), xg_home, xg_away,
    goals_home, goals_away. `p`: half_life_days, prior_matches, goal_mix, rounds. `priors`: {club: (attack, defence)}
    for clubs that should not start at the league average."""
    m = m[m.date < as_of]
    if m.empty:
        return {"clubs": {}, "home": None, "away": None, "matches": 0}
    w = weights((as_of - m.date).dt.total_seconds().to_numpy() / 86400, p["half_life_days"])
    vh = p["goal_mix"] * m.goals_home.to_numpy(float) + (1 - p["goal_mix"]) * m.xg_home.to_numpy(float)
    va = p["goal_mix"] * m.goals_away.to_numpy(float) + (1 - p["goal_mix"]) * m.xg_away.to_numpy(float)
    clubs = sorted(set(m.home_id) | set(m.away_id))
    idx = {c: i for i, c in enumerate(clubs)}
    hi, ai = m.home_id.map(idx).to_numpy(), m.away_id.map(idx).to_numpy()
    n = len(clubs)
    mu_h, mu_a = float((w * vh).sum() / w.sum()), float((w * va).sum() / w.sum())
    scale = float((w * (m.goals_home.to_numpy(float) + m.goals_away.to_numpy(float))).sum() / max(1e-9, (w * (vh + va)).sum()))
    mean_goals = (mu_h + mu_a) / 2
    pa = np.array([(priors or {}).get(c, (1.0, 1.0))[0] for c in clubs])
    pd_ = np.array([(priors or {}).get(c, (1.0, 1.0))[1] for c in clubs])
    k = p["prior_matches"] * mean_goals
    att, de = np.ones(n), np.ones(n)
    for _ in range(p["rounds"]):
        num = np.bincount(hi, w * vh, n) + np.bincount(ai, w * va, n)
        den = np.bincount(hi, w * mu_h * de[ai], n) + np.bincount(ai, w * mu_a * de[hi], n)
        att = (num + k * pa) / (den + k)
        num = np.bincount(hi, w * va, n) + np.bincount(ai, w * vh, n)
        den = np.bincount(hi, w * mu_a * att[ai], n) + np.bincount(ai, w * mu_h * att[hi], n)
        de = (num + k * pd_) / (den + k)
    played = np.bincount(hi, w, n) + np.bincount(ai, w, n)
    return {"clubs": {c: {"attack": float(att[i]), "defence": float(de[i]), "weight": float(played[i])} for c, i in idx.items()},
            "home": mu_h * scale, "away": mu_a * scale, "matches": int(len(m))}


def expected_goals(r: dict, home: str, away: str, priors: dict | None = None) -> tuple[float, float] | None:
    """(home, away) expected goals. A club with no matches on file takes its prior (the league average if none)."""
    if r["home"] is None:
        return None
    def get(c):
        if c in r["clubs"]:
            return r["clubs"][c]["attack"], r["clubs"][c]["defence"]
        return (priors or {}).get(c, (1.0, 1.0))
    (ah, dh), (aa, da) = get(home), get(away)
    return r["home"] * ah * da, r["away"] * aa * dh


def promoted_prior(m: pd.DataFrame, seasons: dict, before_season: int, p: dict) -> tuple[float, float] | None:
    """What promoted clubs have shown: the average attack and defence, over their first season, of clubs that were new
    to the league in a season before `before_season`. `seasons`: {season: set of clubs}. None when there are none."""
    att, de = [], []
    for s in sorted(seasons):
        if s >= before_season or s - 1 not in seasons:
            continue
        new = seasons[s] - seasons[s - 1]
        if not new:
            continue
        end = m[m.season == s].date.max() + pd.Timedelta(days=1)
        r = fit(m[m.season == s], end, p | {"prior_matches": 0.0})
        for c in new:
            if c in r["clubs"]:
                att.append(r["clubs"][c]["attack"])
                de.append(r["clubs"][c]["defence"])
    return (float(np.mean(att)), float(np.mean(de))) if len(att) >= p["promoted_min_clubs"] else None
