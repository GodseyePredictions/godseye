"""How the score and the clock change what happens next, measured from the store.

For each five-minute slice of every league match and each side: was it level, ahead or behind at the start of the
slice, and how many shots, goals, corners, fouls, cards and offsides did it have in the slice. Each count is set
against what that side was expected to do in that match before kick-off (its team volume from earlier matches, or
its expected goals), spread over the match by the usual time-of-match shape. So a strong side shooting a lot does
not pass for "sides in front shoot more", and "it is late" does not pass for "they are behind".

The result is a multiplier per stat per score state, set against the average over all states, and a multiplier per slice of the match
(everything picks up late on; added time is folded into the last slice of each half). The simulator multiplies its
rates by these, which is where its correlations come from.
"""
import numpy as np
import pandas as pd

from soccer.minutes import state_of

KINDS = {"shots": "shot", "corners": "corner", "fouls": "foul", "offsides": "offside", "cards": "card", "goals": "goal"}
STATES = ["level", "lead1", "lead2", "trail1", "trail2"]


def slice_counts(plays: pd.DataFrame, fixtures: pd.DataFrame, n_slices: int, slice_minutes: int) -> dict:
    """{match_id: {stat: array [2 sides, slices]}}: side 0 is the home side. `plays.kind` uses KINDS' values; a goal
    is a shot with result 'goal' or an own goal (credited to the side that benefits)."""
    sides = {r.match_id: (r.home_id, r.away_id) for r in fixtures.itertuples()}
    plays = plays[plays.match_id.isin(sides)].reset_index(drop=True)
    plays["slice"] = np.clip((plays.minute // slice_minutes).astype(int), 0, n_slices - 1)
    plays["is_goal"] = ((plays.kind == "shot") & (plays.result == "goal")) | (plays.kind == "own_goal")
    out = {}
    for mid, g in plays.groupby("match_id"):
        home, away = sides[mid]
        counts = {}
        for stat, kind in KINDS.items():
            sub = g[g.is_goal] if stat == "goals" else g[g.kind == kind]
            c = np.zeros((2, n_slices))
            for club, sl in zip(sub.club_id, sub.slice):
                if club == home:
                    c[0, sl] += 1
                elif club == away:
                    c[1, sl] += 1
            counts[stat] = c
        out[mid] = counts
    return out


def fit(counts: dict, expected: dict, n_slices: int, slice_minutes: int = 5) -> dict:
    """`expected`: {stat: {match_id: (home, away) expected count for the whole match}}. A match with no expectation
    for a stat is left out of that stat. Returns {"state": {stat: {state: x}}, "time": {stat: [x per slice]}, ...}."""
    out = {"state": {}, "time": {}, "matches": {}, "slice_minutes": slice_minutes}
    for stat in KINDS:
        tot = np.zeros(n_slices)
        n = 0
        for c in counts.values():
            tot += c[stat].sum(axis=0)
            n += 1
        time = tot / max(tot.mean(), 1e-9) if n else np.ones(n_slices)
        num, den, used = {s: 0.0 for s in STATES}, {s: 0.0 for s in STATES}, 0
        exp = expected.get(stat, {})
        for mid, c in counts.items():
            if mid not in exp:
                continue
            used += 1
            by_slice = c["goals"][0] - c["goals"][1]
            diff = np.concatenate([[0], np.cumsum(by_slice)[:-1]]).astype(int)      # home lead at the start of each slice
            for side in (0, 1):
                e = exp[mid][side]
                if e is None or not e == e or e <= 0:
                    continue
                for j in range(n_slices):
                    st = state_of(int(diff[j]) if side == 0 else -int(diff[j]))
                    num[st] += c[stat][side, j]
                    den[st] += e / n_slices * time[j]
        raw = {s: (num[s] / den[s] if den[s] > 0 else 1.0) for s in STATES}
        # A side's pre-match expectation is an average over every score it will pass through, so the multipliers
        # are set against that average (weighted by how long sides spend in each state), not against level play.
        base = (sum(num.values()) / sum(den.values())) if sum(den.values()) > 0 else 1.0
        out["state"][stat] = {s: round(raw[s] / base, 4) for s in STATES}
        out["time"][stat] = [round(float(x), 4) for x in time]
        out["matches"][stat] = used
    return out
