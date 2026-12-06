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
