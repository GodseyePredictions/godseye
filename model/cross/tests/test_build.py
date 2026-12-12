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


def test_cross_moneyline_joins_each_sports_best_pick_and_needs_two_sports(no_min_price):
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


def test_a_cross_sport_slip_under_the_minimum_price_is_not_issued_and_says_why(monkeypatch):
    """Owner, 4 December 2026: no slip pays less than +100 at its listed prices multiplied. The setting is off by default."""
    from cross import parlays
    assert build.SETTINGS["min_price"] is None and not build._short(-101, build.SETTINGS)
    monkeypatch.setitem(build.SETTINGS, "min_price", 100)
    monkeypatch.setattr(parlays, "MIN_PRICE", 100)
    out = build.build(parts(), NOW)                                                              # HOU -400 and WSH -375 multiply to -171
    assert not [s for s in out["slips"] if s["kind"] == "ml"]
    assert any("No cross-sport moneyline slip" in n and "-171" in n and "shorter than the +100 a slip needs" in n for n in out["notes"])
    assert out["slips"] and all(s["book_price"] is None or build.to_decimal(s["book_price"]) >= 2 for s in out["slips"])
    none = json.loads(json.dumps(NBA))
    for g in none["games"]:
        g["tickets"] = [t for t in g["tickets"] if t["type"] != "moneyline"]
    out = build.build(parts(nba_doc=none), NOW)
    assert any("only NHL has one" in n and "issued only when it pays +100 or longer" in n for n in out["notes"])
    assert not build._short(None, build.SETTINGS)                                                # no joined price: not judged, never invented
    assert build._short(-101, build.SETTINGS) and not build._short(100, build.SETTINGS)


def test_one_sport_is_not_a_cross_sport_slip_and_a_missing_price_is_not_invented():
    out = build.build(build.nhl_parts(NHL), NOW)
    assert out["slips"] == [] and any("No cross-sport multi-SGP" in n for n in out["notes"])
    unpriced = json.loads(json.dumps(NFL)); unpriced["games"][0]["sgps"][0]["listedMultiplied"] = None
    three = [s for s in build.build(parts(nfl_doc=unpriced), NOW)["slips"] if s["sports"] == ["NHL", "NBA", "NFL"]][0]
    assert three["book_price"] is None and build.multiplied([]) is None and build.multiplied([-110, None]) is None


def test_nothing_under_the_chance_bar_and_only_games_inside_the_window(no_min_price):
    low = {**build.SETTINGS, "min_chance": 0.5}
    out = build.build(parts(), NOW, low)
    assert [s["kind"] for s in out["slips"]] == ["ml"] and any("under the 50% a slip needs" in n for n in out["notes"])
    late = json.loads(json.dumps(NHL))
    for g in late["games"]:
        g["start_utc"] = "2026-12-05T00:00:00Z"                                               # more than a day away: another betting day
    out = build.build(parts(nhl_doc=late), NOW)
    assert [s["sports"] for s in out["slips"] if s["kind"] == "sgp"] == [["NBA", "NFL"]]


def test_a_slip_locks_at_its_first_start(tmp_path, no_min_price):
    src = {}
    for name, doc in (("NBA", NBA), ("NHL", NHL), ("NFL", NFL)):
        src[name] = tmp_path / f"{name}.json"; src[name].write_text(json.dumps(doc))
    site, ledger = tmp_path / "cross.json", tmp_path / "ledger.json"
    first = build.run(NOW, src, site, ledger)
    assert {"2026-12-03-cross-sgp-nhl-nba", "2026-12-03-cross-sgp-nhl-nba-nfl", "2026-12-03-cross-ml-nba-nhl"} <= {s["id"] for s in first["slips"]}
    assert json.loads(site.read_text()) == first and all("made_at" in s for s in json.loads(ledger.read_text())["slips"])
    # before anything starts, a re-run replaces the slips with the latest ones
    better = json.loads(json.dumps(NHL)); better["games"][1]["tickets"][0]["chance"] = 0.70
    src["NHL"].write_text(json.dumps(better))
    again = build.run(datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc), src, site, ledger)
    assert again["slips"][0]["parts"][0]["id"] == "y" and len(json.loads(ledger.read_text())["slips"]) == len(again["slips"])
    # after the first puck drop the slips stay as issued, even though the NHL game can no longer be joined
    after = build.run(datetime(2026, 12, 4, 0, 30, tzinfo=timezone.utc), src, site, ledger)
    assert sorted(s["id"] for s in after["slips"]) == sorted(s["id"] for s in again["slips"]) and all(s.get("locked") for s in after["slips"] if s["start_utc"] <= "2026-12-04T00:30:00+00:00")
    first_sgp = next(s for s in after["slips"] if s["kind"] == "sgp")
    assert first_sgp["parts"][0]["id"] == "y" and first_sgp["made_at"] == "2026-12-03T22:00:00+00:00"
    # and the next day they are off the page but still in the private ledger
    gone = build.run(datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc), src, site, ledger)
    assert gone["slips"] == [] and len(json.loads(ledger.read_text())["slips"]) == len(again["slips"])


def test_price_range_parlays_take_the_highest_chance_set_inside_the_range():
    from cross import parlays as P
    mk = lambda g, c, price, sport="NHL": {"sport": sport, "game": g, "game_id": g, "start_utc": "2026-12-04T00:00:00+00:00", "kind": "slip",  # noqa: E731
                                          "title": "t", "chance": c, "price": price, "books": [], "legs": []}
    parts = [mk("a", 0.60, -150), mk("a", 0.35, 180), mk("b", 0.55, -120), mk("b", 0.30, 200), mk("c", 0.9, -900)]
    f = P.search(parts, 100, 160)
    assert f and 100 <= f["book_price"] <= 160 and len({p["game_id"] for p in f["parts"]}) == len(f["parts"])   # one part per game
    from itertools import product
    brute = 0.0
    for pick in product(*[[None] + [p for p in parts if p["game_id"] == g] for g in "abc"]):
        sel = [p for p in pick if p]
        if len(sel) >= 2:
            d = 1.0
            for p in sel:
                d *= P.dec(p["price"])
            if P.dec(100) <= d <= P.dec(160):
                c = 1.0
                for p in sel:
                    c *= p["chance"]
                brute = max(brute, c)
    assert f["chance"] == round(brute, 5)                                          # the best set the range allows
    assert P.search(parts, 2000, 3000) is None or P.search(parts, 2000, 3000)["book_price"] >= 2000
    cheap = [dict(p, price=p["price"] + 0) for p in parts]
    assert P.search(cheap, 100, 160)["chance"] == f["chance"]                       # same prices, same pick
    slips, notes = P.build(parts, [], "2026-12-03")
    assert all(s["kind"].startswith("nhl-band") for s in slips) and any("No NBA parlay" in n for n in notes)
    assert all(s["chance"] >= P.MIN_CHANCE or s["lotto"] for s in slips)


def test_lines_parlay_needs_both_sports_for_the_cross_sport_one():
    from cross import parlays as P
    ln = lambda sport, g, c, price: {"sport": sport, "game": g, "game_id": g, "start_utc": "2026-12-04T00:00:00+00:00", "kind": "line",  # noqa: E731
                                     "title": f"{g} moneyline", "chance": c, "price": price, "books": ["x"], "legs": []}
    lines = [ln("NHL", "a", 0.82, -375), ln("NHL", "b", 0.81, -300), ln("NHL", "c", 0.80, -250), ln("NBA", "d", 0.78, -280), ln("NBA", "e", 0.76, -240)]
    slips, _ = P.build([], lines, "2026-12-03")
    cross = [s for s in slips if s["kind"] == "cross-lines"]
    assert len(cross) == 1 and {"NBA", "NHL"} <= {p["sport"] for p in cross[0]["parts"]} and 100 <= cross[0]["book_price"] <= 250
    slips, notes = P.build([], [l for l in lines if l["sport"] == "NHL"], "2026-12-03")
    assert not [s for s in slips if s["kind"] == "cross-lines"] and any("needs a qualifying line in both" in n for n in notes)


def test_a_slip_filled_under_relaxed_rules_is_never_a_part(tmp_path):
    """The NBA fills a size its standing rules cannot build and says so in the slip's note. Such a slip stays on its
    game's tab: it is not a game's core part and not a part of any cross-game or cross-sport slip."""
    note = "Filled on the owner's request (every game carries a 4, 6 and 8-leg): no combination cleared the standing rules, so this slip is built with leg floor 75% instead of 80%."
    site = json.loads(json.dumps(NBA))
    top = nba_ticket("f4", "props_4", 0.95, -300); top["note"] = note                 # the most likely 4-leg of the night, but filled
    six = nba_ticket("f6", "props_6", 0.45, +120, 6); six["note"] = note
    flagged = nba_ticket("f8", "props_8", 0.30, +250, 8); flagged["filled"] = True     # a plain flag works too
    site["games"][1]["tickets"] = [top, six, flagged, nba_ticket("m2", "moneyline", 0.82, -400, 1)]
    parts = build.nba_parts(site)
    assert [p["kind"] for p in parts if p["game"] == "TOR @ HOU"] == ["ml"]            # no core part: its only 4-leg is filled; the moneyline stays
    assert {p["id"] for p in parts if p["kind"] == "core"} == {"b", "d"}               # the other games' standing-rule 4-legs are untouched
    src = tmp_path / "nba.json"; src.write_text(json.dumps(site))
    nhl = tmp_path / "nhl.json"; nhl.write_text(json.dumps(NHL))
    ids = {p["id"] for p in build.all_slip_parts({"NBA": str(src), "NHL": str(nhl)})}
    assert not ids & {"f4", "f6", "f8"} and "m2" in ids and "a" in ids


def test_a_note_beside_a_locked_line_parlay_says_no_new_one():
    """Once a moneyline & spread parlay is locked it stays on the page, and the build sees only the games still open.
    The note must not then read as if the sport had no such parlay at all."""
    none = "No NBA moneyline & spread parlay: it needs a line that clears the NBA bar (75%) in two games, and only MIN moneyline (77%) does."
    size = "No 4-leg NBA moneyline & spread parlay: 3.2% is under the 5% a slip needs."
    nhl = "No NHL moneyline & spread parlay: it needs a line that clears the NHL bar in two games, and none does."
    both = "No NBA + NHL moneyline & spread parlay: it needs a line that clears the bar in each sport, and no NHL line does tonight."
    doc = lambda slips: {"slips": slips, "algo": {"NBA": {"lines_notes": [none, size]}, "NHL": {"lines_notes": [nhl]}}, "cross_lines_notes": [both]}  # noqa: E731
    out = build.say_new(doc([{"kind": "nba-lines-3", "locked": True}, {"kind": "nhl-band-180-250", "locked": True}, {"kind": "cross-lines-2"}]))
    assert out["algo"]["NBA"]["lines_notes"] == ["No new " + none[3:], size]      # a locked NBA line parlay is on the page
    assert out["algo"]["NHL"]["lines_notes"] == [nhl]                            # the NHL has none on the page: unchanged
    assert out["cross_lines_notes"] == [both]                                    # an open one is not a locked one
    out = build.say_new(doc([{"kind": "cross-lines-4", "locked": True}]))
    assert out["cross_lines_notes"] == ["No new " + both[3:]] and out["algo"]["NBA"]["lines_notes"] == [none, size]



# ---- the cross-sport lotto (owner, 3 December 2026): the NFL game's anytime TD double and the NHL's best scorer double
TD_DOUBLE = {"title": "Anytime TD double", "pick": True, "p": 0.095, "listedMultiplied": None, "relaxed": True,
             "note": "One scorer from each team. Filled on request with B, whose matchup does not clear.",
             "legs": [{"text": "A anytime TD", "p": 0.22, "listed": "DraftKings · price in app"}, {"text": "B anytime TD", "p": 0.41, "listed": "DraftKings · price in app", "fill": True}]}


def scorer(tid, chance, price, start="2026-12-04T01:00:00Z", n=2):
    return {"id": tid, "kind": tid, "title": "Anytime scorer double", "chance": chance, "book_price": price, "start_utc": start,
            "legs": [{"label": f"G{i} anytime goal scorer", "prob": 0.41, "price": 130.0, "book": "draftkings"} for i in range(n)]}


def lotto_sources(tmp_path, nfl_doc, nhl_doc):
    src = {}
    for name, doc in (("NFL", nfl_doc), ("NHL", nhl_doc)):
        src[name] = tmp_path / f"{name}.json"; src[name].write_text(json.dumps(doc))
    return src


def with_double(double=TD_DOUBLE):
    doc = json.loads(json.dumps(NFL)); doc["games"][0]["atd"] = {"double": double}
    return doc


def test_the_lotto_joins_the_td_double_with_the_most_likely_scorer_double(tmp_path):
    nhl_doc = {**NHL, "multi": [scorer("sc2-1-2", 0.16, 400), scorer("sc2-1-3", 0.17, 330), scorer("sc3-1-2-3", 0.07, 900, n=3)]}
    lot, notes = build.lotto(lotto_sources(tmp_path, with_double(), nhl_doc), NOW)
    assert notes == [] and lot["kind"] == "lotto" and lot["lotto"] is True and lot["sports"] == ["NFL", "NHL"]
    assert [p["id"] for p in lot["parts"]] == ["2026_13_KC_LA-td2", "sc2-1-3"]
    assert lot["chance"] == pytest.approx(0.095 * 0.17, abs=1e-5) and lot["chance"] < build.SETTINGS["min_chance"]
    assert lot["book_price"] is None                       # the NFL legs carry no listed price, so none is made up
    assert "Filled on request with B" in lot["note"] and lot["start_utc"] == "2026-12-04T01:00:00+00:00"


def test_no_nfl_game_means_no_lotto_and_nothing_is_said(tmp_path):
    nhl_doc = {**NHL, "multi": [scorer("sc2-1-3", 0.17, 330)]}
    assert build.lotto(lotto_sources(tmp_path, {"games": []}, nhl_doc), NOW) == (None, [])
    started = datetime(2026, 12, 4, 2, 0, tzinfo=timezone.utc)          # after the 8:15 pm ET kick-off
    assert build.lotto(lotto_sources(tmp_path, with_double(), nhl_doc), started) == (None, [])


def test_the_lotto_says_which_part_is_missing(tmp_path):
    nhl_doc = {**NHL, "multi": [scorer("sc2-1-3", 0.17, 330)]}
    lot, notes = build.lotto(lotto_sources(tmp_path, NFL, nhl_doc), NOW)
    assert lot is None and "the NFL game has no anytime TD double" in notes[0]
    lot, notes = build.lotto(lotto_sources(tmp_path, with_double(), {**NHL, "multi": [scorer("sc3-1-2-3", 0.07, 900, n=3)]}), NOW)
    assert lot is None and "the NHL has no anytime scorer double" in notes[0]


def test_a_run_issues_the_lotto_under_the_bar_and_locks_it(tmp_path, monkeypatch):
    src = {"NBA": tmp_path / "none.json", **lotto_sources(tmp_path, with_double(), {**NHL, "multi": [scorer("sc2-1-3", 0.17, 330)]})}
    site, ledger = tmp_path / "cross.json", tmp_path / "ledger.json"
    monkeypatch.setenv("CROSS_LOTTO", "1")
    out = build.run(NOW, src, site, ledger)
    monkeypatch.delenv("CROSS_LOTTO")
    lot = [s for s in out["slips"] if s["kind"] == "lotto"]
    assert len(lot) == 1 and lot[0]["id"] == "2026-12-03-cross-lotto-nfl-nhl" and out["slips"][-1]["kind"] == "lotto"
    # a relaxed NFL slip is never a part of the standing cross-sport slips
    relaxed = with_double(); relaxed["games"][0]["sgps"][0]["relaxed"] = True
    assert build.nfl_parts(relaxed) == []
    after = build.run(datetime(2026, 12, 4, 1, 30, tzinfo=timezone.utc), src, site, ledger)
    assert [s["id"] for s in after["slips"] if s["kind"] == "lotto"] == ["2026-12-03-cross-lotto-nfl-nhl"] and after["slips"][-1]["locked"]



def test_the_lotto_is_built_on_request_and_then_kept_until_it_locks(tmp_path, monkeypatch):
    monkeypatch.delenv("CROSS_LOTTO", raising=False)
    src = {"NBA": tmp_path / "none.json", **lotto_sources(tmp_path, with_double(), {**NHL, "multi": [scorer("sc2-1-3", 0.17, 330)]})}
    site, ledger = tmp_path / "cross.json", tmp_path / "ledger.json"
    lottos = lambda out: [s for s in out["slips"] if s["kind"] == "lotto"]  # noqa: E731
    assert lottos(build.run(NOW, src, site, ledger)) == []                 # not asked for: an NFL day alone issues none
    monkeypatch.setenv("CROSS_LOTTO", "1")
    assert len(lottos(build.run(NOW, src, site, ledger))) == 1
    monkeypatch.delenv("CROSS_LOTTO")
    # a later run without the flag (another session's) rebuilds it on the parts as they now stand
    src["NHL"].write_text(json.dumps({**NHL, "multi": [scorer("sc2-1-4", 0.18, 320)]}))
    later = lottos(build.run(datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc), src, site, ledger))
    assert len(later) == 1 and later[0]["parts"][1]["id"] == "sc2-1-4" and not later[0].get("locked")


def test_a_sports_parlay_that_locked_is_refilled_from_the_games_still_to_start():
    """Owner, 12 December 2026: "update the 1:30 NHL Parlay sections". The morning games' NHL parlays locked, and the
    afternoon games got none of those kinds. A sport's own parlays are now issued again from the open games, beside the
    locked ones; the cross-sport slips and the lotto keep one a kind a day."""
    now = datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)
    mk = lambda kind, start, sports=("NHL",), title="t": {"id": f"2026-12-12-{kind}", "kind": kind, "title": title, "date": "2026-12-12",  # noqa: E731
                                                          "sports": list(sports), "chance": 0.1, "start_utc": start}
    morning, later = "2026-12-12T18:00:00+00:00", "2026-12-12T20:30:00+00:00"
    ledger = {"slips": [mk("nhl-band-600-1000", morning), mk("nhl-tier-all-600", morning), mk("sgp", morning, ("NBA", "NHL")),
                        mk("lotto", morning, ("NFL", "NHL"))]}
    new = {"slips": [mk("nhl-band-600-1000", later, title="NHL parlay · +600 to +1000"), mk("nhl-tier-all-600", later),
                     mk("nhl-tier-late-600", later), mk("sgp", later, ("NBA", "NHL")), mk("lotto", later, ("NFL", "NHL"))], "notes": []}
    out = build.merge_locked(new, ledger, now)
    ids = sorted(s["id"] for s in out["slips"])
    assert ids == sorted(["2026-12-12-nhl-band-600-1000", "2026-12-12-nhl-band-600-1000-r2", "2026-12-12-nhl-tier-all-600",
                          "2026-12-12-nhl-tier-all-600-r2", "2026-12-12-nhl-tier-late-600", "2026-12-12-sgp", "2026-12-12-lotto"])
    refill = next(s for s in out["slips"] if s["id"].endswith("band-600-1000-r2"))
    assert refill["kind"] == "nhl-band-600-1000" and refill["refill_of"] == "2026-12-12-nhl-band-600-1000" and not refill.get("locked")
    assert refill["title"] == "NHL parlay · +600 to +1000 · games still to start"
    assert all(s.get("locked") for s in out["slips"] if s["start_utc"] == morning)                       # the locked ones stay as issued
    # the refill is replaced run by run, and a third is numbered after the second locks
    again = build.merge_locked(new, ledger, now)
    assert sum(s["id"].endswith("-r2") for s in again["slips"]) == 2 and sum(s["id"].endswith("-r2") for s in ledger["slips"]) == 2
    lotto = {"slips": [{**mk("nhl-band-1200+", later), "lotto": True, "chance": 0.03}], "notes": []}
    assert not [s for s in build.merge_locked(lotto, {"slips": [mk("nhl-band-1200+", morning)]}, now)["slips"] if not s.get("locked")]  # no second lotto
    night = {"slips": [mk("nhl-band-600-1000", "2026-12-13T02:00:00+00:00")], "notes": []}
    out = build.merge_locked(night, ledger, datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc))
    assert "2026-12-12-nhl-band-600-1000-r3" in {s["id"] for s in out["slips"]}


def test_a_band_note_beside_a_locked_band_parlay_says_no_new_one():
    note = "No NHL parlay at +300 to +500: no set of tonight's NHL slips and lines from different games lands there."
    doc = {"slips": [{"kind": "nhl-band-300-500", "locked": True}], "notes": [note], "algo": {"NBA": {"lines_notes": []}, "NHL": {"lines_notes": []}},
           "cross_lines_notes": []}
    assert build.say_new(doc)["notes"] == ["No new " + note[3:]]
