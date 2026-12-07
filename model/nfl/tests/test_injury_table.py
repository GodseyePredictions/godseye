import pandas as pd

from attd.scheme import injury_table


def _inputs():
    rosters = pd.DataFrame({"season": [2026, 2026], "team": ["DAL", "DAL"], "gsis_id": ["g1", "g2"],
                            "pfr_id": ["p1", "p2"], "full_name": ["Guard One", "Tackle Two"],
                            "position": ["OL", "OL"]})
    snaps = pd.DataFrame({"season": 2026, "week": [11, 12, 11, 12], "team": "DAL",
                          "player": ["Guard One", "Guard One", "Tackle Two", "Tackle Two"],
                          "pfr_player_id": ["p1", "p1", "p2", "p2"],
                          "offense_pct": [0.6, 0.7, 1.0, 1.0], "defense_pct": 0.0})
    return rosters, snaps


def _row(gsis, pos, name):
    return {"season": 2026, "week": 13, "team": "DAL", "gsis_id": gsis, "position": pos,
            "full_name": name, "report_status": "Out"}


def test_player_on_report_and_personnel_counts_once():
    rosters, snaps = _inputs()
    report = pd.DataFrame([_row("g1", "G", "Guard One")])
    personnel = pd.DataFrame([_row("g1", "OL", "Guard One")])
    alone = injury_table(report, snaps, rosters)
    both = injury_table(pd.concat([report, personnel], ignore_index=True), snaps, rosters)
    assert round(alone.own_ol_out.iloc[0], 3) == 0.65
    assert round(both.own_ol_out.iloc[0], 3) == 0.65


def test_two_players_still_both_count():
    rosters, snaps = _inputs()
    inj = pd.DataFrame([_row("g1", "G", "Guard One"), _row("g2", "OL", "Tackle Two")])
    assert round(injury_table(inj, snaps, rosters).own_ol_out.iloc[0], 3) == 1.65
