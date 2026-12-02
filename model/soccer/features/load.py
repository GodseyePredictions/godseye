"""Player load: the minutes each player has in his legs going into a match, across every competition.

For every player named in a match-day squad: minutes played and matches started in the last 7, 14 and 30 days
(windows in config), and days since he last played. Only matches that kicked off before this one are counted, so
the row is what was known at kick-off. National-team minutes are counted when the international competitions are
in the store (they come from the same feed with the same player ids).
"""
from datetime import datetime

import numpy as np
import pandas as pd


def _secs(s: pd.Series) -> np.ndarray:
    return np.array([datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp() for x in s])


def build(squads: pd.DataFrame, played: pd.DataFrame, cfg) -> pd.DataFrame:
    """`squads`: one row per (match_id, club_id, player_id, date_utc), the players to describe.
    `played`: one row per (player_id, date_utc, minutes, started) for every appearance in any competition."""
    windows = cfg["context"]["windows_days"]
    if squads.empty:
        return pd.DataFrame()
    played = played.assign(t=_secs(played.date_utc)).sort_values("t")
    by_player = {p: (g.t.to_numpy(), np.concatenate([[0.0], np.cumsum(g.minutes.fillna(0).to_numpy(float))]),
                     np.concatenate([[0], np.cumsum(g.started.fillna(0).to_numpy(int))]))
                 for p, g in played.groupby("player_id", sort=False)}
    squads = squads.assign(t=_secs(squads.date_utc))
    out = {f"min_last_{w}": [] for w in windows} | {f"starts_last_{w}": [] for w in windows} | {"days_since_played": []}
    for pid, t in zip(squads.player_id, squads.t):
        hist = by_player.get(pid)
        if hist is None:
            for w in windows:
                out[f"min_last_{w}"].append(0.0); out[f"starts_last_{w}"].append(0)
            out["days_since_played"].append(None)
            continue
        times, mins, starts = hist
        hi = np.searchsorted(times, t, side="left")           # appearances strictly before this kick-off
        for w in windows:
            lo = np.searchsorted(times, t - w * 86400, side="right")
            lo = min(lo, hi)
            out[f"min_last_{w}"].append(float(mins[hi] - mins[lo])); out[f"starts_last_{w}"].append(int(starts[hi] - starts[lo]))
        out["days_since_played"].append(round((t - times[hi - 1]) / 86400, 2) if hi else None)
    return squads.drop(columns="t").assign(**out)
