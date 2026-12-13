"""Each player's matchup for one NFL game, from the NFL algorithm's own matchup index (attd/atd_versions.py).

    python3 scripts/nfl-matchups.py 2026_12_GB_LA        writes model/output/nfl_matchups_2026_12_GB_LA.json

Backs: own line against the opposing front, the opponent's run defence, goal-line share, stuffs forced.
Receivers and tight ends: expected dropbacks, yards per target the defence allows to that position, end-zone share,
pressure, red-zone pass rate. Quarterbacks: the average index of their team's three main pass-catchers.
Index of 0.6 or more is a strong matchup, -0.6 or less weak, otherwise neutral (the builder's own cut-offs).
"""
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model" / "nfl"))
from attd import atd_versions as av  # noqa: E402
from attd.defense_report import team_defense  # noqa: E402

STRONG, WEAK = 0.6, -0.6
# Weather changes the tactics (owner, 27 November): outdoors in rain or snow, or in wind of WIND_FROM mph or more, teams run
# more and throw short, so a pass-catcher's or quarterback's matchup moves down a step and a back's moves up a step, but only
# when his run matchup is not already weak: against a stingy run front a team in bad weather throws short instead (DEN @ PIT,
# 27 November: Coleman ran for 26 yards and caught 8 passes). The slip builders apply that condition.
# Red zone (owner, 29 November): each defence's touchdowns allowed by type, ranked league-wide from attd/defense_report.py:
# rushing TDs to backs, TDs to receivers, to tight ends and quarterback rushing TDs. A defence in the bottom eight (fewest
# allowed) is stingy for that type, the top eight soft. The touchdown legs step a scorer's mark by it.
WIND_FROM = 15
gid = sys.argv[1]
season, week = int(gid[:4]), int(gid[5:7])
R = av.build(season, week, [gid])
W = R["W"].copy()
D = team_defense(season, week)
n = len(D)
tag = lambda r: "stingy" if r <= 8 else "soft" if r >= n - 7 else "average"  # noqa: E731


def nth(r) -> str:
    """1 -> 1st, 2 -> 2nd, 11 -> 11th, 22 -> 22nd."""
    r = int(r)
    return f"{r}{'th' if 10 <= r % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(r % 10, 'th')}"


def fewest(r) -> str:
    return "the fewest" if int(r) == 1 else "the most" if int(r) == n else f"{nth(r)} fewest"


g0 = W.iloc[0]
outdoor = str(g0.get("roof_type", "")) in ("outdoors", "open")
# NFL_WX=rain (or snow): the owner's own read of the weather for this run, when the forecast feed lags the sky
forced = __import__("os").environ.get("NFL_WX", "").strip().lower()
# NFL_WX_GAMES="<game id>=rain,<game id>=snow": the same read for the named games only, when one game of a slate has turned
# (owner, 13 December 2026, KC @ CIN: "update weather for KC game its showing higher rain now")
forced = dict(x.split("=", 1) for x in __import__("os").environ.get("NFL_WX_GAMES", "").replace(" ", "").lower().split(",") if "=" in x).get(gid.lower(), forced)
sky = forced if forced in ("rain", "snow") else str(g0.get("wx_cat", ""))
bad = outdoor and (sky in ("rain", "snow") or float(g0.get("wind", 0) or 0) >= WIND_FROM)
weather = {"roof": str(g0.get("roof_type", "")), "surface": "turf" if int(g0.get("is_turf", 0) or 0) else "grass", "sky": sky,
           "temp": float(g0.get("temp", 0) or 0), "wind": float(g0.get("wind", 0) or 0), "bad": bool(bad)}
weather["note"] = (f"{weather['sky']}, {weather['temp']:.0f}°F, wind {weather['wind']:.0f} mph: backs up a step, passing game down a step" if bad
                   else f"{weather['sky']}, {weather['temp']:.0f}°F, wind {weather['wind']:.0f} mph: no weather step")
if forced in ("rain", "snow"):
    weather["note"] += " (the owner's read of the weather)"
out = {"game_id": gid, "weather": weather, "made_by": "scripts/nfl-matchups.py from attd/atd_versions.py", "strong": STRONG, "weak": WEAK, "players": {}, "defences": {}}
for t in W.opp.unique():
    r = D.loc[t]
    out["defences"][t] = {"run": f"{tag(r.r_rb_rush)} against the run ({fewest(r.r_rb_rush)} rush yds to backs of {n})",
                          "wr": f"{tag(r.r_wr_yds)} against receivers ({nth(r.r_wr_yds)} of {n})",
                          "te": f"{tag(r.r_te_yds)} against tight ends ({nth(r.r_te_yds)} of {n})",
                          "td": {pos: {"tag": tag(rank), "text": f"{tag(rank)} in the red zone against {what} ({val:.2f} a game, {fewest(rank)} of {n})"}
                                 for pos, rank, val, what in (("RB", r.r_rb_rushtd, r.rb_rushtd, "backs' rushing TDs"), ("WR", r.r_wr_td, r.wr_td, "receivers' TDs"),
                                                              ("TE", r.r_te_td, r.te_td, "tight ends' TDs"), ("QB", r.r_qb_rushtd, r.qb_rushtd, "quarterback rushing TDs"))}}
pc = W[W.pos_group.isin(["WR", "TE"])].sort_values("p_attd", ascending=False)
for _, r in W.iterrows():
    mx = float(r.mx)
    if r.pos_group == "QB":
        mates = pc[pc.team == r.team].head(3)
        mx = float(mates.mx.mean()) if len(mates) else 0.0
    side = {"RB": "run", "WR": "wr", "TE": "te", "QB": "wr"}.get(r.pos_group, "wr")
    out["players"][r["name"]] = {"team": r.team, "opp": r.opp, "pos": r.pos_group, "index": round(mx, 3),
                                 "tag": "strong" if mx >= STRONG else "weak" if mx <= WEAK else "neutral",
                                 "defence": out["defences"][r.opp][side],
                                 "weather_step": (1 if r.pos_group == "RB" else -1) if bad else 0,
                                 "td_defence": out["defences"][r.opp]["td"].get(r.pos_group, {}).get("text", ""),
                                 "td_tag": out["defences"][r.opp]["td"].get(r.pos_group, {}).get("tag", "average")}
(ROOT / "model" / "output" / f"nfl_matchups_{gid}.json").write_text(json.dumps(out))
print(weather["note"])
for k, v in sorted(out["players"].items(), key=lambda x: -x[1]["index"])[:14]:
    print(f"{k:22s} {v['team']} {v['pos']} {v['index']:+.2f} {v['tag']:7s} {v['defence']}")
