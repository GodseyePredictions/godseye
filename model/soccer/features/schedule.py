"""Schedule spots: rest, congestion and travel for every club in every match, across every competition.

Built from the fixture list alone, which is public ahead of time, so nothing here can leak a result. A club's
matches in the league, the cups and Europe are put in one line by kick-off time; rest and congestion are counted
along that line.

Travel is great-circle distance. A club is taken to start from its home ground: an away match is a round trip from
there. `trip_km` is the one-way distance to this match (0 at home), `km_last_N` is the round-trip distance covered in
the last N days, and `prev_europe_away` marks a European away trip as the previous match. A venue with no
coordinates gives no distance (None), never a guess; the caller lists those venues.
"""
import math
from datetime import datetime

import pandas as pd


def km(a: dict | None, b: dict | None, radius: float) -> float | None:
    if not a or not b or a.get("lat") is None or b.get("lat") is None:
        return None
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(h))


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def home_grounds(fixtures: pd.DataFrame) -> dict:
    """{(club_id, season): venue}: where the club played most of its home matches that season."""
    f = fixtures[fixtures.venue.notna()]
    if f.empty:
        return {}
    n = f.groupby(["home_id", "season", "venue"]).size().reset_index(name="n").sort_values("n")
    return {(r.home_id, r.season): r.venue for r in n.itertuples()}      # the largest count is written last


def build(fixtures: pd.DataFrame, stadiums: dict, europe: set, cfg) -> pd.DataFrame:
    """One row per (match, club). `fixtures`: every match in every competition (postponed ones left out by the
    caller). `stadiums`: {venue: {lat, lon}}. `europe`: the European competitions' ids."""
    c = cfg["context"]
    radius, windows = c["earth_radius_km"], c["windows_days"]
    homes = home_grounds(fixtures)
    f = fixtures.sort_values(["date_utc", "match_id"])
    long = pd.concat([f.assign(club_id=f.home_id, opp_id=f.away_id, is_home=1), f.assign(club_id=f.away_id, opp_id=f.home_id, is_home=0)])
    rows = []
    for club, g in long.sort_values(["date_utc", "match_id"]).groupby("club_id", sort=False):
        recs = list(g.itertuples())
        times = [_t(r.date_utc) for r in recs]
        trips = []
        for r in recs:
            base = stadiums.get(homes.get((club, r.season)))
            here = stadiums.get(r.venue)
            trips.append(0.0 if r.is_home and here is not None else km(base, here, radius))
        for i, r in enumerate(recs):
            prev, nxt = (recs[i - 1], times[i - 1]) if i else (None, None), (recs[i + 1], times[i + 1]) if i + 1 < len(recs) else (None, None)
            row = {"match_id": r.match_id, "club_id": club, "opp_id": r.opp_id, "is_home": r.is_home, "comp": r.comp, "season": r.season,
                   "date_utc": r.date_utc,
                   "rest_days": None if prev[0] is None else round((times[i] - prev[1]).total_seconds() / 86400, 2),
                   "days_to_next": None if nxt[0] is None else round((nxt[1] - times[i]).total_seconds() / 86400, 2),
                   "prev_comp": prev[0].comp if prev[0] is not None else None, "next_comp": nxt[0].comp if nxt[0] is not None else None,
                   "prev_match_id": prev[0].match_id if prev[0] is not None else None,
                   "next_match_id": nxt[0].match_id if nxt[0] is not None else None,
                   "prev_europe_away": int(prev[0] is not None and prev[0].comp in europe and not prev[0].is_home),
                   "trip_km": None if trips[i] is None else round(trips[i], 1),
                   "prev_trip_km": None if not i or trips[i - 1] is None else round(trips[i - 1], 1)}
            for w in windows:
                inside = [j for j in range(i) if (times[i] - times[j]).total_seconds() < w * 86400]
                row[f"matches_last_{w}"] = len(inside)
                legs = [trips[j] for j in inside]
                row[f"km_last_{w}"] = None if any(x is None for x in legs) else round(2 * sum(legs), 1)
            rows.append(row)
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    opp = out[["match_id", "club_id", "rest_days"]].rename(columns={"club_id": "opp_id", "rest_days": "opp_rest_days"})
    out = out.merge(opp, on=["match_id", "opp_id"], how="left")
    out["rest_diff"] = out.rest_days - out.opp_rest_days
    return out.sort_values(["date_utc", "match_id", "is_home"]).reset_index(drop=True)


def missing_venues(fixtures: pd.DataFrame, stadiums: dict) -> list[str]:
    """Venues in the fixture list with no coordinates."""
    return sorted({v for v in fixtures.venue.dropna().unique() if stadiums.get(v, {}).get("lat") is None})
