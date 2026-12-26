"""The GodsEye Ladder Challenge's rung options (owner, 3 December 2026): built from what each sport has issued, never rated here."""
import json
from datetime import datetime, timezone

from cross import build, ladder

NOW = datetime(2026, 12, 3, 21, 0, tzinfo=timezone.utc)          # Thursday 4:00 pm ET
T7, T8, T10 = "2026-12-04T00:00:00Z", "2026-12-04T01:00:00Z", "2026-12-04T03:00:00Z"


def leg(label, game, p, price, book="DraftKings", start=T7, **kw):
    return ladder._leg("NHL", game, game, ladder._utc(start), label, p, price, book, **kw)


def test_the_player_a_leg_is_on():
    assert ladder._who("Tye Kartye 1+ shots on goal") == "Tye Kartye"
    assert ladder._who("Josh Giddey 8+ Points") == "Josh Giddey"
    assert ladder._who("Blake Corum anytime TD") == "Blake Corum"
    assert ladder._who("Auston Matthews anytime goal scorer") == "Auston Matthews"
    assert ladder._who("CAR moneyline") == "CAR moneyline"


# ---------------------------------------------------------------- reading each sport
def nhl_site(goalies_ok=False):
    l = lambda label, prob, price, market="sog", **kw: {"label": label, "market": market, "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral", "why": ["a", "b", "c", "d"], **kw}  # noqa: E731
    game = {"id": 7, "label": "CBJ @ CAR", "start_utc": T7, "early": True, "goalies": {"CAR": {"ok": goalies_ok}, "CBJ": {"ok": goalies_ok}},
            "tickets": [{"kind": "sgp4", "title": "4-leg slip", "legs": [l("Sean Walker 1+ shots on goal", 0.84, -750.0), l("CAR moneyline", 0.784, -310.0, "ml"),
                                                                        l("Paper Rung 2+ shots on goal", 0.8, -200.0, rung_verified=False), l("No Price 1+ shots on goal", 0.8, None)]},
                        {"kind": "atg", "title": "Anytime goal scorer", "legs": [l("Jackson Blake anytime goal scorer", 0.368, 225.0, "goals")]}]}
    multi = [{"kind": "lotto", "legs": [l("Long Shot 3+ points", 0.05, 900.0, "pts", game="CBJ @ CAR")]},
             {"kind": "ptsx2", "title": "Points & assists double", "legs": [l("Seth Jarvis 1+ points", 0.66, -160.0, "pts", game="CBJ @ CAR"), l("Sean Walker 1+ shots on goal", 0.84, -750.0, game="CBJ @ CAR"),
                                                                            l("Other Night 1+ points", 0.7, -200.0, "pts", game="AAA @ BBB")]}]
    return {"games": [game], "multi": multi}


def test_nhl_legs_are_the_priced_legs_on_issued_slips():
    legs = ladder.nhl_legs(nhl_site())
    assert [l["label"] for l in legs] == ["Sean Walker 1+ shots on goal", "Jackson Blake anytime goal scorer", "Seth Jarvis 1+ points"]   # each once; no lotto, paper or unpriced leg
    walker = legs[0]
    assert (walker["who"], walker["p"], walker["price"], walker["book"], walker["from"], walker["early"], walker["mark"]) == ("Sean Walker", 0.84, -750.0, "DraftKings", "4-leg slip", True, "neutral")
    assert walker["why"] == ["a", "b", "c"] and walker["start_utc"] == "2026-12-04T00:00:00+00:00"
    assert legs[2]["from"] == "Points & assists double"
    # a game line needs both starting goalies confirmed
    assert "CAR moneyline" in [l["label"] for l in ladder.nhl_legs(nhl_site(goalies_ok=True))]


def test_nba_legs_leave_out_a_slip_filled_on_request():
    site = {"book": "draftkings", "games": [{"id": 1, "away": "UTAH", "home": "POR", "tip_utc": "2026-12-04T03:00:00+00:00", "tickets": [
        {"type": "props_4", "legs": [{"label": "Deni Avdija 3+ Assists", "name": "Deni Avdija", "p": 0.878, "price": -1420.0, "reason": "matchup strong: opponent and pace move this stat +4%"}]},
        {"type": "props_6", "note": "Filled on the owner's request: leg floor 75%", "legs": [{"label": "Filled Leg 10+ Points", "name": "Filled Leg", "p": 0.76, "price": -300.0}]},
        {"type": "moneyline", "legs": [{"label": "POR moneyline", "p": 0.849, "price": -408.0}]}]}]}
    legs = ladder.nba_legs(site)
    assert [(l["label"], l["who"], l["mark"], l["from"], l["line"]) for l in legs] == [
        ("Deni Avdija 3+ Assists", "Deni Avdija", "strong", "Lock · 4-leg props SGP", False), ("POR moneyline", "POR moneyline", None, "Moneyline", True)]


NFL_TODAY = {"games": [{"game": "KC @ LA", "game_id": "2026_13_KC_LA", "kickoff": "Thursday 8:15 pm ET", "day": "2026-12-03",
                        "atd": {"singles": [
                            {"name": "Kenneth Walker III", "p": 0.518, "flag": "single only this week", "listed": "DraftKings · price in app", "mark": "weak", "why": ["x"]},
                            {"name": "Blake Corum", "p": 0.415, "flag": "matchup does not clear: single only", "listed": "DraftKings · price in app", "mark": "weak", "why": ["y"]},
                            {"name": "Kyren Williams", "p": 0.413, "flag": "matchup does not clear: single only", "listed": "DraftKings · price in app", "mark": "weak"},
                            {"name": "Emmett Johnson", "p": 0.346, "flag": "held out of parlays: displaced", "listed": "DraftKings · price in app", "mark": "weak"},
                            {"name": "Not Listed", "p": 0.4, "flag": "", "listed": ""},
                            {"name": "Xavier Worthy", "p": 0.218, "flag": "", "listed": "DraftKings · price in app", "mark": "neutral"}]},
                        "sgps": [{"title": "4-leg SGP", "legs": [{"text": "Rashee Rice 20+ rec yds", "p": 0.907, "listed": "DraftKings · price in app"}]},
                                 {"title": "6-leg SGP", "relaxed": True, "legs": [{"text": "Relaxed Leg 50+ rush yds", "p": 0.4, "listed": "DraftKings · price in app"}]}],
                        "hybrids": [{"title": "4-leg SGP + anytime TD", "legs": [{"text": "Fill Leg anytime TD", "p": 0.4, "fill": True, "listed": "DraftKings · price in app"}]}]}]}


def test_nfl_legs_are_the_td_board_and_standing_slip_legs():
    legs = ladder.nfl_legs(NFL_TODAY)
    assert [l["label"] for l in legs] == ["Kenneth Walker III anytime TD", "Blake Corum anytime TD", "Kyren Williams anytime TD", "Xavier Worthy anytime TD", "Rashee Rice 20+ rec yds"]
    corum = legs[1]                                  # held players, unlisted rungs, relaxed slips and fill legs are never offered
    assert (corum["price"], corum["book"], corum["flag"], corum["from"], corum["start_utc"]) == (None, "DraftKings", "matchup does not clear: single only", "Anytime TD board", "2026-12-04T01:15:00+00:00")


# ---------------------------------------------------------------- the plays
def test_the_pick_is_the_highest_chance_play_in_the_band_one_leg_a_game():
    legs = [leg("A 1+ points", "G1", 0.71, -170.0), leg("B 1+ shots on goal", "G1", 0.89, -900.0),       # two legs of one game never share a play
            leg("C 1+ shots on goal", "G2", 0.88, -900.0), leg("D 1+ shots on goal", "G3", 0.86, -750.0),
            leg("E anytime goal scorer", "G4", 0.40, 125.0), leg("F anytime goal scorer", "G5", 0.50, 250.0)]
    play = ladder.best_exact(legs)
    assert [l["label"] for l in play["legs"]] == ["A 1+ points", "C 1+ shots on goal", "D 1+ shots on goal"]
    assert play["price"] == 100 and abs(play["chance"] - 0.71 * 0.88 * 0.86) < 1e-9 and play["exact"] and play["priced"]
    assert len({l["game_id"] for l in play["legs"]}) == 3
    # the 50% scorer pays +250, past the band, so he is never a rung on his own
    assert all("F anytime" not in l["label"] for l in play["legs"])
    # without A, C and D the next play is the +125 single: B, alone or with F, pays outside the band
    nxt = ladder.best_exact(legs, banned={"A", "C", "D"})
    assert [l["label"] for l in nxt["legs"]] == ["E anytime goal scorer"] and nxt["price"] == 125


def test_a_play_is_at_one_book_and_carries_at_most_max_legs():
    legs = [leg("A 1+ points", "G1", 0.9, -150.0, book="DraftKings"), leg("B 1+ points", "G2", 0.9, -150.0, book="FanDuel")]
    assert ladder.best_exact(legs) is None                       # +178 together, but no one book lists both
    four = ladder.best_exact([leg(f"P{i} 1+ shots on goal", f"G{i}", 0.9, -400.0) for i in range(8)])
    assert len(four["legs"]) == 4 and four["price"] == 144       # 1.25 four times over
    assert ladder.best_exact([leg(f"P{i} 1+ shots on goal", f"G{i}", 0.9, -800.0) for i in range(8)]) is None     # four -800 legs pay -166; it would take seven


def test_prices_that_multiply_to_the_edge_of_the_band_read_plus_100():
    # -525, -425, -750 and -500 multiply to 2.0 exactly; taken in this order floats give 1.9999999999999998, which must read +100, never -100
    legs = [leg("A 1+ shots on goal", "G1", 0.89, -525.0), leg("B 1+ shots on goal", "G2", 0.85, -425.0),
            leg("C 1+ shots on goal", "G3", 0.86, -750.0), leg("D 1+ shots on goal", "G4", 0.83, -500.0)]
    d = 1.0
    for l in sorted(legs, key=lambda l: -l["p"]):
        d *= ladder.to_decimal(l["price"])
    assert d < 2                                                 # the case this test is for
    play = ladder.best_exact(legs)
    assert len(play["legs"]) == 4 and play["price"] == 100


def test_with_no_price_the_band_is_checked_by_the_break_even_chances():
    assert ladder.chance_band() == (1 / 3, 0.5)
    legs = [l for l in ladder.nfl_legs(NFL_TODAY)]
    play = ladder.best_exact(legs)
    assert [l["label"] for l in play["legs"]] == ["Blake Corum anytime TD"] and play["price"] is None and not play["priced"]
    second = ladder.best_exact(legs, banned={"Blake Corum"})
    assert [l["label"] for l in second["legs"]] == ["Kyren Williams anytime TD"]
    assert ladder.best_exact(legs, banned={"Blake Corum", "Kyren Williams"}) is None     # 51.8% and 21.8% are outside 33.3% to 50%


def part(game, title, chance, price, n, kind="slip", book="DraftKings", start=T8):
    return {"sport": "NBA", "game": game, "game_id": game, "start_utc": ladder._iso(ladder._utc(start)), "kind": kind, "id": f"{game}-{title}", "title": title, "chance": chance, "price": price,
            "books": [book], "early": False, "legs": [{"label": f"{game} P{i} 6+ Points" if n > 1 else title, "p": 0.85, "price": -900.0, "book": book} for i in range(n)]}


PARTS = [part("WSH @ MIA", "Star 8-leg SGP", 0.30, 103, 8), part("WSH @ MIA", "6-leg props SGP", 0.46, -156, 6), part("CLE @ CHI", "6-leg props SGP", 0.46, -172, 6),
         part("UTAH @ POR", "8-leg props SGP", 0.33, 100, 8, start=T10), part("UTAH @ POR", "POR moneyline", 0.85, -408.0, 1, kind="line", start=T10),
         part("WSH @ MIA", "MIA moneyline", 0.79, -467.0, 1, kind="line")]


def test_a_same_game_join_needs_its_prices_to_multiply_to_plus_150():
    play = ladder.best_same_game(PARTS)
    # 6-leg + POR moneyline is likelier (39%) but multiplies to +104: an app prices a same-game slip shorter, so it is not used
    assert [p["title"] for p in play["parts"]] == ["WSH @ MIA Star 8-leg SGP", "POR moneyline"]
    assert play["price"] == 153 and abs(play["chance"] - 0.30 * 0.85) < 1e-6 and not play["exact"] and len(play["legs"]) == 9
    # two moneylines alone are not a same-game play, whatever they multiply to
    assert ladder.best_same_game([p for p in PARTS if p["kind"] == "line"]) is None
    # the next join shares no player with it: Miami's other slip and Portland's moneyline are out, and a moneyline does not lift a 6-leg to +150
    second = ladder.best_same_game(PARTS, banned={l["who"] for l in play["legs"]})
    assert [p["title"] for p in second["parts"]] == ["CLE @ CHI 6-leg props SGP", "UTAH @ POR 8-leg props SGP"] and second["price"] == 216
    assert ladder.best_same_game(PARTS, banned={l["who"] for l in play["legs"] + second["legs"]}) is None


def test_a_sport_gets_two_options_that_share_no_player():
    legs = [leg("A 1+ points", "G1", 0.71, -170.0), leg("B 1+ shots on goal", "G2", 0.88, -900.0), leg("C 1+ shots on goal", "G3", 0.86, -750.0),
            leg("A anytime goal scorer", "G1", 0.45, 110.0), leg("E anytime goal scorer", "G4", 0.40, 125.0), leg("F anytime goal scorer", "G5", 0.38, 130.0),
            leg("G anytime goal scorer", "G6", 0.36, 150.0), leg("H anytime goal scorer", "G7", 0.34, 160.0, early=True)]
    options, after, notes = ladder.sport_options("NHL", legs, [], {}, "2026-12-03", "made")
    assert [(o["slot"], o["pick"], o["kind"], o["title"], o["price"]) for o in options] == [
        (1, True, "parlay", "3-leg parlay across 3 games", 100), (2, False, "single", "E anytime goal scorer", 125)]      # A's own scorer leg (45%) shares his name with the pick
    assert options[0]["id"] == "2026-12-03-ladder-nhl-1" and options[0]["games"] == ["G1", "G2", "G3"] and options[0]["miss"] == round(1 - options[0]["chance"], 5)
    assert "exact" in options[0]["note"] and "straight single" in options[1]["note"]
    assert [n["title"] for n in after] == ["F anytime goal scorer", "G anytime goal scorer", "H anytime goal scorer"]
    assert notes == [ladder.TEST_SPORTS["NHL"]]                     # the early leg is only next in line, so no early-card note
    early = ladder.sport_options("NHL", [l for l in legs if l["who"] in ("H",)], [], {}, "2026-12-03", "made")
    assert early[0][0]["early"] and any("early card" in n for n in early[2]) and any(n.startswith("One NHL option") for n in early[2])


def test_notes_say_what_the_page_cannot_check():
    options, after, notes = ladder.sport_options("NFL", ladder.nfl_legs(NFL_TODAY), [], {}, "2026-12-03", "made")
    assert [o["title"] for o in options] == ["Blake Corum anytime TD", "Kyren Williams anytime TD"] and after == []
    assert all(o["price"] is None and "only if your app shows +100 to +200" in o["note"] for o in options)
    assert "Blake Corum: matchup does not clear: single only." in options[0]["note"]
    assert notes[0].startswith("No NFL price is in today's feed") and "50%" in notes[0] and "33.3%" in notes[0]
    assert notes[1].startswith("Kenneth Walker III anytime TD (51.8%, single only this week) sits above that range")
    assert notes[2] == "Both options are in KC @ LA: a split rung needs its second slip from another game."
    nba = ladder.sport_options("NBA", [], PARTS, {}, "2026-12-03", "made")
    assert nba[0][0]["kind"] == "same_game" and "rung only if your app shows +100 to +200" in nba[0][0]["note"]
    assert any("multiply to +150 or longer" in n for n in nba[2])
    assert ladder.sport_options("NBA", [], [], {}, "2026-12-03", "made") == ([], [], ["No NBA game tonight that has not started."])


# ---------------------------------------------------------------- the night's options, and locking
def sources(tmp_path, nfl=NFL_TODAY, nhl=None):
    paths = {"NFL": tmp_path / "nfl_today.json", "NHL": tmp_path / "nhl_site.json", "NBA": tmp_path / "nba_site.json"}
    paths["NFL"].write_text(json.dumps(nfl))
    if nhl is not None:
        paths["NHL"].write_text(json.dumps(nhl))
    return paths


def nhl_night():
    g = lambda gid, start, legs: {"id": gid, "label": f"A{gid} @ H{gid}", "start_utc": start,  # noqa: E731
                                  "tickets": [{"id": f"t{gid}", "kind": "sgp4", "title": "4-leg slip", "chance": legs[0]["prob"], "book_price": legs[0]["price"], "legs": legs}]}
    l = lambda who, prob, price: {"label": f"{who} 1+ shots on goal", "market": "sog", "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral"}  # noqa: E731
    return {"games": [g(1, T7, [l("One", 0.60, 100.0)]), g(2, T8, [l("Two", 0.55, 110.0)]), g(3, T10, [l("Three", 0.50, 120.0)]), g(4, T10, [l("Four", 0.45, 130.0)])], "multi": []}


def test_the_night_has_every_sport_and_an_option_locks_at_its_first_start(tmp_path):
    src, ledger = sources(tmp_path, nhl=nhl_night()), {"slips": []}
    doc = ladder.build(src, NOW, ledger)
    assert doc["date"] == "2026-12-03" and doc["plan"]["band"] == [100, 200] and [s["sport"] for s in doc["sports"]] == ["NFL", "NHL", "NBA"]
    nfl, nhl, nba = doc["sports"]
    assert nfl["games"] == ["KC @ LA"] and [o["title"] for o in nfl["options"]] == ["Blake Corum anytime TD", "Kyren Williams anytime TD"]
    assert [o["title"] for o in nhl["options"]] == ["One 1+ shots on goal", "Two 1+ shots on goal"] and [n["title"] for n in nhl["next"]] == ["Three 1+ shots on goal", "Four 1+ shots on goal"]
    assert nba["options"] == [] and nba["notes"] == ["No NBA game tonight that has not started."]
    assert all("who" not in o for s in doc["sports"] for o in s["options"])                # the ledger keeps the players, the site file does not need them
    assert [(o["sport"], o["slot"]) for o in ledger["ladder"]] == [("NFL", 1), ("NFL", 2), ("NHL", 1), ("NHL", 2)] and ledger["ladder"][0]["who"] == ["Blake Corum"]

    # 7:30 pm ET: game 1 has started, so the pick is locked as issued and the sport is refilled with its next two from the games still open
    night = nhl_night(); night["games"][1]["tickets"][0]["legs"][0]["prob"] = 0.30                # the second game's leg has since dropped
    src["NHL"].write_text(json.dumps(night))
    later = datetime(2026, 12, 4, 0, 30, tzinfo=timezone.utc)
    nhl = ladder.build(src, later, ledger)["sports"][1]
    assert [(o["slot"], o["title"], o.get("locked", False), o["pick"]) for o in nhl["options"]] == [
        (1, "One 1+ shots on goal", True, True), (2, "Three 1+ shots on goal", False, True), (3, "Four 1+ shots on goal", False, False)]      # the first open option is the pick
    assert nhl["options"][0]["made_at"] == "2026-12-03T21:00:00+00:00" and nhl["options"][1]["made_at"] == "2026-12-04T00:30:00+00:00"
    assert nhl["games"] == ["A2 @ H2", "A3 @ H3", "A4 @ H4"] and [n["title"] for n in nhl["next"]] == ["Two 1+ shots on goal"]
    assert any(n.startswith("Tonight's earlier NHL option locked when its first game started.") for n in nhl["notes"])
    assert [(o["sport"], o["slot"], o["title"]) for o in ledger["ladder"] if o["sport"] == "NHL"] == [
        ("NHL", 1, "One 1+ shots on goal"), ("NHL", 2, "Three 1+ shots on goal"), ("NHL", 3, "Four 1+ shots on goal")]

    # 1:30 am ET the next day: nothing is open, so last night's locked options stay up, as issued: the latest two
    after_midnight = datetime(2026, 12, 4, 6, 30, tzinfo=timezone.utc)
    doc = ladder.build(src, after_midnight, ledger)
    assert doc["date"] == "2026-12-03"                                                     # the page heads them with their own day, not the new one
    assert [(o["title"], o["locked"]) for o in doc["sports"][1]["options"]] == [("Three 1+ shots on goal", True), ("Four 1+ shots on goal", True)]
    assert [o["title"] for o in doc["sports"][0]["options"]] == ["Blake Corum anytime TD", "Kyren Williams anytime TD"] and doc["sports"][0]["notes"] == []
    assert doc["sports"][1]["notes"] == [ladder.TEST_SPORTS["NHL"]]                         # NHL options carry the test-slip note, locked or not
    # the new day's first option moves the page to the new day
    friday = nhl_night(); friday["games"] = [{**friday["games"][0], "start_utc": "2026-12-05T00:00:00Z"}]
    src["NHL"].write_text(json.dumps(friday))
    fresh = ladder.build(src, after_midnight, {"slips": [], "ladder": list(ledger["ladder"])})
    assert fresh["date"] == "2026-12-04" and [(o["date"], o.get("locked", False)) for o in fresh["sports"][1]["options"]] == [("2026-12-04", False)]
    assert [o["date"] for o in fresh["sports"][0]["options"]] == ["2026-12-03", "2026-12-03"]   # the NFL has nothing new: last night's stay up
    src["NHL"].write_text(json.dumps(night))
    # and they age out twelve hours after their first start
    gone = ladder.build(src, datetime(2026, 12, 4, 16, 0, tzinfo=timezone.utc), ledger)
    assert all(s["options"] == [] for s in gone["sports"]) and len(ledger["ladder"]) == 5 and gone["date"] == "2026-12-04"


def test_a_refill_waits_for_games_far_enough_off_and_shares_no_player_with_a_locked_option(tmp_path):
    # owner, 3 December 2026, after the 7:00 pm ET games had started: "Update cash out ladder challenge"
    src, ledger = sources(tmp_path, nhl=nhl_night()), {"slips": []}
    ladder.build(src, NOW, ledger)                                                           # One (7 pm) is the pick, Two (8 pm) option 2
    # 7:50 pm ET: One is locked. Two's game starts in ten minutes, inside the lead time, so the refill is from the 10 pm games
    at = datetime(2026, 12, 4, 0, 50, tzinfo=timezone.utc)
    nhl = ladder.build(src, at, ledger)["sports"][1]
    assert [(o["slot"], o["title"], o.get("locked", False)) for o in nhl["options"]] == [
        (1, "One 1+ shots on goal", True), (2, "Three 1+ shots on goal", False), (3, "Four 1+ shots on goal", False)]
    assert nhl["games"] == ["A2 @ H2", "A3 @ H3", "A4 @ H4"] and nhl["next"] == []                # the 8 pm game is still to start, but too close for a refill
    assert all("shares_locked" not in o for o in nhl["options"]) and any(n.endswith("sharing no player with a locked option.") for n in nhl["notes"])
    # a refill keeps clear of a player on a locked option while a play in the range does
    night = nhl_night(); night["games"][2]["tickets"][0]["legs"].append({**night["games"][0]["tickets"][0]["legs"][0], "prob": 0.58, "price": 105.0})
    src["NHL"].write_text(json.dumps(night))
    again = ladder.build(src, at, ledger)["sports"][1]
    assert [o["title"] for o in again["options"]] == ["One 1+ shots on goal", "Three 1+ shots on goal", "Four 1+ shots on goal"]
    assert again["next"] == []                                                                  # and the next in line never carry him
    # when no play in the range keeps clear, the refill may carry him, and the slip says so
    only = nhl_night(); only["games"][2]["tickets"][0]["legs"] = [{**only["games"][0]["tickets"][0]["legs"][0], "prob": 0.58, "price": 105.0}]; only["games"].pop(3)
    src["NHL"].write_text(json.dumps(only))
    shared = ladder.build(src, at, {"slips": [], "ladder": [o for o in ledger["ladder"] if o["slot"] == 1]})["sports"][1]
    assert [(o["slot"], o["title"], o.get("shares_locked")) for o in shared["options"] if not o.get("locked")] == [(2, "One 1+ shots on goal", ["One"])]
    assert "it does not go beside that slip" in shared["options"][1]["note"] and any("says so" in n for n in shared["notes"])
    src["NHL"].write_text(json.dumps(night))
    # 10:30 pm ET: everything has started. Three options were issued; the page keeps the latest two locked
    done = ladder.build(src, datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc), ledger)["sports"][1]
    assert [(o["slot"], o["locked"]) for o in done["options"]] == [(2, True), (3, True)] and done["games"] == []
    assert [o["slot"] for o in ledger["ladder"] if o["sport"] == "NHL"] == [1, 2, 3]


def test_the_builder_writes_the_ladder_into_the_site_file(tmp_path):
    src = sources(tmp_path, nhl=nhl_night())
    site, led = tmp_path / "cross_sport.json", tmp_path / "cross_sport_ledger.json"
    out = build.run(NOW, src, site, led)
    assert [s["sport"] for s in out["ladder"]["sports"]] == ["NFL", "NHL", "NBA"]
    written, ledger = json.loads(site.read_text()), json.loads(led.read_text())
    assert written["ladder"]["sports"][1]["options"][0]["title"] == "One 1+ shots on goal"
    assert len(ledger["ladder"]) == 4 and "ladder" in written and "result" not in json.dumps(written["ladder"])


def test_on_a_date_the_owner_asked_for_a_sport_uses_anytime_goal_scorers_only(tmp_path):
    night = nhl_night()
    sc = lambda who, prob, price: {"label": f"{who} anytime goal scorer", "market": "atg", "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral"}  # noqa: E731
    night["games"][2]["tickets"][0]["legs"].append(sc("Five", 0.44, 120.0))
    night["games"][3]["tickets"][0]["legs"].append(sc("Six", 0.40, 150.0))
    c = {**ladder.SETTINGS, "scorers_only": {"NHL": ["2026-12-03"]}}
    nhl = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []}, c=c)["sports"][1]
    assert [o["title"] for o in nhl["options"]] == ["Five anytime goal scorer", "Six anytime goal scorer"] and nhl["notes"][0] == ladder.SCORER_NOTE
    plain = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []}, c={**c, "scorers_only": {}})["sports"][1]
    assert plain["options"][0]["title"] == "One 1+ shots on goal" and ladder.SCORER_NOTE not in plain["notes"]


def test_on_a_date_the_owner_asked_for_a_sport_uses_goal_scorers_and_point_getters_only(tmp_path):
    night = nhl_night()
    sc = lambda who, prob, price: {"label": f"{who} anytime goal scorer", "market": "atg", "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral"}  # noqa: E731
    pt = lambda who, prob, price: {"label": f"{who} 1+ points", "market": "pts", "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral"}  # noqa: E731
    night["games"][2]["tickets"][0]["legs"].append(sc("Five", 0.44, 120.0))
    night["games"][3]["tickets"][0]["legs"].append(pt("Six", 0.62, -150.0))
    night["games"][1]["tickets"][0]["legs"].append(pt("Seven", 0.70, -200.0))
    c = {**ladder.SETTINGS, "scorers_only": {}, "scorers_points": {"NHL": ["2026-12-03"]}}
    nhl = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []}, c=c)["sports"][1]
    labels = [l["label"] for o in nhl["options"] + nhl["next"] for l in o["legs"] if isinstance(l, dict)] + [l for o in nhl["next"] for l in o["legs"] if isinstance(l, str)]
    assert nhl["options"] and labels and all(l.endswith(" anytime goal scorer") or l.endswith(" 1+ points") for l in labels)
    assert nhl["notes"][0] == ladder.SCORER_POINTS_NOTE
    plain = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []}, c={**c, "scorers_points": {}})["sports"][1]
    assert ladder.SCORER_POINTS_NOTE not in plain["notes"]


def test_on_a_date_the_owner_asked_to_go_deep_more_plays_are_listed_next_in_line(tmp_path):
    night = nhl_night()
    l = lambda who, prob, price: {"label": f"{who} 1+ shots on goal", "market": "sog", "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral"}  # noqa: E731
    night["games"][3]["tickets"][0]["legs"] += [l("Five", 0.44, 140.0), l("Six", 0.43, 150.0), l("Seven", 0.42, 160.0)]
    usual = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []})["sports"][1]
    deep = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []}, c={**ladder.SETTINGS, "next_by_date": {"2026-12-03": 5}})["sports"][1]
    assert len(usual["next"]) == 3 and len(deep["next"]) == 5 and [o["title"] for o in deep["options"]] == [o["title"] for o in usual["options"]]


def test_on_a_date_the_owner_asked_for_a_single_or_double_no_play_is_longer(tmp_path):
    night = nhl_night()
    pt = lambda who, prob, price: {"label": f"{who} 1+ points", "market": "pts", "prob": prob, "price": price, "book": "draftkings", "matchup": "neutral"}  # noqa: E731
    for i, who in enumerate(["Five", "Six", "Seven", "Eight"]):
        night["games"][i]["tickets"][0]["legs"].append(pt(who, 0.72, -200.0))
    c = {**ladder.SETTINGS, "scorers_only": {}, "scorers_points": {"NHL": ["2026-12-03"]}, "max_legs_by_date": {"NHL": {"2026-12-03": 2}}}
    nhl = ladder.build(sources(tmp_path, nhl=night), NOW, {"slips": []}, c=c)["sports"][1]
    assert nhl["options"] and all(len(o["legs"]) <= 2 for o in nhl["options"] + nhl["next"])
    assert any("single or a play of at most 2 legs" in n for n in nhl["notes"])
