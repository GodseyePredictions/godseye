"""Phase 3 maths: the xG model, ratings, the score matrix, Elo and the backtest's scoring."""
import numpy as np
import pandas as pd
import pytest

from soccer import backtest
from soccer.ingest import espn_plays
from soccer.sim import elo, ratings, score_matrix, xg


# ------------------------------------------------------------------ plays
def test_shot_text_is_read():
    t = "Attempt saved. A Player (Club) header from the centre of the box is saved. Assisted by B Player with a cross following a corner."
    assert espn_plays.body(t, "shot-on-target") == "head" and espn_plays.situation(t, "shot-on-target") == "corner"
    assert espn_plays.ASSIST.search(t).group(1) == "cross"
    assert espn_plays.situation("Goal! X converts the penalty", "penalty---scored") == "penalty"
    assert espn_plays.situation("right footed shot from outside the box following a fast break", "shot-off-target") == "fast_break"
    assert espn_plays.body("left footed shot", "goal") == "left" and espn_plays.minute(1, 2880) == 45.0 and espn_plays.minute(2, 3000) == 50.0


def test_plays_parse_names_to_squad_ids():
    doc = {"header": {"competitions": [{"competitors": [{"team": {"id": "1", "displayName": "Home FC"}}, {"team": {"id": "2", "displayName": "Away FC"}}]}]},
           "commentary": [
               {"play": {"id": "10", "type": {"type": "shot-blocked"}, "text": "Attempt blocked. José Sá (Home FC) right footed shot from outside the box is blocked. Assisted by Al Bo.",
                         "period": {"number": 1}, "clock": {"value": 600}, "team": {"displayName": "Home FC"},
                         "participants": [{"athlete": {"displayName": "José Sá"}}, {"athlete": {"displayName": "Al Bo"}}], "fieldPositionX": 80.0, "fieldPositionY": 40.0}},
               {"play": {"id": "11", "type": {"type": "offside"}, "text": "Offside, Away FC. Cy Dee tries a through ball, but Ed Fox is caught offside.",
                         "period": {"number": 2}, "clock": {"value": 3000}, "team": {"displayName": "Away FC"}, "participants": [{"athlete": {"displayName": "Cy Dee"}}]}},
               {"play": {"id": "12", "type": {"type": "kickoff"}, "text": "First Half begins.", "period": {"number": 1}, "clock": {"value": 0}}}]}
    squads = {"espn:1": {"jose sa": "p1", "al bo": "p2"}, "espn:2": {"cy dee": "p3", "ed fox": "p4"}}
    fx = {"match_id": "m", "comp": "eng.1", "date_utc": "2026-08-01T15:00Z", "known_at": "2026-08-01T18:00:00+00:00"}
    rows, notes = espn_plays.parse(doc, fx, squads)
    shot, off = rows
    assert (shot["kind"], shot["result"], shot["player_id"], shot["player2_id"], shot["assist"], shot["minute"]) == ("shot", "blocked", "p1", "p2", "pass", 10.0)
    assert (off["kind"], off["player_id"], off["player2_id"]) == ("offside", "p4", "p3")       # the player caught, then the passer
    assert len(rows) == 2 and notes == {"player_not_in_squad": 0, "offside_player_not_read": 0}


# ------------------------------------------------------------------ xG
def shots_frame(n=6000, seed=0):
    rng = np.random.default_rng(seed)
    dx, dy = rng.uniform(1, 30, n), rng.uniform(-15, 15, n)
    head = rng.random(n) < 0.15
    dist, ang = xg.geometry(dx, dy)
    p = 1 / (1 + np.exp(-(-3.0 - 0.8 * dist / 10 + 2.2 * ang - 0.9 * head)))
    return pd.DataFrame({"x": 100 - dx / 1.05, "y": 50 + dy / 0.68, "body": np.where(head, "head", "right"), "situation": "open", "assist": "pass",
                         "result": np.where(rng.random(n) < p, "goal", "missed"), "date_utc": "2025-09-01T15:00Z"}), p


def test_geometry():
    d, a = xg.geometry([11.0, 11.0], [0.0, 20.0])
    assert d[0] == pytest.approx(11.0) and a[0] == pytest.approx(2 * np.arctan(3.66 / 11.0)) and a[1] < a[0]   # wide of the posts: a narrower goal


def test_both_coordinate_formats_land_on_the_same_metres(cfg):
    pen = lambda x, y: {"x": x, "y": y, "situation": "penalty"}
    old = pd.DataFrame([pen(0.22, 0.5)] * 60 + [{"x": 0.44, "y": 0.5, "situation": "open"}, {"x": 0.0, "y": 0.0, "situation": "open"}])
    new = pd.DataFrame([pen(88.5, 50.0)] * 60 + [{"x": 77.0, "y": 50.0, "situation": "open"}])
    m = xg.metres(pd.concat([old, new], ignore_index=True), cfg)
    assert m.dx.iloc[0] == pytest.approx(11.0) and m.dx.iloc[62] == pytest.approx(11.0)        # the spot is 11 metres in both
    assert m.dx.iloc[60] == pytest.approx(22.0) and m.dx.iloc[-1] == pytest.approx(22.0)       # twice as far out in both
    assert np.isnan(m.dx.iloc[61])                                                            # (0, 0) in the old form is no position


def test_xg_model_learns_distance_angle_and_headers(cfg):
    cfg["xg"]["min_penalties"] = 10 ** 9
    shots, true_p = shots_frame()
    shots = xg.metres(shots, cfg)
    model = xg.fit(shots, cfg)
    got = xg.predict(shots, model)
    assert got.sum() == pytest.approx((shots.result == "goal").sum(), rel=0.01)               # totals match on the shots it was fitted on
    assert np.corrcoef(got, true_p)[0, 1] > 0.97
    assert model["weights"]["head"] < 0 and model["weights"]["angle"] > 0
    pen = shots.head(3).assign(situation="penalty")
    assert list(xg.predict(pen, model)) == [model["penalty"]] * 3
    lost = shots.head(2).assign(dx=np.nan)
    assert list(xg.predict(lost, model)) == [model["mean"]] * 2                                # no position: the average, never a guess at where


def test_each_season_is_scored_by_a_model_from_earlier_seasons(cfg):
    cfg["xg"]["min_shots_to_fit"], cfg["xg"]["min_penalties"] = 1000, 10 ** 9
    a, _ = shots_frame(3000, 1)
    b, _ = shots_frame(3000, 2)
    both = pd.concat([a.assign(date_utc="2024-09-01T15:00Z"), b.assign(date_utc="2025-09-01T15:00Z")], ignore_index=True)
    scored, report = xg.build(both, cfg)
    assert set(scored[scored.season == 2024].xg_model) == {"fit on 2024"} and set(scored[scored.season == 2025].xg_model) == {"fit before 2025"}
    flipped = both.copy()
    flipped.loc[flipped.date_utc.str.startswith("2025"), "result"] = "goal"                    # change what happened in the later season
    again, _ = xg.build(flipped, cfg)
    assert np.allclose(scored.xg, again.xg)                                                    # its xG does not move: it never saw those results


# ------------------------------------------------------------------ ratings
def league_frame(strength: dict, rounds=6, seed=0):
    rng = np.random.default_rng(seed)
    clubs, rows, day = list(strength), [], pd.Timestamp("2025-08-01", tz="UTC")
    for r in range(rounds):
        for h in clubs:
            for a in clubs:
                if h == a:
                    continue
                lh, la = 1.6 * strength[h][0] * strength[a][1], 1.2 * strength[a][0] * strength[h][1]
                rows.append({"home_id": h, "away_id": a, "date": day, "season": 2025, "xg_home": lh, "xg_away": la,
                             "goals_home": rng.poisson(lh), "goals_away": rng.poisson(la)})
                day += pd.Timedelta(days=1)
    return pd.DataFrame(rows)


P = {"half_life_days": 365.0, "prior_matches": 0.0, "goal_mix": 0.0, "rounds": 25, "promoted_min_clubs": 1}


def test_ratings_recover_attack_defence_and_home_advantage():
    true = {"A": (1.4, 0.7), "B": (1.0, 1.0), "C": (0.8, 1.1), "D": (0.8, 1.2)}
    m = league_frame(true)
    r = ratings.fit(m, m.date.max() + pd.Timedelta(days=1), P)
    scale_a, scale_d = np.mean([v[0] for v in true.values()]), np.mean([v[1] for v in true.values()])
    for c, (a, d) in true.items():
        assert r["clubs"][c]["attack"] / r["clubs"]["B"]["attack"] == pytest.approx(a / 1.0, rel=0.02)
        assert r["clubs"][c]["defence"] / r["clubs"]["B"]["defence"] == pytest.approx(d / 1.0, rel=0.02)
    lam = ratings.expected_goals(r, "A", "D")
    assert lam[0] > lam[1] and r["home"] > r["away"]
    assert lam[0] * (m.xg_home.sum() + m.xg_away.sum()) / (m.goals_home.sum() + m.goals_away.sum()) == pytest.approx(1.6 * 1.4 * 1.2, rel=0.03)


def test_ratings_use_only_matches_before_the_day_and_weigh_recent_ones_more():
    m = league_frame({"A": (1.0, 1.0), "B": (1.0, 1.0)}, rounds=10)
    cut = m.date.iloc[10]
    early = ratings.fit(m, cut, P)
    m2 = m.copy()
    m2.loc[m2.date >= cut, "xg_home"] = 9.0
    assert ratings.fit(m2, cut, P)["clubs"] == early["clubs"] and early["matches"] == 10
    assert list(ratings.weights(np.array([0.0, 270.0, 540.0]), 270.0)) == pytest.approx([1.0, 0.5, 0.25])
    m3 = league_frame({"A": (1.0, 1.0), "B": (1.0, 1.0), "C": (1.0, 1.0)}, rounds=10)
    recent = (m3.date > m3.date.max() - pd.Timedelta(days=12)) & (m3.home_id == "A")
    m3.loc[recent, "xg_home"] = 4.0                                             # A turns strong in its last home matches
    end = m3.date.max() + pd.Timedelta(days=1)
    fast, slow = ratings.fit(m3, end, P | {"half_life_days": 5.0}), ratings.fit(m3, end, P)
    assert fast["clubs"]["A"]["attack"] / fast["clubs"]["B"]["attack"] > slow["clubs"]["A"]["attack"] / slow["clubs"]["B"]["attack"] > 1.0


def test_a_new_club_is_shrunk_toward_its_prior():
    m = league_frame({"A": (1.0, 1.0), "B": (1.0, 1.0), "C": (1.0, 1.0)}, rounds=1)
    end = m.date.max() + pd.Timedelta(days=1)
    plain = ratings.fit(m, end, P | {"prior_matches": 20.0})
    weak = ratings.fit(m, end, P | {"prior_matches": 20.0}, {"C": (0.8, 1.2)})
    assert weak["clubs"]["C"]["attack"] < plain["clubs"]["C"]["attack"] and weak["clubs"]["C"]["defence"] > plain["clubs"]["C"]["defence"]
    assert ratings.expected_goals(plain, "A", "Z", {"Z": (0.8, 1.2)})[1] < ratings.expected_goals(plain, "A", "B")[1]   # a club never seen takes its prior


# ------------------------------------------------------------------ score matrix
def test_score_matrix_markets_add_up():
    m = score_matrix.matrix(1.6, 1.1, -0.08)
    mk = score_matrix.markets(m)
    assert m.sum() == pytest.approx(1.0) and mk["home"] + mk["draw"] + mk["away"] == pytest.approx(1.0)
    assert mk["home_or_draw"] == pytest.approx(mk["home"] + mk["draw"]) and mk["home"] > mk["away"]
    assert mk["over_0.5"] == pytest.approx(1 - m[0, 0]) and mk["over_0.5"] > mk["over_1.5"] > mk["over_2.5"] > mk["over_3.5"]
    assert mk["btts"] == pytest.approx(1 - m[0, :].sum() - m[:, 0].sum() + m[0, 0])


def test_low_score_correction_moves_the_four_low_scores():
    plain, dc = score_matrix.matrix(1.3, 1.1, 0.0), score_matrix.matrix(1.3, 1.1, -0.1)
    assert dc[0, 0] > plain[0, 0] and dc[1, 1] > plain[1, 1] and dc[1, 0] < plain[1, 0] and dc[0, 1] < plain[0, 1]
    assert score_matrix.markets(dc)["draw"] > score_matrix.markets(plain)["draw"]


def test_rho_is_recovered_from_scores():
    rng = np.random.default_rng(4)
    m = score_matrix.matrix(1.4, 1.2, -0.12)
    flat = rng.choice(m.size, 40000, p=m.ravel())
    scores = np.column_stack(np.unravel_index(flat, m.shape))
    lams = np.tile([1.4, 1.2], (40000, 1))
    assert score_matrix.fit_rho(lams, scores, [-0.2, -0.16, -0.12, -0.08, -0.04, 0.0, 0.04]) == pytest.approx(-0.12, abs=0.041)


# ------------------------------------------------------------------ Elo and the backtest's scoring
def test_elo(cfg):
    fx = pd.DataFrame([{"match_id": "1", "date_utc": "2025-08-01T15:00Z", "home_id": "T", "away_id": "M", "home_goals": 4, "away_goals": 0},
                       {"match_id": "2", "date_utc": "2025-08-08T15:00Z", "home_id": "M", "away_id": "T", "home_goals": None, "away_goals": None}])
    rows = elo.run(fx, {"T"}, cfg).set_index(["match_id", "club_id"]).elo
    assert rows[("1", "T")] == cfg["elo"]["start_top"] and rows[("1", "M")] == cfg["elo"]["start_other"]
    assert rows[("2", "T")] > rows[("1", "T")] and rows[("2", "M")] < rows[("1", "M")]          # the rating before each match
    assert rows[("2", "T")] - rows[("1", "T")] == pytest.approx(rows[("1", "M")] - rows[("2", "M")])
    assert elo.expected(1500, 1500, 60) > 0.5 and elo.expected(1500, 1500, 0) == 0.5


def test_calibration_and_the_70_calls(cfg):
    sel = pd.DataFrame({"p": [0.70] * 100 + [0.20] * 100, "hit": [1] * 71 + [0] * 29 + [1] * 20 + [0] * 80})
    cal = backtest.calibration(sel, cfg)
    assert cal["calls_70"] == {"selections": 100, "model": 0.7, "hit": 0.71, "gap": 0.01, "pass": True}
    bad = backtest.calibration(pd.DataFrame({"p": [0.70] * 100, "hit": [1] * 60 + [0] * 40}), cfg)
    assert bad["calls_70"]["gap"] == -0.1 and bad["calls_70"]["pass"] is False


def test_selections_cover_every_match_market(cfg):
    pred = pd.DataFrame([{"match_id": "m", "season": 2025, "lam_home": 1.5, "lam_away": 1.0, "goals_home": 2, "goals_away": 1}])
    sel = backtest.selections(pred, -0.08, cfg).set_index("selection")
    assert sel.loc["home", "hit"] == 1 and sel.loc["draw", "hit"] == 0 and sel.loc["home_or_draw", "hit"] == 1 and sel.loc["draw_or_away", "hit"] == 0
    assert sel.loc["over_2.5", "hit"] == 1 and sel.loc["under_2.5", "hit"] == 0 and sel.loc["over_3.5", "hit"] == 0 and sel.loc["btts", "hit"] == 1
    assert sel.loc["over_2.5", "p"] + sel.loc["under_2.5", "p"] == pytest.approx(1.0)
    assert set(sel.market) == {"result", "double_chance", "total_goals", "btts"}
    assert backtest.quick_loss(pred) == pytest.approx(backtest.result_log_loss(pred, 0.0, cfg), abs=1e-6)
