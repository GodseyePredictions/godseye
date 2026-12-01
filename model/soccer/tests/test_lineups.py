"""Phase 4 maths: start chances, the confirmed XI, substitution curves and roles, on made-up squads."""
import numpy as np
import pandas as pd
import pytest

from soccer import lineups, minutes, roles


# ------------------------------------------------------------------ start chances
def test_scale_to_makes_chances_add_up():
    p = np.array([0.9, 0.8, 0.6, 0.3, 0.1])
    s = lineups.scale_to(p, 2.0)
    assert s.sum() == pytest.approx(2.0, abs=1e-6) and list(np.argsort(-s)) == [0, 1, 2, 3, 4]      # the order never changes
    assert list(lineups.scale_to(np.array([0.2, 0.3]), 10.0)) == [1.0, 1.0]                          # fewer players than places


def squad_rows(mid, club, starters, bench, minutes_of=None):
    rows = [{"match_id": mid, "club_id": club, "player_id": p, "starter": 1, "pos": "G" if p.startswith("k") else "CM", "minutes": (minutes_of or {}).get(p, 90)} for p in starters]
    return rows + [{"match_id": mid, "club_id": club, "player_id": p, "starter": 0, "pos": "SUB", "minutes": (minutes_of or {}).get(p, 0)} for p in bench]


def made_up(cfg):
    xi = ["k1"] + [f"o{i}" for i in range(1, 11)]
    lu = pd.DataFrame(squad_rows("m1", "A", xi, ["k2", "b1", "b2"]) + squad_rows("m2", "A", xi, ["k2", "b1", "b2"]) +
                      squad_rows("m3", "A", ["k1", "b1"] + [f"o{i}" for i in range(2, 11)], ["k2", "o1", "b2"]))
    spots = pd.DataFrame([{"match_id": m, "club_id": "A", "comp": "eng.1", "season": 2026, "date_utc": d, "rest_days": r, "importance": 0.3, "next_importance": 0.3}
                          for m, d, r in (("m1", "2026-08-01T15:00Z", None), ("m2", "2026-08-08T15:00Z", 7.0), ("m3", "2026-08-11T19:00Z", 3.2), ("m4", "2026-08-15T15:00Z", 3.8))])
    played = pd.DataFrame([{"player_id": r["player_id"], "date_utc": dict(m1="2026-08-01T15:00Z", m2="2026-08-08T15:00Z", m3="2026-08-11T19:00Z")[r["match_id"]],
                            "minutes": r["minutes"], "started": r["starter"]} for r in lu.to_dict("records")])
    return lineups.frame(lu, spots, played, {("m3", "o2")}, {"eng.1"}, cfg)


def test_frame_uses_only_earlier_squads(cfg):
    f = made_up(cfg).set_index(["match_id", "player_id"])
    assert "m1" not in f.index.get_level_values(0)                              # nothing is known before the first match
    assert (f.loc[("m2", "o1"), "started_last"], f.loc[("m2", "o1"), "start_share"], f.loc[("m2", "o1"), "started"]) == (1, 1.0, 1)
    assert f.loc[("m3", "b1"), "started_last"] == 0 and f.loc[("m3", "b1"), "started"] == 1 and f.loc[("m3", "o1"), "started"] == 0
    assert f.loc[("m3", "o1"), "short_rest"] == 1 and f.loc[("m2", "o1"), "short_rest"] == 0
    m4 = f.xs("m4")
    assert pd.isna(m4.loc["o1", "started"])                                     # not played yet: features, no answer
    assert m4.loc["o1", "start_share"] == pytest.approx(2 / 3) and m4.loc["b1", "start_share"] == pytest.approx(1 / 3)
    assert m4.loc["o2", "sent_off_last"] == 1 and m4.loc["o3", "sent_off_last"] == 0
    assert m4.loc["k1", "group"] == "G" and m4.loc["o3", "group"] == "M" and m4.loc["o3", "load_7"] == pytest.approx(1.0)   # 90 minutes inside 7 days; the match exactly 7 days back is outside


def test_start_chances_sum_to_a_keeper_and_ten_and_pick_an_xi(cfg):
    f = made_up(cfg)
    model = lineups.fit(f, cfg)
    p = lineups.start_probs(f[f.match_id == "m4"], model)
    assert p[p.group == "G"].p_start.sum() == pytest.approx(1.0, abs=1e-4) and p[p.group != "G"].p_start.sum() == pytest.approx(10.0, abs=1e-4)
    xi = lineups.predicted_xi(p)
    assert len(xi) == 11 and len(xi & {"k1", "k2"}) == 1


def test_confirmed_xi_makes_it_certain():
    doc = {"rosters": [{"team": {"id": "9"}, "roster": [{"starter": True, "athlete": {"id": str(i)}} for i in range(11)] + [{"starter": False, "athlete": {"id": "50"}}]},
                       {"team": {"id": "8"}, "roster": []}]}
    xi = lineups.confirmed_xi(doc)
    assert list(xi) == ["espn:9"] and len(xi["espn:9"]) == 11                   # the side not posted yet is left as it was
    probs = pd.DataFrame([{"match_id": "m", "club_id": "espn:9", "player_id": "espn:0", "p_start": 0.6, "comp": "eng.1", "season": 2026, "date_utc": "d"},
                          {"match_id": "m", "club_id": "espn:9", "player_id": "espn:50", "p_start": 0.7, "comp": "eng.1", "season": 2026, "date_utc": "d"},
                          {"match_id": "m", "club_id": "espn:8", "player_id": "espn:77", "p_start": 0.4, "comp": "eng.1", "season": 2026, "date_utc": "d"}])
    out = lineups.apply_confirmed(probs, xi).set_index("player_id")
    assert out.loc["espn:0", "p_start"] == 1.0 and out.loc["espn:50", "p_start"] == 0.0 and out.loc["espn:77", "p_start"] == 0.4
    assert out.loc["espn:5", "p_start"] == 1.0 and out.loc["espn:5", "confirmed"] == 1 and out.loc["espn:77", "confirmed"] == 0   # a starter outside the pool is added


# ------------------------------------------------------------------ minutes
ENDS = [45, 50, 55, 60, 65, 70, 75, 80, 85, 90]


def player(**kw):
    return {"match_id": "m", "club_id": "A", "player_id": "p", "group": "F", "min_on": None, "min_off": None, "sent_off": 0, "club_habit": 0.6,
            "load_7": 0.0, "long_layoff": 0, "regular": 0.0} | kw


def test_person_slices_follow_the_score_and_stop_at_the_event():
    goals = {"m": [(10.0, "A"), (52.0, "B"), (58.0, "B")]}
    rows = minutes.person_slices(pd.DataFrame([player(min_off=63)]), goals, {("m", "p"): 50.0}, ENDS, "off")
    assert list(rows.slice) == [0, 1, 2, 3, 4] and list(rows.event) == [0, 0, 0, 0, 1]      # off in the 60 to 65 stretch
    assert list(rows.state) == ["level", "lead1", "lead1", "level", "trail1"]               # the score at the start of each stretch
    assert list(rows.booked) == [0, 0, 0, 1, 1]                                             # booked at 50: counts from the next stretch
    full = minutes.person_slices(pd.DataFrame([player()]), {}, {}, ENDS, "off")
    assert len(full) == 10 and full.event.sum() == 0                                        # played to the end
    red = minutes.person_slices(pd.DataFrame([player(min_off=30, sent_off=1)]), {}, {}, ENDS, "off")
    assert len(red) == 1 and red.event.sum() == 0                                           # a sending-off is not a substitution
    on = minutes.person_slices(pd.DataFrame([player(min_on=71)]), {}, {}, ENDS, "on")
    assert list(on.slice) == list(range(7)) and on.event.iloc[-1] == 1                     # on at 71: the 70 to 75 stretch
    assert minutes.slice_of(94, ENDS) == 9 and minutes.state_of(-3) == "trail2" and minutes.state_of(1) == "lead1"


def test_expected_minutes_from_a_curve():
    mids = [27.0] + [(a + b) / 2 for a, b in zip(ENDS[:-1], ENDS[1:])]
    never = np.zeros(10)
    assert minutes.expected_minutes(never, ENDS, "off", mids) == (90.0, 1.0)
    h = np.zeros(10); h[4] = 1.0                                                           # certain to come off between 60 and 65
    assert minutes.expected_minutes(h, ENDS, "off", mids) == (62.5, 0.0)
    assert minutes.expected_minutes(h, ENDS, "on", mids) == (27.5, 0.0)                    # on at 62.5 plays 27.5
    half = np.zeros(10); half[9] = 0.5
    m, stay = minutes.expected_minutes(half, ENDS, "off", mids)
    assert m == pytest.approx(0.5 * 87.5 + 0.5 * 90) and stay == 0.5


def test_fitted_curve_learns_who_comes_off():
    rng = np.random.default_rng(2)
    ps = []
    for i in range(3000):
        grp = "F" if i % 2 else "D"
        off = None
        for j, end in enumerate(ENDS[1:], start=1):
            if rng.random() < (0.12 if grp == "F" else 0.02):
                off = end - 2
                break
        ps.append(player(match_id=f"m{i}", player_id=f"p{i}", group=grp, min_off=off))
    rows = minutes.person_slices(pd.DataFrame(ps), {}, {}, ENDS, "off")
    model = minutes.fit(rows, ENDS, "off", 1.0)
    mids = [27.0] + [(a + b) / 2 for a, b in zip(ENDS[:-1], ENDS[1:])]
    f = minutes.expected_minutes(minutes.curve(player(group="F"), model, ENDS), ENDS, "off", mids)
    d = minutes.expected_minutes(minutes.curve(player(group="D"), model, ENDS), ENDS, "off", mids)
    assert f[0] < d[0] and f[1] == pytest.approx(0.88 ** 9, abs=0.04) and d[1] == pytest.approx(0.98 ** 9, abs=0.03)
    mix = minutes.state_mix(rows, ENDS)
    assert len(mix) == 10 and mix[0] == {"level": 1.0}


# ------------------------------------------------------------------ roles
def test_role_shares_are_scaled_by_time_on_the_pitch(cfg):
    pms = pd.DataFrame([{"match_id": "m1", "player_id": "p", "club_id": "A", "date_utc": "2026-10-01T15:00Z", "minutes": 45, "shots": 2, "sot": 1, "xg": 0.3, "xa": 0.1, "key_passes": 1, "fouls": 1, "offsides": 0},
                        {"match_id": "m1", "player_id": "q", "club_id": "A", "date_utc": "2026-10-01T15:00Z", "minutes": 90, "shots": 2, "sot": 0, "xg": 0.2, "xa": 0.0, "key_passes": 0, "fouls": 3, "offsides": 1},
                        {"match_id": "old", "player_id": "p", "club_id": "A", "date_utc": "2024-10-01T15:00Z", "minutes": 90, "shots": 9, "sot": 9, "xg": 3.0, "xa": 0.0, "key_passes": 0, "fouls": 0, "offsides": 0}])
    team = pd.DataFrame([{"match_id": "m1", "club_id": "A", "date_utc": "2026-10-01T15:00Z", "shots": 10, "sot": 4, "xg": 1.0, "fouls": 10, "offsides": 2},
                         {"match_id": "old", "club_id": "A", "date_utc": "2024-10-01T15:00Z", "shots": 9, "sot": 9, "xg": 3.0, "fouls": 1, "offsides": 0}])
    shots = pd.DataFrame([{"match_id": "m1", "club_id": "A", "player_id": "p", "player2_id": "q", "situation": "penalty", "xg": 0.76, "date_utc": "2026-10-01T15:00Z"},
                          {"match_id": "m1", "club_id": "A", "player_id": "q", "player2_id": "p", "situation": "corner", "xg": 0.1, "date_utc": "2026-10-01T15:00Z"}])
    starts = pd.DataFrame([{"player_id": "p", "pos": "F", "date_utc": "2026-10-01T15:00Z"}, {"player_id": "q", "pos": "CD-L", "date_utc": "2026-10-01T15:00Z"}])
    r = roles.build(pms, team, shots, starts, "2026-12-01T00:00:00+00:00", cfg).set_index("player_id")
    assert r.loc["p", "shot_share"] == pytest.approx(2 / (10 * 0.5)) and r.loc["q", "shot_share"] == pytest.approx(0.2)   # half a match on: half the team's shots to share
    assert r.loc["p", "shots_p90"] == 4.0 and r.loc["p", "matches"] == 1                 # the match two years ago is outside the window
    assert r.loc["p", "group"] == "F" and r.loc["q", "group"] == "D" and r.loc["p", "thin"] == 1
    assert r.loc["p", "penalty_rank"] == 1 and r.loc["p", "corner_delivery_share"] == 1.0 and pd.isna(r.loc["q", "penalty_rank"])
