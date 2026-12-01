"""Anytime scorer: the player's share of his team's chance quality (xG), times the team's expected goals tonight from
the Phase 3 score matrix. Never recent goals. Penalties are in his xG, so the penalty taker's duty is in his share.
Poisson: the chance he scores at least once."""
from soccer.props import base

MARKET, STAT, TEAM, RUNGS, DIST = "goals", "xg", "xg", (1, 2), "poisson"


def mean90(pre, team_goals, prior, cfg):
    c = cfg["props"]
    return team_goals * base.share(pre, STAT, TEAM, prior, c["share_prior_matches"], c["team_per_match"][TEAM])
