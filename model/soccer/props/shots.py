"""Player shots. A shot is any attempt: on target, off target, against the woodwork or blocked (ESPN's count, which
the Phase 1 check found includes blocked shots). Expected shots over a full match = the team's expected shots tonight
x the player's share of them while on. Negative binomial."""
from soccer.props import base

MARKET, STAT, TEAM, RUNGS, DIST = "shots", "shots", "shots", (1, 2, 3, 4), "nb"


def mean90(pre, team_volume, prior, cfg):
    c = cfg["props"]
    return team_volume * base.share(pre, STAT, TEAM, prior, c["share_prior_matches"], c["team_per_match"][TEAM])
