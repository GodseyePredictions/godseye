"""Manager profile: how much a manager changes his team, and when he makes substitutions.

Per manager spell: changes to the starting XI from the club's previous match, split by the rest gap before the
match (short or normal) and by league or cup, and the timing of substitutions. A new manager starts on the league
average (the caller blends by matches).

Who managed whom comes from the hand-kept `data/managers.csv` (club, name, from_date, to_date): no free feed carries
it. A club-season with no manager on file is profiled as one spell with the manager left blank, and says so.
"""
import csv
from pathlib import Path

import pandas as pd

TABLE = Path(__file__).resolve().parents[1] / "data" / "managers.csv"
COLS = ["club", "name", "from_date", "to_date"]


def read_table(path: Path | None = None) -> list[dict]:
    path = path or TABLE
    if not path.exists():
        return []
    return [r for r in csv.DictReader(path.open(encoding="utf-8")) if (r.get("name") or "").strip()]


def manager_on(spells: list[dict], club_name: str, day: str) -> str | None:
    for s in spells:
        if s["club"] == club_name and s["from_date"] <= day and (not s.get("to_date") or day <= s["to_date"]):
            return s["name"]
    return None


def xi_changes(lineups: pd.DataFrame, spots: pd.DataFrame) -> pd.DataFrame:
    """One row per (match, club) with a previous match on file: how many of the XI did not start that one."""
    xi = {k: set(g.player_id) for k, g in lineups[lineups.starter == 1].groupby(["match_id", "club_id"])}
    rows = []
    for r in spots.itertuples():
        now, before = xi.get((r.match_id, r.club_id)), xi.get((r.prev_match_id, r.club_id))
        if not now or not before or len(now) != 11 or len(before) != 11:
            continue
        rows.append({"match_id": r.match_id, "club_id": r.club_id, "season": r.season, "comp": r.comp, "date_utc": r.date_utc,
                     "rest_days": r.rest_days, "changes": len(now - before)})
    return pd.DataFrame(rows)


def build(changes: pd.DataFrame, subs: pd.DataFrame, club_names: dict, leagues: set, spells: list[dict], cfg) -> pd.DataFrame:
    """One row per (club, season, manager). `subs`: match_id, club_id, minute. `leagues`: the league competition ids."""
    if changes.empty:
        return pd.DataFrame()
    short = cfg["context"]["short_rest_days"]
    ch = changes.assign(manager=[manager_on(spells, club_names.get(c, ""), d[:10]) for c, d in zip(changes.club_id, changes.date_utc)],
                        is_league=changes.comp.isin(leagues), short=changes.rest_days < short)
    first = subs.groupby(["match_id", "club_id"]).minute.agg(first_sub="min", mean_sub="mean", subs="size").reset_index()
    ch = ch.merge(first, on=["match_id", "club_id"], how="left")
    rows = []
    for (club, season, mgr), g in ch.groupby(["club_id", "season", "manager"], dropna=False):
        lg, cup = g[g.is_league], g[~g.is_league]
        rows.append({"club_id": club, "club": club_names.get(club), "season": season, "manager": None if pd.isna(mgr) else mgr,
                     "matches": len(g),
                     "changes_league_normal_rest": _mean(lg[~lg.short].changes), "changes_league_short_rest": _mean(lg[lg.short].changes),
                     "changes_cup": _mean(cup.changes), "n_league_short_rest": int(lg.short.sum()), "n_cup": len(cup),
                     "first_sub_minute": _mean(g.first_sub), "mean_sub_minute": _mean(g.mean_sub), "subs_per_match": _mean(g.subs.fillna(0)),
                     "manager_known": int(not pd.isna(mgr))})
    return pd.DataFrame(rows)


def _mean(s: pd.Series):
    s = s.dropna()
    return None if s.empty else round(float(s.mean()), 2)
