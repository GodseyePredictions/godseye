"""Phase 1 checks (python3 -m soccer.run_daily check). Writes soccer/output/phase1_check.json and prints a summary.

1. Settlement bake-off: team shots, shots on target, corners, fouls and cards for recent matches, ESPN against
   football-data.co.uk. Two independent counts that disagree show where stat definitions differ. If hand-entered
   bet365 results are in data/manual/settlement/, ESPN's player counts are compared with how bet365 settled them.
2. Fixture coverage: every club in the five leagues, fixtures per competition this season.
3. Row counts and the share of empty values in every column of every table.
"""
import csv
import json
from pathlib import Path

import pandas as pd

from soccer import names, store

OUT = Path(__file__).parent / "output"


def coverage(con, cfg) -> dict:
    season = cfg["seasons"]["current"]
    fx = store.read(con, "SELECT * FROM fixtures WHERE season=?", [season])
    out = {"season": season, "competitions": {}, "clubs": {}, "flags": []}
    if fx.empty:
        out["flags"].append("no fixtures for the current season: the ESPN pull has not run or every slug came back empty")
        return out
    for comp, g in fx.groupby("comp"):
        out["competitions"][comp] = int(len(g))
    for slug in cfg["competitions"]["europe"] + [v for vs in cfg["competitions"]["cups"].values() for v in vs] + \
            [v["espn"] for v in cfg["leagues"].values()]:
        if slug not in out["competitions"]:
            out["flags"].append(f"{slug}: no fixtures this season (wrong slug, or the competition has not been drawn yet)")
    for key, lg in cfg["leagues"].items():
        league_fx = fx[fx.comp == lg["espn"]]
        clubs = sorted(set(league_fx.home_id) | set(league_fx.away_id))
        if league_fx.size and len(clubs) != lg["clubs"]:
            out["flags"].append(f"{lg['name']}: {len(clubs)} clubs found, expected {lg['clubs']}")
        for cid in clubs:
            mine = fx[(fx.home_id == cid) | (fx.away_id == cid)]
            nm = (league_fx[league_fx.home_id == cid].home.tolist() + league_fx[league_fx.away_id == cid].away.tolist() or [cid])[0]
            per = {c: int(n) for c, n in mine.groupby("comp").size().items()}
            out["clubs"][cid] = {"name": nm, "league": key, "fixtures": per}
            n_league = per.get(lg["espn"], 0)
            if n_league != lg["matches"]:
                out["flags"].append(f"{nm}: {n_league} {lg['name']} fixtures, expected {lg['matches']}")
    return out


def bakeoff(con, cfg) -> dict:
    stats = cfg["checks"]["bakeoff_stats"]
    n = cfg["checks"]["bakeoff_matches"]
    espn = store.read(con, """SELECT t.*, f.home, f.away, f.home_id, f.away_id FROM team_match_stats t
                              JOIN fixtures f ON f.match_id = t.match_id
                              WHERE t.source='espn' AND f.league IS NOT NULL AND f.state='final'
                              ORDER BY f.date_utc DESC""")
    fd = store.read(con, "SELECT * FROM team_match_stats WHERE source='football-data'")
    out = {"compared": 0, "mismatches": [], "unmatched_clubs": [], "by_stat": {}}
    if espn.empty or fd.empty:
        out["note"] = "nothing to compare yet: needs both the ESPN and the football-data.co.uk pulls"
        return out
    clubs = store.read(con, "SELECT DISTINCT home_id AS id, home AS name FROM fixtures UNION SELECT DISTINCT away_id, away FROM fixtures")
    aliases = {(r.source, r.name): r.club_id for r in store.read(con, "SELECT * FROM club_aliases").itertuples()}
    find = names.matcher(dict(zip(clubs.id, clubs.name)), aliases)
    fd = fd.assign(espn_club=[find("football-data", c[3:]) for c in fd.club_id], day=fd.date_utc.str[:10])
    out["unmatched_clubs"] = sorted({c[3:] for c, e in zip(fd.club_id, fd.espn_club) if pd.isna(e)})
    fd_idx = {(r.day, r.espn_club): r for r in fd.itertuples() if not pd.isna(r.espn_club)}
    seen = []
    for mid, g in espn.groupby("match_id", sort=False):
        if len(seen) >= n:
            break
        day = g.date_utc.iloc[0][:10]
        pairs = [(r, fd_idx.get((day, r.club_id))) for r in g.itertuples()]
        if any(f is None for _, f in pairs):
            continue
        seen.append(mid)
        for e, f in pairs:
            for s in stats:
                ev, fv = getattr(e, s), getattr(f, s)
                if pd.isna(ev) or pd.isna(fv):
                    continue
                b = out["by_stat"].setdefault(s, {"compared": 0, "differ": 0})
                b["compared"] += 1
                if int(ev) != int(fv):
                    b["differ"] += 1
                    out["mismatches"].append({"match": f"{g.home.iloc[0]} v {g.away.iloc[0]}", "date": day, "club": e.club_id,
                                              "stat": s, "espn": int(ev), "football_data": int(fv)})
    out["compared"] = len(seen)
    return out


def settlement(con, cfg) -> dict:
    """Hand-entered bet365 results (data/manual/settlement/*.csv: date, home, away, player, stat, value) against ESPN."""
    folder = store.MANUAL / "settlement"
    rows = []
    for p in sorted(folder.glob("*.csv")) if folder.exists() else []:
        for r in csv.DictReader(p.open()):
            rows.append(r)
    if not rows:
        return {"note": "no hand-entered bet365 results yet (data/manual/settlement/)", "compared": 0, "mismatches": []}
    pms = store.read(con, """SELECT p.*, l.name, f.home, f.away FROM player_match_stats p
                             JOIN lineups l ON l.match_id=p.match_id AND l.player_id=p.player_id
                             JOIN fixtures f ON f.match_id=p.match_id WHERE p.source='espn'""")
    pms["day"] = pms.date_utc.str[:10]
    out = {"compared": 0, "mismatches": [], "not_found": []}
    for r in rows:
        hit = pms[(pms.day == r["date"]) & (pms.name.map(names.norm) == names.norm(r["player"]))]
        if hit.empty or r["stat"] not in hit.columns:
            out["not_found"].append(r)
            continue
        out["compared"] += 1
        ev = hit.iloc[0][r["stat"]]
        if pd.isna(ev) or float(ev) != float(r["value"]):
            out["mismatches"].append({**r, "espn": None if pd.isna(ev) else int(ev)})
    return out


def run(con, cfg) -> dict:
    report = {"bakeoff": bakeoff(con, cfg), "settlement": settlement(con, cfg), "coverage": coverage(con, cfg),
              "tables": store.counts_and_nulls(con)}
    warn = cfg["checks"]["null_rate_warn"]
    report["empty_columns"] = [f"{t['table']}.{c} {r:.0%}" for t in report["tables"] for c, r in t["null_rate"].items() if r > warn]
    OUT.mkdir(exist_ok=True)
    (OUT / "phase1_check.json").write_text(json.dumps(report, indent=1, default=str))
    return report


def summary(report: dict) -> str:
    b, s, c = report["bakeoff"], report["settlement"], report["coverage"]
    lines = ["PHASE 1 CHECK", "", f"Bake-off (ESPN v football-data.co.uk): {b.get('compared', 0)} matches compared"]
    for stat, v in b.get("by_stat", {}).items():
        lines.append(f"  {stat:8s} {v['differ']} of {v['compared']} team counts differ")
    if b.get("unmatched_clubs"):
        lines.append(f"  clubs not matched to ESPN (add to club_aliases): {', '.join(b['unmatched_clubs'][:20])}")
    if b.get("note"):
        lines.append(f"  {b['note']}")
    lines += ["", f"bet365 settlement v ESPN: {s.get('compared', 0)} player stats compared, {len(s.get('mismatches', []))} differ"]
    if s.get("note"):
        lines.append(f"  {s['note']}")
    lines += ["", f"Fixture coverage {c.get('season')}: {len(c.get('clubs', {}))} clubs, "
              f"{sum(c.get('competitions', {}).values())} fixtures in {len(c.get('competitions', {}))} competitions"]
    lines += [f"  ! {f}" for f in c.get("flags", [])[:40]]
    lines += ["", "Rows per table:"]
    lines += [f"  {t['table']:20s} {t['rows']}" for t in report["tables"]]
    if report["empty_columns"]:
        lines += ["", "Columns more than a quarter empty:"] + [f"  {x}" for x in report["empty_columns"][:60]]
    return "\n".join(lines)
