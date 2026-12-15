"""The displaced-back hold (attd/early.py atd_parlay_pool): which backs a returning teammate keeps off touchdown parlays."""
import pandas as pd

from attd import early as E


def _backs(rows):
    cols = ["name", "team", "pos_group", "p_attd", "singles_only", "returning", "games_back", "sh_carries_lag1", "carries_e3"]
    return pd.DataFrame(rows, columns=cols)


def _held(W, monkeypatch):
    monkeypatch.setattr(E, "override_names", lambda: [])
    ok, held = E.atd_parlay_pool(W, {})
    return set(ok.name), {h[0]: h[2] for h in held}


def test_a_third_back_in_his_first_game_back_displaces_no_one(monkeypatch):
    # LA, 3 December 2026: Rivers returns having carried 34% three weeks ago; Williams carried 26% last week behind Corum
    W = _backs([("Corum", "LA", "RB", 0.42, False, False, 99, 0.68, 15.8),
                ("Williams", "LA", "RB", 0.42, False, False, 99, 0.26, 13.6),
                ("Rivers", "LA", "RB", 0.09, True, True, 0, 0.34, 5.5)])
    ok, held = _held(W, monkeypatch)
    assert ok == {"Corum", "Williams"} and held == {}


def test_a_lead_back_in_his_first_game_back_displaces_the_fill_in(monkeypatch):
    # KC, 3 December 2026: Walker returns having carried 62% in his last game; Johnson carried 89% while he was out
    W = _backs([("Walker", "KC", "RB", 0.53, True, True, 0, 0.62, 18.9),
                ("Johnson", "KC", "RB", 0.35, False, False, 99, 0.89, 12.4)])
    ok, held = _held(W, monkeypatch)
    assert ok == set()
    assert held["Johnson"] == "displaced: Walker is back (he had 62% of the carries in his last game before the absence)"


def test_a_back_who_has_played_one_game_back_displaces_whoever_he_out_carried(monkeypatch):
    W = _backs([("Starter", "DET", "RB", 0.50, True, True, 1, 0.60, 14.0),
                ("Second", "DET", "RB", 0.30, False, False, 99, 0.30, 9.0),
                ("Other", "GB", "RB", 0.40, False, False, 99, 0.20, 8.0)])
    ok, held = _held(W, monkeypatch)
    assert ok == {"Other"}
    assert held == {"Second": "displaced: Starter is back and out-carried him last game"}


def test_the_owners_override_lifts_the_hold(monkeypatch):
    W = _backs([("Walker", "KC", "RB", 0.53, True, True, 0, 0.62, 18.9),
                ("Johnson", "KC", "RB", 0.35, False, False, 99, 0.89, 12.4)])
    monkeypatch.setattr(E, "override_names", lambda: ["Johnson"])
    ok, held = E.atd_parlay_pool(W, {})
    assert set(ok.name) == {"Johnson"} and held == []


def test_without_games_back_the_old_same_game_comparison_stands(monkeypatch):
    W = _backs([("Starter", "DET", "RB", 0.50, True, True, 1, 0.60, 14.0),
                ("Second", "DET", "RB", 0.30, False, False, 99, 0.30, 9.0)]).drop(columns="games_back")
    ok, held = _held(W, monkeypatch)
    assert ok == set() and list(held) == ["Second"]


def test_a_displaced_back_carries_no_props_leg():
    # owner, 3 December 2026: his legs are rated on the snaps he had as the starter, so none goes on a slip
    held = [("Johnson", "KC", "displaced: Walker is back (he had 62% of the carries in his last game before the absence)"),
            ("Purdy", "SF", "backup-QB offence (Jones)")]
    L = pd.DataFrame([("Johnson", "KC", "rec", 2), ("Johnson", "KC", "rush_yds", 30), ("Rice", "KC", "rec", 3),
                      ("Purdy", "SF", "pass_yds", 200), ("Johnson", "DAL", "rec", 2)], columns=["name", "team", "market", "k"])
    out = E.drop_displaced(L, held)
    assert list(zip(out.name, out.team)) == [("Rice", "KC"), ("Purdy", "SF"), ("Johnson", "DAL")]


def test_with_no_displaced_back_the_legs_are_left_as_they_are():
    L = pd.DataFrame([("Rice", "KC", "rec", 3)], columns=["name", "team", "market", "k"])
    assert E.drop_displaced(L, [("Purdy", "SF", "backup-QB offence (Jones)")]) is L
    assert E.drop_displaced(L, []) is L



def test_an_override_reaches_the_player_rows_and_every_pool(monkeypatch, tmp_path):
    # 13 December 2026: Brock Bowers was cleared for touchdown parlays and still shown as a single
    from attd import site
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "ticket_overrides.txt").write_text("Brock Bowers\n")
    monkeypatch.setattr(E, "ROOT", tmp_path)
    F = pd.DataFrame({"name": ["Brock Bowers", "Other Guy", "Brock Bowers"], "game_id": ["g1", "g1", "g2"],
                      "singles_only": [True, True, True], "returning": [True, True, True], "fresh_role": [1, 1, 1]})
    S = pd.DataFrame({"started": [False, True]}, index=["g1", "g2"])
    F_all, pool = site.week_frames(F, S)
    assert list(F_all.singles_only) == [False, True, False] and list(F_all.returning) == [False, True, False]
    assert list(pool.game_id) == ["g1", "g1"] and list(pool.singles_only) == [False, True]


def test_no_override_leaves_the_holds(monkeypatch, tmp_path):
    from attd import site
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "ticket_overrides.txt").write_text("")
    monkeypatch.setattr(E, "ROOT", tmp_path)
    F = pd.DataFrame({"name": ["Brock Bowers"], "game_id": ["g1"], "singles_only": [True], "returning": [True]})
    F_all, _ = site.week_frames(F, pd.DataFrame({"started": [False]}, index=["g1"]))
    assert list(F_all.singles_only) == [True]
