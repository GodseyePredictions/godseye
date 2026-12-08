"""The four parlays asked for by shape: legs of one match counted together, matches multiplied, one book, the 5% bar."""
import numpy as np

from soccer import request_parlays as rp

CFG = {"slips": {"book_priority": ["bet365", "draftkings"], "book_names": {"bet365": "bet365", "draftkings": "DraftKings"},
                 "request_parlays": {"slots": [1, 2, 3, 4], "min_matches": 2, "max_matches": 4, "min_chance": 0.05}},
       "props": {"floor": {"default": 0.7}}}
N = 1000


def arr(share):
    a = np.zeros(N, bool)
    a[:int(N * share)] = True
    return a


def leg(market, book, hits, **k):
    return {"market": market, "book": book, "book_name": book, "hits": hits, "active": None, "p": float(hits.mean()), "price": -200.0, "label": market, "kind": "match"} | k


def game(label, dk_total=True):
    win, over = arr(0.6), arr(0.8)
    m = [leg("ml", "draftkings", win, side="home"), leg("ml", "draftkings", ~win, side="away"), leg("ml", "bet365", win, side="home"),
         leg("double_chance", "bet365", arr(0.9), side="1X"), leg("total_goals", "bet365", over, side="over", line=1.5)]
    if dk_total:
        m.append(leg("total_goals", "draftkings", over, side="over", line=1.5))
    scorer = leg("goals", "draftkings", arr(0.5), kind="prop", active=np.ones(N, bool))
    shot = leg("sot", "draftkings", arr(0.75), kind="prop", active=np.ones(N, bool))
    return {"label": label, "match_legs": m, "scorers_all": [scorer], "pool": [shot], "lineups_confirmed": False}


def test_legs_in_one_match_are_counted_together_not_multiplied():
    best = rp.match_best(game("A v B"), 2, "draftkings")
    assert [l["side"] for l in best["legs"]] == ["home", "over"]
    assert abs(best["chance"] - 0.6) < 1e-9          # the win runs sit inside the over runs: 0.6, not 0.6 x 0.8


def test_shapes_books_and_product_across_matches():
    slips, notes = rp.build([game("A v B"), game("C v D")], CFG)
    by = {s["slot"]: s for s in slips}
    assert not notes and set(by) == {1, 2, 3, 4}
    assert by[1]["book"] == "draftkings" and sorted({l["market"] for l in by[1]["legs"]}) == ["goals", "ml", "total_goals"]
    assert by[3]["book"] == "bet365" and sorted({l["market"] for l in by[3]["legs"]}) == ["double_chance", "total_goals"]
    assert abs(by[2]["chance"] - 0.36) < 1e-9 and len(by[2]["matches"]) == 2
    assert all(len({l["book"] for l in s["legs"]}) == 1 for s in slips)
    assert {l["market"] for l in by[4]["legs"]} & {"sot", "shots", "goals"}


def test_a_match_without_a_listed_line_is_left_out_and_said():
    slips, notes = rp.build([game("A v B"), game("C v D"), game("E v F", dk_total=False)], CFG)
    one = next(s for s in slips if s["slot"] == 1)
    assert "E v F" not in one["matches"] and "E v F" in one["how_chosen"]


def test_under_the_bar_is_not_issued_and_says_its_chance():
    cfg = {**CFG, "slips": {**CFG["slips"], "request_parlays": {**CFG["slips"]["request_parlays"], "min_chance": 0.5}}}
    slips, notes = rp.build([game("A v B"), game("C v D")], cfg)
    assert 2 not in {s["slot"] for s in slips}
    assert any(n.startswith("Slip 2") and "36.0%" in n and "not issued" in n for n in notes)


def test_min_matches_two_needs_two():
    slips, notes = rp.build([game("A v B")], CFG)
    assert slips == [] and len(notes) == 4


def test_down_to_one_match_says_so_with_the_two_match_chance():
    cfg = {**CFG, "slips": {**CFG["slips"], "request_parlays": {"slots": [2], "min_matches": 1, "max_matches": 4, "min_chance": 0.5}}}
    slips, notes = rp.build([game("A v B"), game("C v D")], cfg)
    assert len(slips) == 1 and len(slips[0]["matches"]) == 1 and abs(slips[0]["chance"] - 0.6) < 1e-9
    assert "one match" in slips[0]["how_chosen"] and "36.0%" in slips[0]["how_chosen"]


def test_a_weak_leg_on_a_request_slip_is_named():
    g1, g2 = game("A v B"), game("C v D")
    g1["pool"][0]["mark"] = "weak"
    slips, _ = rp.build([g1, g2], {**CFG, "slips": {**CFG["slips"], "request_parlays": {"slots": [4], "min_matches": 1, "max_matches": 4, "min_chance": 0.05}}})
    assert "weak matchup" in slips[0]["how_chosen"]


def test_slip_one_spreads_its_parts_when_every_match_cannot_clear_the_bar():
    cfg = {**CFG, "slips": {**CFG["slips"], "request_parlays": {**CFG["slips"]["request_parlays"], "min_chance": 0.15}}}
    slips, notes = rp.build([game("A v B"), game("C v D"), game("E v F")], cfg)
    one = next(s for s in slips if s["slot"] == 1)       # every match: 0.5 x 0.5 = 25% over two would pass; force the spread with a higher bar
    assert one["chance"] >= 0.15
    cfg["slips"]["request_parlays"]["min_chance"] = 0.3
    slips, notes = rp.build([game("A v B"), game("C v D"), game("E v F")], cfg)
    one = next(s for s in slips if s["slot"] == 1)
    assert "spread over" in one["how_chosen"] and {"goals", "total_goals"} <= {l["market"] for l in one["legs"]}
    assert {l["market"] for l in one["legs"]} & {"ml", "double_chance"} and len(one["matches"]) >= 2


def test_lotto_search_matches_every_combination_on_a_small_day(tmp_path, monkeypatch):
    from itertools import product
    from soccer import slate
    monkeypatch.setattr(slate, "OUT", tmp_path)
    rng = np.random.default_rng(3)
    games = []
    for i in range(7):
        reads = [{"market": m, "book": "draftkings", "book_name": "DraftKings", "p": float(rng.uniform(0.35, 0.9)), "price": -110.0, "side": "x", "line": 0.0, "label": f"{m}{i}"}
                 for m in ("ml", "double_chance", "total_goals")]
        games.append({"label": f"g{i}", "match_id": f"m{i}", "league": "epl" if i % 2 else "laliga", "start_utc": f"2026-12-05T1{i}:00", "match_reads": reads})
    cfg = {"slips": {"book_priority": ["draftkings"], "book_names": {}, "lotto": {"markets": ["ml", "double_chance", "total_goals"], "min_fair_decimal": 11.0,
                                                                                "min_chance": 0.05, "min_matches": 4, "leagues_required": ["epl", "laliga"]}}}
    got = slate.lotto(games, cfg, "2026-12-05")
    best = 0.0
    for combo in product(*[[None] + g["match_reads"] for g in games]):
        legs = [l for l in combo if l]
        ch = float(np.prod([l["p"] for l in legs])) if legs else 1.0
        if len(legs) >= 4 and 0.05 <= ch <= 1 / 11:
            best = max(best, ch)
    assert got["legs"] and abs(got["chance"] - best) < best * 0.003      # the walk rounds chances to 0.2% steps


def test_europe_per_game_slip_and_all_games_slip():
    cfg = {"slips": {**CFG["slips"], "min_chance": 0.05, "europe_request": {"moneyline_min_prob": 0.6}}, "props": CFG["props"]}
    def eu(label, home_win):
        g = game(label)
        g["sim"] = {"home_win": home_win, "away_win": 1 - home_win - 0.2}
        g["sot_all"] = g.pop("pool")
        g["notes"] = []
        return g
    games = [eu("A v B", 0.65), eu("C v D", 0.45)]
    slips, notes = rp.europe(games, cfg, ["E v F: not rated"])
    t = games[0]["europe_tickets"][0]
    assert t["book"] == "draftkings" and {l["market"] for l in t["legs"]} == {"ml", "total_goals", "sot", "goals"}   # favourite at 65%: moneyline
    assert games[1]["europe_tickets"][0]["chance"] >= 0.05
    assert "DraftKings lists no double chance for this game" in games[1]["europe_tickets"][0]["how_chosen"]      # a market line the book does not list
    allg = slips[0]
    assert len(allg["legs"]) == 2 and "E v F: not rated" in allg["how_chosen"] and "all the games the engine rates" in allg["how_chosen"]
    assert abs(allg["chance"] - np.prod([l["p"] for l in allg["legs"]])) < 1e-12


def test_europe_fills_a_game_with_no_slip_from_the_moneyline_and_says_so():
    cfg = {"slips": {**CFG["slips"], "min_chance": 0.05, "europe_request": {"moneyline_min_prob": 0.6}}, "props": CFG["props"]}
    win, over = arr(0.44), arr(0.62)
    weak = leg("goals", "draftkings", arr(0.25), kind="prop", active=np.ones(N, bool), mark="weak", player_id=7)
    bare = {"label": "G v H", "sim": {"home_win": 0.44, "away_win": 0.30}, "notes": [], "lineups_confirmed": False, "sot_all": [], "scorers_all": [weak],
            "match_legs": [leg("ml", "draftkings", win, side="home"), leg("ml", "draftkings", arr(0.30), side="away"),
                           leg("total_goals", "draftkings", over, side="under", line=3.5), leg("double_chance", "bet365", arr(0.7), side="1X")]}
    usual = game("C v D")                                   # builds under the request's own rules: never filled
    usual |= {"sim": {"home_win": 0.45, "away_win": 0.35}, "sot_all": usual.pop("pool"), "notes": []}
    rp.europe([bare, usual], cfg, [])
    t = bare["europe_tickets"][0]
    assert t["filled"] and t["relaxed"] and t["book"] == "draftkings" and [l["market"] for l in t["legs"]] == ["ml", "total_goals"]
    assert abs(t["chance"] - float((win & over).mean())) < 1e-12                 # counted together, not multiplied
    assert "Filled so that this game has a slip" in t["how_chosen"] and "moneyline at 44%, under that 60% bar" in t["how_chosen"]
    assert not bare["notes"]
    # DraftKings lists a scorer here (marked weak, so held off): the note must not say the book lists none
    assert "No shots on target or anytime scorer leg is used" in t["how_chosen"] and "lists no shots on target" not in t["how_chosen"]
    u = usual["europe_tickets"][0]
    assert "filled" not in u and "ml" not in {l["market"] for l in u["legs"]} and "Filled" not in u["how_chosen"]
    # the weak scorer never fills a place, and with no moneyline listed the game still has no slip and says why
    none = {**bare, "notes": [], "match_legs": [l for l in bare["match_legs"] if l["market"] != "ml"]}
    rp.europe([none], cfg, [])
    assert none["europe_tickets"] == [] and "No same-game slip" in none["notes"][0]


def test_cross_league_fit_recovers_a_league_gap():
    from soccer import cross_league as cl
    rng = np.random.default_rng(1)
    rows = []
    for _ in range(3000):
        gap = rng.uniform(-0.5, 0.5)
        f = {"gap": gap, "xh": 0.0, "xa": 0.0}
        lh, la = cl.goals((0.3, 0.1, 0.8), f)
        rows.append((f, rng.poisson(lh), rng.poisson(la)))
    t = cl.fit(rows)
    assert abs(t[2] - 0.8) < 0.1 and abs(t[0] - 0.3) < 0.05
