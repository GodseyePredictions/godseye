"""MoneyPuck, Daily Faceoff, Scouting the Refs, Natural Stat Trick exports, odds and ladders, and name matching."""
import io
import zipfile

import pandas as pd
import pytest

from nhl import ids
from nhl.ingest import dailyfaceoff, moneypuck, nst, odds, refs
from nhl.tests.conftest import fixture_text


# ------------------------------------------------------------------ MoneyPuck
def shots_zip(rows):
    cols = moneypuck.COLS + ["shotType"]
    text = ",".join(cols) + "\n" + "\n".join(",".join(str(r.get(c, "")) for c in cols) for r in rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("shots_2026.csv", text)
    return buf.getvalue()


def test_moneypuck_shots_use_the_nhl_game_id_and_drop_playoffs():
    base = {"season": 2026, "game_id": 20378, "isPlayoffGame": 0, "period": 1, "time": 151, "isHomeTeam": 1.0,
            "shooterPlayerId": 8478414.0, "goalieIdForShot": 8475660, "xGoal": 0.0712, "goal": 0, "shotWasOnGoal": 1.0,
            "shotOnEmptyNet": 0, "shotType": "WRIST"}
    d = moneypuck.parse_shots(shots_zip([base, {**base, "game_id": 30111, "isPlayoffGame": 1},
                                         {**base, "time": 3590, "goalieIdForShot": 0, "shotOnEmptyNet": 1, "goal": 1, "xGoal": 0.9}]))
    assert len(d) == 2 and set(d.game_id) == {2026020378}
    assert d.iloc[0].to_dict() == {"game_id": 2026020378, "season": 2026, "sec": 151, "period": 1, "is_home": 1,
                                   "shooter_id": 8478414, "goalie_id": 8475660, "xg": 0.0712, "goal": 0, "on_goal": 1, "empty_net": 0}
    assert d.iloc[1].empty_net == 1 and d.iloc[1].goalie_id == 0


# ------------------------------------------------------------------ Daily Faceoff
def test_goalies_confirmed_only_when_labelled_confirmed(cfg):
    rows = dailyfaceoff.parse_goalies(fixture_text("df_goalies.html"), cfg, "2026-11-24T22:00:00+00:00")
    by = {r["team"]: r for r in rows}
    assert by["EDM"]["goalie"] == "Devon Levi" and by["EDM"]["status"] == "Confirmed" and by["EDM"]["confirmed"] == 1
    assert by["VGK"]["goalie"] == "Carter Hart" and by["VGK"]["status"] == "Likely" and by["VGK"]["confirmed"] == 0
    assert by["EDM"]["is_home"] == 1 and by["EDM"]["opp"] == "VGK" and by["EDM"]["date_et"] == "2026-11-24"


def test_lines_units_and_injured_reserve():
    rows = dailyfaceoff.parse_lines(fixture_text("df_lines.html"), "2026-11-24T22:00:00+00:00")
    units = pd.DataFrame(rows).groupby("unit").size().to_dict()
    assert units == {"f1": 3, "f2": 3, "f3": 3, "f4": 3, "d1": 2, "d2": 2, "d3": 2, "g": 2, "pp1": 5, "pp2": 5, "pk1": 4,
                     "pk2": 4, "ir": 3}
    assert {r["team"] for r in rows} == {"NJD"}
    assert next(r for r in rows if r["player"] == "Timo Meier" and r["category"] == "ev")["unit"] == "f1"
    assert all(r["injury"] == "ir" for r in rows if r["unit"] == "ir")


def test_a_changed_page_is_an_error_not_an_empty_night(cfg):
    with pytest.raises(dailyfaceoff.PageChanged):
        dailyfaceoff.parse_goalies("<html>redesigned</html>", cfg)
    with pytest.raises(dailyfaceoff.PageChanged):
        dailyfaceoff.parse_lines('<script id="__NEXT_DATA__">{"props":{"pageProps":{"combinations":{}}}}</script>')


def test_team_slugs_match_daily_faceoff():
    assert [ids.slug(t) for t in ("STL", "MTL", "NJD", "UTA", "VGK")] == \
           ["st-louis-blues", "montreal-canadiens", "new-jersey-devils", "utah-mammoth", "vegas-golden-knights"]


# ------------------------------------------------------------------ referees
def test_referee_post_is_found_and_read():
    url = refs.find_post(fixture_text("refs_index.html"), "2026-11-24")
    assert url and url.endswith("11-24-26/")
    assert refs.find_post(fixture_text("refs_index.html"), "2026-11-25") is None
    rows = refs.parse_post(fixture_text("refs_post.html"), "2026-11-24", "2026-11-24T20:00:00+00:00")
    assert {(r["away"], r["home"]) for r in rows} == {("VGK", "EDM")}
    assert sorted(r["name"] for r in rows if r["role"] == "referee") == ["Corey Syvret", "Michael Markovic"]
    assert sum(r["role"] == "linesperson" for r in rows) == 2


def test_referee_rates_are_shrunk_and_the_crew_is_capped(cfg):
    tg = pd.DataFrame([{"game_id": g, "pen_taken": p} for g, p in [(1, 5), (1, 5), (2, 3), (2, 3), (3, 3), (3, 3)]])
    offs = pd.DataFrame([{"game_id": 1, "name": "Whistle Happy", "role": "referee"}, {"game_id": 2, "name": "Lets Them Play", "role": "referee"},
                         {"game_id": 3, "name": "Lets Them Play", "role": "referee"}, {"game_id": 1, "name": "A Linesperson", "role": "linesperson"}])
    r = refs.ref_rates(offs, tg, cfg).set_index("name")
    assert "A Linesperson" not in r.index
    league = (10 + 6 + 6) / 3
    k = cfg["refs"]["prior_games"]
    assert r.at["Whistle Happy", "factor"] == pytest.approx(1 + (10 / league - 1) * 1 / (1 + k))
    assert r.at["Lets Them Play", "factor"] < 1 < r.at["Whistle Happy", "factor"]
    crew = refs.crew_factor(["Whistle Happy", "Never Seen"], r.reset_index(), cfg)
    assert crew["referees"][1] == {"name": "Never Seen", "games": 0, "factor": 1.0}
    assert crew["factor"] == pytest.approx((r.at["Whistle Happy", "factor"] + 1) / 2)
    wild = pd.DataFrame([{"name": "X", "games": 500, "pens_pg": 20, "league_pg": 7, "factor": 2.5}])
    assert refs.crew_factor(["X"], wild, cfg)["factor"] == 1 + cfg["refs"]["factor_cap"]


# ------------------------------------------------------------------ Natural Stat Trick
def test_nst_export_is_read_and_a_badly_named_file_is_refused(tmp_path):
    f = tmp_path / "team_5v5.csv"
    f.write_text('"","Team","GP","TOI","CF","CA","CF%","xGF","xGA"\n"1","New Jersey Devils","22","1068.5","1041","960","52.02%","45.1","41.3"\n')
    rows = nst.read_export(f, "2026-11-24T12:00:00+00:00")
    assert len(rows) == 1 and (rows[0]["kind"], rows[0]["situation"], rows[0]["entity"]) == ("team", "5v5", "New Jersey Devils")
    import json
    assert json.loads(rows[0]["data"])["CF%"] == 52.02 and json.loads(rows[0]["data"])["xGF"] == 45.1
    bad = tmp_path / "export.csv"
    bad.write_text("Team,GP\nX,1\n")
    with pytest.raises(ValueError):
        nst.read_export(bad)


def test_nst_refusal_is_reported_not_worked_around(cfg, tmp_path, monkeypatch):
    import urllib.error
    from common.http import FetchError

    def refused(*a, **k):
        try:
            raise urllib.error.HTTPError("u", 403, "Forbidden", None, None)
        except urllib.error.HTTPError as e:
            raise FetchError("403 for www.naturalstattrick.com") from e
    monkeypatch.setattr(nst, "get", refused)
    with pytest.raises(nst.NstBlocked):
        nst.fetch(nst.team_table_url(2026), tmp_path, cfg)


# ------------------------------------------------------------------ odds and ladders
SHEET = """game,player,market,rung or line,price
CBJ@NJD,Timo Meier,Shots on Goal,3+,-150
CBJ@NJD,Timo Meier,shots,4+,+140
CBJ@NJD,Jack Hughes,Points,1+,-220
CBJ@NJD,Jake Allen,Saves,o24.5,-115
CBJ@NJD,Brenden Dillon,Hits,2+,-130
CBJ@NJD,New Jersey Devils,Puck Line,-1.5,+165
CBJ@NJD,,Total,o5.5,-110
CBJ@NJD,NJD,Moneyline,,-140
CBJ@NJD,Timo Meier,Anytime Goal Scorer,,+175
"""


def test_ladder_sheet_rungs_become_lines():
    good, bad = odds.read_csv(SHEET, "2026-11-23T20:00:00+00:00")
    assert bad == [] and len(good) == 9
    by = {(r["player_name"], r["market"], r["line"]): r for r in good}
    assert by[("Timo Meier", "sog", 2.5)]["side"] == "over" and by[("Timo Meier", "sog", 3.5)]["price"] == 140
    assert by[("Brenden Dillon", "hits", 1.5)]["book"] == "bet365"
    assert by[("NJD", "spread", -1.5)]["side"] == "team" and by[("NJD", "ml", 0.0)]["side"] == "team"
    assert by[("Timo Meier", "atg", 0.5)]["side"] == "yes" and by[("", "total", 5.5)]["side"] == "over"


def test_ladder_sheet_rejects_bad_rows_and_says_why():
    text = SHEET + "CBJ@NJD,Timo Meier,Shots on Goal,3+,-150\nCBJ@NJD,Jack Hughes,Faceoffs Won,8+,-110\n" \
                   "CBJ@NJD,Jack Hughes,Points,lots,-110\nCBJ@NJD,Jack Hughes,Points,2+,evens\nCBJ vs Narnia,Jack Hughes,Points,2+,+200\n" \
                   "CBJ@NJD,,Total,6+,-110\nCBJ@NJD,Toronto Maple Leafs,Puck Line,-1.5,+150\n"
    good, bad = odds.read_csv(text)
    assert len(good) == 9 and len(bad) == 7
    assert "duplicate" in bad[0] and "not one the NHL engine handles" in bad[1] and "neither a rung" in bad[2]
    assert "not a valid price" in bad[3] and "two NHL teams" in bad[4] and "milestone rung" in bad[5] and "puck line needs" in bad[6]
    assert odds.read_csv("player,price\nX,-110\n") == ([], ["sheet rejected: missing column(s) game, market, rung or line"])


def test_rows_resolve_to_scheduled_games_and_exact_players():
    good, _ = odds.read_csv(SHEET)
    sched = [{"game_id": 2026020378, "date_et": "2026-11-23", "home": "NJD", "away": "CBJ"}]
    index = ids.PlayerIndex([{"player_id": 1, "name": "Timo Meier", "team": "NJD"}, {"player_id": 2, "name": "Jack Hughes", "team": "NJD"},
                             {"player_id": 3, "name": "Jake Allen", "team": "NJD"}])
    out, bad = odds.resolve(good, sched, index, "2026-11-23")
    assert bad == ["Brenden Dillon: no exact player match"]
    assert len(out) == 8 and {r["game_id"] for r in out} == {2026020378}
    assert all("_home" not in r for r in out)
    out, bad = odds.resolve(good, sched, index, "2026-11-25")
    assert out == [] and len(bad) == 9 and "not on the schedule" in bad[0]


def test_api_rows_and_market_list():
    event = {"home_team": "New Jersey Devils", "away_team": "Columbus Blue Jackets", "commence_time": "2026-11-24T00:00:00Z",
             "bookmakers": [{"key": "bet365", "markets": [
                 {"key": "h2h", "outcomes": [{"name": "New Jersey Devils", "price": -140}, {"name": "Columbus Blue Jackets", "price": 120}]},
                 {"key": "spreads", "outcomes": [{"name": "New Jersey Devils", "price": 165, "point": -1.5}]},
                 {"key": "totals", "outcomes": [{"name": "Over", "price": -110, "point": 5.5}]},
                 {"key": "player_shots_on_goal_alternate", "outcomes": [{"name": "Over", "description": "Timo Meier", "price": -150, "point": 2.5}]},
                 {"key": "player_goal_scorer_anytime", "outcomes": [{"name": "Yes", "description": "Timo Meier", "price": 175}]},
                 {"key": "some_new_market", "outcomes": [{"name": "Over", "price": 100, "point": 1}]}]}]}
    rows = odds.rows_from_api(event, "2026-11-23T20:00:00+00:00")
    assert [(r["market"], r["player_name"], r["side"], r["line"]) for r in rows] == [
        ("ml", "NJD", "team", 0.0), ("ml", "CBJ", "team", 0.0), ("spread", "NJD", "team", -1.5), ("total", "", "over", 5.5),
        ("sog", "Timo Meier", "over", 2.5), ("atg", "Timo Meier", "yes", 0.5)]
    out, bad = odds.resolve(rows, [{"game_id": 7, "date_et": "2026-11-23", "home": "NJD", "away": "CBJ"}],
                            ids.PlayerIndex([{"player_id": 1, "name": "Timo Meier", "team": "NJD"}]))
    assert bad == [] and len(out) == 6 and out[4]["player_id"] == 1
    m = odds.all_api_markets()
    assert "player_total_saves_alternate" in m and "player_goal_scorer_anytime_alternate" not in m and "h2h" in m
    assert odds.API.endswith("/icehockey_nhl")


# ------------------------------------------------------------------ names
def test_names_match_exactly_or_not_at_all():
    assert ids.team("Montréal Canadiens") == "MTL" and ids.team("St. Louis Blues") == "STL" and ids.team("VEG") == "VGK"
    assert ids.team("Utah Hockey Club") == "UTA" and ids.team("Hartford Whalers") is None
    index = ids.PlayerIndex([{"player_id": 1, "name": "Sebastian Aho", "team": "CAR"}, {"player_id": 2, "name": "Sebastian Aho", "team": "PIT"},
                             {"player_id": 3, "name": "Tim Stützle", "team": "OTT"}])
    assert index.find("Sebastian Aho", "CAR") == 1 and index.find("Sebastian Aho", "PIT") == 2
    assert index.find("Sebastian Aho") is None and index.find("Tim Stutzle", "OTT") == 3 and index.find("T. Stutzle", "OTT") is None
    assert ("T. Stutzle", "OTT") in index.unmatched
    by_hand = ids.PlayerIndex([{"player_id": 4, "name": "Matt Savoie", "team": "EDM"}], {"Matthew Savoie": "Matt Savoie"})
    assert by_hand.find("Matthew Savoie", "EDM") == 4


# ------------------------------------------------------------------ DraftKings via ESPN (owner, 28 November 2026)
def test_espn_draftkings_reads_milestones_and_anytime_only():
    from nhl.ingest import espn_odds
    ath = lambda i: {"$ref": f"http://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/seasons/2027/athletes/{i}?lang=en"}
    item = lambda kind, i, price, rung=None: {"type": {"name": kind}, "athlete": ath(i), "odds": {"american": {"value": price}},
                                              **({"current": {"target": {"value": rung, "displayValue": f"{rung}+"}}} if rung else {})}
    doc = {"items": [item("Shots on Goal Milestones", 1, "-200", 2.0), item("Shots on Goal Milestones", 1, "+140", 3.0),
                     item("Anytime Goalscorer", 1, "+400"), item("Goalkeeper Saves Milestones", 2, "-105", 24.0),
                     item("Total Shots on Goal", 1, "-115", 2.5),                      # over/under: which side? not used
                     item("Points Milestones", 9, "+120", 1.0),                        # not on either roster
                     item("First Goalscorer", 1, "+1200")]}
    roster = {"athletes": [{"position": "Forwards", "items": [{"id": "1", "fullName": "Skater One"}]},
                           {"position": "Goalies", "items": [{"id": "2", "fullName": "Goalie Two"}]}]}
    names = espn_odds.roster_names(roster)
    assert names == {"1": "Skater One", "2": "Goalie Two"}
    rows, skipped = espn_odds.parse_props(doc, names, "NYR", "CGY", "2026-11-29T00:00Z", "2026-11-28T21:00:00+00:00")
    got = {(r["market"], r["player_name"], r["side"], r["line"], r["price"]) for r in rows}
    assert got == {("sog", "Skater One", "over", 1.5, -200.0), ("sog", "Skater One", "over", 2.5, 140.0),
                   ("atg", "Skater One", "yes", 0.5, 400.0), ("saves", "Goalie Two", "over", 23.5, -105.0)}
    assert all(r["book"] == "draftkings" and r["source"] == "espn" and r["_home"] == "NYR" for r in rows)
    assert len(skipped) == 1 and "no name" in skipped[0]


def test_draftkings_rungs_feed_the_ladder_behind_fanduel_and_betmgm():
    from nhl import tickets
    from nhl.config import copy_config
    cfg = copy_config()
    rows = [{"market": "sog", "player_id": 5, "side": "over", "line": 1.5, "price": -200.0, "book": "draftkings"},
            {"market": "sog", "player_id": 5, "side": "over", "line": 2.5, "price": 140.0, "book": "draftkings"},
            {"market": "sog", "player_id": 5, "side": "over", "line": 2.5, "price": 150.0, "book": "fanduel"},
            {"market": "atg", "player_id": 5, "side": "yes", "line": 0.5, "price": 400.0, "book": "draftkings"}]
    lad = tickets.ladders(rows, cfg)
    assert sorted(lad[("sog", 5)]) == [(2, -200.0, "draftkings"), (3, 150.0, "fanduel")]
    assert lad[("goals", 5)] == [(1, 400.0, "draftkings")]


def test_espn_game_lines_moneyline_and_main_puck_line():
    """2 December 2026: DraftKings' moneyline and main puck line from ESPN. The flagged favourite takes the minus line;
    with no favourite flagged the puck line is not read; other providers are ignored."""
    from nhl.ingest import espn_odds
    item = {"provider": {"name": "DraftKings"}, "spread": -1.5,
            "homeTeamOdds": {"moneyLine": -142, "favorite": True, "spreadOdds": 185.0},
            "awayTeamOdds": {"moneyLine": 120, "favorite": False, "spreadOdds": -225.0}}
    rows = espn_odds.parse_game_lines({"items": [item]}, "MTL", "TBL", "2026-12-03T00:30Z", "2026-12-02T23:00:00+00:00")
    got = {(r["market"], r["player_name"], r["line"]): r["price"] for r in rows}
    assert got == {("ml", "MTL", 0.0): -142.0, ("ml", "TBL", 0.0): 120.0, ("spread", "MTL", -1.5): 185.0, ("spread", "TBL", 1.5): -225.0}
    assert all(r["book"] == "draftkings" and r["source"] == "espn" and r["side"] == "team" and r["_home"] == "MTL" for r in rows)
    # the away side favoured: it takes the minus line even though ESPN's spread figure keeps its sign
    away_fav = {**item, "spread": 1.5, "homeTeamOdds": {"moneyLine": 130, "favorite": False, "spreadOdds": -210.0},
                "awayTeamOdds": {"moneyLine": -155, "favorite": True, "spreadOdds": 170.0}}
    got = {(r["market"], r["player_name"], r["line"]): r["price"] for r in espn_odds.parse_game_lines({"items": [away_fav]}, "MTL", "TBL", "x", "y")}
    assert got[("spread", "TBL", -1.5)] == 170.0 and got[("spread", "MTL", 1.5)] == -210.0
    # no favourite flagged: moneylines only
    flat = {**item, "homeTeamOdds": {"moneyLine": -110, "spreadOdds": 200.0}, "awayTeamOdds": {"moneyLine": -110, "spreadOdds": -250.0}}
    assert {r["market"] for r in espn_odds.parse_game_lines({"items": [flat]}, "MTL", "TBL", "x", "y")} == {"ml"}
    assert espn_odds.parse_game_lines({"items": [{**item, "provider": {"name": "ESPN BET"}}]}, "MTL", "TBL", "x", "y") == []
    # 5 December: the main total, over and under, each at its own price
    tot = [r for r in espn_odds.parse_game_lines({"items": [{**item, "overUnder": 5.5, "overOdds": -130, "underOdds": 110}]}, "MTL", "TBL", "x", "y")
           if r["market"] == "total"]
    assert {(r["side"], r["line"], r["price"]) for r in tot} == {("over", 5.5, -130.0), ("under", 5.5, 110.0)}


def test_a_broken_roster_page_does_not_drop_the_props():
    """ESPN's roster page for one team returned 404 (16 December 2026) and every game's props were lost."""
    from nhl.ingest import espn_odds

    def page_down(url, root, cfg, max_age=None, tag=""):
        if url.endswith("/roster"):
            raise RuntimeError("404 for site.api.espn.com")
        return {"team": {"athletes": [{"id": "9", "fullName": "Jack Eichel"}]}}

    names, why = espn_odds.team_roster("37", None, {}, fetch=page_down)
    assert names == {"9": "Jack Eichel"} and "team page" in why

    def both_down(url, root, cfg, max_age=None, tag=""):
        raise RuntimeError("404 for site.api.espn.com")

    names, why = espn_odds.team_roster("37", None, {}, fetch=both_down)
    assert names == {} and "not matched" in why
    ok = lambda url, root, cfg, max_age=None, tag="": {"athletes": [{"items": [{"id": "9", "fullName": "Jack Eichel"}]}]}
    assert espn_odds.team_roster("37", None, {}, fetch=ok) == ({"9": "Jack Eichel"}, "")
