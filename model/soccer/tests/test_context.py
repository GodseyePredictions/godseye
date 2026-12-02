"""Phase 2 (context) on a made-up league: rest and travel, player load, match importance, manager profiles."""
import numpy as np
import pandas as pd
import pytest

from soccer.features import importance, load, managers, schedule

KM_PER_DEGREE = 6371.0 * np.pi / 180          # one degree of longitude on the equator
WHERE = {"A Park": {"lat": 0.0, "lon": 0.0}, "B Ground": {"lat": 0.0, "lon": 1.0}, "C Arena": {"lat": 0.0, "lon": 10.0}}


def fx(mid, day, home, away, venue, comp="lg", hg=None, ag=None, season=2026, hour=15):
    done = hg is not None
    return {"match_id": mid, "comp": comp, "season": season, "date_utc": f"{day}T{hour:02d}:00Z", "home_id": home, "away_id": away,
            "home": home, "away": away, "venue": venue, "state": "final" if done else "pre", "home_goals": hg, "away_goals": ag}


# ------------------------------------------------------------------ schedule
def spots(cfg):
    f = pd.DataFrame([fx("m1", "2026-08-01", "A", "B", "A Park", hg=1, ag=0), fx("m1b", "2026-08-01", "C", "D", "C Arena", hg=0, ag=0),
                      fx("m2", "2026-08-05", "C", "A", "C Arena", comp="uefa.champions", hg=0, ag=0, hour=19),
                      fx("m3", "2026-08-08", "B", "A", "B Ground"), fx("m4", "2026-08-20", "D", "A", "Nowhere")])
    return schedule.build(f, WHERE, {"uefa.champions"}, cfg).set_index(["match_id", "club_id"])


def test_rest_congestion_and_next_match(cfg):
    s = spots(cfg)
    assert pd.isna(s.loc[("m1", "A"), "rest_days"]) and s.loc[("m1", "A"), "days_to_next"] == pytest.approx(4.17, abs=0.01)
    assert s.loc[("m2", "A"), "rest_days"] == pytest.approx(4.17, abs=0.01)        # 1 Aug 15:00 to 5 Aug 19:00
    assert s.loc[("m3", "A"), "rest_days"] == pytest.approx(2.83, abs=0.01)        # 5 Aug 19:00 to 8 Aug 15:00
    assert (s.loc[("m3", "A"), "matches_last_7"], s.loc[("m3", "A"), "matches_last_14"]) == (1, 2)   # exactly 7 days back is outside
    assert s.loc[("m4", "A"), "matches_last_14"] == 1 and s.loc[("m4", "A"), "matches_last_30"] == 3
    assert s.loc[("m3", "A"), "prev_comp"] == "uefa.champions" and s.loc[("m2", "A"), "next_match_id"] == "m3"
    assert s.loc[("m3", "A"), "rest_diff"] == pytest.approx(2.83 - 7.0, abs=0.01)  # B last played on 1 August


def test_travel_is_round_trips_from_the_home_ground(cfg):
    s = spots(cfg)
    assert s.loc[("m1", "A"), "trip_km"] == 0.0
    assert s.loc[("m2", "A"), "trip_km"] == pytest.approx(10 * KM_PER_DEGREE, abs=0.2)
    assert s.loc[("m3", "A"), "trip_km"] == pytest.approx(KM_PER_DEGREE, abs=0.2)
    assert s.loc[("m3", "A"), "prev_europe_away"] == 1 and s.loc[("m2", "A"), "prev_europe_away"] == 0
    assert s.loc[("m3", "A"), "km_last_7"] == pytest.approx(20 * KM_PER_DEGREE, abs=0.3)      # out to C and back
    assert s.loc[("m4", "A"), "km_last_14"] == pytest.approx(2 * KM_PER_DEGREE, abs=0.3)      # only the trip to B is inside 14 days


def test_a_venue_without_coordinates_gives_no_distance(cfg):
    s = spots(cfg)
    assert pd.isna(s.loc[("m4", "D"), "trip_km"]) and pd.isna(s.loc[("m4", "A"), "trip_km"])   # the venue is not on file
    f = pd.DataFrame([fx("m4", "2026-08-20", "D", "A", "Nowhere")])
    assert schedule.missing_venues(f, WHERE) == ["Nowhere"]
    assert schedule.km(WHERE["A Park"], None, 6371.0) is None


# ------------------------------------------------------------------ player load
def test_player_load_counts_only_what_came_before_kick_off(cfg):
    played = pd.DataFrame([{"player_id": "p", "date_utc": "2026-08-01T15:00Z", "minutes": 90, "started": 1},
                           {"player_id": "p", "date_utc": "2026-08-10T15:00Z", "minutes": 30, "started": 0},
                           {"player_id": "p", "date_utc": "2026-08-12T15:00Z", "minutes": 90, "started": 1}])
    squads = pd.DataFrame([{"match_id": "m", "club_id": "A", "player_id": "p", "date_utc": "2026-08-12T15:00Z"},
                           {"match_id": "m", "club_id": "A", "player_id": "new", "date_utc": "2026-08-12T15:00Z"}])
    got = load.build(squads, played, cfg).set_index("player_id")
    assert (got.loc["p", "min_last_7"], got.loc["p", "min_last_14"], got.loc["p", "starts_last_14"]) == (30.0, 120.0, 1)   # not the match itself
    assert got.loc["p", "days_since_played"] == 2.0
    assert got.loc["new", "min_last_30"] == 0.0 and pd.isna(got.loc["new", "days_since_played"])


# ------------------------------------------------------------------ importance
def test_outcome_chances():
    p = {"slope": 1.0, "home": 1.3, "draw": 0.8}
    h, d, a = importance.probs(1.5, 1.5, p)
    assert h + d + a == pytest.approx(1.0) and h > a                                # level sides: the home side is favoured
    h2, d2, a2 = importance.probs(2.3, 0.8, p)
    assert h2 > h and d2 < d                                                        # a mismatch is drawn less often


def test_table_and_shrunk_strength():
    res = pd.DataFrame([{"home_id": "A", "away_id": "B", "home_goals": 2, "away_goals": 0}, {"home_id": "B", "away_id": "A", "home_goals": 1, "away_goals": 1}])
    t = importance.table(res, ["A", "B", "C"])
    assert t == {"A": [4, 2], "B": [1, 2], "C": [0, 0]}
    s = importance.strengths(t, 6.0, 1.37)
    assert s["C"] == pytest.approx(1.37) and s["A"] == pytest.approx((4 + 6 * 1.37) / 8) and s["A"] > s["C"] > s["B"]


def test_fit_recovers_the_settings_that_made_the_results():
    rng = np.random.default_rng(1)
    true = {"slope": 1.2, "home": 1.4, "draw": 0.8}
    sh, sa = rng.uniform(0.6, 2.4, 20000), rng.uniform(0.6, 2.4, 20000)
    h, d, _ = importance.probs(sh, sa, true)
    u = rng.random(20000)
    samples = pd.DataFrame({"s_home": sh, "s_away": sa, "result": np.where(u < h, 0, np.where(u < h + d, 1, 2))})
    got = importance.fit(samples, {"slope": [0.8, 1.2, 1.6], "home": [1.0, 1.4, 1.8], "draw": [0.6, 0.8, 1.0]})
    assert (got["slope"], got["home"], got["draw"]) == (1.2, 1.4, 0.8) and got["matches"] == 20000


def league(last_day_scores=None):
    """Four clubs, everyone plays everyone twice (12 matches). A wins all its first five; the last day is A v B and C v D."""
    rows, n, day = [], 0, 1
    pairs = [("A", "B"), ("C", "D"), ("A", "C"), ("B", "D"), ("A", "D"), ("B", "C"), ("B", "A"), ("D", "C"), ("C", "A"), ("D", "B")]
    for h, a in pairs:
        n += 1
        hg, ag = (3, 0) if h == "A" else (0, 3) if a == "A" else (1, 1)
        rows.append(fx(f"m{n}", f"2026-08-{day:02d}", h, a, "x", hg=hg, ag=ag))
        day += 2 if n % 2 == 0 else 0
    rows += [fx("last1", "2026-09-01", "D", "A", "x"), fx("last2", "2026-09-01", "C", "B", "x")]
    return pd.DataFrame(rows)


def test_a_settled_title_is_a_dead_rubber_and_a_decider_is_not(cfg):
    c = cfg["context"]["importance"]
    c["sims"], c["min_sims_per_outcome"] = 4000, 50
    targets = {"title": (1, 1), "relegation": (4, 4)}
    params = {"slope": 1.0, "home": 1.3, "draw": 0.8}
    rows = importance.table_stage(league(), targets, params, cfg, np.random.default_rng(3), "league", 0.5)
    last = {(r["match_id"], r["club_id"]): r for r in rows if r["match_id"].startswith("last")}
    a = last[("last1", "A")]
    assert a["swing_title"] == 0.0 and a["swing_relegation"] == 0.0 and a["dead_rubber"] == 1 and a["importance"] == 0.0   # A is champion already
    b, c2 = last[("last2", "B")], last[("last2", "C")]
    assert b["swing_relegation"] < -0.3 and c2["swing_relegation"] < -0.3            # B, C and D are level: losing can send you down
    assert b["dead_rubber"] == 0 and b["importance"] > 0.5
    first = next(r for r in rows if r["match_id"] == "m1" and r["club_id"] == "A")
    assert first["swing_title"] > 0.05 and first["dead_rubber"] == 0                  # the opening day moves the title odds


def test_only_results_before_the_day_are_used(cfg):
    cfg["context"]["importance"]["sims"] = 500
    f = league()
    targets, params = {"title": (1, 1)}, {"slope": 1.0, "home": 1.3, "draw": 0.8}
    early = [r for r in importance.table_stage(f, targets, params, cfg, np.random.default_rng(5), "league", 0.5) if r["match_id"] == "m1"]
    f2 = f.copy()
    f2.loc[f2.match_id == "m9", ["home_goals", "away_goals"]] = [9, 0]              # change a later result
    again = [r for r in importance.table_stage(f2, targets, params, cfg, np.random.default_rng(5), "league", 0.5) if r["match_id"] == "m1"]
    assert early == again


def test_groups_are_the_clubs_that_play_each_other():
    f = pd.DataFrame([fx("a", "2026-09-01", "A", "B", "x"), fx("b", "2026-09-01", "C", "D", "x"), fx("c", "2026-09-08", "B", "E", "x")])
    assert sorted(sorted(g) for g in importance.groups(f)) == [["A", "B", "E"], ["C", "D"]]


def test_knockout_rules(cfg):
    f = pd.DataFrame([fx("l1", "2027-02-10", "A", "B", "x", comp="uefa.champions", hg=3, ag=0), fx("l2", "2027-02-17", "B", "A", "x", comp="uefa.champions"),
                      fx("o1", "2027-02-10", "C", "D", "x", comp="uefa.champions", hg=1, ag=1), fx("o2", "2027-02-17", "D", "C", "x", comp="uefa.champions"),
                      fx("final", "2027-05-30", "A", "C", "x", comp="uefa.champions")])
    rows = {(r["match_id"], r["club_id"]): r for r in importance.knockout(f, set(), cfg, domestic=False)}
    k = cfg["context"]["importance"]["knockout"]
    two_ties = next(v for size, v in k["importance_by_round_ties"] if 2 <= size)
    assert rows[("l1", "A")]["leg"] == 1 and rows[("l1", "A")]["importance"] == two_ties
    assert rows[("l2", "A")]["leg"] == 2 and rows[("l2", "A")]["first_leg_lead"] == 3 and rows[("l2", "B")]["first_leg_lead"] == -3
    assert rows[("l2", "A")]["importance"] == pytest.approx(two_ties * 0.3)          # three up from the first leg: a rotation match
    assert rows[("o2", "C")]["importance"] == pytest.approx(two_ties * 1.0)          # level after the first leg
    assert rows[("final", "A")]["importance"] == 1.0 and rows[("final", "A")]["leg"] is None
    cup = pd.DataFrame([fx("c1", "2026-09-20", "A", "Minnows", "x", comp="eng.league_cup")])
    r = {x["club_id"]: x for x in importance.knockout(cup, {"A", "B"}, cfg, domestic=True)}
    assert r["A"]["opp_lower_division"] == 1 and r["Minnows"]["opp_lower_division"] == 0
    assert r["A"]["importance"] == pytest.approx(r["Minnows"]["importance"] * k["lower_division_factor"])


# ------------------------------------------------------------------ managers
def test_xi_changes_and_profile(cfg):
    xi = lambda mid, club, ids: [{"match_id": mid, "club_id": club, "player_id": f"{club}{i}", "starter": 1} for i in ids]
    lineups = pd.DataFrame(xi("m1", "A", range(11)) + xi("m2", "A", range(3, 14)) + xi("m3", "A", range(3, 14)) +
                           [{"match_id": "m2", "club_id": "A", "player_id": "A99", "starter": 0}])
    sp = pd.DataFrame([{"match_id": "m2", "club_id": "A", "prev_match_id": "m1", "season": 2026, "comp": "eng.league_cup", "date_utc": "2026-08-05T19:00Z", "rest_days": 3.2},
                       {"match_id": "m3", "club_id": "A", "prev_match_id": "m2", "season": 2026, "comp": "eng.1", "date_utc": "2026-08-12T15:00Z", "rest_days": 6.8},
                       {"match_id": "m1", "club_id": "A", "prev_match_id": None, "season": 2026, "comp": "eng.1", "date_utc": "2026-08-01T15:00Z", "rest_days": None}])
    ch = managers.xi_changes(lineups, sp).set_index("match_id")
    assert ch.loc["m2", "changes"] == 3 and ch.loc["m3", "changes"] == 0 and "m1" not in ch.index
    subs = pd.DataFrame([{"match_id": "m2", "club_id": "A", "minute": 60}, {"match_id": "m2", "club_id": "A", "minute": 80}])
    spells = [{"club": "Club A", "name": "First Boss", "from_date": "2026-07-01", "to_date": "2026-08-08"},
              {"club": "Club A", "name": "Second Boss", "from_date": "2026-08-09", "to_date": ""}]
    prof = managers.build(ch.reset_index(), subs, {"A": "Club A"}, {"eng.1"}, spells, cfg).set_index("manager")
    assert prof.loc["First Boss", "changes_cup"] == 3.0 and prof.loc["First Boss", "first_sub_minute"] == 60.0
    assert prof.loc["First Boss", "subs_per_match"] == 2.0 and prof.loc["Second Boss", "changes_league_normal_rest"] == 0.0
    blank = managers.build(ch.reset_index(), subs, {"A": "Club A"}, {"eng.1"}, [], cfg)
    assert len(blank) == 1 and blank.iloc[0].manager is None and blank.iloc[0].manager_known == 0     # no manager on file: one spell, left blank
    assert managers.manager_on(spells, "Club A", "2026-08-09") == "Second Boss" and managers.manager_on(spells, "Club B", "2026-08-09") is None
