"""Phase 6: the simulator's invariants, joint chances, every ticket rule, breakdowns and the listed-price reader."""
import numpy as np
import pandas as pd
import pytest

from soccer import correlation, explain, tickets
from soccer.ingest import espn_odds
from soccer.sim import match_sim, state_fit

ENDS = [45, 50, 55, 60, 65, 70, 75, 80, 85, 90]


def models():
    from soccer import minutes
    off = {c: 0.0 for c in minutes.columns(ENDS, "off")} | {f"s{j}": -3.0 for j in range(10)} | {"s0": -6.0, "grp_F": 1.0}
    on = {c: 0.0 for c in minutes.columns(ENDS, "on")}
    return {"slices": ENDS, "off": {"weights": off}, "on": {"weights": on}, "club_habit_average": 0.6}


def effects(flat=True):
    st = {s: 1.0 for s in ("level", "lead1", "lead2", "trail1", "trail2")}
    return {"slice_minutes": 5, "time": {k: [1.0] * 18 for k in ("shots", "goals", "corners", "offsides", "cards")},
            "state": {k: dict(st) for k in ("shots", "goals", "corners", "offsides", "cards")}}


def side(goals, n=16, confirmed=False, striker_shots=3.5):
    ps = [{"player_id": "k", "group": "G", "p_start": 0.95, "shots": 0.0, "sot_rate": 0.3, "goals": 0.0, "xa_weight": 0.0, "offsides": 0.0, "cards": 0.05}]
    for i in range(n - 1):
        star = i == 0
        ps.append({"player_id": f"p{i}", "group": "F" if i < 3 else "D", "p_start": 1.0 if confirmed and i < 10 else 0.0 if confirmed else (0.9 if i < 10 else 0.2),
                   "shots": striker_shots if star else 1.0, "sot_rate": 0.4, "goals": 0.5 if star else 0.1, "xa_weight": 0.1, "offsides": 0.3, "cards": 0.2,
                   "exp_minutes_start": 80.0, "exp_minutes_bench": 8.0})
    if confirmed:
        ps[0]["p_start"] = 1.0
    return {"goals": goals, "corners": 5.0, "confirmed": confirmed, "players": ps}


def run(cfg, home=1.8, away=1.0, confirmed=False, eff=None, runs=6000):
    cfg["sim"]["runs"] = runs
    return match_sim.simulate({"home": side(home, confirmed=confirmed), "away": side(away, confirmed=confirmed)}, models(), eff or effects(), cfg, seed=7)


# ------------------------------------------------------------------ simulator
def test_every_run_starts_a_keeper_and_ten_others(cfg):
    sim = run(cfg)
    st = sim["home"]["started"]
    assert (st.sum(axis=1) == 11).all() and st[:, 0].all()                       # the only keeper always starts
    assert 0.85 < st[:, 1].mean() < 1.0 and st[:, 12].mean() < 0.5               # likelier starters start more often
    fixed = run(cfg, confirmed=True)["home"]["started"]
    assert (fixed == fixed[0]).all() and fixed[0].sum() == 11 and not fixed[0, 12]      # a confirmed XI is the same every run


def test_counts_hang_together(cfg):
    s = run(cfg)["home"]
    assert (s["sot"] <= s["shots"]).all() and (s["goals"] <= s["sot"]).all()     # a goal is a shot on target
    assert (s["minutes"] <= 90).all() and (s["minutes"][s["started"]] > 0).all()
    assert (s["team_goals"] == s["goals"].sum(axis=1)).all()
    assert (s["assists"].sum(axis=1) <= s["team_goals"]).all()                   # at most one assist a goal
    assert (s["shots"][s["minutes"] == 0] == 0).all()                            # nobody shoots from the bench
    used = (s["minutes"] > 0).sum(axis=1)
    assert used.max() <= 11 + cfg["sim"]["max_subs"]


def test_team_goals_follow_the_expected_goals(cfg):
    sim = run(cfg, confirmed=True, runs=20000)
    assert sim["home"]["team_goals"].mean() == pytest.approx(1.8, rel=0.08) and sim["away"]["team_goals"].mean() == pytest.approx(1.0, rel=0.08)
    assert (sim["home"]["team_goals"] > sim["away"]["team_goals"]).mean() > (sim["away"]["team_goals"] > sim["home"]["team_goals"]).mean()
    assert sim["home"]["corners"].mean() == pytest.approx(5.0, rel=0.05)


def test_correlation_comes_out_of_the_runs(cfg):
    sim = run(cfg, confirmed=True, runs=20000)
    win = sim["home"]["team_goals"] > sim["away"]["team_goals"]
    scored = sim["home"]["goals"][:, 1] >= 1
    assert scored[win].mean() > scored[~win].mean()                              # team to win and its striker to score: the same goals
    two_sot = sim["home"]["sot"][:, 1] >= 2
    assert scored[two_sot].mean() > scored[~two_sot].mean()                      # two on target and a goal: the same shots
    eff = effects()
    eff["state"]["shots"] |= {"trail1": 1.6, "trail2": 1.6, "lead1": 0.6, "lead2": 0.6}
    chase = run(cfg, confirmed=True, eff=eff, runs=20000)
    behind = chase["home"]["team_goals"] < chase["away"]["team_goals"]
    assert chase["home"]["shots"].sum(axis=1)[behind].mean() > chase["home"]["shots"].sum(axis=1)[~behind].mean()   # a side that ends behind shot more


def test_state_codes_and_clock_fit():
    assert list(match_sim.state_codes(np.array([0, 1, 3, -1, -4]))) == [0, 1, 2, 3, 4]
    plays = pd.DataFrame([{"match_id": "m", "minute": 10.0, "kind": "shot", "club_id": "H", "result": "goal"},
                          {"match_id": "m", "minute": 50.0, "kind": "shot", "club_id": "A", "result": "missed"},
                          {"match_id": "m", "minute": 88.0, "kind": "corner", "club_id": "A", "result": None}])
    fx = pd.DataFrame([{"match_id": "m", "home_id": "H", "away_id": "A"}])
    counts = state_fit.slice_counts(plays, fx, 18, 5)
    assert counts["m"]["goals"][0, 2] == 1 and counts["m"]["shots"][1, 10] == 1 and counts["m"]["corners"][1, 17] == 1
    eff = state_fit.fit(counts, {"shots": {"m": (1.0, 1.0)}}, 18)
    assert eff["matches"]["shots"] == 1 and eff["matches"]["corners"] == 0 and len(eff["time"]["shots"]) == 18
    assert eff["state"]["shots"]["trail1"] > eff["state"]["shots"]["lead1"]      # the away side shot while a goal down; the home side did not while ahead


# ------------------------------------------------------------------ joint chances
def leg(p_hits, **kw):
    return {"kind": "prop", "market": "shots", "player_id": "a", "club_id": "H", "book": "draftkings", "price": -200.0, "active": None,
            "hits": np.array(p_hits, bool), "p": float(np.mean(p_hits))} | kw


def test_a_slip_is_counted_not_multiplied():
    a, b = leg([1, 1, 1, 1, 0, 0, 0, 0]), leg([1, 1, 1, 1, 0, 0, 0, 0], player_id="b")
    assert correlation.slip_chance([a, b]) == 0.5 and a["p"] * b["p"] == 0.25                 # perfectly linked legs keep their chance
    c = leg([0, 0, 0, 0, 1, 1, 1, 1], player_id="c")
    assert correlation.slip_chance([a, c]) == 0.0
    void = leg([1, 1, 0, 0, 1, 1, 0, 0], player_id="d", active=np.array([1, 1, 1, 1, 0, 0, 0, 0], bool))
    assert correlation.slip_chance([void]) == 0.5 and correlation.chance(void["hits"], void["active"]) == 0.5   # counted over runs he starts


def test_match_legs():
    sim = {"home": {"team_goals": np.array([2, 1, 0, 3]), "corners": np.array([5, 5, 5, 5])}, "away": {"team_goals": np.array([1, 1, 0, 3]), "corners": np.array([4, 6, 5, 9])}}
    ml = correlation.match_legs(sim, [2.5], [9.5])
    assert list(ml[("ml", "home", 0.0)]) == [True, False, False, False] and list(ml[("double_chance", "X2", 0.0)]) == [False, True, True, True]
    assert list(ml[("total_goals", "over", 2.5)]) == [True, False, False, True] and list(ml[("btts", "yes", 0.0)]) == [True, True, False, True]
    assert list(ml[("corners", "over", 9.5)]) == [False, True, True, True]
    h, a = correlation.player_leg({"goals": np.array([[1], [0]]), "assists": np.array([[0], [1]]), "started": np.array([[True], [False]])}, 0, "score_or_assist", 1)
    assert list(h) == [True, True] and list(a) == [True, False]


# ------------------------------------------------------------------ ticket rules
def test_marks(cfg):
    assert [tickets.mark(r, cfg) for r in (1.08, 1.0, 0.92, None)] == ["strong", "neutral", "weak", "neutral"]


def test_rung_by_mark(cfg):
    ladder = [{"rung": r, "price": p, "book": "draftkings"} for r, p in ((1, -400.0), (2, -150.0), (3, 180.0))]
    probs = {1: 0.88, 2: 0.72, 3: 0.67}
    pick, why = tickets.choose_rung(ladder, probs, "neutral", 0.70, cfg)
    assert pick["rung"] == 2 and why == "floor rung"                              # the highest listed rung at or above the floor, not the lowest
    pick, why = tickets.choose_rung(ladder, probs, "strong", 0.70, cfg)
    assert pick["rung"] == 3 and "one listed rung above" in why                   # strong: one rung up, it still has 66%
    pick, _ = tickets.choose_rung(ladder, probs | {3: 0.50}, "strong", 0.70, cfg)
    assert pick["rung"] == 2                                                      # not if the model does not give the higher rung enough
    assert tickets.choose_rung(ladder, probs, "weak", 0.70, cfg) == (None, "weak matchup: off the slip")
    assert tickets.choose_rung(ladder, {1: 0.6, 2: 0.3, 3: 0.1}, "neutral", 0.70, cfg)[0] is None
    only_listed, _ = tickets.choose_rung([ladder[0], ladder[2]], probs, "neutral", 0.70, cfg)
    assert only_listed["rung"] == 1                                               # rung 2 is not listed: it cannot be chosen


def test_rules_on_a_slip(cfg):
    a = leg([1] * 9 + [0], player_id="a")
    assert not tickets.allowed([a, leg([1] * 8 + [0] * 2, player_id="a")], 4, cfg)                        # two rungs of one market for one player
    assert tickets.allowed([a, leg([1] * 8 + [0] * 2, player_id="a", market="sot")], 4, cfg)
    assert not tickets.allowed([a, leg([1] * 8 + [0] * 2, player_id="b", book="bet365")], 4, cfg)         # one slip is one book
    soft = lambda pid: leg([1] * 6 + [0] * 4, player_id=pid)
    assert tickets.allowed([a, soft("b")], 4, cfg) and not tickets.allowed([a, soft("b"), soft("c")], 4, cfg)   # at most one leg under 65%
    home = {"kind": "match", "market": "ml", "side": "home", "book": "draftkings", "price": -150.0, "p": 0.7, "hits": np.ones(10, bool), "active": None}
    dc = home | {"market": "double_chance", "side": "1X"}
    assert not tickets.allowed([home, dc], 4, cfg) and tickets.allowed([home, home | {"market": "total_goals", "side": "over"}], 4, cfg)


def test_best_slip_takes_the_highest_joint_chance(cfg):
    rng = np.random.default_rng(1)
    base_run = rng.random(4000) < 0.8
    linked = [leg(base_run & (rng.random(4000) < 0.97), player_id=f"l{i}") for i in range(4)]             # four legs that hit together
    loose = [leg(rng.random(4000) < 0.80, player_id=f"u{i}") for i in range(4)]                           # four unrelated legs, slightly likelier each
    slip = tickets.best_slip(linked + loose, 4, cfg)
    assert {l["player_id"] for l in slip["legs"]} == {"l0", "l1", "l2", "l3"} and slip["chance"] > 0.65   # linked legs hold their chance
    assert slip["price_decimal"] == pytest.approx(1.5 ** 4, abs=0.01) and slip["book"] == "draftkings"
    assert tickets.best_slip(linked[:3], 4, cfg) is None                                                  # not enough legs: no slip, never a padded one


def test_scorer_goes_on_his_own_slip_unless_he_clears_the_floor_and_lifts_it(cfg):
    miss = lambda i: [0 if j == i else 1 for j in range(10)]                                              # each leg misses in a different run
    slip = tickets.best_slip([leg(miss(i), player_id=f"p{i}") for i in range(4)], 4, cfg)
    assert slip["chance"] == pytest.approx(0.6)
    low = leg([1] * 3 + [0] * 7, player_id="s", market="goals")
    assert tickets.with_scorer(slip, low, 0.70, cfg) == (None, "scorer leg at 30% is under the 70% floor: on its own slip")
    sure = leg([1] * 10, player_id="s", market="goals")
    joined, why = tickets.with_scorer(slip, sure, 0.70, cfg)
    assert joined is not None and "joined" in why and any(l["market"] == "goals" for l in joined["legs"])
    same = leg([0, 0, 0, 0] + [1] * 6 + [0] * 0, player_id="s", market="goals")[:0] if False else leg([0] * 4 + [1] * 6, player_id="s", market="goals") | {"p": 0.75}
    assert tickets.with_scorer(slip, same, 0.70, cfg)[0] is None                                          # clears the floor but does not lift the slip


def test_multi_game_slip(cfg):
    mk = lambda mid, p: {"match_id": mid, "label": mid, "pool": [leg([1] * int(p * 10) + [0] * (10 - int(p * 10)), player_id=f"{mid}{i}") for i in range(3)]}
    m = tickets.multi_game([mk("A", 0.9), mk("B", 0.8), mk("C", 0.7)], 2, 2, cfg)
    assert m["games"] == ["A", "B"] and m["size"] == 4 and m["chance"] == pytest.approx(0.9 * 0.8)          # matches are independent: chances multiply across them
    assert tickets.multi_game([mk("A", 0.9)], 2, 2, cfg) is None


# ------------------------------------------------------------------ breakdowns and prices
def test_labels_and_breakdown():
    assert explain.player_label("A Striker", "shots", 2) == "A Striker 2+ shots" and explain.player_label("A Striker", "goals", 1) == "A Striker to score"
    assert explain.match_label("double_chance", "1X", 0.0, "Home", "Away") == "Home or draw" and explain.match_label("total_goals", "over", 2.5, "H", "A") == "Over 2.5 goals"
    lines = explain.player_breakdown({"market": "shots", "mark": "strong", "mark_ratio": 1.12, "team_name": "Home", "team_volume": 18.9, "volume_of": "shots",
                                      "venue": "at home", "opponent": "Away", "team_usual": 16.8, "share": 0.19, "mean90": 3.6, "exp_minutes": 81.0, "confirmed": False,
                                      "p_start": 0.86, "rung": 2, "p": 0.74, "why": "floor rung", "book_name": "DraftKings", "price": -150.0})
    assert lines[0].startswith("Matchup strong: Home are expected 18.9 shots at home against Away, 12% above their usual 16.8.")
    assert "void if he does not" in lines[2] and lines[3] == "Simulated chance of 2+: 74.0%. Rung: floor rung." and lines[4] == "Listed by DraftKings at -150."


def test_listed_prices_are_read_as_listed():
    fx = {"match_id": "espn:1", "home": "Home", "away": "Away"}
    main = {"items": [{"provider": {"id": "2000"}, "homeTeamOdds": {"odds": {"summary": "4/7"}}, "awayTeamOdds": {"odds": {"summary": "4/1"}}, "drawOdds": {"summary": "7/2"},
                       "bettingOdds": {"teamOdds": {"preMatchDoubleChanceHomeOrDraw": {"value": "1/5"}, "preMatchOverUnderHandicap": {"value": "2.5"},
                                                    "preMatchGoalLineOver": {"value": "EVS"}, "preMatchGoalLineUnder": {"value": "4/5"}}}},
                      {"provider": {"id": "100"}, "homeTeamOdds": {"current": {"moneyLine": {"decimal": 1.5}}}, "awayTeamOdds": {"current": {"moneyLine": {"decimal": 6.0}}},
                       "current": {"draw": {"decimal": 4.5}, "total": {"american": "2.5"}, "over": {"decimal": 1.8}, "under": {"decimal": 2.0}}},
                      {"provider": {"id": "999"}}]}
    rows = {(r["book"], r["market"], r["side"]): r for r in espn_odds.parse_main(main, fx, "t")}
    assert rows[("bet365", "ml", "home")]["price"] == -175.0 and rows[("bet365", "double_chance", "1X")]["price"] == -500.0
    assert rows[("bet365", "total_goals", "over")]["price"] == 100.0 and rows[("bet365", "total_goals", "over")]["line"] == 2.5
    assert rows[("draftkings", "ml", "away")]["price"] == 500.0 and len({b for b, _, _ in rows}) == 2          # an unknown book is not read
    ref = lambda i: {"$ref": f"http://x/athletes/{i}?lang=en"}
    props = {"items": [{"athlete": ref(7), "type": {"name": "Shots Milestones"}, "current": {"over": {"decimal": 1.5}, "target": {"value": 2.0}}},
                       {"athlete": ref(7), "type": {"name": "Anytime Goalscorer"}, "current": {"over": {"decimal": 3.0}}},
                       {"athlete": ref(8), "type": {"name": "Shots Milestones"}, "current": {"over": {"decimal": 1.5}, "target": {"value": 2.0}}},
                       {"type": {"name": "Total Corners"}, "current": {"over": {"decimal": 2.0}, "target": {"value": 10.5}}}]}
    got, skipped = espn_odds.parse_props(props, fx, {"7": "A Striker"}, "t")
    assert [(r["market"], r["rung"], r["line"], r["price"], r["book"], r["player_id"]) for r in got] == [("shots", 2, 1.5, -200.0, "draftkings", "espn:7"), ("goals", 1, 0.5, 200.0, "draftkings", "espn:7")]
    assert len(skipped) == 1 and "neither squad" in skipped[0]                                                  # corners are not read; an unknown player gets no row


def test_a_favourite_is_not_marked_down_twice(cfg):
    """Rates fall for a side in front. Without the pilot scaling a strong favourite's totals drift under its pre-match
    numbers; with it they match, while the score still moves rates inside each run."""
    eff = effects()
    eff["state"]["shots"] |= {"lead1": 0.7, "lead2": 0.7, "trail1": 1.3, "trail2": 1.3}
    eff["state"]["goals"] |= {"lead1": 0.7, "lead2": 0.7, "trail1": 1.3, "trail2": 1.3}
    match = {"home": side(2.6, confirmed=True), "away": side(0.6, confirmed=True)}
    cfg["sim"]["runs"], cfg["sim"]["pilot_runs"] = 20000, 0
    raw = match_sim.simulate(match, models(), eff, cfg, seed=3)
    cfg["sim"]["pilot_runs"] = 6000
    fixed = match_sim.simulate(match, models(), eff, cfg, seed=3)
    assert raw["home"]["team_goals"].mean() < 2.6 * 0.93 and raw["scale"] is None
    assert fixed["home"]["team_goals"].mean() == pytest.approx(2.6, rel=0.04) and fixed["away"]["team_goals"].mean() == pytest.approx(0.6, rel=0.06)
    assert fixed["scale"]["home"]["shots"][1] > 1.0 > fixed["scale"]["away"]["shots"][1]          # the favourite's striker is lifted, the underdog's eased
    for s_ in ("home", "away"):                                                                   # each starter's simulated shots match his own rate over the minutes he played
        on = fixed[s_]["minutes"].mean(axis=0) / 90.0
        for i in (1, 2, 5):
            assert fixed[s_]["shots"][:, i].mean() == pytest.approx(match[s_]["players"][i]["shots"] * on[i], rel=0.05)
    behind = fixed["home"]["team_goals"] < fixed["away"]["team_goals"]
    assert fixed["home"]["shots"].sum(axis=1)[behind].mean() > fixed["home"]["shots"].sum(axis=1)[~behind].mean()   # the score still moves rates within a run


def test_a_starter_is_not_marked_down_for_leaving_before_the_busy_late_slices(cfg):
    eff = effects()
    eff["time"]["shots"] = [0.7] * 9 + [0.8] * 8 + [3.3]                                          # everything happens late on (mean 1.0)
    match = {"home": side(1.5, confirmed=True), "away": side(1.5, confirmed=True)}
    cfg["sim"]["runs"], cfg["sim"]["pilot_runs"] = 20000, 0
    raw = match_sim.simulate(match, models(), eff, cfg, seed=5)["home"]
    cfg["sim"]["pilot_runs"] = 6000
    fixed = match_sim.simulate(match, models(), eff, cfg, seed=5)["home"]
    rate = lambda o, i: o["shots"][:, i].mean() / (o["minutes"][:, i].mean() / 90.0)
    assert rate(raw, 1) < 3.5 * 0.97                                                              # the striker, often off late, falls short of his 3.5 a match
    assert rate(fixed, 1) == pytest.approx(3.5, rel=0.03)


def test_what_was_issued_stays_after_kick_off(tmp_path):
    import json
    from soccer import slate
    prev = {"date": "2026-12-02", "made_at": "2026-12-02T19:26:00+00:00",
            "games": [{"id": "a", "label": "A v B", "start_utc": "2026-12-02T19:30Z", "tickets": [{"kind": "sgp4", "chance": 0.5}]},
                      {"id": "c", "label": "C v D", "start_utc": "2026-12-02T20:15Z", "tickets": [{"kind": "atg", "chance": 0.2}]}],
            "multi": [{"kind": "long6", "games": ["A v B", "C v D"], "chance": 0.37}, {"kind": "late", "games": ["C v D"], "chance": 0.6}]}
    path = tmp_path / "site.json"
    path.write_text(json.dumps(prev))
    new = {"date": "2026-12-02", "made_at": "2026-12-02T19:56:00+00:00",
           "games": [{"id": "c", "label": "C v D", "start_utc": "2026-12-02T20:15Z", "tickets": [{"kind": "atg", "chance": 0.3}]}],
           "multi": [{"kind": "long6", "games": ["C v D"], "chance": 0.9}, {"kind": "late", "games": ["C v D"], "chance": 0.7}]}
    out = slate.keep_issued(new, path)
    a, c = out["games"]
    assert a["id"] == "a" and a["started"] and a["locked"] and a["tickets"] == [{"kind": "sgp4", "chance": 0.5}]     # kicked off: kept as issued
    assert c["tickets"][0]["chance"] == 0.3 and not c["started"]                                                   # still to start: refreshed
    multi = {m["kind"]: m for m in out["multi"]}
    assert multi["long6"]["chance"] == 0.37 and multi["long6"]["locked"] and multi["long6"]["games"] == ["A v B", "C v D"]   # not rebuilt from the late match
    assert multi["late"]["chance"] == 0.7 and not multi["late"]["locked"]
    other_day = slate.keep_issued({"date": "2026-12-03", "made_at": "2026-12-03T10:00:00+00:00", "games": [], "multi": []}, path)
    assert other_day["games"] == [] and other_day["multi"] == []                                                   # a new day starts clean
