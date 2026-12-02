"""ESPN, Understat, football-data.co.uk, ClubElo and the bet365 sheet: every parser on a saved response."""
import json

from soccer.config import all_slugs, league_of_slug
from soccer.ingest import bet365_sheet, clubelo, espn, football_data, understat
from soccer.tests.conftest import fixture_json, fixture_text


# ------------------------------------------------------------------ config
def test_every_competition_is_read_and_only_the_five_leagues_take_tickets(cfg):
    slugs = all_slugs(cfg)
    assert {"eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions", "uefa.europa", "uefa.europa.conf", "eng.fa"} <= set(slugs)
    assert len(slugs) == len(set(slugs))
    assert set(cfg["competitions"]["ticket_competitions"]) == set(league_of_slug(cfg))


def test_season_windows_are_the_twelve_months_july_to_june(cfg):
    w = espn.season_windows(2026, cfg)
    assert w == ["202607", "202608", "202609", "202610", "202611", "202612", "202701", "202702", "202703", "202704", "202705", "202706"]


# ------------------------------------------------------------------ ESPN
def test_scoreboard_rows(cfg):
    rows = espn.parse_scoreboard(fixture_json("espn_scoreboard.json"), "eng.1", "epl", 2026, cfg)
    done, later = rows
    assert done["match_id"] == "espn:740001" and done["home_id"] == "espn:364" and done["away"] == "Tottenham Hotspur"
    assert done["state"] == "final" and (done["home_goals"], done["away_goals"]) == (2, 1) and done["decided"] == "REG"
    assert done["known_at"] == "2026-11-29T18:00:00+00:00"            # kick-off plus result_known_after_hours
    assert later["state"] == "pre" and later["home_goals"] is None    # no score is stored before full time


def test_minute_reads_stoppage_time():
    assert espn.minute({"displayValue": "63'"}) == 63
    assert espn.minute({"displayValue": "90'+4'"}) == 94
    assert espn.minute({"value": 1800}) == 30
    assert espn.minute(None) is None


def test_summary_lineups_minutes_and_box_score(cfg):
    fx = espn.parse_scoreboard(fixture_json("espn_scoreboard.json"), "eng.1", "epl", 2026, cfg)[0]
    out = espn.parse_summary(fixture_json("espn_summary.json"), fx)
    pms = {r["player_id"]: r for r in out["player_match_stats"]}
    striker, sub, keeper, defender = (pms[f"espn:{i}"] for i in (1001, 1002, 1003, 2001))
    assert (striker["min_on"], striker["min_off"], striker["minutes"]) == (0, 72, 72)
    assert (striker["shots"], striker["sot"], striker["goals"], striker["offsides"]) == (5, 3, 2, 2)
    assert (sub["started"], sub["min_on"], sub["minutes"]) == (0, 72, 18)
    assert keeper["minutes"] == 90 and keeper["saves"] == 2
    assert defender["min_off"] == 93 and defender["red"] == 1        # a red card ends a player's minutes
    assert "espn:1004" not in pms                                    # unused substitute: in the squad, no stats row
    assert {r["player_id"] for r in out["lineups"]} == {"espn:1001", "espn:1002", "espn:1003", "espn:1004", "espn:2001"}
    assert [r for r in out["lineups"] if r["player_id"] == "espn:1003"][0]["captain"] == 1
    assert out["substitutions"] == [{"match_id": "espn:740001", "club_id": "espn:364", "minute": 72, "player_on": "espn:1002",
                                     "player_off": "espn:1001", "date_utc": fx["date_utc"], "known_at": fx["known_at"]}]
    tms = {r["club_id"]: r for r in out["team_match_stats"]}
    assert tms["espn:364"]["corners"] == 8 and tms["espn:364"]["possession"] == 58.4 and tms["espn:364"]["goals"] == 2
    assert tms["espn:367"]["red"] == 1 and tms["espn:367"]["is_home"] == 0
    assert out["officials"][0]["name"] == "Anthony Taylor" and out["officials"][0]["role"] == "referee"
    assert out["match_events"][0]["kind"] == "goal" and out["match_events"][0]["minute"] == 12


def test_extra_time_matches_run_to_120(cfg):
    fx = {**espn.parse_scoreboard(fixture_json("espn_scoreboard.json"), "eng.fa", None, 2026, cfg)[0], "decided": "ET"}
    out = espn.parse_summary(fixture_json("espn_summary.json"), fx)
    keeper = [r for r in out["player_match_stats"] if r["player_id"] == "espn:1003"][0]
    assert keeper["minutes"] == 120


# ------------------------------------------------------------------ Understat
def test_understat_league_and_match():
    ms = understat.parse_league(fixture_json("understat_league.json"))
    assert ms[0]["done"] and ms[0]["home_xg"] == 2.31 and not ms[1]["done"]
    out = understat.parse_match(fixture_json("understat_match.json"), ms[0], "2026-11-29T18:00:00+00:00")
    assert [s["result"] for s in out["shots"]] == ["goal", "saved"] and out["shots"][0]["xg"] == 0.41
    p = {r["player_id"]: r for r in out["player_match_stats"]}
    assert "understat:9003" not in p                                  # 0 minutes: not a row
    assert p["understat:9001"]["started"] == 1 and p["understat:9002"]["started"] == 0
    assert p["understat:9001"]["xg"] == 1.22 and p["understat:9001"]["key_passes"] == 1
    assert {t["club_id"]: t["xg"] for t in out["team_match_stats"]} == {"understat:87": 2.31, "understat:82": 0.87}


def test_understat_embedded_page_reads_the_same_data():
    data = fixture_json("understat_league.json")["dates"]
    blob = json.dumps(data).encode("unicode_escape").decode().replace("'", "\\x27")
    html = f"<script>var datesData = JSON.parse('{blob}');</script>"
    assert understat.parse_league(understat.embedded(html)) == understat.parse_league({"dates": data})


# ------------------------------------------------------------------ football-data.co.uk
def test_football_data_rows():
    out = football_data.parse(fixture_text("football_data_E0.csv"), "epl", 2026)
    assert len(out["matches"]) == 2
    t = {(r["match_id"], r["is_home"]): r for r in out["team_match_stats"]}
    home = t[("fd:epl:2026-11-29:Liverpool:Tottenham", 1)]
    assert (home["shots"], home["sot"], home["corners"], home["fouls"], home["yellow"]) == (17, 7, 8, 11, 2)
    assert home["offsides"] is None                                   # this file carries no offsides column
    assert out["officials"][0]["name"] == "A Taylor"
    closes = [o for o in out["odds_main"] if o["match_id"].endswith("Liverpool:Tottenham")]
    assert all(o["is_close"] == 1 for o in closes) and {o["market"] for o in closes} == {"ml", "total_goals"}
    assert [o["price"] for o in closes if o["side"] == "home"] == [-189.0]


def test_football_data_url():
    assert football_data.url("E0", 2025) == "https://football-data.co.uk/mmz4281/2526/E0.csv"


# ------------------------------------------------------------------ ClubElo
def test_clubelo():
    rows = clubelo.parse(fixture_text("clubelo.csv"), "2026-12-01")
    assert [r["club"] for r in rows] == ["Liverpool", "Bayern", "Some Club"] and rows[2]["level"] == 2


# ------------------------------------------------------------------ bet365 sheet
def test_bet365_sheet_reads_rungs_lines_and_match_markets():
    rows, bad = bet365_sheet.read_csv(fixture_text("bet365_sheet.csv"), known_at="2026-11-29T13:00:00+00:00")
    props = {(r["market"], r["side"], r["line"]): r for r in rows["odds_props"]}
    assert props[("sot", "over", 1.5)]["rung"] == 2 and props[("sot", "over", 1.5)]["price"] == 120
    assert props[("shots", "over", 2.5)]["rung"] is None
    assert props[("goals", "over", 0.5)]["rung"] == 1
    assert props[("offsides", "over", 0.5)]["rung"] == 1            # offsides as a milestone rung
    assert props[("offsides", "under", 1.5)]["price"] == -200       # and as an over/under line
    main = {(r["market"], r["side"]): r for r in rows["odds_main"]}
    assert main[("double_chance", "1X")]["home"] == "Liverpool"      # Away@Home is read the right way round
    assert main[("total_goals", "over")]["line"] == 2.5 and main[("ml", "home")]["price"] == -189
    assert ("corners", "over") in main and ("btts", "yes") in main
    assert len(bad) == 5
    assert any("2.25" in b for b in bad) and any("cartwheels" in b for b in bad) and any("sideways" in b for b in bad)
    assert any("0+" in b for b in bad) and any("banana" in b for b in bad)


def test_bet365_sheet_missing_columns_is_rejected_whole():
    rows, bad = bet365_sheet.read_csv("game,player,price\nA v B,X,+100\n")
    assert rows == {"odds_props": [], "odds_main": []} and "missing column" in bad[0]
