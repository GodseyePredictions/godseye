"""The engine's own Elo: one number per club that is comparable across leagues.

Needed to set a Bundesliga side against a Serie A side in Europe and a top-flight side against a lower-division cup
opponent. The build plan named ClubElo for this; it serves plain http only and cannot be reached from a cloud
session, so the engine keeps its own from every club match on file (leagues, cups, Europe), which is where clubs
from different leagues meet. Used for context only (cups and Europe carry no tickets).
"""
import pandas as pd


def expected(r_home: float, r_away: float, home_edge: float) -> float:
    return 1.0 / (1.0 + 10 ** (-(r_home + home_edge - r_away) / 400.0))


def run(fixtures: pd.DataFrame, top_clubs: set, cfg) -> pd.DataFrame:
    """One row per (match, club): the club's rating before the match. `fixtures`: finished club matches in date order."""
    c = cfg["elo"]
    rating: dict[str, float] = {}
    rows = []
    for r in fixtures.sort_values(["date_utc", "match_id"]).itertuples():
        rh = rating.setdefault(r.home_id, c["start_top"] if r.home_id in top_clubs else c["start_other"])
        ra = rating.setdefault(r.away_id, c["start_top"] if r.away_id in top_clubs else c["start_other"])
        rows.append({"match_id": r.match_id, "club_id": r.home_id, "date_utc": r.date_utc, "elo": round(rh, 1)})
        rows.append({"match_id": r.match_id, "club_id": r.away_id, "date_utc": r.date_utc, "elo": round(ra, 1)})
        if pd.isna(r.home_goals) or pd.isna(r.away_goals):
            continue
        e = expected(rh, ra, c["home_edge"])
        s = 1.0 if r.home_goals > r.away_goals else 0.5 if r.home_goals == r.away_goals else 0.0
        k = c["k"] * (1 + c["margin_bonus"] * max(0, abs(int(r.home_goals - r.away_goals)) - 1))
        rating[r.home_id], rating[r.away_id] = rh + k * (s - e), ra - k * (s - e)
    return pd.DataFrame(rows)
