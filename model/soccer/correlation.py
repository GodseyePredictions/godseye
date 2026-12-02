"""A slip's chance: the share of simulated matches in which every leg hits.

Legs are never multiplied together. Each leg carries, for every simulated match, whether it hit (`hits`) and, for a
player leg, whether the player started (`active`): a leg on a player who does not start is void ("no confirmed
start, no leg"), so the chance is counted over the runs in which every leg's player starts. `common.tickets.joint`
does the counting; this module turns the simulator's output into legs.
"""
import numpy as np

from common.tickets import joint

PLAYER_STATS = {"shots": "shots", "sot": "sot", "goals": "goals", "assists": "assists", "offsides": "offsides", "cards": "cards"}


def player_leg(sim_side: dict, index: int, market: str, rung: int) -> tuple[np.ndarray, np.ndarray]:
    """(hits, active) for "player has `rung` or more" in one market. Score or assist is goals plus assists."""
    if market == "score_or_assist":
        count = sim_side["goals"][:, index] + sim_side["assists"][:, index]
    else:
        count = sim_side[PLAYER_STATS[market]][:, index]
    return count >= rung, sim_side["started"][:, index]


def match_legs(sim: dict, total_lines, corner_lines=()) -> dict:
    """{(market, side, line): hits} for every match market the simulator can settle."""
    h, a = sim["home"]["team_goals"], sim["away"]["team_goals"]
    out = {("ml", "home", 0.0): h > a, ("ml", "draw", 0.0): h == a, ("ml", "away", 0.0): a > h,
           ("double_chance", "1X", 0.0): h >= a, ("double_chance", "X2", 0.0): a >= h, ("double_chance", "12", 0.0): h != a,
           ("btts", "yes", 0.0): (h > 0) & (a > 0), ("btts", "no", 0.0): (h == 0) | (a == 0)}
    for line in total_lines:
        out[("total_goals", "over", float(line))] = (h + a) > line
        out[("total_goals", "under", float(line))] = (h + a) < line
    corners = sim["home"]["corners"] + sim["away"]["corners"]
    for line in corner_lines:
        out[("corners", "over", float(line))] = corners > line
        out[("corners", "under", float(line))] = corners < line
    return out


def chance(hits: np.ndarray, active: np.ndarray | None = None) -> float:
    if active is None:
        return float(hits.mean())
    return float(hits[active].mean()) if active.any() else 0.0


def slip_chance(legs: list[dict]) -> float:
    return joint(legs)
