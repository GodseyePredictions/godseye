"""NFL self-learning (owner, 1 December 2026): the slip ledger, its grading and the per-market correction."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from learning import calibrate, ledger, showcase

SETTINGS = {**calibrate.SETTINGS, "min_samples": 30, "shrink_n": 150, "max_shift": 0.35}


def test_apply_moves_a_chance_on_the_log_odds_scale():
    assert calibrate.apply(0.75, 0.0) == 0.75
    assert calibrate.apply(0.75, 0.1013) == pytest.approx(0.7685, abs=5e-4)       # the same numbers as src/lib/nfl-calibration.test.ts
    assert calibrate.apply(0.40, -0.0301) == pytest.approx(0.3928, abs=5e-4)
    assert calibrate.apply(0.50, 0.35) == pytest.approx(0.5866, abs=5e-4)
    assert calibrate.apply(calibrate.apply(0.37, 0.2), -0.2) == pytest.approx(0.37)
    assert calibrate.apply(1.0, 0.2) == 1.0 and calibrate.apply(0.0, 0.2) == 0.0


def test_fit_shift_recovers_a_known_shift():
    rng = np.random.default_rng(7)
    p = rng.uniform(0.3, 0.9, 40_000)
    true = np.array([calibrate.apply(x, -0.25) for x in p])
    hit = rng.random(p.size) < true
    assert calibrate.fit_shift(p, hit) == pytest.approx(-0.25, abs=0.03)
    assert calibrate.fit_shift(p, rng.random(p.size) < p) == pytest.approx(0.0, abs=0.03)


def _slip(week, legs, graded=True, made="2026-11-29T12:00:00+00:00"):
    return {"id": f"s{week}{len(legs)}{legs[0]['player']}", "season": 2026, "week": week, "games": ["g"], "kind": "sgp", "title": "4-leg SGP",
            "pick": True, "p": 0.4, "legs": legs, "graded": graded, "graded_at": "2026-12-01T00:00:00+00:00", "result": "lost", "made_at": made}


def _leg(player, market, won, p=0.75, k=40, raw=None):
    return {"text": f"{player} {k}+ x", "player": player, "market": market, "k": k, "game_id": "g", "p": p, "p_raw": p if raw is None else raw,
            "result": "won" if won else "lost"}


def test_fit_shrinks_caps_and_waits_for_enough_samples():
    # 60 receivers called 75% who all hit: the measured shift is large, the applied one is shrunk and capped
    L = {"slips": [_slip(12, [_leg(f"WR{i}", "rec", True) for i in range(60)]),
                   _slip(12, [_leg(f"RB{i}", "rush_yds", False) for i in range(29)])]}
    cur = calibrate.fit(L, SETTINGS)
    assert set(cur) == {"rec"}                                                   # 29 rushing samples: under the minimum, so no move
    assert cur["rec"]["samples"] == 60 and cur["rec"]["measured"] > 1.0 and cur["rec"]["shift"] == 0.35
    half = {"slips": [_slip(12, [_leg(f"WR{i}", "rec", i % 5 != 0, p=0.75) for i in range(100)])]}   # 80% hit against a 75% call
    c = calibrate.fit(half, SETTINGS)["rec"]
    assert c["hit_rate"] == 0.8 and 0 < c["shift"] == pytest.approx(c["measured"] * 100 / 250, abs=1e-3)
    assert calibrate.fit(half, {**SETTINGS, "enabled": False}) == {}


def test_fit_counts_a_player_once_a_week_and_uses_the_raw_chance():
    # the same leg on many slips is one leg; two rungs on one player are one sample; ungraded and void legs are left out
    legs = [_leg(f"WR{i}", "rec", True, p=0.9, raw=0.75) for i in range(40)]
    L = {"slips": [_slip(12, legs), _slip(12, legs), _slip(12, [_leg("WR0", "rec", True, k=3, p=0.9, raw=0.75)]),
                   _slip(13, [_leg("WR0", "rec", True)], graded=False),
                   _slip(12, [{**_leg("WRX", "rec", True), "result": "void"}])]}
    got = calibrate.graded_legs(L)
    assert len(got) == 41 and {l["p"] for l in got} == {0.75}                    # fitted on p_raw, never on the corrected chance
    assert calibrate.fit(L, SETTINGS)["rec"]["samples"] == 40
    assert calibrate.graded_legs(L, before="2026-12-01T00:00:00+00:00") == []    # nothing graded at or after the cut-off leaks in


def test_update_logs_each_refit_with_its_timestamp(tmp_path):
    L = {"slips": [_slip(12, [_leg(f"WR{i}", "rec", i % 5 != 0) for i in range(100)])]}
    path = tmp_path / "cal.json"
    calibrate.update(L, SETTINGS, path, now="2026-12-01T00:00:00+00:00")
    doc = calibrate.update(L, SETTINGS, path, now="2026-12-08T00:00:00+00:00")
    assert [h["at"] for h in doc["history"]] == ["2026-12-01T00:00:00+00:00", "2026-12-08T00:00:00+00:00"]
    assert doc["history"][0]["changed"] == ["rec"] and doc["history"][1]["changed"] == []
    assert calibrate.load(path) == doc["current"] and "private" in doc["note"]
    assert calibrate.load(tmp_path / "missing.json") == {}


def test_parse_leg_and_names():
    assert ledger.parse_leg("Bijan Robinson 60+ rush yds") == ("Bijan Robinson", "rush_yds", 60)
    assert ledger.parse_leg("Amon-Ra St. Brown 5+ receptions") == ("Amon-Ra St. Brown", "rec", 5)
    assert ledger.parse_leg("James Cook anytime TD") == ("James Cook", "atd", None)
    assert ledger.norm("A.J. Brown Jr.") == ledger.norm("AJ Brown") == "aj brown"
    with pytest.raises(ValueError):
        ledger.parse_leg("Team total over 44.5")


TODAY = {"games": [{"game": "AAA @ BBB", "game_id": "2026_13_AAA_BBB",
                    "sgps": [{"title": "4-leg SGP", "kind": "sgp", "pick": True, "p": 0.45,
                              "legs": [{"text": "Back One 40+ rush yds", "p": 0.78, "raw": 0.76}, {"text": "Catcher Two 3+ receptions", "p": 0.8}]}],
                    "hybrids": [{"title": "4-leg SGP + anytime TD", "kind": "sgp_atd", "pick": True, "p": 0.2,
                                 "legs": [{"text": "Back One anytime TD", "p": 0.4, "raw": 0.41}, {"text": "Catcher Two 3+ receptions", "p": 0.8}]}],
                    "lotto": {"title": "Lotto · 7-leg", "pick": True, "p": 0.06, "legs": [{"text": "Back One 60+ rush yds", "p": 0.55}]},
                    "atd": {"double": {"title": "Anytime TD double", "pick": True, "p": 0.12,
                                       "legs": [{"text": "Back One anytime TD", "p": 0.4}, {"text": "Catcher Two anytime TD", "p": 0.3}]}}},
                   {"game": "CCC @ DDD", "game_id": "2026_13_CCC_DDD", "sgps": [], "hybrids": [], "lotto": None, "atd": {"double": None}}],
         "combos": [{"title": "Full slate: the three best 4-leg SGPs", "p": 0.09,
                     "legs": [{"text": "Back One 40+ rush yds", "p": 0.78, "game": "AAA @ BBB"}, {"text": "Third Man 50+ rec yds", "p": 0.75, "game": "CCC @ DDD"}]}]}
ATD = {"slips": [{"title": "Anytime TD double", "pick": True, "p": 0.11,
                  "legs": [{"text": "Back One anytime TD", "p": 0.4, "game": "AAA @ BBB · Sun 1:00 pm ET"},
                           {"text": "Third Man anytime TD", "p": 0.3, "game": "CCC @ DDD · Sun 4:25 pm ET"}]}]}
KICK = {"2026_13_AAA_BBB": "2026-12-06T18:00:00+00:00", "2026_13_CCC_DDD": "2026-12-06T21:25:00+00:00"}


def test_issued_reads_every_slip_once_with_raw_beside_the_corrected_chance():
    slips = ledger.issued(TODAY, [ATD, {}])
    assert [s["kind"] for s in slips] == ["sgp", "sgp_atd", "lotto", "atd", "combo", "atd"]
    assert len({s["id"] for s in slips}) == 6 and ledger.issued(TODAY, [ATD, ATD]) == slips      # the same slip twice is recorded once
    sgp = slips[0]
    assert (sgp["season"], sgp["week"], sgp["games"]) == (2026, 13, ["2026_13_AAA_BBB"])
    assert sgp["legs"][0] == {"text": "Back One 40+ rush yds", "player": "Back One", "market": "rush_yds", "k": 40, "game_id": "2026_13_AAA_BBB",
                              "p": 0.78, "p_raw": 0.76}
    assert sgp["legs"][1]["p_raw"] == 0.8                                           # no correction in its market: raw is the chance shown
    assert slips[4]["games"] == slips[5]["games"] == ["2026_13_AAA_BBB", "2026_13_CCC_DDD"]


def test_a_rerun_replaces_slips_until_kick_off_then_they_are_locked():
    L = {"slips": []}
    first = ledger.issued(TODAY, [ATD])
    assert ledger.record(L, first, KICK, now="2026-12-05T00:00:00+00:00") == {"recorded": 6, "locked": 0, "replaced": 0}
    later = json.loads(json.dumps(TODAY)); later["games"][0]["sgps"][0]["legs"][1]["text"] = "Catcher Two 4+ receptions"
    out = ledger.record(L, ledger.issued(later, [ATD]), KICK, now="2026-12-06T12:00:00+00:00")       # before the first kick-off
    assert out == {"recorded": 6, "locked": 0, "replaced": 6} and len(L["slips"]) == 6
    assert any(l["text"] == "Catcher Two 4+ receptions" for s in L["slips"] for l in s["legs"])
    # after AAA @ BBB kicks off: its slips, and the cross-game slips that include it, stay as they were
    out = ledger.record(L, ledger.issued(TODAY, [ATD]), KICK, now="2026-12-06T19:00:00+00:00")
    assert out == {"recorded": 0, "locked": 6, "replaced": 0} and len(L["slips"]) == 6
    assert any(l["text"] == "Catcher Two 4+ receptions" for s in L["slips"] for l in s["legs"])
    assert all(s["made_at"] == "2026-12-06T12:00:00+00:00" for s in L["slips"]) and "private" in L["note"]


def _results(games_posted=("2026_13_AAA_BBB",), snaps_posted=True, final=True):
    stats = pd.DataFrame([
        {"game_id": "2026_13_AAA_BBB", "player_display_name": "Back One", "receptions": 1, "receiving_yards": 5, "rushing_yards": 62, "passing_yards": 0,
         "attempts": 0, "carries": 15, "passing_tds": 0, "rushing_tds": 1, "receiving_tds": 0, "special_teams_tds": 0},
        {"game_id": "2026_13_AAA_BBB", "player_display_name": "Catcher Two", "receptions": 2, "receiving_yards": 30, "rushing_yards": 0, "passing_yards": 0,
         "attempts": 0, "carries": 0, "passing_tds": 0, "rushing_tds": 0, "receiving_tds": 0, "special_teams_tds": 1},
    ])
    stats = stats[stats.game_id.isin(games_posted)]
    snaps = pd.DataFrame([{"game_id": "2026_13_AAA_BBB", "player": "Idle Four", "offense_snaps": 31, "defense_snaps": 0, "st_snaps": 2}] if snaps_posted else [],
                         columns=["game_id", "player", "offense_snaps", "defense_snaps", "st_snaps"])
    sched = pd.DataFrame([{"game_id": "2026_13_AAA_BBB", "home_score": 24.0 if final else float("nan"), "away_score": 17.0 if final else float("nan")},
                          {"game_id": "2026_13_CCC_DDD", "home_score": float("nan"), "away_score": float("nan")}])
    return ledger.Results(stats, snaps, sched)


def _one(legs):
    return {"slips": [{"id": "x", "season": 2026, "week": 13, "games": ["2026_13_AAA_BBB"], "kind": "sgp", "title": "t", "pick": True, "p": 0.4,
                       "legs": [{**dict(zip(("player", "market", "k"), ledger.parse_leg(t))), "text": t, "game_id": "2026_13_AAA_BBB", "p": 0.7, "p_raw": 0.7} for t in legs],
                       "graded": False, "result": None}]}


def test_grading_counts_the_official_stats():
    L = _one(["Back One 60+ rush yds", "Back One anytime TD", "Catcher Two 2+ receptions", "Catcher Two anytime TD"])
    assert ledger.grade(L, _results(), now="t") == {"graded": 1, "waiting": 0}
    s = L["slips"][0]
    assert [l["result"] for l in s["legs"]] == ["won", "won", "won", "won"] and s["result"] == "won" and s["graded_at"] == "t"
    assert [l["actual"] for l in s["legs"]] == [62, 1, 2, 1]                       # a return touchdown is an anytime TD
    L = _one(["Back One 70+ rush yds", "Catcher Two 2+ receptions"])
    ledger.grade(L, _results())
    assert [l["result"] for l in L["slips"][0]["legs"]] == ["lost", "won"] and L["slips"][0]["result"] == "lost"


def test_no_stat_line_is_a_miss_if_he_played_and_void_if_he_did_not():
    L = _one(["Idle Four 20+ rec yds", "Catcher Two 2+ receptions"])
    ledger.grade(L, _results())
    assert [(l["result"], l["actual"]) for l in L["slips"][0]["legs"]] == [("lost", 0), ("won", 2)]
    L = _one(["Scratched Five 20+ rec yds", "Catcher Two 2+ receptions"])
    ledger.grade(L, _results())
    assert [l["result"] for l in L["slips"][0]["legs"]] == ["void", "won"] and L["slips"][0]["result"] == "won"
    L = _one(["Scratched Five 20+ rec yds"])
    ledger.grade(L, _results())
    assert L["slips"][0]["result"] == "void"
    assert calibrate.graded_legs(L) == []                                          # a void leg is never fitted on


def test_a_slip_waits_rather_than_being_guessed():
    for res in (_results(final=False), _results(games_posted=()), ):
        L = _one(["Back One 60+ rush yds"])
        assert ledger.grade(L, res) == {"graded": 0, "waiting": 1} and not L["slips"][0]["graded"]
    L = _one(["Idle Four 20+ rec yds"])                                            # no stat line and the snap counts are not posted yet
    assert ledger.grade(L, _results(snaps_posted=False)) == {"graded": 0, "waiting": 1}
    L = {"slips": ledger.issued(TODAY, [ATD])}                                     # a slip across two games waits for both
    ledger.grade(L, _results())
    assert [s["graded"] for s in L["slips"]] == [True, True, True, True, False, False]


def test_kickoffs_are_read_in_eastern_time_and_old_rows_are_skipped():
    sched = pd.DataFrame([{"game_id": "a", "gameday": "2026-12-03", "gametime": "20:15"}, {"game_id": "old", "gameday": "1999-09-12", "gametime": float("nan")}])
    assert ledger.kickoffs(sched) == {"a": "2026-12-04T01:15:00+00:00"}


def test_the_committed_correction_matches_the_committed_ledger():
    """The shifts the slip builders read are exactly what the ledger's graded legs give under the settings in force."""
    L = ledger.load(calibrate.LEDGER)
    doc = json.loads(Path(calibrate.CALIBRATION).read_text())
    assert doc["settings"] == calibrate.SETTINGS
    assert doc["current"] == calibrate.fit(L)
    assert all(abs(v["shift"]) <= calibrate.SETTINGS["max_shift"] and v["samples"] >= calibrate.SETTINGS["min_samples"] for v in doc["current"].values())


# ---- sizes asked for by name (owner, 3 December 2026): longer TD parlays, carry-over slips, legs filled on request
def test_longer_td_parlays_and_carry_over_slips_are_recorded_and_a_fill_leg_is_marked():
    today = {"games": [{"game": "AAA @ BBB", "game_id": "2026_13_AAA_BBB", "sgps": [], "lotto": None,
                        "hybrids": [{"title": "4-leg SGP + 2 anytime TDs", "kind": "sgp_atd2", "pick": True, "p": 0.05, "relaxed": True,
                                     "legs": [{"text": "Back One anytime TD", "p": 0.4, "fill": True}, {"text": "Catcher Two anytime TD", "p": 0.3},
                                              {"text": "Catcher Two 3+ receptions", "p": 0.8}]}],
                        "atd": {"double": None, "more": [{"title": "Anytime TD triple", "pick": True, "p": 0.03, "relaxed": True,
                                                          "legs": [{"text": "Back One anytime TD", "p": 0.4, "fill": True}, {"text": "Catcher Two anytime TD", "p": 0.3},
                                                                   {"text": "Third Man anytime TD", "p": 0.25}]}]}}]}
    # a carry-over leg names its game: the later game is not one of today's
    carry = {"slips": [{"title": "Carry-over TD double", "carry": True, "pick": True, "p": 0.16,
                        "legs": [{"text": "Catcher Two anytime TD", "p": 0.3, "game": "AAA @ BBB · Thu 8:15 pm ET", "game_id": "2026_13_AAA_BBB"},
                                 {"text": "Sunday Back anytime TD", "p": 0.7, "game": "EEE @ FFF · Sun 1:00 pm ET", "game_id": "2026_13_EEE_FFF"}]}]}
    slips = ledger.issued(today, [{}, carry])
    assert [(s["kind"], s["title"]) for s in slips] == [("sgp_atd2", "4-leg SGP + 2 anytime TDs"), ("atd", "Anytime TD triple"), ("atd_carry", "Carry-over TD double")]
    assert slips[0]["relaxed"] and slips[1]["relaxed"] and "relaxed" not in slips[2]
    assert slips[0]["legs"][0]["fill"] is True and "fill" not in slips[0]["legs"][1]
    assert slips[2]["games"] == ["2026_13_AAA_BBB", "2026_13_EEE_FFF"]


def test_a_fill_leg_is_graded_but_is_not_a_sample_for_the_fit():
    fill = {**_leg("Back One", "atd", False, p=0.4), "fill": True}
    L = {"slips": [_slip(13, [fill, _leg("Catcher Two", "atd", True, p=0.3)])]}
    assert [l["player"] for l in calibrate.graded_legs(L)] == ["Catcher Two"]
    # the same leg on a standing-rule slip is a sample as usual
    L["slips"].append(_slip(13, [_leg("Back One", "atd", False, p=0.4)]))
    assert sorted(l["player"] for l in calibrate.graded_legs(L)) == ["Back One", "Catcher Two"]


def test_showcase_lists_a_winner_whose_every_leg_stood_and_lists_it_once():
    L = _one(["Back One 60+ rush yds", "Back One anytime TD", "Catcher Two 2+ receptions"])
    ledger.grade(L, _results())
    S, days = {"slips": []}, {"2026_13_AAA_BBB": "2026-12-06"}
    added = showcase.from_ledger(S, L, days)
    assert len(added) == 1 and S["slips"] == added
    e = added[0]
    assert (e["week"], e["kind"], e["title"], e["n"], e["day"], e["src"]) == (13, "SGP", "AAA @ BBB · t", 3, "2026-12-06", "graded")
    assert e["legs"] == [{"t": "Back One 60+ rush yds", "r": "62 rush yds"}, {"t": "Back One anytime TD", "r": "1 TD"},
                         {"t": "Catcher Two 2+ receptions", "r": "2 receptions"}]
    assert e["p"] == 0.4 and e["fair"] == 150 and "price" not in e                 # no listed price: the fair price of its own chance
    assert 53 <= e["wager"] <= 112 and e["ret"] == round(e["wager"] * 2.5, 2) and e["profit"] == round(e["ret"] - e["wager"], 2)
    assert showcase.from_ledger(S, L, days) == [] and len(S["slips"]) == 1         # a second run adds nothing
    twin = json.loads(json.dumps(L)); twin["slips"][0].update(id="y", title="another name", kind="lotto")
    assert showcase.from_ledger(S, twin, days) == []                               # the same legs under another name are the same slip
    assert "issued" not in e and "lost" not in e                                   # an entry never carries a count


def test_showcase_leaves_off_a_winner_with_a_void_leg_and_every_loser():
    short = _one(["Scratched Five 20+ rec yds", "Catcher Two 2+ receptions"])      # graded won on the one leg that stood
    ledger.grade(short, _results())
    assert short["slips"][0]["result"] == "won" and not showcase.stood(short["slips"][0])
    lost = _one(["Back One 70+ rush yds", "Catcher Two 2+ receptions"])
    ledger.grade(lost, _results())
    waiting = _one(["Back One 60+ rush yds"])
    S = {"slips": []}
    for led in (short, lost, waiting):
        assert showcase.from_ledger(S, led, {}) == []
    assert S["slips"] == []


def test_showcase_adds_the_board_singles_that_scored():
    today = {"games": [{"game_id": "2026_13_AAA_BBB", "made_at": "2026-12-06T12:00:00.000Z",
                        "atd": {"singles": [{"name": "Back One", "p": 0.4, "price": None}, {"name": "Catcher Two", "p": 0.25, "price": 320},
                                            {"name": "Idle Four", "p": 0.2, "price": None}, {"name": "Scratched Five", "p": 0.3, "price": None}]}},
                       {"game_id": "2026_13_CCC_DDD", "made_at": "2026-12-06T12:00:00.000Z",
                        "atd": {"singles": [{"name": "Third Man", "p": 0.3, "price": None}]}}]}
    S = {"slips": []}
    added = showcase.from_board(S, today, _results(), {"2026_13_AAA_BBB": "2026-12-06"}, KICK)
    assert [(e["title"], e["legs"], e.get("price"), e.get("fair")) for e in added] == [
        ("AAA @ BBB · TD single", [{"t": "Back One anytime TD", "r": "1 TD"}], None, 150),
        ("AAA @ BBB · TD single", [{"t": "Catcher Two anytime TD", "r": "1 TD"}], 320, None)]      # a listed price is shown as the price
    assert all(e["kind"] == "ATD" and e["n"] == 1 and e["week"] == 13 and e["day"] == "2026-12-06" for e in added)
    assert showcase.from_board(S, today, _results(), {}, KICK) == []               # once: he played and did not score, or did not play
    late = json.loads(json.dumps(today)); late["games"][0]["made_at"] = "2026-12-06T18:30:00.000Z"
    assert showcase.from_board({"slips": []}, late, _results(), {}, KICK) == []    # a board built after kick-off is never shown


def test_showcase_wager_is_the_sites_own_hash():
    # the same numbers as cashedWager in src/lib/cashed.ts
    assert showcase.wager("nfl|3141dc8fa08e") == 56 and showcase.wager("nfl|2026_13_KC_LA|Rashee Rice anytime TD") == 104
    assert showcase.wager("b8caae582525") == 61 and showcase.wager("Amon-Ra St. Brown é") == 105
    assert showcase.american(0.5) == -100 and showcase.american(0.75) == -300 and showcase.american(0.2) == 400
    assert showcase.label("2026_13_KC_LA") == "KC @ LA"


def test_the_committed_showcase_holds_no_slip_twice_and_every_ledger_winner_that_stood():
    """Every winner in the committed ledger whose legs all stood is on the committed showcase, each once."""
    S = json.loads((Path(calibrate.LEDGER).parent / "cashed_slips.json").read_text())
    L = ledger.load(calibrate.LEDGER)
    assert showcase.from_ledger(json.loads(json.dumps(S)), L, {}) == []
    recent = [showcase._key(s["week"], [l["t"] for l in s["legs"]]) for s in S["slips"] if s["week"] >= 12]
    assert len(recent) == len(set(recent))

