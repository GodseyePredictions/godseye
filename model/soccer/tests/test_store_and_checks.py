"""The store (point-in-time reads, the insert-only price archive), name matching and the phase 1 checks."""
from soccer import checks, names, store
from soccer.ingest import bet365_sheet, espn, football_data
from soccer.tests.conftest import fixture_json, fixture_text


def loaded(cfg):
    con = store.connect(":memory:")
    fx = espn.parse_scoreboard(fixture_json("espn_scoreboard.json"), "eng.1", "epl", 2026, cfg)
    store.write(con, "fixtures", fx)
    out = espn.parse_summary(fixture_json("espn_summary.json"), fx[0])
    for t in ("lineups", "substitutions", "match_events", "player_match_stats", "team_match_stats", "officials"):
        store.write(con, t, out[t])
    fd = football_data.parse(fixture_text("football_data_E0.csv"), "epl", 2026)
    store.write(con, "team_match_stats", fd["team_match_stats"])
    return con


def test_point_in_time_reads(cfg):
    con = loaded(cfg)
    assert store.before(con, "player_match_stats", "2026-11-29T17:59:59+00:00").empty      # not known until 3 h after kick-off
    assert len(store.before(con, "player_match_stats", "2026-11-29T18:00:01+00:00")) == 4


def test_price_archive_never_overwrites(cfg):
    con = store.connect(":memory:")
    rows, _ = bet365_sheet.read_csv(fixture_text("bet365_sheet.csv"), known_at="2026-11-29T13:00:00+00:00")
    first = store.write(con, "odds_props", rows["odds_props"])
    again = store.write(con, "odds_props", [{**r, "price": 999.0} for r in rows["odds_props"]])
    assert first == len(rows["odds_props"]) and again == 0
    assert 999.0 not in set(store.read(con, "SELECT price FROM odds_props").price)
    later, _ = bet365_sheet.read_csv(fixture_text("bet365_sheet.csv"), known_at="2026-11-29T14:00:00+00:00")
    assert store.write(con, "odds_props", later["odds_props"]) == len(rows["odds_props"])   # a new snapshot is kept beside the old


def test_names_match_across_sources():
    find = names.matcher({"espn:364": "Liverpool", "espn:367": "Tottenham Hotspur", "espn:360": "Manchester United",
                          "espn:382": "Manchester City"}, {("football-data", "Wolves"): "espn:380"})
    assert find("football-data", "Tottenham") == "espn:367"
    assert find("football-data", "Man United") == "espn:360"
    assert find("football-data", "Wolves") == "espn:380"                # the alias table wins
    assert find("football-data", "Manchester") is None                  # ambiguous: two clubs, so no guess


def test_bakeoff_compares_espn_with_football_data(cfg):
    out = checks.bakeoff(loaded(cfg), cfg)
    assert out["compared"] == 1
    assert out["by_stat"]["shots"] == {"compared": 2, "differ": 0}
    assert out["mismatches"] == []
    assert "Man United" in out["unmatched_clubs"]                       # ESPN has not seen that match, so no club to join


def test_bakeoff_reports_a_definition_mismatch(cfg):
    con = loaded(cfg)
    con.execute("UPDATE team_match_stats SET corners=9 WHERE source='football-data' AND club_id='fd:Liverpool'")
    out = checks.bakeoff(con, cfg)
    assert out["by_stat"]["corners"]["differ"] == 1
    m = out["mismatches"][0]
    assert (m["stat"], m["espn"], m["football_data"]) == ("corners", 8, 9)


def test_coverage_flags_a_short_fixture_list(cfg):
    out = checks.coverage(loaded(cfg), cfg)
    assert out["competitions"] == {"eng.1": 2}
    assert any("expected 20" in f for f in out["flags"])                 # three clubs found, the league has twenty
    assert any("uefa.champions" in f for f in out["flags"])
    assert out["clubs"]["espn:364"]["fixtures"] == {"eng.1": 2}


def test_check_report_lists_tables_and_empty_columns(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "OUT", tmp_path)
    rep = checks.run(loaded(cfg), cfg)
    t = {x["table"]: x for x in rep["tables"]}
    assert t["player_match_stats"]["rows"] == 4 and t["odds_props"]["rows"] == 0
    assert any(e.startswith("player_match_stats.xg") for e in rep["empty_columns"])
    assert (tmp_path / "phase1_check.json").exists()
    assert "PHASE 1 CHECK" in checks.summary(rep)
