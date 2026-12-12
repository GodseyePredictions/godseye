"""A minimum price on soccer slips (soccer/min_price.py; master session, 12 December 2026): built switched off. Off, the
builders run exactly as before; on, every slip reaches it and is still the likeliest set its rules allow that does."""
from itertools import combinations, product

import numpy as np

from common.odds_math import to_decimal
from soccer import league_request as lr
from soccer import min_price
from soccer import request_parlays as rp
from soccer.config import CONFIG
from soccer.slate import held_to_min
from soccer.tests.test_request_parlays import CFG, game

ON = lambda cfg, am=100, sg=100: cfg | {"slips": cfg["slips"] | {"min_price": am, "min_price_same_game": sg}}
OFF = lambda cfg: ON(cfg, None, None)                                  # the tests set the setting themselves, whatever the day's config holds


def test_pick_is_exact_against_every_choice():
    rng = np.random.default_rng(11)
    for trial in range(30):
        groups = [[{"chance": float(rng.uniform(0.3, 0.95)), "price_decimal": float(rng.uniform(1.05, 2.2)), "k": int(rng.integers(1, 3)),
                    "lg": int(rng.integers(0, 3)), "id": (g, j)} for j in range(int(rng.integers(1, 4)))] for g in range(7)]
        size, m, need = 4, float(rng.uniform(1.5, 6.0)), frozenset({0, 1})
        got = min_price.pick(groups, size, m, weight=lambda p: p["k"], cover=lambda p: p["lg"], need=need)
        best = None
        for r in range(1, size + 1):
            for gs in combinations(range(len(groups)), r):
                for parts in product(*(groups[g] for g in gs)):
                    if sum(p["k"] for p in parts) != size or not need <= {p["lg"] for p in parts}:
                        continue
                    if np.prod([p["price_decimal"] for p in parts]) < m - 1e-9:
                        continue
                    c = float(np.prod([p["chance"] for p in parts]))
                    if best is None or c > best[0] + 1e-12:
                        best = (c, parts)
        if best is None:
            assert got is None
        else:
            assert abs(float(np.prod([p["chance"] for p in got])) - best[0]) < 1e-9


def test_off_changes_nothing():
    assert "min_price" in CONFIG["slips"] and "min_price_same_game" in CONFIG["slips"] and min_price.setting(OFF(CONFIG)) is None
    games = [game(f"T{i} v U{i}") for i in range(4)]
    off = rp.build(games, CFG)
    explicit = rp.build(games, CFG | {"slips": CFG["slips"] | {"min_price": None, "min_price_same_game": None}})
    assert repr(off) == repr(explicit)
    out = {"multi": [], "build_notes": ["n"], "request_parlays": list(off[0])}
    assert held_to_min(out, games, OFF(CONFIG)) is out and "min_price" not in out and out["build_notes"] == ["n"]


def _side_game(label, p, price):
    n = 1000
    h = np.zeros(n, bool)
    h[:int(n * p)] = True
    leg = {"market": "ml", "side": "home", "line": 0.0, "p": float(h.mean()), "book": "draftkings", "book_name": "DraftKings", "price": price,
           "hits": h, "active": None, "label": f"{label} home", "breakdown": []}
    return {"label": label, "league": "epl", "match_legs": [leg], "lineups_confirmed": False}


SIDE = OFF(CONFIG | {"slips": CONFIG["slips"] | {"book_priority": ["draftkings"],
                                                 "league_request": CONFIG["slips"]["league_request"] | {"side_sizes": [2], "bars": {"ml": 0.6, "double_chance": 0.7}}}})


def test_on_the_parlay_is_the_likeliest_set_that_reaches_the_minimum():
    games = [_side_game("A", 0.90, -900), _side_game("B", 0.85, -600), _side_game("C", 0.70, -150), _side_game("D", 0.65, +110)]
    off, _ = lr.side_parlays(games, SIDE, "ml", {})
    assert [l["match"] for l in off[0]["legs"]] == ["A", "B"]                      # off: the two likeliest, at about -320
    on, _ = lr.side_parlays(games, ON(SIDE), "ml", {})
    legs = on[0]["legs"]
    assert min_price.price(legs) >= 2.0 - 1e-9
    reach = [c for c in combinations(games, 2) if np.prod([to_decimal(g["match_legs"][0]["price"]) for g in c]) >= 2.0 - 1e-9]
    best = max(reach, key=lambda c: np.prod([g["match_legs"][0]["p"] for g in c]))
    assert sorted(l["match"] for l in legs) == sorted(g["label"] for g in best)
    assert "+100 or longer" in on[0]["how_chosen"]


def test_on_with_no_set_reaching_it_says_why_with_the_likeliest_chance_and_price():
    games = [_side_game("A", 0.90, -900), _side_game("B", 0.85, -600)]
    on, notes = lr.side_parlays(games, ON(SIDE), "ml", {})
    assert on == []
    assert any("not issued while the +100 minimum price is on" in n and "76.5%" in n for n in notes)


def test_on_a_slip_with_a_leg_priced_in_the_app_is_not_issued_and_says_so():
    t = {"title": "x", "chance": 0.4, "legs": [{"match": "A", "price": None, "p": 0.6}, {"match": "B", "price": 150.0, "p": 0.66}]}
    out = {"multi": [], "build_notes": [], "request_parlays": [t]}
    held_to_min(out, [], ON(CONFIG))
    assert out["request_parlays"] == [] and any("priced in the app" in n for n in out["request_notes"])
    assert out["min_price"] == {"min_price": 100, "min_price_same_game": 100}


def test_on_a_slip_with_two_legs_in_one_match_says_how_an_app_prices_them():
    same = {"title": "s", "chance": 0.5, "how_chosen": "Chosen.", "legs": [{"match": "A", "price": 110.0}, {"match": "A", "price": 100.0}]}
    apart = {"title": "a", "chance": 0.5, "how_chosen": "Chosen.", "legs": [{"match": "A", "price": 110.0}, {"match": "B", "price": 100.0}]}
    out = {"multi": [], "build_notes": [], "request_parlays": [same, apart]}
    held_to_min(out, [], ON(CONFIG))
    assert "prices legs from the same match together and shows a shorter price" in same["how_chosen"] and same["how_chosen"].startswith("Chosen.")
    assert apart["how_chosen"] == "Chosen."
    assert any("shorter price than the legs multiplied" in n for n in out["build_notes"])


def test_on_the_four_parlays_reach_the_minimum_or_say_why():
    games = [game(f"T{i} v U{i}") for i in range(4)]
    slips, notes = rp.build(games, ON(CFG))
    for s in slips:
        assert min_price.price(s["legs"]) >= 2.0 - 1e-9
    built = {s["slot"] for s in slips}
    assert all(any(n.startswith(f"Slip {k} ") for n in notes) for k in (1, 2, 3, 4) if k not in built)


def test_on_a_same_game_slip_is_the_likeliest_combination_that_reaches_it(cfg):
    from soccer import tickets
    from soccer.tests.test_slips import leg
    rng = np.random.default_rng(5)
    pool = [leg(rng.random(4000) < p, player_id=f"p{i}") | {"price": price} for i, (p, price) in
            enumerate([(0.9, -800.0), (0.88, -700.0), (0.86, -600.0), (0.84, -500.0), (0.75, -200.0), (0.72, -150.0), (0.7, -120.0)])]
    cfg = OFF(cfg)
    off = tickets.best_slip(pool, 4, cfg)
    assert off["price_decimal"] < 2.0                                              # off: the four likeliest, well short of evens
    on = ON(cfg)
    fell = []
    got = tickets.best_slip(pool, 4, on, fell=fell)
    assert got["price_decimal"] >= 2.0 - 1e-9
    ok = [c for c in combinations(pool, 4) if tickets.allowed(list(c), 4, on) and min_price.reaches(list(c), 2.0)]
    best = max(ok, key=lambda c: tickets.joint(list(c)))
    assert abs(got["chance"] - tickets.joint(list(best))) < 1e-12
    assert fell == []                                                              # a slip was found: nothing fell short
    none = tickets.best_slip(pool[:4], 4, on, fell=fell)
    assert none is None and len(fell) == 1 and fell[0]["price_decimal"] < 2.0     # none reaches it: the likeliest that fell short is kept for the note
