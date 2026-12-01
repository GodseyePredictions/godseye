"""Player shots on target: a thinned version of shots. Expected count = expected shots x the share of his shots that
are on target, that share shrunk toward the average for his position. Thinning a negative binomial keeps its size,
so the spread carries over from shots."""
import numpy as np

from soccer.props import base, shots

MARKET, STAT, TEAM, RUNGS, DIST = "sot", "sot", "sot", (1, 2, 3), "nb"


def on_target_rate(pre, prior_rate: dict, prior_shots: float) -> np.ndarray:
    base_rate = pre.group.map(prior_rate).fillna(np.mean(list(prior_rate.values())) if prior_rate else 0.33).to_numpy(float)
    return (pre.pre_sot.to_numpy(float) + prior_shots * base_rate) / (pre.pre_shots.to_numpy(float) + prior_shots)


def group_rate(pre) -> dict:
    g = pre.groupby("group").agg(n=("pre_sot", "sum"), d=("pre_shots", "sum"))
    return {k: float(r.n / r.d) if r.d > 0 else 0.33 for k, r in g.iterrows()}


def mean90(pre, team_shot_volume, shot_prior, rate_prior, cfg):
    return shots.mean90(pre, team_shot_volume, shot_prior, cfg) * on_target_rate(pre, rate_prior, cfg["props"]["sot_prior_shots"])
