"""The owner's league-day request of 11 December 2026: team totals read from the feed, the per-match slip, slips
across matches and the moneyline and double chance parlays (soccer/league_request.py)."""
import numpy as np

from soccer import league_request as lr
from soccer.config import CONFIG
from soccer.ingest import espn_odds

R = 1000


def _leg(market, p, book="draftkings", side="x", price=-150.0, hits=None, player=None, mark=None, active=None):
    rng = np.random.default_rng(abs(hash((market, side, p))) % 2**32)
    h = rng.random(R) < p if hits is None else hits
    return {"market": market, "side": side, "line": 0.0, "p": float(h.mean()), "book": book, "price": price, "hits": h, "active": active,
            "player_id": player, "mark": mark, "label": f"{market} {side}", "book_name": book, "breakdown": []}


def _row(team, open_am, open_line, line, am):
    return {"type": {"name": "Team Total Goals"}, "team": {"$ref": f"http://x/teams/{team}?lang=en"},
            "open": {"over": {"american": open_am}, "target": {"value": open_line}}, "current": {"over": {"american": am}, "target": {"value": line}}}


def test_team_goals_are_read_only_when_one_series_lengthens_with_the_line():
    # the feed's real shape (Levante's board, 11 December): two series per club, told apart by their opening price
    rows = [_row("86", "+261", 4.5, l, a) for l, a in ((1.5, "-660"), (2.5, "-186"), (3.5, "+135"))]
    rows += [_row("86", "-504", 4.5, l, a) for l, a in ((1.5, "+355"), (2.5, "+128"), (3.5, "-197"))]
    got, why = espn_odds.team_ladder(rows)
    assert why == "" and got[("over", 1.5)] == -660 and got[("under", 1.5)] == 355 and got[("under", 3.5)] == -197
    # one line only: nothing ties a price to a side
    got, why = espn_odds.team_ladder([_row("86", "-140", 7.5, 7.5, "-140"), _row("86", "-105", 7.5, 7.5, "+100")])
    assert got == {} and why == "one line only"
    # both series move the same way: not read
    bad = [_row("86", "+261", 4.5, l, a) for l, a in ((1.5, "-660"), (2.5, "-186"))] + [_row("86", "-504", 4.5, l, a) for l, a in ((1.5, "-300"), (2.5, "+128"))]
    assert espn_odds.team_ladder(bad)[0] == {}
    # an over and under that do not add up to a book's margin: not read
    off = [_row("86", "+261", 4.5, l, a) for l, a in ((1.5, "+150"), (2.5, "+300"))] + [_row("86", "-504", 4.5, l, a) for l, a in ((1.5, "+150"), (2.5, "+120"))]
    assert espn_odds.team_ladder(off)[0] == {}


def test_parse_match_props_stores_unread_team_lines_without_a_side():
    fx = {"match_id": "espn:1", "home": "Home", "away": "Away", "home_id": "espn:86", "away_id": "espn:97"}
    corners = [{"type": {"name": "Team Total Corners"}, "team": {"$ref": "http://x/teams/86?lang=en"},
                "open": {"over": {"american": o}, "target": {"value": 7.5}}, "current": {"over": {"american": a}, "target": {"value": 7.5}}}
               for o, a in (("-140", "-140"), ("-105", "+100"))]
    rows, notes = espn_odds.parse_match_props(corners, fx, "t", [])
    assert {(r["market"], r["side"], r["line"]) for r in rows} == {("team_corners", "home_row1", 7.5), ("team_corners", "home_row2", 7.5)}
    assert any("no price is tied to a side" in n for n in notes)


def test_a_leg_that_adds_nothing_is_redundant():
    h = np.random.default_rng(1).integers(0, 4, R)
    a = np.random.default_rng(2).integers(0, 4, R)
    home_win = _leg("ml", 0, side="home", hits=h > a)
    home_or_draw = _leg("double_chance", 0, side="1X", hits=h >= a)
    away_under = _leg("team_goals", 0, side="away_under", hits=a < 2.5)
    assert lr.redundant(home_win, home_or_draw) and lr.redundant(home_or_draw, home_win)
    assert not lr.redundant(home_or_draw, away_under)


def test_best_set_takes_different_markets_and_the_highest_joint_chance():
    rng = np.random.default_rng(3)
    base = rng.random(R)
    p1 = (base < 0.82) & ~((base > 0.10) & (base < 0.12))                 # moves with the total, but neither covers the other
    c = {"sot": [_leg("sot", 0, hits=p1, player="p1"), _leg("sot", 0, hits=rng.random(R) < 0.9, player="p2")],
         "total_goals": [_leg("total_goals", 0, hits=base < 0.75)],
         "team_corners": [_leg("team_corners", 0, hits=rng.random(R) < 0.85)],
         "double_chance": [_leg("double_chance", 0, hits=rng.random(R) < 0.95)]}
    got = lr.best_set(c, 4)
    assert len({l["market"] for l in got["legs"]}) == 4
    # the correlated sot leg (p1, same draws as the total) beats the likelier independent one (p2)
    assert any(l["player_id"] == "p1" for l in got["legs"])
    want = np.logical_and.reduce([l["hits"] for l in got["legs"]]).mean()
    assert abs(got["chance"] - want) < 1e-12
    assert lr.best_set(c, 5) is None                                        # only four markets
    c["sot"] = [_leg("sot", 0, hits=base < 0.8, player="p3")]               # every hit of the total is a hit of this leg: it adds nothing
    assert lr.best_set(c, 4) is None and lr.best_set(c, 3)["legs"]
    assert not any(l.get("player_id") == "p3" and any(x["market"] == "total_goals" for x in lr.best_set(c, 3)["legs"]) for l in lr.best_set(c, 3)["legs"])


STRICT = CONFIG | {"slips": CONFIG["slips"] | {"league_request": CONFIG["slips"]["league_request"] | {"club_places": False},
                                               "min_price": None, "min_price_same_game": None}}   # the rules alone, whatever the day's minimum price


def test_match_slip_keeps_the_floor_and_drops_weak_players():
    rng = np.random.default_rng(4)
    g = {"label": "A v B", "league": "epl", "lineups_confirmed": False,
         "pool": [_leg("sot", 0, hits=rng.random(R) < 0.9, player="p", mark="weak")],
         "match_legs": [_leg("double_chance", 0, hits=rng.random(R) < 0.9, side="1X"), _leg("total_goals", 0, hits=rng.random(R) < 0.6)],
         "btts_legs": [], "team_legs": [_leg("team_goals", 0, hits=rng.random(R) < 0.8, side="away_under")]}
    t, why = lr.match_slip(g, STRICT, {})
    assert t is None and "fewer than 3 markets" in why                     # the weak player and the 60% total are off
    g["team_legs"].append(_leg("team_corners", 0, hits=rng.random(R) < 0.8, side="home_over", price=None))
    t, why = lr.match_slip(g, STRICT, {})
    assert t["size"] == 3 and t["price_decimal"] is None and "price in app" in t["how_chosen"] and t["relaxed"] is False


def _game(label, league, sides):
    """A match with listed moneyline and double chance legs at DraftKings: sides {side: chance}."""
    legs = [_leg("ml" if s in ("home", "draw", "away") else "double_chance", 0, side=s, hits=np.random.default_rng(len(label) + i).random(R) < p, price=-200.0)
            for i, (s, p) in enumerate(sides.items())]
    return {"label": label, "league": league, "lineups_confirmed": False, "match_legs": legs}


def test_moneyline_parlays_use_the_likeliest_side_at_its_bar_and_never_relax_it():
    games = [_game("A v B", "epl", {"home": 0.72, "draw": 0.18, "away": 0.10}), _game("C v D", "laliga", {"home": 0.20, "draw": 0.15, "away": 0.65}),
             _game("E v F", "seriea", {"home": 0.45, "draw": 0.30, "away": 0.25})]
    out, notes = lr.side_parlays(games, CONFIG, "ml", {})
    assert [t["kind"] for t in out] == ["req_ml2"]
    legs = out[0]["legs"]
    assert {l["match"] for l in legs} == {"A v B", "C v D"} and {l["side"] for l in legs} == {"home", "away"}
    assert abs(out[0]["chance"] - legs[0]["p"] * legs[1]["p"]) < 1e-12
    assert {l["bar_cleared"] for l in legs} == {"the 70% leg floor", "the 60% result bar"}
    assert any(n.startswith("Moneyline parlay of 3: not issued, only 2 matches") for n in notes)


def test_across_joins_the_best_slips_at_one_book_and_keeps_the_bar():
    mk = lambda ch, book="draftkings": ({"book": book, "chance": ch, "legs": [_leg("ml", 0.5)]}, {"label": f"g{ch}", "league": "epl"})
    out, notes = lr.across([mk(0.5), mk(0.4), mk(0.3), mk(0.9, "bet365")], CONFIG, {})
    assert [t["kind"] for t in out] == ["req_x2", "req_x3"]
    assert abs(out[0]["chance"] - 0.2) < 1e-12 and out[0]["games"] == ["g0.5", "g0.4"]
    assert any(n.startswith("Same-game slips across 4 matches: not issued") for n in notes)
    out, notes = lr.across([mk(0.2), mk(0.2)], CONFIG, {})
    assert out == [] and any("under 5%" in n for n in notes)


def test_club_places_let_each_clubs_team_goals_take_its_own_place():
    rng = np.random.default_rng(5)
    g = {"label": "A v B", "league": "epl", "lineups_confirmed": False, "pool": [], "btts_legs": [],
         "match_legs": [_leg("double_chance", 0, hits=rng.random(R) < 0.85, side="1X")],
         "team_legs": [_leg("team_goals", 0, hits=rng.random(R) < 0.8, side="home_over"), _leg("team_goals", 0, hits=rng.random(R) < 0.9, side="away_under")]}
    strict = CONFIG | {"slips": CONFIG["slips"] | {"league_request": CONFIG["slips"]["league_request"] | {"club_places": False}}}
    t, why = lr.match_slip(g, strict, {})
    assert t is None                                                         # two markets only
    clubs = CONFIG | {"slips": CONFIG["slips"] | {"league_request": CONFIG["slips"]["league_request"] | {"club_places": True}}}
    t, why = lr.match_slip(g, clubs, {})
    assert t["size"] == 3 and {l["side"] for l in t["legs"]} == {"1X", "home_over", "away_under"} and "places of their own" in t["how_chosen"]


def test_league_day_locks_keep_both_bars_and_leave_unpriced_legs_off():
    rng = np.random.default_rng(6)
    g1 = {"label": "A v B", "league": "epl", "lineups_confirmed": False, "pool": [], "btts_legs": [],
          "match_legs": [_leg("double_chance", 0, hits=rng.random(R) < 0.9, side="1X", price=-250.0),
                         _leg("ml", 0, hits=rng.random(R) < 0.8, side="home", price=-400.0)],              # too short for a lock
          "team_legs": [_leg("team_corners", 0, hits=rng.random(R) < 0.85, side="home_over", price=None)]}  # no price: never a lock
    g2 = {"label": "C v D", "league": "seriea", "lineups_confirmed": False, "pool": [], "btts_legs": [], "team_legs": [],
          "match_legs": [_leg("double_chance", 0, hits=rng.random(R) < 0.75, side="X2", price=-200.0)]}
    board, slips, notes = lr.locks([g1, g2], CONFIG, {})
    assert [(l["match"], l["market"]) for l in board["legs"]] == [("A v B", "double_chance"), ("C v D", "double_chance")]
    assert any("priced shorter than -300" in n for n in board["notes"]) and any("ties no price" in n for n in board["notes"])
    assert len(slips) == 1 and slips[0]["kind"] == "ucl_locks" and abs(slips[0]["chance"] - board["legs"][0]["p"] * board["legs"][1]["p"]) < 1e-12
    assert notes == []
