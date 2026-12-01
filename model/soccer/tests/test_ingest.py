"""The feed readers, on saved responses: Ipswich Town 2-2 Aston Villa, 28 November 2026 (ESPN match 401878752)."""
from soccer import store
from soccer.ingest import espn, espn_odds, sheets, understat

from .conftest import KNOWN, fixture_json, understat_page


def test_scoreboard_gives_fixtures_teams_and_venues():
    got = espn.parse_scoreboard(fixture_json("espn_scoreboard.json"), "eng.1", KNOWN)
    assert len(got["fixtures"]) == 3
    f = next(f for f in got["fixtures"] if f["match_id"] == 401878752)
    assert (f["comp_id"], f["season"], f["state"], f["home_goals"], f["away_goals"]) == ("eng.1", 2026, "final", 2, 2)
    assert {t["team_id"] for t in got["teams"]} >= {373, 362}
    assert espn.calendar_dates(fixture_json("espn_scoreboard.json"))[0] == "2026-08-21"


def test_summary_lineups_and_minutes(summary):
    m = espn.parse_summary(summary, KNOWN)
    by = {m["names"][r["player_id"]]: r for r in m["player_match"]}
    assert sum(l["starter"] for l in m["lineups"]) == 22
    assert {l["formation"] for l in m["lineups"] if l["team_id"] == 373} == {"4-2-3-1"}
    assert by["Christian Walton"]["minutes"] == 90.0                     # started, never came off
    assert by["Exequiel Palacios"]["minute_off"] == 67.3                 # replaced at 67:18
    assert by["Florentino"]["minute_on"] == 67.3 and by["Florentino"]["minutes"] == 22.7
    assert by["Darnell Furlong"]["minutes"] == 0.0 and by["Darnell Furlong"]["minute_on"] is None   # unused substitute
    for team in (373, 362):                                              # no red cards: each side played 11 x 90
        assert round(sum(r["minutes"] for r in m["player_match"] if r["team_id"] == team), 1) == 990.0


def test_summary_stats_and_events(summary):
    m = espn.parse_summary(summary, KNOWN)
    by = {m["names"][r["player_id"]]: r for r in m["player_match"]}
    assert (by["Johan Manzambi"]["shots"], by["Johan Manzambi"]["sot"], by["Johan Manzambi"]["assists"]) == (5, 1, 1)
    home = next(t for t in m["team_match"] if t["is_home"])
    assert (home["goals"], home["shots"], home["sot"], home["corners"], home["offsides"], home["fouls"], home["yellow"]) == (2, 14, 5, 4, 1, 16, 2)
    kinds = [e["type"] for e in m["events"]]
    assert kinds.count("goal") == 4 and kinds.count("sub") == 8 and kinds.count("yellow") == 7
    offside = [m["names"][e["player_id"]] for e in m["events"] if e["type"] == "offside"]
    assert sorted(offside) == ["Ian Maatsen", "Jaden Philogene"]         # the player caught, not the passer
    assert m["officials"] == [] and m["notes"] == []                     # ESPN names no referee


def test_first_half_added_time_does_not_run_into_the_second_half():
    assert espn._capped(1, 2880) == 2700 and espn._capped(2, 2710) == 2710 and espn._capped(2, 5700) == 5400


def test_event_types():
    assert [espn.event_type(s) for s in ("goal---header", "penalty---scored", "own-goal", "shot-hit-woodwork", "shot-blocked",
                                         "handball", "corner-awarded", "kickoff")] == \
        ["goal", "goal", "own_goal", "shot_off_target", "shot_blocked", "foul", "corner", "other"]


def test_match_rows_fit_the_schema(summary):
    con = store.connect(":memory:")
    m = espn.parse_summary(summary, KNOWN)
    for table in ("lineups", "events", "player_match", "team_match"):
        assert store.write(con, table, m[table]) == len(m[table])
    store.write(con, "fixtures", [m["fixture"]])
    assert len(store.before(con, "player_match", "2026-11-28T22:00:01+00:00")) == len(m["player_match"])
    assert len(store.before(con, "player_match", KNOWN)) == 0            # known strictly before, never at


def test_competitions_seed(cfg):
    con = store.connect(":memory:")
    store.seed_competitions(con, cfg)
    df = store.read(con, "SELECT * FROM competitions")
    assert len(df[df.kind == "league"]) == 5 and df[df.kind != "league"].tickets.sum() == 0   # cups and Europe: intel only


def test_bet365_and_draftkings_main_prices(cfg):
    rows = espn_odds.parse_main(fixture_json("espn_odds.json"), 401879222, KNOWN, cfg["pricelog"]["espn_books"])
    b365 = {(r["market"], r["selection"], r["side"]): r for r in rows if r["book"] == "bet365"}
    assert b365[("ml", "home", "win")]["price"] == 1.5714 and b365[("ml", "draw", "win")]["price"] == 4.5   # 4/7 and 7/2
    assert b365[("dc", "draw_away", "yes")]["price"] == 2.3                                                 # 13/10
    assert b365[("total", "match", "over")]["line"] == 3.25 and b365[("total", "match", "over")]["price"] == 2.0
    dk = {(r["market"], r["selection"], r["side"]): r for r in rows if r["book"] == "draftkings"}
    assert dk[("ml", "away", "win")]["price"] == 5.25 and dk[("total", "match", "under")]["line"] == 3.5


def test_fraction():
    assert espn_odds.fraction("EVS") == 2.0 and espn_odds.fraction("17/20") == 1.85 and espn_odds.fraction("x") is None


def test_prop_rows_are_only_listed_rungs(cfg):
    names = espn_odds.squad_names(fixture_json("espn_roster.json"))
    rows, skipped = espn_odds.parse_props(fixture_json("espn_props.json"), 401879222, KNOWN, names, {363: "Chelsea", 384: "Crystal Palace"}, cfg["pricelog"])
    assert {r["market"] for r in rows} == {"shots", "sot", "offsides", "tackles", "scorer", "card", "corners", "team_corners"}
    assert all(r["book"] == "draftkings" and r["price"] > 1 for r in rows)
    shots = [r for r in rows if r["market"] == "shots"]
    assert all(r["side"] == "over" and r["line"] % 1 == 0.5 and r["player_id"] for r in shots)   # "3+" is over 2.5
    assert not [r for r in rows if r["market"] == "first_scorer"]         # a market not in the config is not read
    assert {r["selection"] for r in rows if r["market"] == "corners"} == {"match"}
    rows2, skipped2 = espn_odds.parse_props(fixture_json("espn_props.json"), 401879222, KNOWN, {}, {}, cfg["pricelog"])
    assert not [r for r in rows2 if r["player_id"]] and skipped2          # a player on neither squad list gets no row


FIXTURES = [{"match_id": 401878752, "kickoff_utc": "2026-11-28T17:30Z", "home_id": 373, "away_id": 362}]
TEAMS = {373: {"name": "Ipswich Town", "short": "Ipswich", "abbrev": "IPS"}, 362: {"name": "Aston Villa", "short": "Aston Villa", "abbrev": "AVL"}}


def test_price_sheet():
    text = ("date,match,player,market,rung or line,price\n"
            "2026-11-28,Ipswich v Aston Villa,Julio Enciso,Shots,2+,4/6\n"
            "2026-11-28,Ipswich v Aston Villa,Julio Enciso,Anytime Scorer,,+250\n"
            "2026-11-28,Ipswich v Leeds,Julio Enciso,Shots,2+,1.5\n"
            "2026-11-28,Ipswich v Aston Villa,Julio Enciso,Shots,two,1.5\n"
            "2026-11-28,Ipswich v Aston Villa,Julio Enciso,Throw-ins,2+,1.5\n")
    rows, bad = sheets.read_prices(text, FIXTURES, TEAMS, known_at=KNOWN)
    assert [(r["market"], r["side"], r["line"], r["price"]) for r in rows] == [("shots", "over", 1.5, 1.6667), ("scorer", "yes", 0.5, 3.5)]
    assert all(r["book"] == "bet365" and r["match_id"] == 401878752 for r in rows)
    assert len(bad) == 3 and "row 4" in bad[0] and "row 5" in bad[1] and "row 6" in bad[2]


def test_settlement_sheet():
    text = ("date,match,player,market,rung,result\n"
            "2026-11-28,Ipswich Town v Aston Villa,Julio Enciso,Shots on target,2+,won\n"
            "2026-11-28,Ipswich Town v Aston Villa,Julio Enciso,Shots,2+,maybe\n")
    rows, bad = sheets.read_settlements(text, FIXTURES, TEAMS)
    assert [(r["market"], r["line"], r["result"]) for r in rows] == [("sot", 1.5, "won")] and len(bad) == 1


def test_understat_parsers():
    shots = {"h": [{"id": "1", "minute": "12", "result": "Goal", "X": "0.9", "Y": "0.5", "xG": "0.4", "player": "José Sá", "player_id": "7"},
                   {"id": "2", "minute": "30", "result": "BlockedShot", "X": "0.8", "Y": "0.4", "xG": "0.05", "player": "José Sá", "player_id": "7"},
                   {"id": "3", "minute": "55", "result": "ShotOnPost", "X": "0.8", "Y": "0.4", "xG": "0.1", "player": "José Sá", "player_id": "7"}],
             "a": [{"id": "4", "minute": "70", "result": "SavedShot", "X": "0.8", "Y": "0.4", "xG": "0.1", "player": "A B", "player_id": "9"}]}
    line = {"goals": "1", "assists": "0", "yellow_card": "1", "red_card": "0", "xG": "0.55", "xA": "0", "key_passes": "2", "time": "90", "position": "FW"}
    rosters = {"h": {"100": line | {"player": "José Sá", "player_id": "7"}}, "a": {"200": line | {"player": "A B", "player_id": "9", "goals": "0"}}}
    got = understat.parse_match(understat_page(shotsData=shots, rostersData=rosters))
    sa = next(p for p in got["players"] if p["name"] == "José Sá")
    assert (sa["shots"], sa["sot"], sa["goals"], sa["yellow"], sa["minutes"]) == (3, 1, 1, 1, 90.0)   # the post is not on target
    assert [s["type"] for s in got["shots"]] == ["goal", "shot_blocked", "shot_off_target", "shot_on_target"]
    dates = [{"id": "5", "isResult": True, "h": {"title": "Arsenal"}, "a": {"title": "Chelsea"}, "goals": {"h": "2", "a": "1"}, "datetime": "2026-11-28 15:00:00"},
             {"id": "6", "isResult": False, "h": {"title": "Fulham"}, "a": {"title": "Everton"}, "goals": {"h": None, "a": None}, "datetime": "2026-12-05 15:00:00"}]
    assert understat.parse_league(understat_page(datesData=dates)) == [
        {"source_id": "5", "kickoff_utc": "2026-11-28T15:00:00Z", "home": "Arsenal", "away": "Chelsea", "home_goals": 2, "away_goals": 1}]


def test_understat_down_is_reported_not_guessed():
    import pytest
    with pytest.raises(understat.Unavailable, match="come back soon"):
        understat.page_var("<html>We will come back soon</html>", "datesData")
