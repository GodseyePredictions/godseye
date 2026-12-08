"""Which defenders an upcoming game is projected with."""
import pandas as pd

from attd import defenders as DF


def frames():
    sched = pd.DataFrame([
        {"season": 2026, "week": 12, "game_id": "2026_12_AAA_BBB", "gameday": "2026-11-29", "home_team": "BBB", "away_team": "AAA",
         "home_score": 20.0},
        {"season": 2026, "week": 13, "game_id": "2026_13_AAA_CCC", "gameday": "2026-12-03", "home_team": "CCC", "away_team": "AAA",
         "home_score": float("nan")},
        {"season": 2026, "week": 13, "game_id": "2026_13_DDD_EEE", "gameday": "2026-12-07", "home_team": "EEE", "away_team": "DDD",
         "home_score": float("nan")},
    ])
    dg = pd.DataFrame([{"game_id": "2026_12_AAA_BBB", "season": 2026, "week": 12, "team": "AAA", "player": name, "pkey": key,
                        "unit": "CB"} for name, key in (("Old Scratch", "g1"), ("New Scratch", "g2"), ("Sent Away", "g3"),
                                                        ("On The Report", "g4"), ("Plays", "g5"))])
    rosters = pd.DataFrame([{"season": 2026, "week": 13, "team": "AAA", "gsis_id": k, "status": "ACT"} for k in ("g1", "g2", "g3", "g4", "g5")])
    injuries = pd.DataFrame([{"season": 2026, "week": 13, "gsis_id": "g4", "report_status": "Out"}])
    return sched, dg, rosters, injuries


def personnel(tmp_path, monkeypatch, rows):
    pd.DataFrame(rows, columns=["name", "team", "status", "note", "as_of"]).to_csv(tmp_path / "personnel.csv", index=False)
    monkeypatch.setattr(DF.D, "DATA_DIR", tmp_path)


def test_an_old_inactive_row_does_not_bar_a_defender_this_week(tmp_path, monkeypatch):
    sched, dg, rosters, injuries = frames()
    personnel(tmp_path, monkeypatch, [
        ("Old Scratch", "AAA", "OUT", "Official inactive Nov 15 (DB)", "2026-11-15"),
        ("New Scratch", "AAA", "OUT", "ESPN Out (CB, Knee)", "2026-12-03"),
        ("Sent Away", "AAA", "OUT", "Traded to BBB on Wednesday", "2026-11-04"),
    ])
    up = DF.projected_defenders(2026, 13, sched, rosters, None, injuries, dg)
    assert set(up.pkey) == {"g1", "g5"}
    assert set(up.game_id) == {"2026_13_AAA_CCC"}


def test_a_row_for_another_team_does_not_bar_a_namesake(tmp_path, monkeypatch):
    sched, dg, rosters, injuries = frames()
    personnel(tmp_path, monkeypatch, [("Plays", "ZZZ", "OUT", "ESPN Out (CB, Knee)", "2026-12-03"),
                                     ("Old Scratch", None, "IR", "Injured reserve", "2026-10-01")])
    up = DF.projected_defenders(2026, 13, sched, rosters, None, injuries, dg)
    assert set(up.pkey) == {"g2", "g3", "g5"}


def test_the_week_runs_to_its_last_game_day(tmp_path):
    sched, _, _, _ = frames()
    pd.DataFrame([("Monday Before", "AAA", "OUT", "inactive", "2026-11-30"), ("Monday Night", "AAA", "OUT", "inactive", "2026-12-07"),
                  ("After", "AAA", "OUT", "inactive", "2026-12-08")],
                 columns=["name", "team", "status", "note", "as_of"]).to_csv(tmp_path / "personnel.csv", index=False)
    assert DF.personnel_out(sched, 2026, 13, tmp_path / "personnel.csv") == {("AAA", "mondaynight")}


def test_a_defender_now_rostered_elsewhere_is_dropped(tmp_path, monkeypatch):
    sched, dg, rosters, injuries = frames()
    personnel(tmp_path, monkeypatch, [])
    rosters.loc[rosters.gsis_id == "g5", "team"] = "ZZZ"   # moved on; still ACT with his new team
    up = DF.projected_defenders(2026, 13, sched, rosters, None, injuries, dg)
    assert set(up.pkey) == {"g1", "g2", "g3"}
