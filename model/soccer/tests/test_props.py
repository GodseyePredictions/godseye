"""Phase 5 maths: the count distributions, a player's history and share, and each market's own rules."""
import numpy as np
import pandas as pd
import pytest

from soccer import backtest_props
from soccer.props import assists, base, cards, corners, goals, offsides, shots, sot


def test_negative_binomial_tail():
    m = np.array([1.5])
    assert base.nb_sf(0, m, 3.0)[0] == 1.0
    assert base.nb_sf(1, m, None)[0] == pytest.approx(1 - np.exp(-1.5))                 # Poisson
    assert base.nb_sf(1, m, 1e9)[0] == pytest.approx(1 - np.exp(-1.5))                  # a huge size is Poisson
    assert base.nb_sf(1, m, 2.0)[0] == pytest.approx(1 - (2 / 3.5) ** 2)                # P(0) = (r / (r + mean)) ^ r
    assert base.nb_sf(1, m, 2.0)[0] < base.nb_sf(1, m, None)[0]                         # more spread: more zeros
    pmf = base.nb_pmf(1.5, 2.0, 40)
    assert pmf.sum() == pytest.approx(1.0, abs=1e-6) and (pmf * np.arange(len(pmf))).sum() == pytest.approx(1.5, abs=1e-3)


def test_size_is_recovered_and_poisson_is_kept_when_it_fits():
    rng = np.random.default_rng(0)
    mean = rng.uniform(0.5, 4, 30000)
    spread = rng.negative_binomial(3.0, 3.0 / (3.0 + mean))
    assert base.fit_size(mean, spread, [1, 2, 3, 4, 8, 20]) in (3.0, 4.0, 2.0) and base.fit_size(mean, spread, [1, 2, 3, 4, 8, 20]) == 3.0
    assert base.fit_size(mean, rng.poisson(mean), [1, 2, 3]) is None


def test_a_leg_is_averaged_over_when_he_comes_off():
    h = np.array([[0.0, 0.5, 0.0], [0.0, 0.0, 0.0]])                                      # player 1: even chance of leaving in the second stretch
    leave, finish = base.leave_probs(h)
    assert list(leave[0]) == [0.0, 0.5, 0.0] and finish[0] == 0.5 and finish[1] == 1.0
    mids = [27.0, 60.0, 80.0]
    p = base.leg_prob(1, np.array([2.0, 2.0]), None, leave, finish, mids)
    assert p[1] == pytest.approx(1 - np.exp(-2.0))
    assert p[0] == pytest.approx(0.5 * (1 - np.exp(-2.0)) + 0.5 * (1 - np.exp(-2.0 * 60 / 90))) and p[0] < p[1]


def line(mid, day, pid, mins, **kw):
    d = {"match_id": mid, "date_utc": day, "player_id": pid, "minutes": mins, "group": "F"} | {s: 0 for s in base.STATS} | {f"team_{s}": 0 for s in base.TEAM_STATS}
    return d | kw


def test_running_history_is_what_came_before_and_fades():
    rows = pd.DataFrame([line("m1", "2026-01-01T15:00Z", "p", 90, shots=4, team_shots=10), line("m2", "2026-09-01T15:00Z", "p", 45, shots=1, team_shots=20),
                         line("m3", "2026-09-08T15:00Z", "p", 90, shots=9, team_shots=9), line("m3", "2026-09-08T15:00Z", "q", 90)])
    r = base.running(rows, half_life=243.0).set_index(["match_id", "player_id"])
    assert r.loc[("m1", "p"), "pre_minutes"] == 0 and r.loc[("m3", "q"), "pre_matches"] == 0      # nothing before the first match
    assert r.loc[("m2", "p"), "pre_shots"] == pytest.approx(4 * 0.5, rel=1e-3)                    # 243 days on: half the weight
    w = 0.5 ** (7 / 243)
    assert r.loc[("m3", "p"), "pre_shots"] == pytest.approx(4 * 0.5 * w + 1, rel=1e-2)
    assert r.loc[("m3", "p"), "pre_team_shots"] == pytest.approx(10 * 0.5 * w + 20 * 0.5 * w, rel=1e-2)   # half of m2's 20: he was on for half of it
    assert r.loc[("m3", "p"), "pre_shots"] < 9                                                    # the match itself is not in its own history


def test_current_history_does_not_move_with_the_second_a_run_starts():
    """A slate counts its form weights back from the end of its match day. Two runs a minute apart on the same stored
    matches must give the same history to the last bit: the simulator's draws follow from it."""
    rows = pd.DataFrame([line("m1", "2026-01-01T15:00Z", "p", 90, shots=4, team_shots=10), line("m2", "2026-09-01T15:00Z", "p", 45, shots=1, team_shots=20),
                         line("m3", "2026-09-08T15:00Z", "q", 90, shots=2, team_shots=9)])
    end = "2026-09-10T00:00:00+00:00"
    a = base.current(rows, 240.0, "2026-09-09T15:53:44+00:00", decay_to=end)
    b = base.current(rows, 240.0, "2026-09-09T15:54:32+00:00", decay_to=end)
    pd.testing.assert_frame_equal(a, b, check_exact=True)
    free = [base.current(rows, 240.0, at) for at in ("2026-09-09T15:53:44+00:00", "2026-09-09T15:54:32+00:00")]
    assert not free[0].equals(free[1])                                       # counted back from the run's clock, 48 seconds move every weight
    days = lambda kick_off: (pd.Timestamp(end) - pd.Timestamp(kick_off)).total_seconds() / 86400.0
    p = a.set_index("player_id").loc["p"]
    assert p.pre_shots == pytest.approx(4 * 0.5 ** (days("2026-01-01T15:00Z") / 240.0) + 0.5 ** (days("2026-09-01T15:00Z") / 240.0), rel=1e-12)
    assert (a[[c for c in a.columns if c.startswith("pre_")]].to_numpy() >= 0).all() and p.pre_matches < 2          # no weight above one
    # what is counted still follows the run's clock: a match that kicks off after the run started is not in it
    early = base.current(rows, 240.0, "2026-09-08T14:00:00+00:00", decay_to=end)
    assert "q" not in set(early.player_id) and "q" in set(a.player_id)
    assert early.set_index("player_id").loc["p"].pre_shots == p.pre_shots    # and the earlier run weighs what it does count the same


def test_a_slates_form_clock_is_the_end_of_its_match_day():
    from soccer import slate
    assert slate.form_clock("2026-12-08") == "2026-12-09T00:00:00+00:00"
    assert pd.Timestamp(slate.form_clock("2026-12-31")) == pd.Timestamp("2027-01-01", tz="UTC")


def test_share_is_shrunk_toward_the_position(cfg):
    pre = pd.DataFrame({"group": ["F", "F", "D"], "pre_shots": [0.0, 60.0, 0.0], "pre_team_shots": [0.0, 200.0, 0.0]})
    prior = {"F": 0.19, "D": 0.05}
    s = base.share(pre, "shots", "shots", prior, 4.0, 12.5)
    assert s[0] == pytest.approx(0.19) and s[2] == pytest.approx(0.05)                             # no history: his position's share
    assert 0.19 < s[1] < 0.30 and s[1] == pytest.approx((60 + 50 * 0.19) / 250)
    assert list(shots.mean90(pre, np.array([10.0, 10.0, 10.0]), prior, cfg)) == pytest.approx(list(10 * s))
    assert base.group_share(pre.assign(pre_shots=[10.0, 30.0, 5.0], pre_team_shots=[100.0, 100.0, 100.0]), "shots", "shots") == {"D": 0.05, "F": 0.2}


def test_shots_on_target_are_thinned_shots(cfg):
    pre = pd.DataFrame({"group": ["F", "F"], "pre_shots": [0.0, 100.0], "pre_sot": [0.0, 50.0], "pre_team_shots": [0.0, 500.0]})
    rate = sot.on_target_rate(pre, {"F": 0.4}, 12.0)
    assert rate[0] == pytest.approx(0.4) and rate[1] == pytest.approx((50 + 12 * 0.4) / 112)
    m = sot.mean90(pre, np.array([12.0, 12.0]), {"F": 0.2}, {"F": 0.4}, cfg)
    assert list(m) == pytest.approx(list(shots.mean90(pre, np.array([12.0, 12.0]), {"F": 0.2}, cfg) * rate))


def test_scorer_and_assist_scale_with_team_goals(cfg):
    pre = pd.DataFrame({"group": ["F"], "pre_xg": [10.0], "pre_xa": [3.0], "pre_team_xg": [40.0], "pre_offsides": [8.0], "pre_team_offsides": [30.0]})
    g1, g2 = goals.mean90(pre, np.array([1.0]), {"F": 0.2}, cfg), goals.mean90(pre, np.array([2.0]), {"F": 0.2}, cfg)
    assert g2[0] == pytest.approx(2 * g1[0]) and 0.2 < g1[0] < 0.25
    cfg["props"]["xa_share_of_xg"] = 0.7
    a = assists.mean90(pre, np.array([1.5]), {"F": 0.09}, 0.7, cfg)
    assert a[0] == pytest.approx(1.5 * base.share(pre, "xa", "xg", {"F": 0.09}, 4.0, 1.35)[0])     # assisted goals and assisted xG are the same share here
    assert assists.score_or_assist_mean(0.4, 0.2) == pytest.approx(0.6)
    assert offsides.mean90(pre, np.array([2.0]), {"F": 0.1}, cfg)[0] > 0


def test_cards_need_a_referee_and_follow_him(cfg):
    assert cards.gate(None) == (False, "no referee assigned: no card leg") and cards.gate("M Oliver") == (True, "")
    assert cards.referee_factor(60, 10, 4.0, 10.0) == pytest.approx((60 + 40) / (20 * 4.0))       # 6 a match against 4: shrunk to 1.25
    assert cards.referee_factor(0, 0, 4.0, 10.0) == 1.0
    assert cards.heat(0.3, 0.7, cfg) == pytest.approx(1.0) and cards.heat(0.9, 0.95, cfg) > 1.0 > cards.heat(0.0, 0.2, cfg)
    assert cards.heat(None, 0.7, cfg) == pytest.approx(1.0)
    pre = pd.DataFrame({"group": ["D", "D"], "pre_yellow": [0.0, 9.0], "pre_red": [0.0, 1.0], "pre_minutes": [0.0, 2700.0]})
    rate = cards.player_rate(pre, {"D": 0.2}, 900.0)
    assert rate[0] == pytest.approx(0.2) and rate[1] == pytest.approx((10 + 10 * 0.2) / 40)
    strict = cards.mean90(pre, 1.3, 1.0, 1.0, {"D": 0.2}, cfg)
    assert list(strict) == pytest.approx(list(rate * 1.3))


def test_corner_lines():
    assert corners.team_over(4.5, np.array([5.0]), None)[0] == pytest.approx(base.nb_sf(5, np.array([5.0]), None)[0])
    over, more = corners.match_over(9.5, 5.5, 4.5, 8.0), corners.match_over(9.5, 6.5, 5.5, 8.0)
    assert 0.4 < over < 0.6 and more > over > corners.match_over(10.5, 5.5, 4.5, 8.0)


def test_a_market_stays_off_slips_when_it_runs_cold_or_has_too_few_legs(cfg):
    ok = backtest_props.status({"legs": 500, "model": 0.76, "hit": 0.75, "gap": -0.01}, cfg)
    cold = backtest_props.status({"legs": 500, "model": 0.76, "hit": 0.70, "gap": -0.06}, cfg)
    few = backtest_props.status({"legs": 12, "model": 0.72, "hit": 0.9, "gap": 0.18}, cfg)
    assert ok["on_slips"] and not cold["on_slips"] and "6.0 points under" in cold["reason"] and not few["on_slips"] and "too few" in few["reason"]
    c = backtest_props.calib(np.array([0.9] * 10 + [0.2] * 10), np.array([1] * 9 + [0] + [0] * 8 + [1] * 2), 0.70, cfg)
    assert c["floor"] == {"floor": 0.7, "legs": 10, "model": 0.9, "hit": 0.9, "gap": 0.0} and c["legs"] == 20
