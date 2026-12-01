from attd.issue_rules import apply


def leg(i, mk="rec", k=2, p=0.8):
    return {"id": f"p{i}", "mk": mk, "k": k, "p": p}


def data():
    return {
        "script_sgp": [{
            "game": "2026_13_AAA_BBB",
            "ladder": [{"n": 4, "p": 0.45, "legs": [leg(i) for i in range(4)]},
                       {"n": 6, "p": 0.25, "legs": [leg(i) for i in range(6)]},
                       {"n": 10, "p": 0.04, "legs": [leg(i) for i in range(10)]}],
            "hybrid1": {"p": 0.3, "legs": [leg(0, "atd", None, 0.5)] + [leg(i) for i in range(1, 5)]},
            "hybrid2": {"p": 0.15, "legs": [leg(0, "atd", None, 0.5), leg(1, "atd", None, 0.5)] + [leg(i) for i in range(2, 6)]},
            "h82": {"p": 0.08, "legs": [leg(i) for i in range(8)]},
            "h81": {"p": 0.03, "legs": [leg(i) for i in range(8)]},
            "lotto": {"p": 0.02, "legs": [leg(i) for i in range(10)]},
        }],
        "algo": {
            "atd": [{"n": 4, "p": 0.19, "legs": ["a", "b", "c", "d"]}],
            "atd_styles": {"chalk": {"tickets": [{"n": 2, "p": 0.4, "legs": ["a", "b"]}, {"n": 4, "p": 0.19, "legs": ["a", "b", "c", "d"]}]}},
            "atd_combos": [{"n": 2, "p": 0.3, "legs": ["a", "b"]}, {"n": 3, "p": 0.12, "legs": ["a", "b", "c"]}],
            "props": [{"p": 0.5, "legs": []}, {"p": 0.03, "legs": []}],
            "sgp": [{"p": 0.36, "legs": []}],
        },
        "crossgame": {"props": [], "allpos": [], "stacks": []},
        "early": None,
    }


def test_core_slip_is_the_4_leg():
    d = data(); apply(d)
    lad = d["script_sgp"][0]["ladder"]
    assert [t["n"] for t in lad if t["core"]] == [4]


def test_no_two_td_sgps():
    d = data(); apply(d)
    s = d["script_sgp"][0]
    assert "hybrid2" not in s and "h82" not in s and "hybrid1" in s


def test_td_parlays_are_doubles_only():
    d = data(); apply(d)
    A = d["algo"]
    assert A["atd"] == []
    assert [t["n"] for t in A["atd_combos"]] == [2]
    assert [t["n"] for t in A["atd_styles"]["chalk"]["tickets"]] == [2]


def test_nothing_under_5_percent_except_the_lotto():
    d = data(); apply(d)
    s = d["script_sgp"][0]
    assert [t["n"] for t in s["ladder"]] == [4, 6]
    assert "h81" not in s
    assert "lotto" in s
    assert [t["p"] for t in d["algo"]["props"]] == [0.5]


def test_one_lotto_per_game_day():
    def game(gid, p):
        return {"game": gid, "ladder": [{"n": 4, "p": 0.45, "legs": [leg(i) for i in range(4)]}],
                "lotto": {"p": p, "legs": [leg(i) for i in range(7)]}}
    d = {"games": [{"id": "a", "day": "2026-12-06"}, {"id": "b", "day": "2026-12-06"}, {"id": "c", "day": "2026-12-07"}],
         "script_sgp": [game("a", 0.06), game("b", 0.09), game("c", 0.03)], "algo": {}, "crossgame": {}, "early": None}
    apply(d)
    has = {s["game"]: "lotto" in s for s in d["script_sgp"]}
    assert has == {"a": False, "b": True, "c": True}
    assert d["script_sgp"][1]["lotto"]["day_lotto"] is True
