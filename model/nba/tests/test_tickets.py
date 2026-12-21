import json
import sqlite3

import numpy as np
import pandas as pd

from common import tickets as tk
from nba import grading, ledger, sgp
from nba.config import CONFIG as LIVE_CONFIG

# the standing rules without the day's price range limit; the limit has its own test against the live config
CONFIG = {**LIVE_CONFIG, "slip_min_price": None}
from nba.store import SCHEMA, upsert

N = 4000


def leg(pid, market, p, price=-250, seed=0, kind="prop", **kw):
    rng = np.random.default_rng(seed)
    base = {"id": f"{pid}|{market}|{seed}", "kind": kind, "player_id": pid, "team_id": "T", "market": market, "line": 9.5, "side": "over",
            "p": p, "price": price, "hits": rng.random(N) < p, "active": None, "gate_ok": True, "eligible_player": True,
            "starter": True, "rung_rank": 1, "flagged_game": False, "p_blowout": p, "p_close": p, "script": None,
            "label": f"P{pid} 10+ {market}", "book": "bet365", "price_seen_at": "t", "reason": "r"}
    base.update(kw)
    return base


def test_every_rule_for_a_same_game_parlay_leg():
    ok = lambda l, **k: sgp.sgp_eligible(l, CONFIG, **k)
    assert ok(leg("a", "pts", 0.81))[0]
    assert ok(leg("a", "pts", 0.79))[1].endswith("under the floor")                # 80% floor (owner, 1 December)
    assert ok(leg("a", "pts", 0.76))[1].endswith("under the floor")
    assert ok(leg("a", "pts", 0.8, eligible_player=False))[1] == "player not confirmed in"
    assert ok(leg("a", "pts", 0.8, gate_ok=False))[1] == "fails the shooting gate"
    assert ok(leg("a", "pts", 0.8, price=None))[1] == "no book price"
    assert ok(leg("a", "dd", 0.9, kind="dd"))[1] == "not a props-ticket market"            # never mixed into props tickets
    assert ok(leg("a", "pts", 0.8, flagged_game=True, p_blowout=0.6))[1] == "under the floor inside blowout simulations"
    assert ok(leg("a", "pts", 0.8, flagged_game=True, rung_rank=3))[1] == "starter's upper rung in a blowout-flagged game"
    assert ok(leg("a", "pts", 0.8, flagged_game=True, rung_rank=3, starter=False))[0]


def test_ticket_uses_joint_probability_and_limits():
    shared = np.random.default_rng(1).random(N) < 0.8
    pool = [leg("a", "pts", 0.8, hits=shared), leg("b", "fg3m", 0.8, hits=shared), leg("c", "ast", 0.8, hits=shared),
            leg("d", "pts", 0.8, hits=shared), leg("e", "fg3m", 0.75, seed=5), leg("a", "fg3m", 0.75, seed=6), leg("a", "ast", 0.75, seed=7)]
    t = tk.best_ticket(pool, 4, CONFIG)
    assert abs(t["joint"] - np.logical_and.reduce([l["hits"] for l in t["legs"]]).mean()) < 1e-12
    assert t["joint"] > 0.8 ** 4 + 0.1                                    # correlated legs: far above the naive product
    per = pd.Series([l["player_id"] for l in t["legs"]]).value_counts()
    assert per.max() <= CONFIG["max_legs_per_player"]
    assert t["price_is_estimate"] is True and t["ev"] is not None


def test_combo_is_not_stacked_with_its_own_component():
    pool = [leg("a", "pra", 0.8, seed=1), leg("a", "pts", 0.8, seed=2), leg("b", "fg3m", 0.8, seed=3), leg("c", "ast", 0.8, seed=4),
            leg("d", "fg3m", 0.8, seed=5)]
    assert not tk.allowed([pool[0], pool[1], pool[2], pool[3]], CONFIG)
    assert tk.allowed([pool[0], pool[2], pool[3], pool[4]], CONFIG)
    assert not tk.allowed([leg("a", "pts", 0.8, seed=1), leg("a", "pts", 0.9, seed=2, line=7.5)], CONFIG)   # two rungs of one market


def test_no_bet_is_a_valid_result():
    weak = [leg(x, "pts", 0.72, seed=i) for i, x in enumerate("abcdef")]
    assert tk.best_ticket(weak, 6, CONFIG) is None                         # six independent 72% legs cannot clear the joint minimum
    card = {"scripts": [], "matchup": "A @ B"}
    built = sgp.build_tickets(weak[:3], None, card, CONFIG)
    assert built["tickets"] == [] and any("no bet" in n for n in built["notes"])
    assert any("no game leg" in n or "props_4" in n for n in built["notes"])


def test_double_double_ticket_is_separate_and_singles_are_edges_only():
    legs = [leg(x, "pts", 0.8, seed=i) for i, x in enumerate("abcd")] + [leg("a", "dd", 0.82, kind="dd", price=-300, seed=9),
                                                                         leg("b", "pts", 0.45, price=150, seed=10, line=29.5)]
    built = sgp.build_tickets(legs, None, {"scripts": [], "matchup": "A @ B"}, dict(CONFIG, sgp_sizes=[4], singles_enabled=True))
    types = {t["type"]: t for t in built["tickets"]}
    assert set(types) == {"props_4", "double_double"}
    assert all(l["kind"] == "prop" for l in types["props_4"]["legs"]) and [l["market"] for l in types["double_double"]["legs"]] == ["dd"]
    assert [s["market"] for s in built["singles"]] == ["pts"] and built["singles"][0]["p"] < CONFIG["sgp_leg_floor"]
    assert 0 < built["singles"][0]["kelly_stake"] <= CONFIG["kelly_cap"]


def test_placed_ticket_is_timestamped_and_locked():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA)
    ledger.init(con)
    upsert(con, "nba_tickets", [{"ticket_id": "t1", "run_id": "r", "run_at": "x", "game_id": "g", "type": "props_4", "leg_ids": "[]",
                                 "slip_json": "[]", "joint_prob": 0.4, "book_price": 200, "price_is_estimate": 1, "fair_price": 150,
                                 "ev": 0.2, "status": "proposed", "placed_at": None, "stake": None, "locked": 0}])
    assert ledger.place(con, "t1", stake=10, book_price=180)["ok"]
    row = con.execute("SELECT status, locked, placed_at, book_price, price_is_estimate FROM nba_tickets").fetchone()
    assert row[0] == "placed" and row[1] == 1 and row[2] and row[3] == 180 and row[4] == 0
    assert not ledger.place(con, "t1")["ok"]                                # cannot be placed (or re-priced) twice
    assert ledger.supersede(con, "g") == 0                                  # a re-run never touches a placed ticket


def test_grading_results_and_cause_tags():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA)
    ledger.init(con)
    game = {"game_id": "g", "season": 2027, "date_et": "2026-11-10", "tip_utc": "2026-11-11T00:00:00+00:00", "known_at": "2026-11-11T02:30:00+00:00",
            "home_id": "H", "away_id": "A", "home": "NY", "away": "MIL", "venue": "", "neutral": 0, "completed": 1, "home_pts": 120,
            "away_pts": 100, "periods": 4, "hq1": 30, "hq2": 30, "hq3": 30, "hq4": 30, "aq1": 25, "aq2": 25, "aq3": 20, "aq4": 30,
            "max_lead_2h_home": 24, "max_lead_2h_away": 0, "close_last5": 0}
    upsert(con, "games", [game])
    box = lambda pid, **k: {"game_id": "g", "team_id": "H", "player_id": pid, "name": pid, "min": 34, "pts": 20, "reb": 5, "ast": 5,
                            "fg3m": 2, "stl": 1, "blk": 0, "fga": 16, "fgm": 7, "known_at": "x", **k}
    upsert(con, "player_games", [box("hit"), box("blow", min=24, pts=12), box("hurt", min=6, pts=2), box("cold", pts=11, fga=18, fgm=4),
                                 box("dnp", min=0, pts=0)])
    P = lambda pid, **k: {"run_id": "r", "run_at": "x", "game_id": "g", "player_id": pid, "name": pid, "min_mean": 34.0, "min_p10": 28.0,
                          "pts": 20.0, "exp_fg_pct": 0.47, **k}
    upsert(con, "nba_projections", [P(x) for x in ("hit", "blow", "hurt", "cold", "dnp")])
    L = lambda pid, **k: {"leg_id": pid, "run_id": "r", "run_at": "x", "game_id": "g", "kind": "prop", "player_id": pid, "team_id": "H",
                          "label": f"{pid} 15+ Points", "market": "pts", "line": 14.5, "side": "over", "model_prob": 0.75,
                          "sgp_eligible": 1, "gate_ok": 1, **k}
    upsert(con, "nba_legs", [L(x) for x in ("hit", "blow", "hurt", "cold", "dnp")] +
           [{**L("ml"), "kind": "game", "player_id": None, "market": "ml", "line": 0.0, "side": "team", "label": "NY Money Line"}])
    T = lambda tid, ids: {"ticket_id": tid, "run_id": "r", "run_at": "x", "game_id": "g", "type": "props_4", "leg_ids": json.dumps(ids),
                          "slip_json": json.dumps([{"description": i} for i in ids]), "joint_prob": 0.5, "status": "proposed", "locked": 0}
    upsert(con, "nba_tickets", [T("won", ["hit", "ml", "dnp"]), T("lost", ["hit", "blow", "hurt", "cold"]), T("void", ["dnp"])])
    card = grading.grade_date(con, "2026-11-10")
    res = dict(con.execute("SELECT leg_id, result FROM nba_legs").fetchall())
    assert res == {"hit": "won", "blow": "lost", "hurt": "lost", "cold": "lost", "dnp": "void", "ml": "won"}
    tr = {r[0]: (r[1], json.loads(r[2])) for r in con.execute("SELECT ticket_id, result, miss_causes FROM nba_tickets")}
    assert tr["won"][0] == "won" and tr["void"][0] == "void" and tr["lost"][0] == "lost"
    assert tr["lost"][1] == ["blowout", "injury in game", "shooting variance"]
    assert card["eligible_legs"]["n"] == 5 and card["eligible_legs"]["hit"] == 2 and "REPORT CARD" in card["text"]


def test_four_leg_slip_uses_four_players_and_rebounds_need_the_higher_floor():
    pool = [leg("a", "pts", 0.85, seed=1), leg("a", "ast", 0.84, seed=2), leg("b", "pts", 0.8, seed=3),
            leg("c", "pts", 0.8, seed=4), leg("d", "ast", 0.78, seed=5), leg("e", "fg3m", 0.76, seed=6)]
    cfg = {**CONFIG, "ticket_min_joint": {4: 0.0, 6: 0.0, 8: 0.0}}
    four = tk.best_ticket(pool, 4, cfg, require_price=False)
    assert len({l["player_id"] for l in four["legs"]}) == 4
    assert tk.allowed([pool[0], pool[1]], cfg, size=6) and not tk.allowed([pool[0], pool[1]], cfg, size=4)
    assert not sgp.sgp_eligible(leg("a", "reb", 0.79))[0] and sgp.sgp_eligible(leg("a", "reb", 0.81))[0]
    low = dict(CONFIG, sgp_leg_floor=0.70)                      # a market floor still applies above a lower general floor
    assert sgp.sgp_eligible(leg("a", "pts", 0.74), low)[0] and not sgp.sgp_eligible(leg("a", "reb", 0.74), low)[0]


def test_rebound_cap_and_second_four_leg_slip():
    reb = [leg(p, "reb", 0.85, seed=i) for i, p in enumerate("abcd")]
    assert not tk.allowed([reb[0]], CONFIG, size=4)                         # no rebound leg on a 4-leg slip
    assert tk.allowed([reb[0]], CONFIG, size=6) and not tk.allowed([reb[0], reb[1]], CONFIG, size=6)   # one at most elsewhere
    pool = [leg(p, m, 0.8 + i / 200, seed=10 + i, team_id="HA"[i % 2]) for i, (p, m) in enumerate(
        [("a", "pts"), ("b", "pts"), ("c", "ast"), ("d", "fg3m"), ("e", "pts"), ("f", "ast"), ("g", "fg3m"), ("h", "pts")])]
    cfg = dict(CONFIG, ticket_min_joint={4: 0.0, 5: 0.0, 6: 0.0})

    class S:
        game_id = "g"
    built = sgp.build_tickets(pool, S(), {"scripts": []}, cfg, require_price=True)
    by = {t["type"]: t for t in built["tickets"]}
    assert {"props_4", "props_4b", "props_6"} <= set(by)                         # (the 8-leg returned on 2 December; tested below)
    a, b = ({l["player_id"] for l in by[k]["legs"]} for k in ("props_4", "props_4b"))
    assert len(a) == 4 and len(b) == 4 and not (a & b)                      # two independent slips
    assert all(l["market"] != "reb" for k in ("props_4", "props_4b") for l in by[k]["legs"])


def test_calibration_shift_is_fitted_shrunk_and_point_in_time():
    import sqlite3
    import numpy as np
    from nba import calibrate, ledger
    con = sqlite3.connect(":memory:")
    ledger.init(con)
    rng = np.random.default_rng(0)
    rows = []
    for i in range(400):                                  # forecasts of 75% that really hit 85%
        rows.append(("l%d" % i, "r1", "2026-01-01T00:00:00", "g%d" % (i % 40), "prop", "p%d" % i, "pts", "over", 0.75,
                     "won" if rng.random() < 0.85 else "lost", "2026-01-02T09:00:00"))
    con.executemany("INSERT INTO nba_legs (leg_id, run_id, run_at, game_id, kind, player_id, market, side, model_prob, result, graded_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    allcfg = dict(CONFIG, cal_fit_on="all_legs")                 # the mechanics; the slip-legs filter is tested below
    cal = calibrate.fit(con, allcfg)
    c = cal["pts"]
    assert 0 < c["shift"] < c["measured"] and c["shift"] <= CONFIG["cal_max_shift"]          # shrunk and capped
    assert 0.75 < calibrate.apply(0.75, c["shift"]) < 0.85
    assert calibrate.fit(con, allcfg, before="2026-01-02T00:00:00") == {}                    # nothing graded yet at that time
    # owner, 1 December: by default only legs that made an issued slip are fitted; here no slip was issued, so nothing moves
    assert calibrate.fit(con, CONFIG) == {}
    con.execute("INSERT INTO nba_tickets (ticket_id, run_id, run_at, game_id, type, leg_ids, status) VALUES (?,?,?,?,?,?,?)",
                ["t1", "r1", "2026-01-01T00:00:00", "g0", "props_4", json.dumps([f"l{i}" for i in range(200)]), "proposed"])
    slip = calibrate.fit(con, CONFIG)["pts"]
    assert slip["legs"] == 200 and 0 < slip["shift"] <= CONFIG["cal_max_shift"]
    assert calibrate.apply(0.75, 0.0) == 0.75 and "reb" not in cal


def test_all_games_slip_takes_one_ticket_from_every_game():
    from nba import run_slate
    def t(j, d):
        return {"joint": j, "decimal": d, "legs": [leg("a", "pts", 0.8, seed=i) for i in range(4)]}
    per = {g: {"matchup": g, 4: t(0.4, 3.0), 5: t(0.3, 4.0)} for g in ("g1", "g2", "g3", "g4")}
    on = dict(CONFIG, multi_all_games_legs=4)
    assert run_slate.multi_game_slips(per, CONFIG) == []                                       # 12/15-prop and all-games slips stopped (1 Dec)
    old = dict(CONFIG, multi_legs_per_game=[4, 5])
    on = dict(old, multi_all_games_legs=4)
    assert "multi_all" not in {s["type"] for s in run_slate.multi_game_slips(per, old)}        # off unless asked for
    slips = {s["type"]: s for s in run_slate.multi_game_slips(per, on)}
    big = slips["multi_all"]
    assert big["n_legs"] == 16 and len(big["parts"]) == 4 and abs(big["joint"] - 0.4 ** 4) < 1e-12
    assert "multi_12" in slips and len(slips["multi_12"]["parts"]) == 3
    three = {s["type"] for s in run_slate.multi_game_slips({g: per[g] for g in ("g1", "g2", "g3")}, on)}
    assert "multi_all" not in three                      # with three games it would repeat the 12-prop slip


def test_results_are_kept_off_the_site_file(tmp_path, monkeypatch):
    from nba import run_slate
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA)
    ledger.init(con)
    monkeypatch.setattr(run_slate, "OUT", tmp_path)
    monkeypatch.setattr(run_slate, "HERE", tmp_path)
    (tmp_path / "data").mkdir()
    run_slate.write_track_file(con, dict(CONFIG, site_show_results=False))
    public = json.loads((tmp_path / "nba_track.json").read_text())
    assert public["slates"] == [] and public["totals"] == {}
    assert (tmp_path / "data" / "nba_track_private.json").exists()


def test_book_gap_guard_is_off_by_default_and_still_works_when_set():
    # odds never make a pick (owner, 25 November): by default a leg is never dropped because of its price
    assert sgp.sgp_eligible(leg("a", "ast", 0.81, price=117))[0]
    old = dict(CONFIG, max_model_edge_vs_book=0.15)
    ok, why = sgp.sgp_eligible(leg("a", "ast", 0.81, price=117), old)       # book implies 46%
    assert not ok and "above the book" in why
    assert sgp.sgp_eligible(leg("a", "ast", 0.82, price=-250), old)[0]      # book implies 71%: a normal gap


def test_matchup_mark_weak_off_neutral_floor_strong_one_rung_up():
    import numpy as np
    row = {"items": [("ast", "opp_position", np.log(1.08)), ("reb", "opp_position", np.log(0.90)), ("ast", "form", np.log(1.5))]}
    assert sgp.matchup_mark(row, "ast")[0] == "strong"                       # last-5 form is not a matchup item
    assert sgp.matchup_mark(row, "reb")[0] == "weak"
    assert sgp.matchup_mark(row, "fg3m")[0] == "neutral"
    weak = dict(leg("a", "reb", 0.90), matchup="weak")
    assert not sgp.sgp_eligible(weak)[0] and "weak matchup" in sgp.sgp_eligible(weak)[1]
    cfg = dict(CONFIG, strong_rung_prob=0.70)
    lo, hi = dict(leg("b", "ast", 0.85), line=3.5, matchup="strong"), dict(leg("b", "ast", 0.72), line=5.5, matchup="strong")
    assert sgp.sgp_eligible(hi, cfg)[0] and not sgp.sgp_eligible(hi)[0]    # 72% clears a 70% strong bar, not the default 75%
    assert [l["line"] for l in sgp.floor_rungs([lo, hi], cfg)] == [5.5]     # strong: one rung above the floor rung
    n_lo, n_hi = dict(lo, matchup="neutral"), dict(hi, matchup="neutral")
    assert [l["line"] for l in sgp.floor_rungs([n_lo, n_hi], cfg)] == [3.5] # neutral: the floor rung


def test_cashed_showcase_lists_winners_with_example_stakes_and_the_full_count():
    from nba import run_slate
    leg_ = {"label": "A 10+ Points", "p": 0.8, "price": -300.0, "result": "won", "actual": 14.0}
    track = {"made_at": "t", "slates": [{"date": "2026-11-11", "tickets": [
        {"id": "w1", "game": "X @ Y", "type": "props_6", "result": "won", "joint": 0.3, "price": 400.0, "n": 6, "legs": [leg_]},
        {"id": "w2", "game": "X @ Y", "type": "props_4", "result": "won", "joint": 0.4, "price": 150.0, "n": 4, "legs": [leg_]},
        {"id": "l1", "game": "X @ Y", "type": "props_4b", "result": "lost", "joint": 0.4, "price": 120.0, "n": 4, "legs": [leg_]},
        {"id": "p1", "game": "X @ Y", "type": "props_4", "result": "pending", "joint": 0.4, "price": 120.0, "n": 4, "legs": [leg_]}]}]}
    c = run_slate.cashed_showcase(track, CONFIG)
    assert c["issued"] == 3 and c["cashed"] == 2 and [s["id"] for s in c["slips"]] == ["w1", "w2"]      # losers are counted, not listed
    long_, short = c["slips"]
    assert long_["stake"] == CONFIG["cashed_stake_long"] and abs(long_["returned"] - 250.0) < 1e-9
    assert short["stake"] == CONFIG["cashed_stake_short"] and abs(short["profit"] - 127.5) < 1e-9
    assert c["nights"] == [{"date": "2026-11-11", "issued": 3, "cashed": 2}]
    assert c["all_staked"] == 50 + 85 + 85 and abs(c["all_net"] - (250.0 + 212.5 - 220)) < 1e-9          # losers' stakes count against the total


def test_band_slips_land_in_their_price_band_and_a_band_out_of_reach_is_a_note():
    import numpy as np
    from nba import bands
    rng = np.random.default_rng(3)

    def leg_(i, p, price):
        return {"kind": "prop", "player_id": f"p{i}", "team_id": str(i % 2), "starter": True, "gate_ok": True, "eligible_player": True, "rung_rank": 1,
                "market": "pts", "line": 9.5, "side": "over", "p": p, "p_blowout": p, "p_close": p, "price": price, "hits": rng.random(4000) < p,
                "active": None, "script": None, "flagged_game": False, "label": f"P{i} 10+ Points", "id": f"g|pts|p{i}|over|9.5"}
    legs = [leg_(i, 0.80, -300.0) for i in range(8)] + [leg_(8, 0.60, 110.0)]            # the last leg is under the floor
    cfg = {**CONFIG, "price_band_slips": [{"key": "a", "min_price": 301, "max_price": 500}, {"key": "b", "min_price": 2000, "max_price": 3000}]}
    out, notes = bands.band_tickets(legs, cfg)
    assert [t["type"] for t in out] == ["a"] and len(out[0]["legs"]) == 6 and 301 <= out[0]["book_price"] <= 500
    assert all(l["p"] >= CONFIG["sgp_leg_floor"] for l in out[0]["legs"])
    assert len(notes) == 1 and notes[0].startswith("b: no bet")
    # the lotto slip joins each game's longest band slip; its chance is the product of the games' counted chances
    lot = bands.lotto({"g1": ("A @ B", out), "g2": ("C @ D", out)}, cfg)
    assert lot["n_legs"] == 12 and abs(lot["joint"] - out[0]["joint"] ** 2) < 1e-12
    assert bands.lotto({"g1": ("A @ B", out), "g2": ("C @ D", [])}, {**cfg, "lotto_games": 2}) is None   # too few games with a band slip
    big = {f"g{i}": (f"T{i} @ U{i}", out) for i in range(9)}
    assert bands.lotto(big, cfg)["n_legs"] == 6 * cfg["lotto_games"]                        # a 9-game slate still makes a 3-game lotto


def test_value_locks_keep_the_price_range_and_the_parlay_takes_one_leg_per_player():
    import numpy as np
    from nba import bands
    hits = np.ones(100, dtype=bool)

    def leg_(pid, market, p, price):
        return {"kind": "prop", "player_id": pid, "team_id": "1", "starter": True, "gate_ok": True, "eligible_player": True, "rung_rank": 1,
                "market": market, "line": 2.5, "side": "over", "p": p, "p_blowout": p, "p_close": p, "price": price, "hits": hits,
                "active": None, "script": None, "flagged_game": False, "label": f"{pid} {market}", "id": f"g|{market}|{pid}|over|2.5"}
    legs = [leg_("a", "pts", 0.85, -290.0), leg_("a", "reb", 0.84, -250.0), leg_("b", "reb", 0.83, -240.0), leg_("c", "reb", 0.82, -230.0),
            leg_("d", "pts", 0.90, -900.0), leg_("e", "pts", 0.78, -150.0)]
    v = bands.value_locks(legs, CONFIG)
    assert [l["player_id"] for l in v] == ["a", "a", "b", "c"]                            # -900 is outside the range; 70% is under the floor
    par = bands.value_parlay({"g1": ("A @ B", v), "g2": ("C @ D", [leg_("x", "ast", 0.81, -200.0), leg_("y", "pts", 0.81, -210.0)])},
                             {**CONFIG, "value_parlay_legs": 4, "value_parlay_min_legs": 4})
    picked = [l["label"] for p in par["parts"] for l in p["legs"]]
    assert picked == ["a pts", "b reb", "x ast", "y pts"]                                 # one leg per player, one rebound leg per game


def test_big_slip_guards_team_cap_blowout_sims_and_bench_points():
    six = dict(CONFIG)
    legs4 = [leg(p, "ast", 0.8, seed=i, team_id="H") for i, p in enumerate("abcd")]
    assert not tk.allowed(legs4, six, size=6) and tk.allowed(legs4[:3], six, size=6)      # at most 3 legs from one team on a 6-leg
    assert tk.allowed(legs4, dict(six, max_legs_per_team_by_size={}), size=6)
    ok = lambda **k: sgp.big_slip_ok(leg("a", k.pop("m", "pts"), 0.8, **k))[0]
    assert ok(game_blowout_prob=0.5, p_blowout=0.82, min_mean=30)
    assert not ok(game_blowout_prob=0.5, p_blowout=0.70, min_mean=30)                    # under its floor in the blowout sims
    assert ok(game_blowout_prob=0.3, p_blowout=0.70, min_mean=30)                        # not a likely blowout: no check
    assert not ok(game_blowout_prob=0.3, min_mean=22) and ok(m="ast", game_blowout_prob=0.3, min_mean=22)   # bench points leg


def test_matchup_mark_counts_game_pace():
    import numpy as np
    row = {"items": [("ast", "opp_position", np.log(1.01))]}
    assert sgp.matchup_mark(row, "ast")[0] == "neutral"
    assert sgp.matchup_mark(row, "ast", pace=1.03)[0] == "strong"                         # 1% opponent plus 3% more possessions
    assert sgp.matchup_mark(row, "ast", dict(CONFIG, matchup_pace=False), pace=1.03)[0] == "neutral"


def test_script_bias_learns_from_low_scoring_nights_and_is_logged():
    import json
    import sqlite3
    from nba import calibrate
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE games (game_id TEXT, date_et TEXT, home_pts REAL, away_pts REAL)")
    con.execute("CREATE TABLE nba_game_cards (run_id TEXT, game_id TEXT, run_at TEXT, card_json TEXT)")
    con.execute("CREATE TABLE nba_tickets (run_id TEXT, leg_ids TEXT, status TEXT)")
    con.execute("CREATE TABLE nba_legs (run_id TEXT, run_at TEXT, game_id TEXT, leg_id TEXT, player_id TEXT, market TEXT, side TEXT, kind TEXT, "
                "model_prob REAL, model_prob_raw REAL, result TEXT, graded_at TEXT)")
    for i in range(40):                                    # every game finished 10 points under the model and 2 points better at home
        con.execute("INSERT INTO games VALUES (?,?,?,?)", [f"g{i}", f"2026-11-{1 + i % 27:02d}", 106.0, 104.0])
        con.execute("INSERT INTO nba_game_cards VALUES (?,?,?,?)", ["r", f"g{i}", "2026-11-01T00:00",
                    json.dumps({"total": {"ours": 220.0}, "margin_home": {"ours": 0.0}})])
    sb = calibrate.script_bias(con, CONFIG)
    k = 40 / (40 + CONFIG["script_bias_shrink_n"])
    assert sb["games"] == 40 and abs(sb["total"] - max(-10 * k, -CONFIG["script_bias_cap_total"])) < 1e-9
    assert abs(sb["margin"] - min(2 * k, CONFIG["script_bias_cap_margin"])) < 1e-9
    assert calibrate.script_bias(con, CONFIG, before="2026-10-01") == {}                 # point in time: nothing graded before
    assert calibrate.script_bias(con, dict(CONFIG, script_bias_on=False)) == {}
    upd = calibrate.log_update(con, "2026-11-27", CONFIG)
    row = con.execute("SELECT slate_date, script_json FROM nba_learning").fetchone()
    assert row[0] == "2026-11-27" and json.loads(row[1])["total"] == upd["script"]["total"]


def test_star_slips_carry_each_star_whose_leg_clears_and_say_why_a_star_is_left_off():
    from nba import bands
    mk = lambda pid, team, m, p, i, **k: leg(pid, m, p, seed=40 + i, team_id=team, game_blowout_prob=0.2, min_mean=34, **k)
    legs = [mk("s1", "H", "pts", 0.82, 0), mk("s2", "A", "ast", 0.60, 1)]                       # away star under the floor
    legs += [mk(f"h{i}", "H", ["ast", "fg3m", "pts"][i % 3], 0.90, 2 + i) for i in range(5)]
    legs += [mk(f"a{i}", "A", ["ast", "fg3m", "pts"][i % 3], 0.90, 9 + i) for i in range(5)]
    cfg = dict(CONFIG, ticket_min_joint={6: 0.0, 8: 0.0})
    out, notes = bands.star_tickets(legs, None, cfg, star_map={"H": ("s1", "Home Star"), "A": ("s2", "Away Star")})
    by = {t["type"]: t for t in out}
    assert set(by) == {"star_6", "star_8"}
    for t in out:
        ids = [l["player_id"] for l in t["legs"]]
        assert "s1" in ids and "s2" not in ids                                                 # the star is carried even though weaker
        teams = [l["team_id"] for l in t["legs"]]
        assert max(teams.count("H"), teams.count("A")) <= (3 if len(ids) == 6 else 4)          # balanced sides
    assert any(n.startswith("Away Star (star) left off") and "under the floor" in n for n in notes)


def test_core_card_settings_owner_1_december():
    assert CONFIG["sgp_leg_floor"] == 0.80 and CONFIG["sgp_leg_floor_by_market"]["reb"] == 0.80 and CONFIG["strong_rung_prob"] == 0.75   # owner, 4 December: strong legs step up again
    assert [b["key"] for b in CONFIG["price_band_slips"]] == ["band_up6"]                    # Safe and Realistic bands stopped
    assert CONFIG["multi_legs_per_game"] == [] and CONFIG["lotto_slip"] is False
    assert CONFIG["star_slip_sizes"] == [6, 8] and 6 in CONFIG["sgp_sizes"] and CONFIG["second_four_leg"]
    assert CONFIG["cal_fit_on"] == "slip_legs"


def test_moneyline_pick_is_the_engine_side_and_needs_the_bar_and_a_listed_price():
    from nba import moneyline
    card = {"win_prob_home": 0.22, "margin_home": {"blend": -7.5}}
    ml = lambda team, price: {"kind": "game", "market": "ml", "team_id": team, "price": price, "book": "draftkings", "id": f"g|ml|{team}",
                              "player_id": None, "label": f"{team} Money Line", "p": 0.78, "side": "over"}
    legs = [ml("H", 180.0), ml("A", -230.0)]
    line, t = moneyline.pick(card, legs, "H", "A", {"H": "HOU", "A": "LAL"}, None, CONFIG)
    assert line["side"] == "LAL" and abs(line["p"] - 0.78) < 1e-9 and line["price"] == -230 and line["pick"]      # the away side, 78%
    assert t["type"] == "moneyline" and t["legs"][0]["label"] == "LAL moneyline" and t["book_price"] == -230 and not t["price_is_estimate"]
    # odds never choose the side: a longer price on the other team changes nothing
    line2, _ = moneyline.pick(card, [ml("H", 500.0), ml("A", -230.0)], "H", "A", {"H": "HOU", "A": "LAL"}, None, CONFIG)
    assert line2["side"] == "LAL"
    under, t2 = moneyline.pick({"win_prob_home": 0.30, "margin_home": {"blend": -4.0}}, legs, "H", "A", {"H": "HOU", "A": "LAL"}, None, CONFIG)
    assert not under["pick"] and t2 is None                                                # 70% is under the 75% bar
    noprice, t3 = moneyline.pick(card, [], "H", "A", {"H": "HOU", "A": "LAL"}, None, CONFIG)
    assert noprice["price"] is None and not noprice["pick"] and t3 is None                 # no listed price, no pick
    cal, t4 = moneyline.pick(card, legs, "H", "A", {"H": "HOU", "A": "LAL"}, {"ml": {"shift": -0.5}}, CONFIG)
    assert cal["p_raw"] == 0.78 and cal["p"] < 0.75 and t4 is None                         # its own calibration market applies


def test_eight_leg_is_built_for_every_game_and_a_missing_size_says_how_many_legs_cleared():
    assert CONFIG["sgp_sizes"] == [4, 6, 8]
    pool = [leg(p, ["pts", "ast", "fg3m"][i % 3], 0.9, seed=60 + i, team_id="HA"[i % 2], game_blowout_prob=0.2, min_mean=34)
            for i, p in enumerate("abcdefghij")]
    cfg = dict(CONFIG, ticket_min_joint={4: 0.0, 6: 0.0, 8: 0.0})

    class S:
        game_id = "g"
    by = {t["type"]: t for t in sgp.build_tickets(pool, S(), {"scripts": []}, cfg, True)["tickets"]}
    assert len(by["props_8"]["legs"]) == 8
    teams = [l["team_id"] for l in by["props_8"]["legs"]]
    assert max(teams.count("H"), teams.count("A")) <= 4                          # at most 4 from one team on an 8-leg
    few = sgp.build_tickets(pool[:5], S(), {"scripts": []}, cfg, True)
    assert any(n.startswith("props_8: no bet") and "5 legs on 5 players" in n for n in few["notes"])


def test_candidates_are_the_most_likely_legs_when_ranked_by_chance():
    # odds never choose a leg (owner, 25 November): with ticket_rank "joint" the price does not decide which legs are searched
    likely = [leg(p, "pts", 0.95, seed=80 + i, price=-2000) for i, p in enumerate("abcd")]
    long_ = [leg(p, "pts", 0.81, seed=90 + i, price=-150) for i, p in enumerate("efghijklmnop")]
    t = tk.best_ticket(long_ + likely, 4, dict(CONFIG, sgp_candidate_pool=4, ticket_min_joint={4: 0.0}))
    assert {l["player_id"] for l in t["legs"]} == set("abcd")


def test_every_size_is_filled_with_a_labelled_slip_when_the_standing_rules_build_none():
    # owner, 2 December: every game carries a 4, 6 and 8-leg
    legs = [leg(f"p{i}", "pts", 0.77, seed=i, team_id="A" if i % 2 else "B", min_mean=30) for i in range(5)]
    assert sgp.fill_ticket(legs, 4, {**CONFIG, "sgp_fill_ladder": []}) is None
    t = sgp.fill_ticket(legs, 4, CONFIG)
    assert t is not None and len(t["legs"]) == 4 and t["fill_step"] == 1 and "leg floor 75%" in t["note"]
    # a weak leg comes back only on a later step, at the safer chance that step names
    weak = [leg(f"w{i}", "ast", 0.86, seed=10 + i, matchup="weak", team_id="A", min_mean=30) for i in range(4)]
    assert all(not sgp.sgp_eligible(l, CONFIG)[0] for l in weak)
    t = sgp.fill_ticket(weak, 4, CONFIG)
    assert t["fill_step"] == 4 and "weak-matchup legs allowed at 85%" in t["note"]   # floors first, weak legs last (4 December)
    low_weak = [leg(f"w{i}", "ast", 0.78, seed=20 + i, matchup="weak", team_id="A") for i in range(4)]
    assert sgp.fill_ticket(low_weak, 4, {**CONFIG, "sgp_fill_ladder": CONFIG["sgp_fill_ladder"][:3]}) is None
    # kept on every step: confirmed players, a listed price, the slip minimum
    out = [leg(f"o{i}", "pts", 0.90, seed=30 + i, eligible_player=False) for i in range(4)]
    assert sgp.fill_ticket(out, 4, CONFIG) is None
    assert sgp.fill_ticket([leg(f"n{i}", "pts", 0.90, seed=40 + i, price=None) for i in range(4)], 4, CONFIG) is None
    # build_tickets keeps a standing-rule slip untouched and labels a filled one
    good = [leg(f"g{i}", "pts", 0.90, seed=50 + i, team_id="A" if i % 2 else "B", min_mean=30) for i in range(4)]
    res = sgp.build_tickets(good + legs, None, {"blowout_prob": 0.1, "matchup": "A @ B"}, CONFIG)
    by = {t["type"]: t for t in res["tickets"]}
    assert "note" not in by["props_4"] and "note" in by["props_6"] and "note" in by["props_8"]


def test_cashed_showcase_leaves_off_a_won_slip_with_a_void_leg():
    from nba import run_slate
    won = {"label": "A 10+ Points", "p": 0.8, "price": -300.0, "result": "won", "actual": 14.0}
    void = {"label": "B 1+ Threes Made", "p": 0.8, "price": -300.0, "result": "void", "actual": None}
    track = {"made_at": "t", "slates": [{"date": "2026-12-02", "tickets": [
        {"id": "v1", "game": "X @ Y", "type": "props_8", "result": "won", "joint": 0.18, "price": 299.0, "n": 8, "legs": [won, void]},
        {"id": "w1", "game": "X @ Y", "type": "props_4", "result": "won", "joint": 0.6, "price": -250.0, "n": 4, "legs": [won]}]}]}
    c = run_slate.cashed_showcase(track, CONFIG)
    assert [s["id"] for s in c["slips"]] == ["w1"]


def test_minimum_price_limits_the_range_but_the_chance_still_chooses():
    # owner via the master session, 4 December: every slip pays at least +100 (+150 with two or more legs from one game)
    from common import tickets as tk
    from nba import moneyline
    CONFIG = {**LIVE_CONFIG, "slip_min_price": 100, "slip_min_price_same_game": 150}
    assert LIVE_CONFIG["slip_min_price"] is None and LIVE_CONFIG["slip_min_price_same_game"] == 100   # 4 December only
    short = [leg(f"s{i}", "pts", 0.95, price=-1000, seed=i, team_id="A" if i % 2 else "B", min_mean=30) for i in range(6)]
    longer = [leg(f"l{i}", "ast", 0.82, price=-200, seed=20 + i, team_id="A" if i % 2 else "B", min_mean=30) for i in range(6)]
    off = tk.best_ticket(short + longer, 4, {**CONFIG, "slip_min_price": None})
    assert all(l["price"] == -1000 for l in off["legs"])                       # without the limit: the four most likely legs
    on = tk.best_ticket(short + longer, 4, CONFIG)
    assert on["decimal"] >= 2.5 - 1e-9                                           # +150 for a same-game slip
    assert on["joint"] <= off["joint"]
    assert tk.best_ticket(short, 4, CONFIG) is None                              # nothing reaches the minimum: no slip
    res = sgp.build_tickets(short, None, {"blowout_prob": 0.1, "matchup": "A @ B"}, {**CONFIG, "sgp_fill_ladder": []})
    assert not any(t["type"] == "props_4" for t in res["tickets"])
    assert any(n.startswith("props_4: no bet (no combination reaches the minimum price of +150; the best that fell short:")
               for n in res["notes"])
    # a single needs +100: the moneyline pick is held back and says why
    card = {"win_prob_home": 0.85, "margin_home": {"blend": 9.0}}
    ml = [{"kind": "game", "market": "ml", "team_id": "H", "price": -400, "book": "DraftKings", "label": "H ML", "id": "g|ml"}]
    line, t = moneyline.pick(card, ml, "H", "A", {"H": "HOM"}, None, CONFIG)
    assert t is None and line["pick"] is False and "under the +100 minimum" in line["why"]
    line, t = moneyline.pick(card, ml, "H", "A", {"H": "HOM"}, None, {**CONFIG, "slip_min_price": None})
    assert t is not None and line["pick"] is True
    # cross-game: one leg a game needs only +100
    a = leg("x", "pts", 0.8, price=-110, game_id="g1")
    b = leg("y", "pts", 0.8, price=-110, game_id="g2")
    assert abs(tk.min_decimal([a, b], CONFIG) - 2.0) < 1e-9 and abs(tk.min_decimal([a, a], CONFIG) - 2.5) < 1e-9


def test_with_a_minimum_the_standing_search_sees_every_qualifying_leg_and_the_fill_note_says_why():
    # master session, 4 December: the legs that reach the minimum are the longer-priced ones; a short list cut them
    from common import tickets as tk
    cfg = {**LIVE_CONFIG, "slip_min_price": 100, "slip_min_price_same_game": 100}
    assert cfg["sgp_candidate_pool_min_price"] >= 24
    sure = [leg(f"s{i}", "pts", 0.97, price=-3000, seed=i, team_id="A" if i % 2 else "B") for i in range(22)]
    long_ = [leg(f"l{i}", "ast", 0.81, price=-150, seed=40 + i, team_id="A" if i % 2 else "B") for i in range(2)]
    t = tk.best_ticket(sure + long_, 4, cfg)
    assert t is not None and {l["player_id"] for l in long_} <= {l["player_id"] for l in t["legs"]}
    assert "at the +100 minimum price" in sgp.fill_note(cfg["sgp_fill_ladder"][0], cfg)
    assert "minimum price" not in sgp.fill_note(cfg["sgp_fill_ladder"][0], {**cfg, "slip_min_price": None})


def test_a_strong_matchup_steps_up_any_number_of_rungs_and_with_a_minimum_both_rungs_are_offered():
    # owner, 4 December: "add higher milestones when the algorithm clears the props for the player ... maybe 5 7 or 10"
    rung = lambda line, p, m="strong": leg("a", "reb", p, seed=int(line), line=line, matchup=m, label=f"A {int(line) + 1}+ Rebounds")
    ladder = [rung(2.5, 0.95), rung(4.5, 0.86), rung(6.5, 0.79), rung(9.5, 0.76), rung(11.5, 0.60)]
    out = sgp.floor_rungs(ladder, CONFIG)                      # no minimum: the highest rung still at the strong bar
    assert len(out) == 1 and out[0]["line"] == 9.5 and "2 rungs above the floor rung (A 5+ Rebounds" in out[0]["reason"]
    on = sgp.floor_rungs(ladder, {**CONFIG, "slip_min_price": 100})
    assert sorted(l["line"] for l in on) == [4.5, 6.5, 9.5]   # floor rung plus each stepped rung; the search picks one
    from common import tickets as tk
    assert not tk.allowed([on[0], on[1]], CONFIG)              # never two rungs of one player's market on a slip
    neutral = [rung(4.5, 0.86, "neutral"), rung(6.5, 0.79, "neutral")]
    assert [l["line"] for l in sgp.floor_rungs(neutral, CONFIG)] == [4.5]
    # the fill ladder relaxes the floor before it lets weak-matchup legs in
    lad = CONFIG["sgp_fill_ladder"]
    first_weak = next(i for i, s in enumerate(lad) if s.get("weak_min_prob") is not None)
    assert all(s.get("weak_min_prob") is None for s in lad[:first_weak]) and min(s["floor"] for s in lad[:first_weak]) <= 0.65


def test_started_game_is_kept_as_issued_on_a_rerun():
    """A re-run rates only games still to start; a started game of the same slate date stays in the site file as issued."""
    from nba import run_slate
    slip = {"id": "t1", "type": "props_4", "joint": 0.55, "legs": [{"label": "A 10+ Points", "p": 0.86, "price": -500.0}]}
    prev = {"run_at": "2026-12-08T22:18:04+00:00", "games": [
        {"id": "g1", "tip_utc": "2026-12-09T00:00:00+00:00", "card": {"date": "2026-12-08"}, "tickets": [slip]},
        {"id": "g2", "tip_utc": "2026-12-09T02:30:00+00:00", "card": {"date": "2026-12-08"}, "tickets": []},
        {"id": "g0", "tip_utc": "2026-12-08T00:00:00+00:00", "card": {"date": "2026-12-07"}, "tickets": [slip]}]}
    new = [{"id": "g2", "tip_utc": "2026-12-09T02:30:00+00:00", "card": {"date": "2026-12-08"}, "tickets": []}]
    kept = run_slate.kept_games(prev, new, "2026-12-09T01:03:53+00:00", CONFIG)
    assert [g["id"] for g in kept] == ["g1"]                         # the started game of tonight; not yesterday's, not the re-run one
    g = kept[0]
    assert g["tickets"] == [slip]                                    # copied, not re-rated
    assert g["started"] and g["locked"] and g["kept"] and g["kept_from"] == prev["run_at"]
    again = run_slate.kept_games({"run_at": "2026-12-09T01:03:53+00:00", "games": kept + new}, new, "2026-12-09T02:00:00+00:00", CONFIG)
    assert again[0]["kept_from"] == prev["run_at"]                   # a later re-run keeps the run it was issued in
    assert run_slate.kept_games(prev, new, "2026-12-08T23:00:00+00:00", CONFIG) == []          # before its tip nothing is kept
    assert run_slate.kept_games(prev, [], "2026-12-09T01:03:53+00:00", CONFIG) == []           # no open game: the file is not rewritten
    assert run_slate.kept_games(None, new, "2026-12-09T01:03:53+00:00", CONFIG) == []
    assert run_slate.kept_games(prev, new, "2026-12-09T01:03:53+00:00", {**CONFIG, "site_keep_started": False}) == []


def test_calibration_note_is_a_config_setting_and_says_where_the_fit_came_from():
    """The line added to the slate notes after the ledger was rebuilt lives in config, not in code."""
    import inspect
    from nba import run_slate
    assert "rebuilt from the committed slates" in CONFIG["calibration_note"]
    assert 'cfg.get("calibration_note")' in inspect.getsource(run_slate.run)


def test_higher_milestones_take_each_players_highest_rung_at_70_and_only_on_listed_dates():
    # owner, 21 December 2026: "push the prop milestones higher to get the value" (master session's reading)
    from nba import bands
    cfg = {**CONFIG, "higher_milestones": {"dates": ["2026-12-21"], "size": 4, "min_prob": 0.70, "min_above": 2,
                                          "min_joint": 0.05, "pool": 22}}
    def lad(pid, rungs, m="neutral", market="pts"):
        return [leg(pid, market, p, seed=hash((pid, line)) % 10000, line=line, matchup=m, team_id=pid,
                    label=f"{pid} {int(line + 0.5)}+ {market}", min_mean=34.0, game_blowout_prob=0.1) for line, p in rungs]
    legs = (lad("a", [(9.5, 0.92), (14.5, 0.84), (19.5, 0.74), (24.5, 0.55)])      # floor 15+, highest at 70%: 20+
            + lad("b", [(4.5, 0.90), (9.5, 0.78), (14.5, 0.60)], market="ast")     # floor 5+, top 10+
            + lad("c", [(9.5, 0.86), (14.5, 0.62)])                                  # top is the floor rung itself
            + lad("d", [(9.5, 0.83), (14.5, 0.72)], market="fg3m")
            + lad("e", [(9.5, 0.95), (14.5, 0.90)], m="weak")                        # weak matchup: off
            + lad("f", [(9.5, 0.88)], market="reb"))                                 # no rebound on a 4-leg
    assert bands.higher_tickets(legs, cfg, "2026-12-22") == ([], [])                 # only on a listed date
    out, notes = bands.higher_tickets(legs, cfg, "2026-12-21")
    assert not notes and len(out) == 1
    t = out[0]
    got = {l["player_id"]: l["line"] for l in t["legs"]}
    assert got == {"a": 19.5, "b": 9.5, "c": 9.5, "d": 14.5}                         # the highest rung at 70%+, never the 55%
    assert sum(l["above_floor"] for l in t["legs"]) >= 2 and t["filled"] and t["type"] == "higher_4"
    assert "owner's request" in t["note"] and "above the floor rung" in next(l for l in t["legs"] if l["player_id"] == "a")["reason"]
    assert t["joint"] == tk.joint(t["legs"])
    # with fewer than two legs above their floor rung, nothing is issued and the note says why
    few = lad("a", [(9.5, 0.92)]) + lad("b", [(4.5, 0.90)], market="ast") + lad("c", [(9.5, 0.86)]) + lad("d", [(9.5, 0.83), (14.5, 0.72)], market="fg3m")
    out, notes = bands.higher_tickets(few, cfg, "2026-12-21")
    assert out == [] and notes[0].startswith("higher_4: no bet")
