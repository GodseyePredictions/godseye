"""Weather games (owner, 6 December 2026): the slip and the larger parlay join the weather games' own rushing picks."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("nfl_combos", Path(__file__).resolve().parents[3] / "scripts/nfl-combos.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def game(gid, p, rush=True):
    s = {"title": "2-leg rushing SGP", "pick": True, "p": p, "legs": [{"text": f"{gid} back 40+ rush yds", "p": 0.7}, {"text": f"{gid} back 10+ carries", "p": 0.8}]}
    other = dict(s, pick=False, p=p / 2)
    return {"game": gid, "game_id": gid, "rush": [s, other] if rush else []}


def test_the_slip_joins_the_two_likeliest_weather_games_and_multiplies_their_chances():
    games = [game("A", 0.5), game("B", 0.6), game("C", 0.4), game("D", 0.9)]
    out, notes = C.weather_combos(games, {"A": "rain", "B": "rain", "C": "snow"})
    slip, big = out
    assert slip["games"] == ["B", "A"] and abs(slip["p"] - 0.30) < 1e-9 and len(slip["legs"]) == 4
    assert big["games"] == ["B", "A", "C"] and abs(big["p"] - 0.12) < 1e-9      # D is not a weather game
    assert not notes


def test_the_larger_parlay_drops_the_least_likely_games_to_stay_at_the_bar_and_says_so():
    games = [game("A", 0.5), game("B", 0.5), game("C", 0.5), game("D", 0.3), game("E", 0.2)]
    out, _ = C.weather_combos(games, {g["game_id"]: "rain" for g in games})
    big = out[1]
    assert big["games"] == ["A", "B", "C"] and "D, E" in big["note"] and big["p"] >= 0.05


def test_nothing_under_the_bar_is_issued_and_a_game_with_no_rushing_slip_is_named():
    games = [game("A", 0.2), game("B", 0.2), game("C", 0.2), game("D", 0.5, rush=False)]
    out, notes = C.weather_combos(games, {g["game_id"]: "rain" for g in games})
    assert out == [] and len(notes) == 3 and any(n.startswith("D:") for n in notes)


def sgp_game(gid, p, **kw):
    s = dict({"title": "4-leg SGP", "pick": True, "p": p, "legs": [{"text": f"{gid} leg {i}", "p": 0.8} for i in range(4)]}, **kw)
    return {"game": gid, "game_id": gid, "sgps": [s], "hybrids": []}


def test_cross_game_parlays_join_the_likeliest_standing_rule_picks_of_a_type():
    games = [sgp_game("A", 0.5), sgp_game("B", 0.6), sgp_game("C", 0.4), sgp_game("D", 0.9, relaxed=True)]
    out, notes = C.cross_parlays(games)
    two, three = out
    assert two["games"] == ["B", "A"] and abs(two["p"] - 0.30) < 1e-9 and len(two["legs"]) == 8      # D is relaxed: never a part
    assert three["games"] == ["B", "A", "C"] and abs(three["p"] - 0.12) < 1e-9
    assert any(n.startswith("6-leg SGP: no cross-game parlay") for n in notes)


def test_a_cross_game_parlay_under_the_bar_is_not_issued_and_says_its_chance():
    out, notes = C.cross_parlays([sgp_game("A", 0.2), sgp_game("B", 0.2)])
    assert out == [] and any("4.0%" in n for n in notes)


def algo_game(gid, p2, ptd=None):
    two = {"title": "2-leg SGP", "pick": True, "p": p2, "legs": [{"text": f"{gid} a", "p": 0.9}, {"text": f"{gid} b", "p": 0.9}]}
    hy = [] if ptd is None else [{"title": "2-leg SGP + anytime TD", "pick": True, "p": ptd, "legs": two["legs"] + [{"text": f"{gid} TD", "p": 0.6}]}]
    return {"game": gid, "game_id": gid, "sgps": [two], "hybrids": hy}


def test_an_algo_parlay_is_two_props_legs_a_game_plus_one_touchdown_and_takes_the_likeliest_touchdown_game():
    games = [algo_game("A", 0.8, 0.5), algo_game("B", 0.7, 0.2), algo_game("C", 0.9), algo_game("D", 0.6)]
    out, notes = C.algo_parlays(games, "early", sizes=(6, 8))
    six, eight = out
    assert six["games"] == ["A", "C", "B"] and abs(six["p"] - 0.5 * 0.9 * 0.7) < 1e-9 and len(six["legs"]) == 7
    assert eight["games"] == ["A", "C", "B", "D"] and len(eight["legs"]) == 9 and not notes


def test_an_algo_parlay_that_cannot_be_built_or_is_under_the_bar_says_so():
    out, notes = C.algo_parlays([algo_game("A", 0.2, 0.1), algo_game("B", 0.2), algo_game("C", 0.2)], "early", sizes=(6, 8))
    assert out == [] and "under the 5% bar" in notes[0] and "not built" in notes[1]


def test_the_days_lotto_stays_in_a_game_that_has_kicked_off_and_is_not_issued_twice():
    # a later run the same day keeps started games as issued: their lotto is the day's one, whatever a later game's chance
    started = {"game": "A @ B", "started": True, "lotto": {"p": 0.02, "note": "The day's one lotto: the highest-chance lotto slip across today's games. "}}
    later = {"game": "C @ D", "lotto": {"p": 0.04, "note": ""}}
    C.keep_one_lotto([started, later])
    assert started["lotto"]["p"] == 0.02 and later["lotto"] is None
    assert started["lotto"]["note"].count("The day's one lotto") == 1
    # with no started game the highest chance stays, as before
    a, b = {"game": "A @ B", "lotto": {"p": 0.02}}, {"game": "C @ D", "lotto": {"p": 0.04}}
    C.keep_one_lotto([a, b])
    assert a["lotto"] is None and b["lotto"]["p"] == 0.04
