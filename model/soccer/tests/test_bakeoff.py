"""The bake-off's three checks, on the saved match and on small made-up lines."""
from soccer import bakeoff, run_daily
from soccer.ingest import espn

from .conftest import KNOWN


def test_espn_box_score_counts_blocked_shots(summary):
    res = bakeoff.internal_check(espn.parse_summary(summary, KNOWN))
    assert res["shots"]["players"] == 40 and res["shots"]["differ"] == 0
    assert res["shots_unblocked"]["differ"] > 0                     # leave blocked shots out and the lines no longer match
    assert res["goals"]["differ"] == 0 and res["yellow"]["differ"] == 0 and res["offsides"]["differ"] == 0


def line(name, **stats):
    return {"name": name, "minutes": 90} | stats


def test_pairing_by_name_then_by_a_surname_only_one_player_has():
    a = {("h", "joao gomes"): line("João Gomes"), ("h", "alysson"): line("Alysson"), ("a", "sam smith"): line("Sam Smith")}
    b = {("h", "joao victor gomes"): line("Joao Victor Gomes"), ("h", "alysson edward"): line("Alysson Edward"), ("a", "bob jones"): line("Bob Jones")}
    pairs, un = bakeoff.pair_players(a, b)
    assert len(pairs) == 2 and sorted(un) == ["Bob Jones (second feed only)", "Sam Smith (first feed only)"]


def test_compare_counts_differences_and_flipped_legs():
    pairs = [(line("A", shots=3, sot=1, fouls=2), line("A", shots=2, sot=1)),      # one blocked shot counted by one feed only
             (line("B", shots=0, sot=0, fouls=0), line("B", shots=0, sot=0)),
             (line("C", shots=4, sot=2, fouls=1), line("C", shots=4, sot=1))]
    res = bakeoff.compare(pairs, ["shots", "sot", "fouls"], {"shots": [1, 2, 3], "sot": [1, 2]}, "X v Y")
    assert res["stats"]["shots"] == {"players": 3, "differ": 1, "abs_diff": 1} and "fouls" not in res["stats"]   # second feed has no fouls
    assert res["flips"]["shots 3+"] == {"legs": 2, "flipped": 1} and res["flips"]["shots 2+"] == {"legs": 2, "flipped": 0}
    assert res["flips"]["sot 2+"] == {"legs": 1, "flipped": 1}
    assert res["examples"] == ["X v Y: A shots 3 against 2", "X v Y: C sot 2 against 1"]


def test_settlement_check():
    lines = {1: {("h", "julio enciso"): line("Julio Enciso", shots=5, sot=3, yellow=0, red=0, goals=0)}}
    legs = [{"match_id": 1, "player": "Julio Enciso", "market": "sot", "line": 2.5, "result": "won"},
            {"match_id": 1, "player": "Enciso", "market": "shots", "line": 5.5, "result": "won"},       # feed says 5: disagree
            {"match_id": 1, "player": "Julio Enciso", "market": "card", "line": 0.5, "result": "lost"},
            {"match_id": 1, "player": "Julio Enciso", "market": "offsides", "line": 0.5, "result": "lost"},  # stat not in the feed
            {"match_id": 1, "player": "Nobody", "market": "shots", "line": 0.5, "result": "void"}]
    res = bakeoff.settlement_check(lines, legs)
    assert (res["legs"], res["agree"], res["disagree"], res["not_covered"], res["void"]) == (5, 2, 1, 1, 1)


def test_report_never_fills_in_a_check_that_did_not_run(cfg, summary):
    parsed = espn.parse_summary(summary, KNOWN)
    report = {"run_at": KNOWN, "matches": [{"match_id": 401878752, "comp_id": "eng.1", "kickoff_utc": "2026-11-28T17:30Z", "home": "Ipswich Town",
                                            "away": "Aston Villa", "score": "2-2", "understat_id": None}],
              "feeds": {"espn": {"available": True, "matches": 1}, "understat": {"available": False, "matches": 0, "why": "site down"}},
              "internal": {"espn": bakeoff.internal_check(parsed)}, "between": None, "bet365": None, "notes": []}
    text = bakeoff.markdown(report, cfg)
    assert "Understat was not read" in text and "provisionally" in text
    assert "Not run: the second feed was not available." in text and "Not run: no settled legs are entered." in text


def test_understat_match_is_found_by_day_and_club_names():
    m = {"kickoff_utc": "2026-11-28T17:30Z", "home": "Paris Saint-Germain", "away": "Wolverhampton Wanderers"}
    listing = [{"source_id": "1", "kickoff_utc": "2026-11-28T17:30:00Z", "home": "Paris Saint Germain", "away": "Wolverhampton Wanderers"},
               {"source_id": "2", "kickoff_utc": "2026-11-28T15:00:00Z", "home": "Lyon", "away": "Nice"},
               {"source_id": "3", "kickoff_utc": "2026-08-20T17:30:00Z", "home": "Paris Saint Germain", "away": "Wolverhampton Wanderers"}]
    assert bakeoff.map_understat(m, listing) == "1" and bakeoff.map_understat(m, listing[1:]) is None


def test_price_archive_round_trip(tmp_path):
    rows = [{"known_at": KNOWN, "source": "espn", "book": "bet365", "match_id": 5, "market": "ml", "selection": "home", "player_id": None,
             "side": "win", "line": 0.0, "price": 1.5714, "is_close": 0},
            {"known_at": KNOWN, "source": "espn", "book": "draftkings", "match_id": 5, "market": "shots", "selection": "João Gomes", "player_id": 301524,
             "side": "over", "line": 1.5, "price": 2.2, "is_close": 0}]
    assert run_daily.archive(rows, "2026-11-28T2200Z", tmp_path) == "2026-11-28T2200Z.csv.gz"
    assert run_daily.read_archive(tmp_path) == rows
    assert run_daily.archive([], "x", tmp_path) is None
