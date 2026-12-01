"""Cross-sport slips (owner, 1 December 2026): joined from each sport's own issued slips, never rated here."""
import json
from datetime import datetime, timezone

import pytest

from cross import build

NOW = datetime(2026, 12, 3, 21, 0, tzinfo=timezone.utc)          # Thursday 4:00 pm ET


def nba(tickets_by_game):
    return {"book": "draftkings", "games": [
        {"id": gid, "away": gid.split("@")[0], "home": gid.split("@")[1], "tip_utc": tip, "tickets": ts} for gid, tip, ts in tickets_by_game]}


def nba_ticket(tid, kind, joint, price, n=4):
    return {"id": tid, "type": kind, "joint": joint, "book_price": price, "legs": [{"label": f"P{i} 10+ Points", "p": 0.85, "price": -700.0} for i in range(n)]}


def nhl(games):
    return {"games": [{"id": gid, "label": label, "start_utc": start, "tickets": ts} for gid, label, start, ts in games]}


def nhl_ticket(tid, kind, chance, price, legs=4, book="fanduel"):
    return {"id": tid, "kind": kind, "chance": chance, "book_price": price,
            "legs": [{"label": f"S{i} 1+ shots on goal", "prob": 0.86, "price": -800.0, "book": book} for i in range(legs)]}


NFL = {"games": [{"game": "KC @ LA", "game_id": "2026_13_KC_LA", "kickoff": "Thursday 8:15 pm ET", "day": "2026-12-03",
                  "sgps": [{"title": "4-leg SGP", "pick": True, "p": 0.5, "listedMultiplied": 120,
                            "legs": [{"text": "A 40+ rush yds", "p": 0.8, "listed": "DraftKings -300"}, {"text": "B 3+ receptions", "p": 0.8, "listed": "DraftKings · price in app"}]},
                           {"title": "4-leg SGP", "pick": False, "p": 0.48, "legs": []}, {"title": "6-leg SGP", "pick": True, "p": 0.3, "legs": []}]}]}
NBA = nba([("NY@CHI", "2026-12-04T01:00:00+00:00", [nba_ticket("a", "props_4", 0.55, -150), nba_ticket("b", "props_4b", 0.60, -200), nba_ticket("s", "star_6", 0.7, -110, 6),
                                                    nba_ticket("m1", "moneyline", 0.78, -330, 1)]),
           ("TOR@HOU", "2026-12-04T01:30:00+00:00", [nba_ticket("c", "props_4", 0.50, -120), nba_ticket("m2", "moneyline", 0.82, -400, 1)]),
           ("IND@CLE", "2026-12-03T20:00:00+00:00", [nba_ticket("d", "props_4", 0.90, -900)])])            # already started at NOW
NHL = nhl([("1", "VAN @ WSH", "2026-12-04T00:00:00Z", [nhl_ticket("x", "sgp4", 0.64, -203), nhl_ticket("x6", "sgp6", 0.45, 106, 6), nhl_ticket("xm", "ml", 0.82, -375, 1)]),
           ("2", "CGY @ DET", "2026-12-04T00:00:00Z", [nhl_ticket("y", "sgp4", 0.56, -146), nhl_ticket("ya", "atg", 0.1, 572, 2)])])


def parts(nba_doc=NBA, nhl_doc=NHL, nfl_doc=NFL):
    return build.nba_parts(nba_doc) + build.nhl_parts(nhl_doc) + build.nfl_parts(nfl_doc)


def test_each_sport_is_read_into_one_shape():
    p = parts()
    assert [(x["sport"], x["kind"], x["id"]) for x in p] == [
        ("NBA", "core", "b"), ("NBA", "ml", "m1"), ("NBA", "core", "c"), ("NBA", "ml", "m2"), ("NBA", "core", "d"),
        ("NHL", "core", "x"), ("NHL", "ml", "xm"), ("NHL", "core", "y"), ("NFL", "core", "2026_13_KC_LA-sgp4")]
    lock = p[0]                                                          # the Lock is the higher-chance of the two 4-legs
    assert (lock["title"], lock["chance"], lock["price"], lock["books"]) == ("Lock · 4-leg props SGP", 0.6, -200, ["DraftKings"])
    nfl = p[-1]
    assert nfl["start_utc"] == "2026-12-04T01:15:00+00:00"               # 8:15 pm Eastern
    assert [(l["price"], l["book"]) for l in nfl["legs"]] == [(-300.0, "DraftKings"), (None, "DraftKings")]
    assert p[5]["legs"][0] == {"label": "S0 1+ shots on goal", "p": 0.86, "price": -800.0, "book": "FanDuel"}
    early = json.loads(json.dumps(NHL)); early["games"][0]["early"] = True                 # an NHL early slip keeps its label when joined
    assert [x["early"] for x in build.nhl_parts(early)] == [True, True, False] and not any(x["early"] for x in p)


def test_multi_sgp_joins_each_sports_best_core_slip_by_chance_alone():
    out = build.build(parts(), NOW)
    sgp = [s for s in out["slips"] if s["kind"] == "sgp"]
    assert [s["sports"] for s in sgp] == [["NHL", "NBA"], ["NHL", "NBA", "NFL"]]                 # two sports, then three; most likely first
    two, three = sgp
    assert [p["id"] for p in two["parts"]] == ["x", "b"]                                         # IND@CLE's 90% slip has started: not used
    assert two["chance"] == pytest.approx(0.64 * 0.60) and two["miss"] == pytest.approx(1 - 0.64 * 0.60)
    assert three["chance"] == pytest.approx(0.64 * 0.60 * 0.5)
    assert two["book_price"] == build.multiplied([-203, -200]) == 124                            # the parts' listed prices multiplied
    assert two["start_utc"] == "2026-12-04T00:00:00+00:00" and two["date"] == "2026-12-03"       # the betting day, Eastern
    assert two["id"] == "2026-12-03-cross-sgp-nhl-nba" and "chance alone" in two["how_chosen"]
    # a price never changes which part is used
    cheap = json.loads(json.dumps(NBA)); cheap["games"][0]["tickets"][1]["book_price"] = +900
    assert [p["id"] for p in build.build(parts(nba_doc=cheap), NOW)["slips"][0]["parts"]] == ["x", "b"]


def test_cross_moneyline_joins_each_sports_best_pick_and_needs_two_sports():
    out = build.build(parts(), NOW)
    ml = [s for s in out["slips"] if s["kind"] == "ml"]
    assert len(ml) == 1 and [p["id"] for p in ml[0]["parts"]] == ["m2", "xm"]                    # HOU 82% then WSH 82%: each sport's best pick
    assert ml[0]["chance"] == pytest.approx(0.82 * 0.82) and ml[0]["book_price"] == build.multiplied([-400, -375])
    none = json.loads(json.dumps(NBA))
    for g in none["games"]:
        g["tickets"] = [t for t in g["tickets"] if t["type"] != "moneyline"]
    out = build.build(parts(nba_doc=none), NOW)
    assert not [s for s in out["slips"] if s["kind"] == "ml"]
    assert any("No cross-sport moneyline slip" in n and "only NHL has one" in n for n in out["notes"])


def test_one_sport_is_not_a_cross_sport_slip_and_a_missing_price_is_not_invented():
    out = build.build(build.nhl_parts(NHL), NOW)
    assert out["slips"] == [] and any("No cross-sport multi-SGP" in n for n in out["notes"])
    unpriced = json.loads(json.dumps(NFL)); unpriced["games"][0]["sgps"][0]["listedMultiplied"] = None
    three = [s for s in build.build(parts(nfl_doc=unpriced), NOW)["slips"] if s["sports"] == ["NHL", "NBA", "NFL"]][0]
    assert three["book_price"] is None and build.multiplied([]) is None and build.multiplied([-110, None]) is None


def test_nothing_under_the_chance_bar_and_only_games_inside_the_window():
    low = {**build.SETTINGS, "min_chance": 0.5}
    out = build.build(parts(), NOW, low)
    assert [s["kind"] for s in out["slips"]] == ["ml"] and any("under the 50% a slip needs" in n for n in out["notes"])
    late = json.loads(json.dumps(NHL))
    for g in late["games"]:
        g["start_utc"] = "2026-12-05T00:00:00Z"                                               # more than a day away: another betting day
    out = build.build(parts(nhl_doc=late), NOW)
    assert [s["sports"] for s in out["slips"] if s["kind"] == "sgp"] == [["NBA", "NFL"]]


def test_a_slip_locks_at_its_first_start(tmp_path):
    src = {}
    for name, doc in (("NBA", NBA), ("NHL", NHL), ("NFL", NFL)):
        src[name] = tmp_path / f"{name}.json"; src[name].write_text(json.dumps(doc))
    site, ledger = tmp_path / "cross.json", tmp_path / "ledger.json"
    first = build.run(NOW, src, site, ledger)
    assert [s["id"] for s in first["slips"]] == ["2026-12-03-cross-sgp-nhl-nba", "2026-12-03-cross-sgp-nhl-nba-nfl", "2026-12-03-cross-ml-nba-nhl"]
    assert json.loads(site.read_text()) == first and all("made_at" in s for s in json.loads(ledger.read_text())["slips"])
    # before anything starts, a re-run replaces the slips with the latest ones
    better = json.loads(json.dumps(NHL)); better["games"][1]["tickets"][0]["chance"] = 0.70
    src["NHL"].write_text(json.dumps(better))
    again = build.run(datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc), src, site, ledger)
    assert again["slips"][0]["parts"][0]["id"] == "y" and len(json.loads(ledger.read_text())["slips"]) == 3
    # after the first puck drop the slips stay as issued, even though the NHL game can no longer be joined
    after = build.run(datetime(2026, 12, 4, 0, 30, tzinfo=timezone.utc), src, site, ledger)
    assert [s["id"] for s in after["slips"]] == [s["id"] for s in again["slips"]] and all(s["locked"] for s in after["slips"])
    assert after["slips"][0]["parts"][0]["id"] == "y" and after["slips"][0]["made_at"] == "2026-12-03T22:00:00+00:00"
    # and the next day they are off the page but still in the private ledger
    gone = build.run(datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc), src, site, ledger)
    assert gone["slips"] == [] and len(json.loads(ledger.read_text())["slips"]) == 3
