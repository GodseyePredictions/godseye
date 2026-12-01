"""Assists: the player's share of the chance quality his team creates from passes (xA: the xG of the shots he set up),
times the team's expected goals tonight, times the share of goals that have an assist. Poisson."""
from soccer.props import base

MARKET, STAT, TEAM, RUNGS, DIST = "assists", "xa", "xg", (1,), "poisson"


def mean90(pre, team_goals, prior, assisted_share: float, cfg):
    c = cfg["props"]
    # his xA over the team's xG while on is his share of the chances; assisted goals are that share of the team's goals
    return team_goals * base.share(pre, STAT, TEAM, prior, c["share_prior_matches"], c["team_per_match"][TEAM]) * assisted_share / max(c["xa_share_of_xg"], 1e-9)


def score_or_assist_mean(goal_mean, assist_mean):
    """A goal has one scorer and at most one assister, never the same player, so his goal involvements are the two
    added. The simulator draws them jointly; this is the quick form."""
    return goal_mean + assist_mean
