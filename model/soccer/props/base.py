"""The skeleton every player market shares: the team's expected volume tonight, times the player's share of it
while he is on the pitch, times how long he is expected to be on.

- **Team volume** comes from the same rating machinery as team strength (`sim/ratings.py`), run on a count instead of
  xG: how many shots (corners, fouls, offsides ...) this team makes, set against what its opponents allow.
- **Player share** is his count over his team's count in the matches he played, scaled by the time he was on, with
  recent matches weighing more, shrunk toward the average for his position until he has played enough.
- **Minutes** are the starter's substitution curve (Phase 4): a leg's chance is averaged over when he might come off.
- **Spread.** Shots, fouls, corners and offsides are more spread out than Poisson, so they use a negative binomial
  whose extra spread is fitted per market. Goals and assists are Poisson.

Everything a player or team brings to a match is built only from matches before it.
"""
from math import lgamma

import numpy as np
import pandas as pd

STATS = ("shots", "sot", "goals", "assists", "xg", "xa", "fouls", "offsides", "yellow", "red")
TEAM_STATS = ("shots", "sot", "fouls", "offsides", "xg", "goals")


def nb_sf(k: int, mean: np.ndarray, r: float | None) -> np.ndarray:
    """P(X >= k) for a negative binomial with the given mean and size `r` (None or very large: Poisson)."""
    mean = np.maximum(np.asarray(mean, float), 1e-9)
    cdf = np.zeros_like(mean)
    for i in range(k):
        if r is None or r > 1e5:
            cdf += np.exp(i * np.log(mean) - mean - lgamma(i + 1))
        else:
            p = r / (r + mean)
            cdf += np.exp(lgamma(i + r) - lgamma(r) - lgamma(i + 1) + r * np.log(p) + i * np.log1p(-p))
    return np.clip(1.0 - cdf, 0.0, 1.0)


def nb_pmf(mean: float, r: float | None, top: int) -> np.ndarray:
    sf = np.array([float(nb_sf(k, np.array([mean]), r)[0]) for k in range(top + 2)])
    return sf[:-1] - sf[1:]


def fit_size(mean: np.ndarray, count: np.ndarray, grid) -> float | None:
    """The negative-binomial size that makes the counts most likely given their means. None: Poisson is as good."""
    mean, count = np.maximum(np.asarray(mean, float), 1e-9), np.asarray(count, int)
    lg = np.array([lgamma(c + 1) for c in count])
    best, best_ll = None, float((count * np.log(mean) - mean - lg).sum())
    for r in grid:
        p = r / (r + mean)
        ll = float((np.array([lgamma(c + r) for c in count]) - lgamma(r) - lg + r * np.log(p) + count * np.log1p(-p)).sum())
        if ll > best_ll:
            best, best_ll = float(r), ll
    return best


def leg_prob(k: int, mean90: np.ndarray, r, leave: np.ndarray, finish: np.ndarray, mids: list, full: float = 90.0) -> np.ndarray:
    """P(X >= k) for starters, averaged over when each might come off. `mean90`: expected count over a full match;
    `leave` [n, stretches]: chance he leaves in each stretch (not conditional); `finish` [n]: chance he plays it all."""
    out = finish * nb_sf(k, mean90, r)
    for j, m in enumerate(mids):
        out += leave[:, j] * nb_sf(k, mean90 * m / full, r)
    return out


def leave_probs(h: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """From conditional chances per stretch [n, stretches]: the chance of leaving in each, and of finishing."""
    alive, out = np.ones(len(h)), np.zeros_like(h)
    for j in range(h.shape[1]):
        out[:, j] = alive * h[:, j]
        alive = alive * (1 - h[:, j])
    return out, alive


def running(rows: pd.DataFrame, half_life: float, full: float = 90.0) -> pd.DataFrame:
    """For every (match, player) row, what he had done before that match: decayed minutes, decayed counts, and the
    decayed team count he was on the pitch for (the team's count times his share of the match).
    `rows`: one per player per match in any club competition, with date_utc, minutes, every stat in STATS and
    `team_<stat>` for TEAM_STATS. Returns `rows` with `pre_minutes`, `pre_<stat>`, `pre_team_<stat>`, `pre_matches`."""
    rows = rows.sort_values(["date_utc", "match_id"]).reset_index(drop=True)
    t = (pd.to_datetime(rows.date_utc, utc=True) - pd.Timestamp("2000-01-01", tz="UTC")).dt.total_seconds().to_numpy() / 86400.0   # days
    cols = ["minutes"] + list(STATS) + [f"team_{s}" for s in TEAM_STATS]
    vals = rows[["minutes"] + list(STATS)].fillna(0).to_numpy(float)
    on = np.clip(rows.minutes.fillna(0).to_numpy(float) / full, 0, 1)
    team = rows[[f"team_{s}" for s in TEAM_STATS]].fillna(0).to_numpy(float) * on[:, None]
    add = np.hstack([vals, team, np.ones((len(rows), 1))])
    out = np.zeros_like(add)
    state: dict = {}
    for i, pid in enumerate(rows.player_id.to_numpy()):
        s = state.get(pid)
        if s is not None:
            cur = s[1] * 0.5 ** ((t[i] - s[0]) / half_life)
            out[i] = cur
        else:
            cur = np.zeros(add.shape[1])
        state[pid] = (t[i], cur + add[i])
    names = [f"pre_{c}" for c in cols] + ["pre_matches"]
    return pd.concat([rows, pd.DataFrame(out, columns=names)], axis=1)


def group_share(pre: pd.DataFrame, stat: str, team_stat: str) -> dict:
    """{position group: the average share of the team's count a player of that group takes while on}, from rows."""
    g = pre.groupby("group").agg(n=(f"pre_{stat}", "sum"), d=(f"pre_team_{team_stat}", "sum"))
    return {k: float(r.n / r.d) if r.d > 0 else 0.0 for k, r in g.iterrows()}


def share(pre: pd.DataFrame, stat: str, team_stat: str, prior: dict, prior_matches: float, team_per_match: float) -> np.ndarray:
    """Each row's share of his team's count while on, shrunk toward his position's share as if he had been on for
    `prior_matches` more matches at that share."""
    k = prior_matches * team_per_match
    base = pre.group.map(prior).fillna(np.mean(list(prior.values())) if prior else 0.0).to_numpy(float)
    return (pre[f"pre_{stat}"].to_numpy(float) + k * base) / (pre[f"pre_team_{team_stat}"].to_numpy(float) + k)


def current(rows: pd.DataFrame, half_life: float, as_of: str, full: float = 90.0, decay_to: str | None = None) -> pd.DataFrame:
    """Every player's history as it stands at `as_of`: the same decayed sums as `running`, counting every match that
    kicked off before `as_of`. One row per player with `pre_*` columns, for pricing a match not yet played.
    `decay_to` is the moment the weights are counted back from (default `as_of`). `running` counts back from the match
    being priced, so a slate passes the end of its match day: what is counted still follows the run's clock, but the
    weights do not move with the second a run started."""
    rows = rows[rows.date_utc < as_of].sort_values(["date_utc", "match_id"])
    now = (pd.Timestamp(decay_to or as_of) - pd.Timestamp("2000-01-01", tz="UTC")).total_seconds() / 86400.0
    t = (pd.to_datetime(rows.date_utc, utc=True) - pd.Timestamp("2000-01-01", tz="UTC")).dt.total_seconds().to_numpy() / 86400.0
    w = 0.5 ** ((now - t) / half_life)
    on = np.clip(rows.minutes.fillna(0).to_numpy(float) / full, 0, 1)
    data = {"player_id": rows.player_id.to_numpy(), "pre_minutes": rows.minutes.fillna(0).to_numpy(float) * w, "pre_matches": w}
    for s in STATS:
        data[f"pre_{s}"] = rows[s].fillna(0).to_numpy(float) * w
    for s in TEAM_STATS:
        data[f"pre_team_{s}"] = rows[f"team_{s}"].fillna(0).to_numpy(float) * on * w
    return pd.DataFrame(data).groupby("player_id", as_index=False).sum()
