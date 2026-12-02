"""To be carded. Three things together: the referee (his cards a match against the league's), how hot the fixture is
(a tight, important match), and the player (his cards per 90, shrunk toward his position's, and how much his team
fouls tonight). No referee assigned, no card leg: `gate` says so. Poisson on yellows and reds together.

A player's own fouls per 90 enter through his card rate; the direct duel (a full-back against an elite dribbler) is
in the spec but needs who-marks-whom data the feed does not carry."""
import numpy as np

MARKET, RUNGS, DIST = "cards", (1,), "poisson"


def gate(referee: str | None) -> tuple[bool, str]:
    return (True, "") if referee else (False, "no referee assigned: no card leg")


def player_rate(pre, prior_rate: dict, prior_minutes: float) -> np.ndarray:
    """Cards per 90, shrunk toward the position's rate."""
    base_rate = pre.group.map(prior_rate).fillna(np.mean(list(prior_rate.values())) if prior_rate else 0.15).to_numpy(float)
    cards = pre.pre_yellow.to_numpy(float) + pre.pre_red.to_numpy(float)
    return (cards + prior_minutes / 90.0 * base_rate) / ((pre.pre_minutes.to_numpy(float) + prior_minutes) / 90.0)


def group_rate(pre) -> dict:
    g = pre.assign(c=pre.pre_yellow + pre.pre_red).groupby("group").agg(n=("c", "sum"), d=("pre_minutes", "sum"))
    return {k: float(r.n / r.d * 90) if r.d > 0 else 0.15 for k, r in g.iterrows()}


def referee_factor(ref_cards: float, ref_matches: float, league_cards: float, prior_matches: float) -> float:
    """The referee's cards a match over the league's, shrunk toward 1 until he has refereed enough."""
    return (ref_cards + prior_matches * league_cards) / ((ref_matches + prior_matches) * league_cards) if league_cards > 0 else 1.0


def heat(importance: float | None, closeness: float, cfg) -> float:
    """Fixture temperature: more cards when the match matters and the sides are close."""
    c = cfg["props"]["cards"]
    return 1.0 + c["importance_weight"] * ((importance if importance is not None and importance == importance else c["importance_mid"]) - c["importance_mid"]) \
        + c["closeness_weight"] * (closeness - c["closeness_mid"])


def mean90(pre, ref_factor, heat_factor, team_foul_factor, prior_rate, cfg):
    return player_rate(pre, prior_rate, cfg["props"]["cards"]["prior_minutes"]) * ref_factor * heat_factor * team_foul_factor
