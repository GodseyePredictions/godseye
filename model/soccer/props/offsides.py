"""Player offsides: the team's expected offsides tonight (how often it is caught, against how often this opponent
catches teams: its line) x the player's share of them while on. The noisiest market: low counts and baselines that
move between leagues and seasons, so it carries a higher floor (config)."""
from soccer.props import base

MARKET, STAT, TEAM, RUNGS, DIST = "offsides", "offsides", "offsides", (1, 2, 3), "nb"


def mean90(pre, team_volume, prior, cfg):
    c = cfg["props"]
    return team_volume * base.share(pre, STAT, TEAM, prior, c["share_prior_matches"], c["team_per_match"][TEAM])
