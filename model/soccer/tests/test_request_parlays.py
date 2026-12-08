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


def test_europe_both_teams_to_score_is_its_own_place_and_the_slip_says_how_it_is_priced():
    cfg = {"slips": {**CFG["slips"], "min_chance": 0.05, "europe_request": {"moneyline_min_prob": 0.6}}, "props": CFG["props"]}
    def eu(label, btts):
        g = game(label)
        return g | {"sim": {"home_win": 0.65, "away_win": 0.15}, "sot_all": g.pop("pool"), "notes": [], "btts_legs": btts}
    yes = arr(0.7)
    sided = [leg("btts", "draftkings", yes, side="yes", price=-235.0, price_by_order=True), leg("btts", "draftkings", ~yes, side="no", price=180.0, price_by_order=True)]
    g = eu("A v B", sided)
    rp.europe([g], cfg, [])
    t = g["europe_tickets"][0]
    assert [l["market"] for l in t["legs"]] == ["ml", "total_goals", "btts", "sot", "goals"] and t["title"] == "5-leg same-game slip"
    assert next(l for l in t["legs"] if l["market"] == "btts")["side"] == "yes"       # "no" never lands with the home win in these runs: the legs are counted together
    assert abs(t["chance"] - 0.5) < 1e-12 and abs(t["price_decimal"] - 1.5 ** 4 * (1 + 100 / 235)) < 1e-3       # the listed prices multiplied, -235 for the yes
    assert "treat the leg as untested" in t["how_chosen"] and "read from the feed's row order (yes first)" in t["how_chosen"]
    assert "The feed has no both-teams-to-score price" not in t["how_chosen"]
    # listed, but the feed could not tie a price to a side: the leg carries no price, the slip shows none, and it says so
    g = eu("A v B", [{k: v for k, v in l.items() if k != "price_by_order"} | {"price": None, "price_in_app": True} for l in sided])
    rp.europe([g], cfg, [])
    t = g["europe_tickets"][0]
    assert "btts" in {l["market"] for l in t["legs"]} and t["price_decimal"] is None
    assert "that leg shows no price and the slip shows none" in t["how_chosen"] and "row order" not in t["how_chosen"]
    # a hand-entered price names its side: nothing to say about the feed's order
    g = eu("A v B", [{k: v for k, v in l.items() if k != "price_by_order"} for l in sided])
    rp.europe([g], cfg, [])
    assert "row order" not in g["europe_tickets"][0]["how_chosen"] and "untested" in g["europe_tickets"][0]["how_chosen"]
    # no both-teams-to-score price in the feed for the book: the place is empty and the slip says the feed has none, not that the book lists none
    g = eu("A v B", [])
    rp.europe([g], cfg, [])
    t = g["europe_tickets"][0]
    assert "btts" not in {l["market"] for l in t["legs"]} and "The feed has no both-teams-to-score price from DraftKings for this game" in t["how_chosen"]
    assert "untested" not in t["how_chosen"]
    # a place left off to clear the bar is named in words
    high = {**cfg, "slips": {**cfg["slips"], "min_chance": 0.55}}
    g = eu("A v B", sided)
    rp.europe([g], high, [])
    t = g["europe_tickets"][0]
    assert [l["market"] for l in t["legs"]] == ["ml", "total_goals", "btts", "sot"] and abs(t["chance"] - 0.6) < 1e-12
    assert "Left off to clear the 55% bar, or because the only candidates were the same player: anytime scorer." in t["how_chosen"]
    # across the rated games it is one more candidate for a game's most likely leg
    likely = [leg("btts", "draftkings", arr(0.95), side="yes", price=-900.0, price_by_order=True)]
    slips, _ = rp.europe([eu("A v B", likely), eu("C v D", likely)], cfg, [])
    assert slips[0]["book"] == "draftkings" and [l["market"] for l in slips[0]["legs"]] == ["btts", "btts"] and abs(slips[0]["chance"] - 0.95 ** 2) < 1e-12
    assert "treat the leg as untested" in slips[0]["how_chosen"]
    slips, _ = rp.europe([eu("A v B", likely), eu("C v D", [])], cfg, [])                 # bet365's double chance in both games is likelier: no such leg, no such note
    assert slips[0]["book"] == "bet365" and "untested" not in slips[0]["how_chosen"]


def test_a_leg_whose_price_is_in_the_app_reaches_the_site_file_with_no_price(tmp_path, monkeypatch):
    import json
    from soccer import slate
    monkeypatch.setattr(slate, "OUT", tmp_path)
    cfg = {"slips": {**CFG["slips"], "min_chance": 0.05, "europe_request": {"moneyline_min_prob": 0.6}}, "props": CFG["props"]}
    games = []
    for i, label in enumerate(("A v B", "C v D")):
        g = game(label)
        bt = [leg("btts", "draftkings", arr(0.95), side="yes", price=None, price_in_app=True, breakdown=["Listed by DraftKings; price in app."])]
        games.append(g | {"sim": {"home_win": 0.65, "away_win": 0.15}, "sot_all": g.pop("pool"), "notes": [], "btts_legs": bt, "match_id": f"espn:{i}", "league": "ucl",
                          "home": label[0], "away": label[-1], "start_utc": "2099-01-01T20:00Z", "skipped": [], "status": "provisional", "pool": []})
    slips, notes = rp.europe(games, cfg, [])
    out = {"date": "2099-01-01", "made_at": "2098-12-31T10:00:00+00:00", "status": "test slips", "games": [], "multi": [], "sims": N, "floor": 0.7,
           "book_names": CFG["slips"]["book_names"], "league_names": {"ucl": "Champions League"}, "competition": "Champions League", "build_notes": [], "unrated": [],
           "request_parlays": slips, "request_notes": notes}
    for p in out["request_parlays"]:                                    # as run_europe does
        p["legs"] = [slate.clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in p["legs"]]
    for g in games:
        g["tickets"] = g.pop("europe_tickets")
    slate.write(out, games, 0.05)
    site = json.loads((tmp_path / "soccer_site_2099-01-01.json").read_text())
    own = site["games"][0]["tickets"][0]
    bt = next(l for l in own["legs"] if l["market"] == "btts")
    assert bt["price"] is None and bt["price_in_app"] is True and own["book_price"] is None and own["kind"] == "ucl_sgp"
    assert all("price_in_app" not in l and l["price"] == -200.0 for l in own["legs"] if l["market"] != "btts")
    across = site["parlays"][0]
    assert across["kind"] == "ucl_all" and across["book_price"] is None and all(l["price_in_app"] is True and l["price"] is None for l in across["legs"])
    assert "that leg shows no price and the slip shows none" in across["how_chosen"]


def test_a_request_day_drops_the_notes_about_slips_it_does_not_build():
    from soccer import slate
    notes = ["no 4-leg slip: not enough legs clear the rules at one book", "no 6-leg slip: not enough legs clear the rules at one book",
             "Scorer leg: scorer leg at 24% is under the 70% floor: on its own slip.", "No scorer slip: no likely starter with a listed price has a 20% chance to score.",
             "official lineups could not be checked (timeout)", "no squad on file for one side: no slips"]
    assert slate.request_notes(notes) == notes[4:]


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
