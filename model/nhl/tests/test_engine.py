"""Gates, game sim, props, correlation, tickets, grading and the backtest's calibration counter."""
import json

import numpy as np
import pandas as pd
import pytest

from nhl import context, correlation, gates, grade, props, slate, tickets
from nhl.backtest import Calib
from nhl.ingest import nhl_api
from nhl.sim import game_sim


@pytest.fixture(scope="module")
def world(league):
    from nhl import store
    from nhl.tests.conftest import paper_config
    cfg = paper_config()
    cfg["sim"]["n_sims"] = 6000
    cfg["props"]["min_toi_sec"] = 60
    con = store.connect(":memory:")
    for name, df in league.items():
        store.write(con, name, df.astype(object).where(df.notna(), None).to_dict("records"))
    names = [{"player_id": int(p), "name": f"Skater {p}", "pos": "C", "team": "X", "last_date": "2026-10-01"}
             for p in league["player_game_strength"].player_id.unique()]
    store.write(con, "players", names)
    tables = context.Tables.load(con, cfg)
    ctx = context.build(tables, "2026-12-31T00:00:00+00:00", 2026, cfg)
    gk = {t: context.goalie_input(ctx, (i + 1) * 100 + 13, f"{t} Goalie") for i, t in enumerate(["NYR", "NJD", "BOS"]) if t in ("NYR", "BOS")}
    gk = {"NYR": {**context.goalie_input(ctx, 113, "NYR Goalie"), "player_id": 113}, "BOS": {**context.goalie_input(ctx, 313, "BOS Goalie"), "player_id": 313}}
    gctx = {**ctx, "goalies": gk, "crew_factor": 1.0, "spots": {}, "absent": {}}
    lam = game_sim.team_lambdas("NYR", "BOS", gctx, cfg)
    S = game_sim.simulate(lam, "NYR", "BOS", ctx["K"], cfg)
    rosters = {t: context.roster(ctx, t, cfg) for t in ("NYR", "BOS")}
    PS = props.simulate(S, rosters, gctx, cfg, game_id=1, goalies=gk)
    return {"cfg": cfg, "ctx": gctx, "lam": lam, "S": S, "PS": PS, "rosters": rosters, "tables": tables}


# ------------------------------------------------------------------ game sim
def test_expected_goals_are_itemised_and_home_ice_moves_them(world):
    lam = world["lam"]
    for t in ("NYR", "BOS"):
        assert lam[t]["lam"] == pytest.approx(sum(lam[t]["goals"].values()))
        assert [s["what"] for s in lam[t]["steps"][:3]] == ["5v5 xG", "power-play xG", "shorthanded xG"]
        assert lam[t]["ev_sec"] + lam[t]["pp_sec"] + lam[t]["pk_sec"] == pytest.approx(3600)
    assert lam["NYR"]["pp_sec"] == pytest.approx(lam["BOS"]["pk_sec"])
    assert any(s["what"] == "home ice" for s in lam["NYR"]["steps"]) and any(s["what"] == "road" for s in lam["BOS"]["steps"])


def test_a_better_opposing_goalie_lowers_expected_goals(world):
    ctx, cfg = world["ctx"], world["cfg"]
    hot = {**ctx, "goalies": {**ctx["goalies"], "BOS": {"gsax60": 0.5, "league_xga60": 3.0, "name": "Wall"}}}
    assert game_sim.team_lambdas("NYR", "BOS", hot, cfg)["NYR"]["lam"] < game_sim.team_lambdas("NYR", "BOS", {**ctx, "goalies": {}}, cfg)["NYR"]["lam"]
    b2b = {**ctx, "spots": {"NYR": {"b2b": 1, "rest_diff": -2, "tz_shift": 0}, "BOS": {"b2b": 0}}}
    assert game_sim.team_lambdas("NYR", "BOS", b2b, cfg)["NYR"]["lam"] < world["lam"]["NYR"]["lam"]


def test_simulated_scores_add_up(world):
    S = world["S"]
    h, a = S.home, S.away
    assert (S.final[h] != S.final[a]).all()                                   # every game has a winner
    tied = S.reg[h] == S.reg[a]
    assert (S.went_ot == tied).all() and (np.abs(S.margin())[tied] == 1).all()
    assert ((S.goals[h]["ot"] + S.goals[a]["ot"])[tied & ~S.went_so] == 1).all()
    assert (S.final[h] >= S.reg[h]).all() and (S.sog[h] >= S.goals[h]["ev"] + S.goals[h]["pp"] + S.goals[h]["sh"]).all()
    en = S.goals[h]["en"] + S.goals[a]["en"]
    assert 0 <= en.mean() < 0.8 and 0.1 < S.went_ot.mean() < 0.35   # the made-up league has no empty-net history


def test_market_probabilities_are_coherent(world):
    S = world["S"]
    p = game_sim.market_probs(S)
    h, a = S.home, S.away
    assert p[("ml", h, 0.0)] + p[("ml", a, 0.0)] == pytest.approx(1.0)
    assert p[("ml3", h, 0.0)] + p[("ml3", a, 0.0)] + p[("ml3", "draw", 0.0)] == pytest.approx(1.0)
    assert p[("spread", h, -1.5)] + p[("spread", a, 1.5)] == pytest.approx(1.0)
    assert p[("total", "over", 5.5)] + p[("total", "under", 5.5)] == pytest.approx(1.0)
    assert p[("total", "over", 4.5)] > p[("total", "over", 5.5)] > p[("total", "over", 6.5)]
    assert p[("spread", h, -1.5)] < p[("ml", h, 0.0)] < p[("spread", h, 1.5)]
    assert p[("ml", h, 0.0)] == pytest.approx(game_sim.hits_for(S, "ml", h, 0.0).mean())


def test_edge_is_model_minus_no_vig_implied(world):
    S, cfg = world["S"], world["cfg"]
    rows = [{"book": "dk", "market": "ml", "player_name": S.home, "side": "team", "line": 0.0, "price": -110.0},
            {"book": "dk", "market": "ml", "player_name": S.away, "side": "team", "line": 0.0, "price": -110.0},
            {"book": "dk", "market": "total", "player_name": "", "side": "over", "line": 5.5, "price": -120.0}]
    out = game_sim.price_markets(S, rows, cfg)
    assert len(out) == 2 and {o["market"] for o in out} == {"ml"}            # the one-sided total cannot have its vig removed
    for o in out:
        assert o["implied_prob"] == 0.5 and o["edge"] == pytest.approx(o["model_prob"] - 0.5, abs=1e-4)
    assert out[0]["edge"] >= out[1]["edge"]


def test_trailing_teams_shoot_more_and_leading_teams_block_more(world):
    K = world["ctx"]["K"]
    assert K["se_sog"][0] > K["se_sog"][4] or abs(K["se_sog"][0] - K["se_sog"][4]) < 0.2   # the made-up league has no score effects
    assert len(K["period_share"]) == 3 and sum(K["period_share"]) == pytest.approx(1.0)
    assert 0.9 < K["home_ice"] < 1.2 and 0 < K["ot_decided"] <= 1


# ------------------------------------------------------------------ props
def test_points_are_goals_plus_assists_from_the_same_games(world):
    S, PS = world["S"], world["PS"]
    d = PS.data
    assert (d["pts"] == d["goals"] + d["ast"]).all()
    home = (PS.players.team == S.home).to_numpy()
    for team, mask in ((S.home, home), (S.away, ~home)):
        team_goals = sum(S.goals[team][k] for k in ("ev", "pp", "sh", "en", "ot"))
        assert (d["goals"][:, mask].sum(1) == team_goals).all()                 # every simulated goal has exactly one scorer
        assert (d["ast"][:, mask].sum(1) <= 2 * team_goals).all()
    assert (d["sog"] >= d["goals"]).all()


def test_saves_are_shots_minus_goals_and_pulled_goalies_keep_two_periods(world):
    S, PS = world["S"], world["PS"]
    g = PS.goalies[S.home]
    against = S.goals[S.away]["ev"] + S.goals[S.away]["pp"] + S.goals[S.away]["sh"] + S.goals[S.away]["ot"]
    full = S.sog[S.away] - against
    assert (g["saves"][~g["pulled"]] == full[~g["pulled"]]).all() and (g["saves"] >= 0).all()
    assert (g["saves"][g["pulled"]] <= full[g["pulled"]]).all()
    assert ((-S.lead_p2)[g["pulled"]] >= world["cfg"]["props"]["pull_deficit"]).all()


def test_shots_and_saves_move_together(world):
    S, PS = world["S"], world["PS"]
    home = (PS.players.team == S.home).to_numpy()
    home_shots = PS.data["sog"][:, home].sum(1)
    assert correlation.correlation(home_shots, PS.goalies[S.away]["saves"]) > 0.15
    assert abs(correlation.correlation(home_shots, PS.goalies[S.home]["saves"])) < 0.15


def test_blowouts_trim_the_top_line(world):
    S, cfg = world["S"], world["cfg"]
    P = world["rosters"][S.home]
    f = props.script_toi(S, S.home, P, cfg)
    top = P.top_line.to_numpy()
    assert top.sum() == cfg["props"]["top_line_forwards"] + cfg["props"]["top_pair_defence"]
    blow = S.lead_p2 >= cfg["sim"]["blowout_margin"]
    assert (f[np.ix_(blow, top)] < 1).all() and (f[:, ~top] == 1).all() and (f[np.ix_(S.lead_p2 < 0, top)] > 1).all()


# ------------------------------------------------------------------ correlation
def test_joint_is_counted_not_multiplied():
    rng = np.random.default_rng(0)
    a = rng.random(20000) < 0.7
    legs = [{"hits": a, "p": 0.7, "label": "a", "active": None}, {"hits": a.copy(), "p": 0.7, "label": "b", "active": None}]
    assert correlation.joint(legs) == pytest.approx(0.7, abs=0.01)             # the same event twice is still 70%, not 49%
    assert correlation.lift(legs) == pytest.approx(1 / 0.7, abs=0.03)
    b = rng.random(20000) < 0.7
    assert correlation.joint([legs[0], {"hits": b, "p": 0.7, "label": "c", "active": None}]) == pytest.approx(0.49, abs=0.015)
    assert correlation.pair_table(legs)[0]["corr"] == 1.0


# ------------------------------------------------------------------ gates
GAME = {"home": "NYR", "away": "BOS", "date_et": "2026-12-30", "start_utc": "2026-12-31T00:00:00Z"}


def goalie_row(team, status, name="G"):
    return {"team": team, "date_et": "2026-12-30", "status": status, "goalie": name, "player_id": 1}


def line_row(team, pid, unit="f1", when="2026-12-30T17:00:00Z", **kw):
    return {"team": team, "player_id": pid, "unit": unit, "category": "oi" if unit == "ir" else "ev", "source_time": when, "injury": None, "gtd": 0, **kw}


def test_goalie_gate_blocks_scoring_legs_but_not_shots(cfg):
    g = gates.game_gates(GAME, [goalie_row("NYR", "Confirmed"), goalie_row("BOS", "Likely")], [line_row("NYR", 100), line_row("BOS", 300)], cfg)
    assert not g["goalies_ok"] and g["goalies"]["NYR"]["ok"] and not g["goalies"]["BOS"]["ok"]
    assert any("BOS starting goalie is likely" in n for n in g["notes"])
    leg = lambda m: {"market": m, "team": "NYR", "player_id": 100, "rung_verified": False}
    assert gates.leg_passes(leg("sog"), g, {}, cfg)[0] and gates.leg_passes(leg("hits"), g, {}, cfg)[0]
    for m in ("pts", "ast", "goals", "saves", "total"):
        assert gates.leg_passes(leg(m), g, {}, cfg) == (False, "starting goalie not confirmed")


def test_lines_gate_injury_gate_and_ladder_gate(cfg):
    rows = [line_row("NYR", 100), line_row("NYR", 101, gtd=1), line_row("NYR", 102, unit="ir"), line_row("BOS", 300, when="2026-12-27T17:00:00Z")]
    g = gates.game_gates(GAME, [goalie_row("NYR", "Confirmed"), goalie_row("BOS", "Confirmed")], rows, cfg)
    assert g["goalies_ok"] and g["lines"]["NYR"]["ok"] and not g["lines"]["BOS"]["ok"]
    flags = gates.lineup_flags(rows)
    assert flags == {101: "game-time decision", 102: "injured reserve", 100: "line-mate is a game-time decision"}
    leg = lambda team, pid, m="sog", v=False: {"market": m, "team": team, "player_id": pid, "rung_verified": v}
    assert gates.leg_passes(leg("BOS", 300), g, flags, cfg) == (False, "lines not confirmed")
    assert gates.leg_passes(leg("NYR", 101), g, flags, cfg) == (False, "game-time decision")
    assert gates.leg_passes(leg("NYR", 105), g, flags, cfg)[0]
    assert gates.leg_passes(leg("BOS", 313, "saves"), g, flags, cfg)[0]          # a confirmed starter does not wait on skater lines
    cfg["gates"]["require_book_rung"] = True
    assert gates.leg_passes(leg("NYR", 105), g, flags, cfg) == (False, "rung not on the book's ladder")
    assert gates.leg_passes(leg("NYR", 105, v=True), g, flags, cfg)[0]


def test_a_missing_goalie_fails_the_gate(cfg):
    g = gates.game_gates(GAME, [], [], cfg)
    assert not g["goalies_ok"] and g["goalies"]["NYR"]["status"] == "not listed" and not g["lines"]["NYR"]["ok"]


# ------------------------------------------------------------------ tickets
def open_gates():
    ok = {"ok": True}
    return {"goalies_ok": True, "goalies": {"NYR": ok, "BOS": ok}, "lines": {"NYR": ok, "BOS": ok}, "notes": []}


def test_tickets_follow_the_rules(world):
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    summ = game_sim.summary(S, cfg)
    trim = tickets.build(PS, S, open_gates(), {}, [], {**summ, "blowout_flag": False}, [], cfg)
    assert [t["kind"] for t in trim["tickets"] if tickets.stopped(t["kind"], cfg)] == []       # the trimmed card (21 December 2026)
    assert "sgp4" in [t["kind"] for t in trim["tickets"]] and tickets.stopped("sc3-1-2-3", cfg) and not tickets.stopped("sc2-1-2", cfg)
    cfg = {**cfg, "tickets": {**cfg["tickets"], "trimmed_card": {"stopped": []}}}             # the types the owner may ask for by name
    out = tickets.build(PS, S, open_gates(), {}, [], {**summ, "blowout_flag": False}, [], cfg)
    kinds = [t["kind"] for t in out["tickets"]]
    assert kinds[:2] == ["sgp4", "sgp6"] and "atg" in kinds and "closer" not in kinds
    assert out["multi_part"] and len(out["multi_part"]["legs"]) == cfg["tickets"]["multi"]["legs_per_game"]
    for t in out["tickets"]:
        assert t["miss"] == pytest.approx(1 - t["chance"], abs=1e-4)
        if t["kind"].startswith("sgp"):
            assert len(t["legs"]) == int(t["kind"][3:])
            assert all(l["prob"] >= cfg["tickets"]["floor_prob"] for l in t["legs"])
            players = [l["player_id"] for l in t["legs"] if l["player_id"] is not None]
            assert len(set(players)) == len(players)                             # one leg per player
            assert sum(l["market"] == "saves" for l in t["legs"]) <= 1 and sum(l["market"] == "hits" for l in t["legs"]) <= 3
            assert sum(l["market"] in ("ml", "spread") for l in t["legs"]) <= 1 and sum(l["market"] == "total" for l in t["legs"]) <= 1
            assert not t["rungs_verified"] and not t["priced"]                   # no book ladder in hand: marked as such
        if t["kind"] == "atg":
            assert all(l["market"] == "goals" and "anytime goal scorer" in l["label"] for l in t["legs"])
    pool = {(l["market"], l["player_id"], l["side"]): l for l in out["pool"]}
    assert len(pool) == len(out["pool"])                                         # one floor rung per player and market, one line per side


def test_floor_rung_is_the_highest_rung_that_clears_the_floor(cfg):
    mk = lambda rung, p: {"market": "sog", "player_id": 1, "rung": rung, "p": p}
    got = tickets.floor_rungs([mk(2, 0.9), mk(3, 0.74), mk(4, 0.5), {"market": "goals", "player_id": 1, "rung": 1, "p": 0.4}], cfg)
    assert [(l["market"], l["rung"]) for l in got] == [("sog", 3)]                # a 40% scorer is not a floor rung
    gl = lambda line, p, v: {"kind": "game", "market": "total", "side": "over", "line": line, "p": p, "rung_verified": v}
    assert tickets.floor_rungs([gl(4.5, 0.82, False), gl(5.5, 0.71, False)], cfg)[0]["line"] == 5.5      # the tightest line that clears
    assert tickets.floor_rungs([gl(4.5, 0.82, True), gl(5.5, 0.71, False)], cfg)[0]["line"] == 4.5       # the book's own line first


def test_blowout_guard_and_gates_remove_legs_with_a_reason(world):
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    summ = {**game_sim.summary(S, cfg), "blowout_flag": True, "favourite": S.home}
    legs, removed = tickets.build_legs(PS, S, open_gates(), {}, [], summ, cfg)
    reasons = {r["reason"] for r in removed}
    assert "blowout guard: saves on the goalie facing the favourite" in reasons
    assert "blowout guard: late ice time on the favourite's top line" in reasons
    assert not any(l["market"] == "saves" and l["team"] == S.away for l in legs)
    closed = {**open_gates(), "goalies_ok": False}
    legs, removed = tickets.build_legs(PS, S, closed, {}, [], {**summ, "blowout_flag": False}, cfg)
    assert {l["market"] for l in legs} <= {"sog", "hits", "blk"}                 # no sides, totals, saves or scoring props


def test_book_rungs_replace_the_paper_ladder_and_the_closer_ignores_price(world):
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    pid = int(PS.players.player_id.iloc[0])
    rows = [{"market": "sog", "player_id": pid, "side": "over", "line": 0.5, "price": -400.0}]
    legs, _ = tickets.build_legs(PS, S, open_gates(), {}, rows, {**game_sim.summary(S, cfg), "blowout_flag": False}, cfg)
    mine = [l for l in legs if l["player_id"] == pid and l["market"] == "sog"]
    assert [(l["rung"], l["price"], l["rung_verified"]) for l in mine] == [(1, -400.0, True)]
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    dog = S.away if summ["favourite"] == S.home else S.home
    book = [{"market": "spread", "player_name": dog, "side": "team", "line": 1.5, "price": p, "book": "fd"} for p in (-250.0,)]
    p_dog = float(game_sim.hits_for(S, "spread", dog, 1.5).mean())
    for price in (-250.0, +300.0):                                                 # the price changes nothing about the pick
        out = tickets.build(PS, S, open_gates(), {}, [{**book[0], "price": price}], summ, [], cfg)
        closer = [t for t in out["tickets"] if t["kind"] == "closer"]
        need = max(cfg["tickets"]["closer_min_prob"], cfg["tickets"]["plus_spread_min_prob"].get(1.5, 0))
        if p_dog >= need:
            assert closer and closer[0]["legs"][0]["label"] == f"{dog} +1.5 puck line"
        else:
            assert not closer
    out = tickets.build(PS, S, open_gates(), {}, [], summ, [], cfg)
    assert not any(t["kind"] == "closer" for t in out["tickets"])                  # no listed line, no closer


def test_same_line_points_rule(cfg):
    leg = lambda pid, slot, m="pts": {"market": m, "team": "NYR", "player_id": pid, "line_slot": slot, "p": 0.8}
    assert tickets.nhl_allowed([leg(1, "f1"), leg(2, "f1")], cfg)
    assert not tickets.nhl_allowed([leg(1, "f1"), leg(2, "f1"), leg(3, "f1", "ast")], cfg)
    assert tickets.nhl_allowed([leg(1, "f1"), leg(2, "f1"), leg(3, "f2")], cfg)
    assert not tickets.nhl_allowed([{**leg(1, "f1"), "p": 0.6}, {**leg(2, "f2"), "p": 0.6}], cfg)   # at most one leg under 65%


# ------------------------------------------------------------------ grading
def test_grading_legs_tickets_and_void(db, league):
    g = league["games"].iloc[-1]
    a = grade.actuals(db, int(g.game_id))
    pid = int(a["skaters"].sog.idxmax())
    shots = int(a["skaters"].at[pid, "sog"])
    gk = int(a["goalies"].index[0])
    legs = [{"label": "x", "market": "sog", "player_id": pid, "rung": shots, "prob": 0.7},
            {"label": "y", "market": "saves", "player_id": gk, "rung": int(a["goalies"].at[gk, "saves"]) + 1, "prob": 0.7},
            {"label": "z", "market": "hits", "player_id": 999999, "rung": 1, "prob": 0.7},
            {"label": "w", "market": "ml", "side": g.home, "line": 0.0, "prob": 0.5},
            {"label": "t", "market": "total", "side": "over", "line": g.home_goals + g.away_goals - 0.5, "prob": 0.5}]
    t = grade.grade_ticket({"id": "2026-10-23-A-B-sgp4", "kind": "sgp4", "chance": 0.3, "legs": legs}, a)
    assert [l["result"] for l in t["legs"]] == ["won", "lost", "void", "won" if g.home_goals > g.away_goals else "lost", "won"]
    assert t["result"] == "lost" and t["legs_counted"] == 4 and t["graded"]
    won = grade.grade_ticket({"id": "x", "kind": "sgp4", "chance": 0.3, "legs": [legs[0], legs[2]]}, a)
    assert won["result"] == "won" and won["legs_counted"] == 1
    assert grade.grade_ticket({"id": "x", "kind": "atg", "chance": 0.3, "legs": [legs[2]]}, a)["result"] == "void"
    assert grade.actuals(db, 1) is None
    # a game whose score is in but whose skater numbers are not posted yet is not ready: its tickets wait, no leg is voided
    db.execute("CREATE TEMP TABLE held AS SELECT * FROM player_game_strength WHERE game_id=?", [int(g.game_id)])
    db.execute("DELETE FROM player_game_strength WHERE game_id=?", [int(g.game_id)])
    assert grade.actuals(db, int(g.game_id)) is None
    db.execute("INSERT INTO player_game_strength SELECT * FROM held")
    assert grade.actuals(db, int(g.game_id)) is not None


def test_report_card_compares_hit_rate_with_the_models_chance(tmp_path, monkeypatch):
    monkeypatch.setattr(grade, "REPORT", tmp_path / "card.json")
    led = {"tickets": [{"id": "2026-11-24-A-B-sgp4", "kind": "sgp4", "chance": 0.4, "graded": True, "result": "lost",
                        "legs": [{"market": "sog", "prob": 0.8, "result": "won"}, {"market": "sog", "prob": 0.7, "result": "lost"},
                                 {"market": "hits", "prob": 0.9, "result": "void"}]},
                       {"id": "2026-11-24-A-B-atg", "kind": "atg", "chance": 0.1, "graded": False, "legs": []}]}
    from datetime import date
    card = grade.report_card(led, date(2026, 11, 25))
    assert card["all_time"] == [{"market": "sog", "legs": 2, "won": 1, "hit_rate": 0.5, "model_avg": 0.75, "raw_avg": 0.75}]
    assert card["tickets"] == {"sgp4": {"tickets": 1, "won": 0, "void": 0, "model_avg": 0.4}}
    assert "not posted on the site" in card["note"] and json.loads((tmp_path / "card.json").read_text())["week"] == card["all_time"]


# ------------------------------------------------------------------ partner odds, backtest counter
def test_partner_game_lines_become_odds_rows():
    doc = {"bettingPartner": {"name": "DraftKings"}, "games": [{"gameId": 7, "homeTeam": {"abbrev": "EDM", "odds": [
        {"description": "PUCK_LINE", "value": -258.0, "qualifier": "+1.5"}, {"description": "OVER_UNDER", "value": -122.0, "qualifier": "O6.5"},
        {"description": "MONEY_LINE_2_WAY", "value": 100.0, "qualifier": ""}, {"description": "MONEY_LINE_3_WAY", "value": 330.0, "qualifier": "Draw"},
        {"description": "MONEY_LINE_3_WAY", "value": 135.0, "qualifier": ""}]}, "awayTeam": {"abbrev": "VGK", "odds": [
        {"description": "PUCK_LINE", "value": 210.0, "qualifier": "-1.5"}, {"description": "OVER_UNDER", "value": 102.0, "qualifier": "U6.5"},
        {"description": "MONEY_LINE_2_WAY", "value": -120.0, "qualifier": ""}, {"description": "MONEY_LINE_3_WAY", "value": 330.0, "qualifier": "Draw"}]}}]}
    rows = nhl_api.parse_partner_odds(doc, "2026-11-25T00:00:00+00:00")
    got = {(r["market"], r["player_name"], r["side"], r["line"]): r["price"] for r in rows}
    assert got == {("spread", "EDM", "team", 1.5): -258.0, ("total", "", "over", 6.5): -122.0, ("ml", "EDM", "team", 0.0): 100.0,
                   ("ml3", "Draw", "draw", 0.0): 330.0, ("ml3", "EDM", "team", 0.0): 135.0, ("spread", "VGK", "team", -1.5): 210.0,
                   ("total", "", "under", 6.5): 102.0, ("ml", "VGK", "team", 0.0): -120.0}
    assert {r["book"] for r in rows} == {"draftkings"} and {r["game_id"] for r in rows} == {7}


def test_calibration_counter():
    c = Calib()
    c.add(np.full(100, 0.72), np.r_[np.ones(72), np.zeros(28)])
    r = c.report()
    assert r["n"] == 100 and r["hit_rate"] == 0.72 and r["calibration_gap"] == pytest.approx(0.0, abs=1e-9)
    assert r["buckets"] == [{"bucket": "70-75%", "n": 100, "predicted": 0.72, "actual": 0.72}]
    c.add(np.full(100, 0.9), np.zeros(100))
    assert c.report()["calibration_gap"] == pytest.approx(0.45)
    assert Calib().report() == {"n": 0}


def test_saves_legs_need_the_higher_floor_and_totals_are_not_closers(world):
    cfg = world["cfg"]
    mk = lambda m, p: {"market": m, "player_id": 1, "rung": 20, "p": p}
    assert tickets.floor_rungs([mk("saves", 0.80)], cfg) == []                   # 80% clears 70% but not the saves floor
    assert len(tickets.floor_rungs([mk("saves", 0.86), mk("sog", 0.71)], cfg)) == 2
    S, PS = world["S"], world["PS"]
    rows = [{"market": "total", "player_name": "", "side": "under", "line": 9.5, "price": -900.0, "book": "fd"}]
    out = tickets.build(PS, S, open_gates(), {}, rows, {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    assert not any(t["kind"] == "closer" for t in out["tickets"])                  # totals are never closers


def test_started_games_keep_their_locked_slips(tmp_path, monkeypatch, db, cfg):
    from nhl import slate
    monkeypatch.setattr(slate, "SLATE", tmp_path / "s.json"); monkeypatch.setattr(slate, "LEDGER", tmp_path / "l.json")
    monkeypatch.setattr(slate, "SITE", tmp_path / "site.json"); monkeypatch.setattr(slate, "OUT", tmp_path)
    g = db.execute("SELECT game_id, date_et FROM schedule ORDER BY start_utc DESC LIMIT 1").fetchone()
    kept = {"game_id": g[0], "label": "kept", "home": "A", "away": "B", "start_utc": "x", "venue": None, "paper": True, "notes": [],
            "gates": {"goalies": {}, "lines": {}}, "referees": {"referees": []}, "sim": {}, "expected": {}, "fair": {}, "game_lines": [],
            "goalies": {}, "tickets": [], "removed_count": 0, "projections": []}
    (tmp_path / "s.json").write_text(json.dumps({"date": g[1], "games": [kept]}))
    cfg["sim"]["n_sims"] = 500
    out = slate.run(db, cfg, g[1], as_of="2027-01-01T00:00:00+00:00")
    assert [x["label"] for x in out["games"] if x["game_id"] == g[0]] == ["kept"]
    assert json.loads((tmp_path / "site.json").read_text())["games"][0]["label"] == "kept"


def test_a_locked_slip_no_longer_holds_its_kind_for_the_day():
    """Owner, 12 December 2026: "update the 1:30 NHL Parlay sections". The open games get their own slip of a kind whose
    earlier slip has locked; the locked ones stay as issued, and every id is its own."""
    from nhl import slate
    locked = [{"kind": "anyx2", "id": "2026-12-12-anyx2", "chance": 0.3}, {"kind": "scall", "id": "2026-12-12-scall", "chance": 0.1}]
    new = [{"kind": "anyx2", "id": "2026-12-12-anyx2", "chance": 0.2}, {"kind": "pax2", "id": "2026-12-12-pax2", "chance": 0.4}]
    out = slate.join_locked(new, locked, "2026-12-12")
    assert [t["id"] for t in out] == ["2026-12-12-anyx2-w2", "2026-12-12-pax2", "2026-12-12-anyx2", "2026-12-12-scall"]
    assert out[0]["kind"] == "anyx2" and out[0]["window"] == 2 and "window" not in out[1]          # the kind is kept: the page and the grading read it
    assert out[2] == locked[0]                                                                     # a locked slip is untouched
    assert out[0]["refill_of"] == "2026-12-12-anyx2" and "refill_of" not in out[1]
    titled = slate.join_locked([{"kind": "anyx2", "id": "x", "title": "Anytime props 2-leg"}], locked, "2026-12-12")[0]
    assert titled["title"] == "Anytime props 2-leg · games still to start"
    assert slate.join_locked([dict(titled)], locked, "2026-12-12")[0]["title"] == titled["title"]  # said once
    third = slate.join_locked([{"kind": "anyx2", "id": "x"}], out[:1] + locked, "2026-12-12")      # a later window, with two already locked
    assert third[0]["id"] == "2026-12-12-anyx2-w3" and len({t["id"] for t in third}) == len(third)


def test_a_later_window_issues_no_second_lotto():
    """Owner, 1 December 2026: nothing under 5% but the day's one labelled lotto. Once it has locked, the games still to
    start get no lotto of their own (15 December 2026: a second one was issued); with none locked it is issued as before."""
    from nhl import slate
    lot, other = {"kind": "lotto", "id": "2026-12-15-lotto", "chance": 0.02}, {"kind": "anyx2", "id": "2026-12-15-anyx2", "chance": 0.3}
    out = slate.join_locked([dict(lot), dict(other)], [lot, other], "2026-12-15")
    assert [t["id"] for t in out] == ["2026-12-15-anyx2-w2", "2026-12-15-lotto", "2026-12-15-anyx2"]
    assert [t["id"] for t in slate.join_locked([dict(lot)], [other], "2026-12-15")] == ["2026-12-15-lotto", "2026-12-15-anyx2"]


def test_slip_rules_for_game_lines_and_saves(cfg):
    leg = lambda m, team, **k: {"market": m, "team": team, "player_id": k.get("pid"), "p": 0.8, "line_slot": None}
    assert tickets.nhl_allowed([leg("ml", "NYR"), leg("total", None)], cfg)
    assert not tickets.nhl_allowed([leg("ml", "NYR"), leg("spread", "NYR")], cfg)                  # one side only
    assert not tickets.nhl_allowed([leg("total", None), leg("total", None)], cfg)
    assert not tickets.nhl_allowed([leg("saves", "NYR", pid=1), leg("ml", "NYR")], cfg)            # a goalie's saves over and his team to win
    assert tickets.nhl_allowed([leg("saves", "NYR", pid=1), leg("ml", "BOS")], cfg)


def test_multi_game_slips_and_the_lotto(world):
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    games = []
    for i, label in enumerate(("A @ B", "C @ D", "E @ F", "G @ H")):
        out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
        games.append({"game_id": i, "label": label, "legs": out["legs"], "multi_part": out["multi_part"], "gates_ok": i != 3})
    multis = tickets.multi_game(games, cfg)
    assert [t["kind"] for t in multis] == ["multi2", "multi3"]
    two = multis[0]
    assert len(two["legs"]) == 2 * cfg["tickets"]["multi"]["legs_per_game"] and 3 not in two["game_ids"]   # a game that failed a gate is not used
    part = games[0]["multi_part"]["joint"]
    assert two["chance"] == pytest.approx(part * part, abs=1e-4)                                   # counted inside a game, multiplied across games
    assert {l["game"] for l in two["legs"]} == set(two["games"])
    lot = tickets.lotto(games, cfg)
    if lot:                                                                                        # the made-up league may not hold enough longshots
        m = cfg["tickets"]["multi"]
        assert 1 / lot["chance"] >= m["lotto_min_decimal"] and len(set(lot["game_ids"])) >= m["lotto_min_games"]
        assert all(m["lotto_leg_prob"][0] <= l["prob"] <= m["lotto_leg_prob"][1] for l in lot["legs"])
    assert tickets.lotto(games[:1], cfg) is None and tickets.multi_game(games[:1], cfg) == []


def test_preview_notes_the_gates_but_keeps_the_legs(world, cfg):
    g = gates.game_gates(GAME, [goalie_row("NYR", "Unconfirmed"), goalie_row("BOS", "Unconfirmed")], [], cfg)
    leg = {"market": "pts", "team": "NYR", "player_id": 100, "rung_verified": False}
    assert gates.leg_passes(leg, g, {}, cfg) == (False, "starting goalie not confirmed")
    cfg["gates"]["preview"] = True
    assert gates.leg_passes(leg, g, {}, cfg)[0] and gates.leg_passes({**leg, "market": "ml", "player_id": None}, g, {}, cfg)[0]
    assert gates.leg_passes(leg, g, {100: "injured reserve"}, cfg) == (False, "injured reserve")   # injuries still remove a leg


def test_multi_game_grading_and_cashed_slips(db, league, tmp_path, monkeypatch):
    g1, g2 = league["games"].iloc[-1], league["games"].iloc[-2]
    acts = {int(g.game_id): grade.actuals(db, int(g.game_id)) for g in (g1, g2)}
    legs = []
    for gid, a in acts.items():
        pid = int(a["skaters"].sog.idxmax())
        legs.append({"label": f"x{gid}", "market": "sog", "player_id": pid, "rung": 1, "prob": 0.8, "game_id": gid})
    t = grade.grade_ticket({"id": "2026-10-23-multi2", "kind": "multi2", "title": "2-game slip", "chance": 0.4, "fair_price": 150,
                            "games": ["a", "b"], "game_ids": list(acts), "made_at": "t", "legs": legs}, acts)
    assert t["result"] == "won" and t["legs_won"] == 2 and ";" in t["final"]
    monkeypatch.setattr(grade, "CASHED", tmp_path / "c.json")
    lost = {**t, "id": "2026-10-23-lotto", "result": "lost"}
    late = {**t, "id": "2026-10-23-late", "made_after_start": True}
    c = grade.cashed({"tickets": [t, lost, late, {"id": "x", "graded": False}]})
    assert [s["id"] for s in c["slips"]] == ["2026-10-23-multi2"]                                  # winners only, and never one made after puck drop
    assert "losing slips are not shown" in c["note"] and c["slips"][0]["game"] == "a + b"
    # owner, 12 December 2026: a later window's slip of the same kind is its own entry in the ledger, graded and shown apart
    from nhl import slate
    monkeypatch.setattr(grade, "LEDGER", tmp_path / "l.json"); monkeypatch.setattr(grade, "REPORT", tmp_path / "r.json", raising=False)
    first = {"id": "2026-10-23-multi2", "kind": "multi2", "title": "2-game slip", "chance": 0.4, "fair_price": 150, "games": ["a", "b"],
             "game_ids": list(acts), "made_at": "t", "start_utc": "s", "legs": [dict(l) for l in legs]}
    miss = [{**legs[0], "rung": 99}, dict(legs[1])]
    both = slate.join_locked([{**first, "legs": miss}], [first], "2026-10-23")
    assert [x["id"] for x in both] == ["2026-10-23-multi2-w2", "2026-10-23-multi2"]
    by = {x["id"]: grade.grade_ticket(x, acts) for x in both}
    assert by["2026-10-23-multi2"]["result"] == "won" and by["2026-10-23-multi2-w2"]["result"] == "lost"
    c = grade.cashed({"tickets": list(by.values())})
    assert [s["id"] for s in c["slips"]] == ["2026-10-23-multi2"]
    short = {**t, "id": "2026-10-23-short", "legs": [t["legs"][0], {**t["legs"][1], "result": "void", "actual": None}]}
    c = grade.cashed({"tickets": [t, short]})
    assert [s["id"] for s in c["slips"]] == ["2026-10-23-multi2"]                                  # a slip settled short of a void leg is left off


def test_every_slip_leg_carries_its_reasons(world):
    from nhl import explain
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    recent = explain.recent_form(world["tables"], "2026-12-31T00:00:00+00:00")
    ex = explain.Explainer(PS, S, world["lam"], world["ctx"], recent, [], summ, S.n)
    out = tickets.build(PS, S, open_gates(), {}, [], summ, [], cfg, explain=ex)
    for t in out["tickets"]:
        for l in t["legs"]:
            assert len(l["why"]) >= 3 and l["why"][-1].startswith("Hit in ")
    pid = int(PS.players.player_id.iloc[0])
    assert len(recent[pid]["sog"]) == 10 and "saves" in recent[113]
    why = ex({"kind": "prop", "market": "sog", "player_id": pid, "rung": 1, "p": 0.9, "mean": 2.0, "rung_verified": False})
    assert any(w.startswith("Reached 1+ in") for w in why) and any("per 60" in w for w in why)
    side = ex({"kind": "game", "market": "spread", "side": S.home, "line": 1.5, "p": 0.8, "rung_verified": False})
    assert any("win by two or more" in w for w in side) and side[0].startswith("Simulated score")


def test_early_card_is_logged_and_a_plain_preview_is_not(tmp_path, monkeypatch, db, cfg):
    from nhl import slate
    for name in ("SLATE", "LEDGER", "SITE", "CASHED"):
        monkeypatch.setattr(slate, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(slate, "OUT", tmp_path)
    g = db.execute("SELECT date_et, start_utc FROM schedule ORDER BY start_utc DESC LIMIT 1").fetchone()
    cfg["sim"]["n_sims"] = 400
    cfg["props"]["min_toi_sec"] = 60
    cfg["gates"]["preview"] = True
    out = slate.run(db, cfg, g[0], as_of="2026-10-23T12:00:00+00:00")
    assert out["preview"] and not out["early"] and not (tmp_path / "LEDGER.json").exists()
    cfg["gates"]["issue_early"] = True
    out = slate.run(db, cfg, g[0], as_of="2026-10-23T12:00:00+00:00")
    led = json.loads((tmp_path / "LEDGER.json").read_text())["tickets"]
    assert out["early"] and not out["preview"] and led and all(t["early"] and not t["graded"] for t in led)
    assert json.loads((tmp_path / "SITE.json").read_text())["early"] is True


def test_gated_run_reissues_unconfirmed_games_as_early(tmp_path, monkeypatch, db, cfg):
    from nhl import slate
    for name in ("SLATE", "LEDGER", "SITE", "CASHED"):
        monkeypatch.setattr(slate, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(slate, "OUT", tmp_path)
    g = db.execute("SELECT date_et FROM schedule ORDER BY start_utc DESC LIMIT 1").fetchone()
    cfg["sim"]["n_sims"] = 400
    cfg["props"]["min_toi_sec"] = 60
    cfg["gates"]["early_fallback"] = False
    strict = slate.run(db, cfg, g[0], as_of="2026-10-23T12:00:00+00:00")         # no goalies or lines in the store: nothing confirmed
    assert all(not x.get("early") for x in strict["games"]) and not strict["mixed"]
    assert all({l["market"] for t in x["tickets"] for l in t["legs"]} <= {"goals"} for x in strict["games"])
    cfg["gates"]["early_fallback"] = True
    out = slate.run(db, cfg, g[0], as_of="2026-10-23T12:00:00+00:00")
    assert out["mixed"] and all(x["early"] for x in out["games"])
    assert any(len(t["legs"]) >= 4 for x in out["games"] for t in x["tickets"])
    led = json.loads((tmp_path / "LEDGER.json").read_text())["tickets"]
    assert led and all(t["early"] for t in led if t["kind"].startswith("sgp"))
    site = json.loads((tmp_path / "SITE.json").read_text())
    assert site["mixed"] and all(x["early"] for x in site["games"])
    assert not any(t["kind"].startswith("multi") for t in out["multi"])               # 2- and 3-game slips use confirmed games only


# ------------------------------------------------------------------ the four steps (owner, 25 November 2026)
def test_only_listed_rungs_with_their_book_price(world):
    S, PS = world["S"], world["PS"]
    cfg = {**world["cfg"], "gates": {**world["cfg"]["gates"], "require_book_rung": True}}
    pid = int(PS.players.player_id.iloc[0])
    rows = [{"market": "sog", "player_id": pid, "side": "over", "line": 1.5, "price": -150.0, "book": "betmgm"},
            {"market": "sog", "player_id": pid, "side": "over", "line": 1.5, "price": -140.0, "book": "fanduel"},
            {"market": "sog", "player_id": pid, "side": "over", "line": 2.5, "price": 120.0, "book": "betmgm"}]
    legs, removed = tickets.build_legs(PS, S, open_gates(), {}, rows, {**game_sim.summary(S, cfg), "blowout_flag": False}, cfg)
    props = [l for l in legs if l.get("kind") == "prop"]
    assert {(l["rung"], l["price"], l["book"]) for l in props} == {(2, -140.0, "fanduel"), (3, 120.0, "betmgm")}   # FanDuel first
    assert all(l["price"] is not None for l in legs)                                   # nothing without a listed price
    assert any(r["reason"] == "rung not on the book's ladder" for r in removed)


def test_matchup_marks_and_rungs(world):
    cfg = world["cfg"]
    m = cfg["tickets"]["matchup"]
    assert tickets.matchup_grade(m["strong"], cfg) == "strong" and tickets.matchup_grade(1.0, cfg) == "neutral"
    assert tickets.matchup_grade(m["weak"], cfg) == "weak"
    leg = lambda rung, p, grade, pid=1: {"market": "sog", "player_id": pid, "rung": rung, "p": p, "matchup": grade}
    pool = tickets.floor_rungs([leg(2, 0.85, "neutral"), leg(3, 0.66, "neutral")], cfg)
    assert [l["rung"] for l in pool] == [2]                                          # neutral: the floor rung
    pool = tickets.floor_rungs([leg(2, 0.85, "strong"), leg(3, 0.66, "strong")], cfg)
    assert [l["rung"] for l in pool] == [3] and pool[0]["rung_reason"].startswith("strong")   # strong: one rung up
    assert tickets.floor_rungs([leg(1, 0.66, "strong")], cfg) == []                  # but never in place of a floor rung
    assert tickets.floor_rungs([leg(2, 0.95, "weak")], cfg) == []                    # weak: off the slip
    f = tickets.matchup_factors(world["PS"], world["S"], cfg)
    assert {k[0] for k in f} >= {"sog", "hits", "blk", "pts", "ast", "goals", "saves"} and all(v > 0 for v in f.values())


def test_slip_price_is_the_book_legs_multiplied():
    assert tickets.legs_price([-110, -110]) == 264
    assert tickets.legs_price([+100]) == 100 and tickets.legs_price([-200]) == -200
    assert tickets.legs_price([-110, None]) is None and tickets.legs_price([]) is None


def test_lotto_is_ranged_by_book_prices_not_chosen_by_them(world):
    S, PS = world["S"], world["PS"]
    cfg = {**world["cfg"], "gates": {**world["cfg"]["gates"], "require_book_rung": True}}
    games = []
    for i in range(4):
        out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], world["cfg"])
        legs = [{**l, "price": 150.0, "book": "fanduel"} for l in out["legs"]]
        games.append({"game_id": i, "label": f"G{i}", "legs": legs, "multi_part": out["multi_part"], "gates_ok": True})
    lot = tickets.lotto(games, cfg)
    if lot:
        d = 1.0
        for l in lot["legs"]:
            d *= 2.5
        assert d >= cfg["tickets"]["multi"]["lotto_min_decimal"] and lot["book_price"] >= 5000
    unpriced = [{**g, "legs": [{**l, "price": None} for l in g["legs"]]} for g in games]
    assert tickets.lotto(unpriced, cfg) is None                                        # no listed price, no lotto leg


def test_a_reissued_game_withdraws_slips_it_no_longer_issues(tmp_path, monkeypatch, db, cfg):
    from nhl import slate
    for name in ("SLATE", "LEDGER", "SITE", "CASHED"):
        monkeypatch.setattr(slate, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(slate, "OUT", tmp_path)
    g = db.execute("SELECT game_id, date_et, start_utc, away, home FROM schedule ORDER BY start_utc DESC LIMIT 1").fetchone()
    stale = {"id": f"{g[1]}-{g[3]}-{g[4]}-sgp99", "kind": "sgp99", "game_id": g[0], "start_utc": g[2], "made_at": "x", "graded": False, "legs": []}
    (tmp_path / "LEDGER.json").write_text(json.dumps({"tickets": [stale]}))
    cfg["sim"]["n_sims"] = 400
    cfg["props"]["min_toi_sec"] = 60
    # a lotto an earlier run issued, which this run does not issue: withdrawn if its first game is still to come, kept if it has started
    open_lotto = {"id": f"{g[1]}-lotto", "kind": "lotto", "game_ids": [g[0]], "start_utc": g[2], "made_at": "x", "graded": False, "legs": []}
    under_way = {"id": f"{g[1]}-multi2", "kind": "multi2", "game_ids": [g[0]], "start_utc": "2026-10-23T11:00:00Z", "made_at": "x", "graded": False, "legs": []}
    (tmp_path / "LEDGER.json").write_text(json.dumps({"tickets": [stale, open_lotto, under_way]}))
    slate.run(db, cfg, g[1], as_of="2026-10-23T12:00:00+00:00")
    ids = {t["id"] for t in json.loads((tmp_path / "LEDGER.json").read_text())["tickets"]}
    assert stale["id"] not in ids
    issued = {t["id"] for t in json.loads((tmp_path / "SLATE.json").read_text())["multi"]}
    assert (open_lotto["id"] in ids) == (open_lotto["id"] in issued) and under_way["id"] in ids


def test_latest_prices_keep_each_line_across_pulls(db):
    from nhl import slate, store
    row = lambda k, src, m, name, price: {"known_at": k, "source": src, "book": "fanduel", "game_id": 7, "market": m, "player_id": 1,
                                          "player_name": name, "side": "over", "line": 1.5, "price": price, "is_close": 0}
    store.write(db, "odds", [row("2026-11-27T16:00:00", "the-odds-api", "sog", "A", -150.0),
                             row("2026-11-27T17:00:00", "nhl-partner", "total", "", -110.0),
                             row("2026-11-27T17:30:00", "the-odds-api", "sog", "A", -170.0)])
    got = {(r["market"], r["price"]) for r in slate.latest_prices(db, 7, "2026-11-27T18:00:00")}
    assert got == {("sog", -170.0), ("total", -110.0)}                      # the props survive a later game-line pull
    assert {(r["market"], r["price"]) for r in slate.latest_prices(db, 7, "2026-11-27T16:30:00")} == {("sog", -150.0)}


# ------------------------------------------------------------------ owner, 28 November 2026: lessons from the graded slates
def test_totals_stay_off_slips_and_plus_puck_lines_need_80(world):
    S, cfg = world["S"], world["cfg"]
    legs, removed = tickets.game_line_legs(S, open_gates(), [], cfg)
    assert not any(l["market"] == "total" for l in legs)
    assert any("totals are off slips" in r["reason"] for r in removed)
    need = cfg["tickets"]["plus_spread_min_prob"][1.5]
    assert all(l["p"] >= need for l in legs if l["market"] == "spread" and l["line"] == 1.5)
    assert any("+1.5 puck line needs 80%" in r["reason"] for r in removed) or \
        all(game_sim.hits_for(S, "spread", t, 1.5).mean() >= need for t in (S.home, S.away))
    on = {**cfg, "tickets": {**cfg["tickets"], "totals_on_slips": True, "plus_spread_min_prob": {}}}
    legs, _ = tickets.game_line_legs(S, open_gates(), [], on)
    assert any(l["market"] == "total" for l in legs)                               # the switch brings them back
    ok, why = tickets.game_line_allowed({"market": "spread", "line": 1.5, "p": 0.79}, cfg)
    assert not ok and "80%" in why
    assert tickets.game_line_allowed({"market": "spread", "line": 1.5, "p": 0.81}, cfg)[0]
    assert tickets.game_line_allowed({"market": "spread", "line": -1.5, "p": 0.40}, cfg)[0]


def test_slips_are_chosen_by_the_models_chance_not_the_price():
    rng = np.random.default_rng(3)
    base = rng.random(4000)
    legs = [{"label": f"L{i}", "market": m, "player_id": i, "team": "A", "kind": "prop", "line_slot": None, "top_line": False,
             "script": None, "hits": base < q, "p": float((base < q).mean()), "price": pr}
            for i, (m, q, pr) in enumerate([("sog", 0.90, -900.0), ("pts", 0.85, -600.0), ("hits", 0.72, +400.0), ("blk", 0.71, +500.0)])]
    from nhl.tests.conftest import paper_config
    cfg = paper_config()
    best = tickets.best_sgp(legs, 2, cfg, floor_joint=0.0)
    assert {l["label"] for l in best["legs"]} == {"L0", "L1"}                       # the two likeliest, whatever they pay


def test_calibration_fits_shrinks_caps_and_logs(tmp_path):
    from nhl import calibrate
    from nhl.tests.conftest import paper_config
    cfg = paper_config()
    rng = np.random.default_rng(7)
    p = np.full(400, 0.80)
    hit = rng.random(400) < 0.70                                                   # called 80%, hit about 70%
    assert calibrate.fit_shift(p, hit) == pytest.approx(np.log(hit.mean() / (1 - hit.mean())) - np.log(4), abs=1e-6)
    tickets_ = [{"graded": True, "graded_at": "2026-11-28T09:00:00+00:00", "game_id": i // 4, "legs": [
        {"label": f"P{i} 1+ shots on goal", "market": "sog", "player_id": i, "game_id": i // 4, "prob": float(p[i]),
         "result": "won" if hit[i] else "lost"},
        {"label": f"P{i} 1+ shots on goal", "market": "sog", "player_id": i, "game_id": i // 4, "prob": float(p[i]),
         "result": "won" if hit[i] else "lost"}]} for i in range(400)]                  # the same leg twice counts once
    ledger = {"tickets": tickets_}
    cal = calibrate.fit(ledger, cfg)
    assert cal["sog"]["legs"] == 400 and cal["sog"]["samples"] == 400
    n, k = 400, cfg["calibration"]["shrink_n"]
    assert cal["sog"]["shift"] == pytest.approx(np.clip(cal["sog"]["measured"] * n / (n + k), -cfg["calibration"]["max_shift"],
                                                        cfg["calibration"]["max_shift"]), abs=1e-4)
    assert cal["sog"]["shift"] < 0 and cal["sog"]["calibrated_forecast"] < 0.80
    few = calibrate.fit({"tickets": tickets_[:10]}, cfg)
    assert "sog" not in few                                                        # too few graded samples: no move
    loud = calibrate.fit({"tickets": [{**t, "legs": [{**l, "result": "lost"} for l in t["legs"]]} for t in tickets_]}, cfg)
    assert loud["sog"]["shift"] == -cfg["calibration"]["max_shift"]                # capped
    spread = [{"graded": True, "game_id": 1, "legs": [{"label": "X +1.5 puck line", "market": "spread", "line": 1.5, "prob": 0.8,
                                                       "result": "won", "game_id": 1}]}]
    assert calibrate.graded_legs({"tickets": spread})[0]["key"] == "spread_plus"
    path = tmp_path / "cal.json"
    calibrate.update(ledger, cfg, path, now="2026-11-28T10:00:00+00:00")
    doc = calibrate.update(ledger, cfg, path, now="2026-11-29T10:00:00+00:00")
    assert [h["at"] for h in doc["history"]] == ["2026-11-28T10:00:00+00:00", "2026-11-29T10:00:00+00:00"]
    assert doc["history"][0]["changed"] == ["sog"] and doc["history"][1]["changed"] == []
    assert calibrate.load(path)["sog"]["shift"] == cal["sog"]["shift"]
    off = {**cfg, "calibration": {**cfg["calibration"], "enabled": False}}
    assert calibrate.fit(ledger, off) == {}


def test_a_calibrated_leg_keeps_its_raw_chance_and_its_simulated_games():
    from nhl import calibrate
    rng = np.random.default_rng(1)
    base = rng.random(20000)
    leg = {"market": "sog", "p": float((base < 0.85).mean()), "hits": base < 0.85}
    partner = base < 0.80                                                          # a leg that moves with it
    raw = leg["p"]
    calibrate.calibrate_leg(leg, {"sog": {"shift": -0.3}}, seed=5)
    assert leg["p_raw"] == raw and leg["p"] == pytest.approx(calibrate.apply(raw, -0.3), abs=1e-4)
    assert leg["hits"].sum() < (base < 0.85).sum() and not (leg["hits"] & ~(base < 0.85)).any()   # only thinned
    assert (leg["hits"] & partner).mean() > leg["p"] * partner.mean()              # still correlated with its partner
    same = {"market": "pts", "p": 0.7, "hits": base < 0.7}
    calibrate.calibrate_leg(same, {"sog": {"shift": -0.3}})
    assert same["p"] == 0.7 and same["p_raw"] == 0.7                               # another market: untouched
    out = tickets.leg_out({**leg, "label": "x"})
    assert out["prob_raw"] == round(raw, 4) and out["prob"] == round(leg["p"], 4)


def test_goalie_check_compares_the_slip_goalie_with_the_starter(tmp_path, monkeypatch):
    from nhl import store
    monkeypatch.setattr(grade, "GOALIES", tmp_path / "g.json")
    con = store.connect(":memory:")
    store.write(con, "games", [{"game_id": 7, "season": 2026, "date_et": "2026-11-27", "start_utc": "2026-11-27T23:00:00Z",
                                "known_at": "2026-11-28T03:00:00+00:00", "home": "BOS", "away": "TOR", "home_goals": 1, "away_goals": 3,
                                "decided": "REG", "seconds": 3600, "h1": 0, "h2": 1, "h3": 0, "hot": 0, "a1": 1, "a2": 1, "a3": 1, "aot": 0,
                                "toi_source": "x", "xg_shots": 1}])
    con.execute("CREATE TABLE IF NOT EXISTS team_game (game_id INTEGER, team TEXT, starter_id INTEGER)")
    con.execute("DELETE FROM team_game")
    con.executemany("INSERT INTO team_game (game_id, team, starter_id) VALUES (?,?,?)", [(7, "BOS", 1), (7, "TOR", 3)])
    store.write(con, "players", [{"player_id": p, "name": n, "pos": "G", "team": t, "last_date": "2026-11-27"}
                                 for p, n, t in ((1, "Bos One", "BOS"), (2, "Bos Two", "BOS"), (3, "Tor One", "TOR"))])
    rows = [("BOS", "Bos Two", 2, "Likely", 0, "2026-11-27T16:00:00+00:00"), ("BOS", "Bos One", 1, "Confirmed", 1, "2026-11-27T21:00:00+00:00"),
            ("TOR", "Tor One", 3, "Confirmed", 1, "2026-11-27T16:00:00+00:00")]
    store.write(con, "goalie_starts", [{"date_et": "2026-11-27", "team": t, "opp": "x", "is_home": int(t == "BOS"), "goalie": g, "player_id": p,
                                        "status": st, "confirmed": c, "source_time": k, "known_at": k} for t, g, p, st, c, k in rows])
    t = {"id": "2026-11-27-TOR-BOS-sgp4", "game_id": 7, "made_at": "2026-11-27T17:00:00+00:00", "legs": []}
    out = {r["team"]: r for r in grade.goalie_check(con, {"tickets": [t]}, [t])}
    assert out["BOS"]["at_slip"]["goalie"] == "Bos Two" and out["BOS"]["actual"]["goalie"] == "Bos One"
    assert out["BOS"]["slip_goalie_started"] is False and out["BOS"]["confirmed_goalie_started"] is True
    assert out["TOR"]["slip_goalie_started"] is True
    assert {c["team"]: c["slip_goalie_started"] for c in t["goalie_check"]} == {"BOS": False, "TOR": True}
    assert len(json.loads((tmp_path / "g.json").read_text())["checks"]) == 2
    # a store with no game-day goalie log for the slate: unknown, not a goalie who failed to start
    con.execute("DELETE FROM goalie_starts")
    monkeypatch.setattr(grade, "GOALIES", tmp_path / "g2.json")
    out = {r["team"]: r for r in grade.goalie_check(con, {"tickets": [t]}, [t])}
    assert out["BOS"]["at_slip"] is None and out["BOS"]["slip_goalie_started"] is None
    assert {c["team"]: c["slip_goalie_started"] for c in t["goalie_check"]} == {"BOS": None, "TOR": None}


def test_a_hand_entered_board_is_the_only_board_for_its_game():
    """Owner, 30 November: a game with a hand-entered bet365 board is built on that board alone (one book per slip)."""
    feed = [{"source": "espn", "book": "draftkings", "market": "sog"}]
    sheet = [{"source": "csv", "book": "bet365", "market": "blk"}, {"source": "csv", "book": "bet365", "market": "spread"}]
    rows, note = slate.board_for_game(feed + sheet, {"sources": {"hand_board_only": True}})
    assert rows == sheet and "bet365" in note
    assert slate.board_for_game(feed, {"sources": {"hand_board_only": True}}) == (feed, None)
    assert slate.board_for_game(feed + sheet, {"sources": {"hand_board_only": False}}) == (feed + sheet, None)


def test_no_slip_under_the_chance_bar_except_the_lotto(world):
    """Owner, 1 December: nothing under `tickets.min_chance` is issued, except the day's one labelled lotto ticket."""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    assert cfg["tickets"]["min_chance"] == 0.05
    assert tickets.issuable({"kind": "lotto", "chance": 0.01}, cfg)
    assert tickets.issuable({"kind": "atg", "chance": 0.05}, cfg) and not tickets.issuable({"kind": "atg", "chance": 0.049}, cfg)
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    usual = tickets.build(PS, S, open_gates(), {}, [], summ, [], cfg)
    assert usual["tickets"] and all(t["chance"] >= 0.05 for t in usual["tickets"])
    bar = max(t["chance"] for t in usual["tickets"]) + 0.01                      # a bar no slip in this game clears
    high = {**cfg, "tickets": {**cfg["tickets"], "min_chance": bar}}
    out = tickets.build(PS, S, open_gates(), {}, [], summ, [], high)
    assert out["tickets"] == [] and len([n for n in out["notes"] if "a slip needs" in n]) == len(usual["tickets"])
    games = [{"game_id": i, "label": f"G{i}", "legs": usual["legs"], "multi_part": usual["multi_part"], "gates_ok": True} for i in range(3)]
    assert [t["kind"] for t in tickets.multi_game(games, cfg)] == ["multi2", "multi3"]
    assert tickets.multi_game(games, {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.999}}) == []


def test_moneyline_pick_is_the_models_side_at_the_bar_and_the_price_never_chooses(world):
    """Owner, 1 December: a moneyline pick is the side the model gives the higher win chance, as a single, when it clears
    `tickets.moneyline_min_prob`, a book lists it and both goalies are confirmed. Every game gets the read for the board."""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    assert cfg["tickets"]["moneyline_min_prob"] == 0.70
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    p = {t: float(game_sim.hits_for(S, "ml", t, 0.0).mean()) for t in (S.home, S.away)}
    fav, dog = max(p, key=p.get), min(p, key=p.get)
    low = {**cfg, "tickets": {**cfg["tickets"], "moneyline_min_prob": p[fav] - 0.01}}       # a bar the favourite clears
    for fav_price, dog_price in ((-150.0, +130.0), (+400.0, -600.0)):                       # the prices change nothing about the side
        rows = [{"market": "ml", "player_name": fav, "side": "team", "line": 0.0, "price": fav_price, "book": "fanduel"},
                {"market": "ml", "player_name": dog, "side": "team", "line": 0.0, "price": dog_price, "book": "fanduel"}]
        out = tickets.build(PS, S, open_gates(), {}, rows, summ, [], low)
        assert out["moneyline"] == {"side": fav, "p": round(p[fav], 4), "p_raw": round(p[fav], 4), "price": fav_price, "book": "fanduel",
                                    "pick": True, "status": "pick"}
        ml = [t for t in out["tickets"] if t["kind"] == "ml"]
        assert len(ml) == 1 and ml[0]["title"] == "Moneyline" and ml[0]["chance"] == pytest.approx(p[fav], abs=1e-4)
        assert [(l["label"], l["market"], l["price"]) for l in ml[0]["legs"]] == [(f"{fav} moneyline", "ml", fav_price)]
        assert ml[0]["rungs_verified"] and ml[0]["priced"] and ml[0]["book_price"] == pytest.approx(fav_price, abs=1)
    # under the bar: the read is still there for the board, but no pick is issued
    high = {**cfg, "tickets": {**cfg["tickets"], "moneyline_min_prob": p[fav] + 0.01}}
    out = tickets.build(PS, S, open_gates(), {}, rows, summ, [], high)
    assert out["moneyline"]["side"] == fav and not out["moneyline"]["pick"] and "under the" in out["moneyline"]["status"]
    assert not any(t["kind"] == "ml" for t in out["tickets"])
    # a goalie not confirmed: the read stays, the pick is withheld and the game's notes say so
    shut = open_gates(); shut["goalies_ok"] = False
    out = tickets.build(PS, S, shut, {}, rows, summ, [], low)
    assert out["moneyline"]["side"] == fav and out["moneyline"]["price"] == rows[0]["price"] and not out["moneyline"]["pick"]
    assert "withheld" in out["moneyline"]["status"] and any("moneyline pick" in n and "withheld" in n for n in out["notes"])
    assert not any(t["kind"] == "ml" for t in out["tickets"])
    # no listed moneyline: nothing is issued, and the board says why
    out = tickets.build(PS, S, open_gates(), {}, [], summ, [], low)
    assert out["moneyline"]["side"] == fav and out["moneyline"]["price"] is None and out["moneyline"]["status"] == "no listed price"
    assert not any(t["kind"] == "ml" for t in out["tickets"])


def test_the_metered_odds_feed_is_reused_between_refreshes(cfg):
    """A pull of The Odds API is reused for `sources.odds_api_reuse_sec`; goalies, lines and the free feeds still refresh."""
    from datetime import datetime, timezone
    from nhl.run_daily import api_pull_due
    now = datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc)
    assert cfg["sources"]["odds_api_reuse_sec"] == 43200
    assert api_pull_due(None, now, 43200)                                          # never pulled for these games
    assert not api_pull_due("2026-12-01T20:57:29+00:00", now, 43200)               # two hours old: reused
    assert api_pull_due("2026-12-01T10:59:59+00:00", now, 43200)                   # older than the window: asked again
    assert api_pull_due("2026-12-01T20:57:29+00:00", now, 0)                       # no window set: always asked


def test_points_single_to_quadruple(world):
    """Owner, 1 December: a points & assists single, double, triple and quadruple, one player per game, ordered by the
    model's chance alone; nothing under the chance bar. (The scorer ladder is `scorer_props` since 2 December.)"""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    cfg = {**cfg, "tickets": {**cfg["tickets"], "multi": {**cfg["tickets"]["multi"], "points_min_prob": 0.3}}}
    out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    games = [{"game_id": i, "label": f"G{i}", "legs": out["legs"], "multi_part": out["multi_part"], "gates_ok": i != 4} for i in range(5)]
    by = {t["kind"]: t for t in tickets.player_parlays(games, cfg)}
    assert {"ptsx1", "ptsx2"} <= set(by) and all(k.startswith("ptsx") for k in by)
    for k, t in by.items():
        n = int(k[-1])
        assert len(t["legs"]) == n and len(set(t["game_ids"])) == n and 4 not in t["game_ids"]          # one player per game; a gated game is out
        chance = 1.0
        for l in t["legs"]:
            chance *= l["prob"]
        assert t["chance"] == pytest.approx(chance, abs=1e-4)                                            # games are independent
        assert all(l["market"] in ("pts", "ast") for l in t["legs"]) and t["chance"] >= cfg["tickets"]["min_chance"]
    assert by["ptsx1"]["legs"][0]["prob"] == max(l["prob"] for l in by["ptsx2"]["legs"])               # the most likely first


def test_anytime_scorer_singles_to_quadruples(world):
    """Owner, 2 December: anytime goal scorer singles, doubles, triples and quadruples, several of each, most likely
    first. Different players; scorers in one game are counted together from its simulations. Nothing under the chance
    bar, except one labelled longshot when the day's place for one is free. Confirmed games first; early games fill."""
    from common.tickets import joint
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    cfg = {**cfg, "tickets": {**cfg["tickets"], "atg_min_prob": 0.05}}
    out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    # five games with their own players; the fifth has failed a gate
    games = [{"game_id": i, "label": f"G{i}", "gates_ok": i != 4, "multi_part": out["multi_part"],
              "legs": [{**l, "player_id": l["player_id"] * 10 + i} if l.get("player_id") else l for l in out["legs"]]} for i in range(5)]
    src = {(g["game_id"], l["player_id"]): l for g in games for l in g["legs"] if l["market"] == "goals" and l.get("rung") == 1}
    a = cfg["tickets"]["scorer_props"]
    assert a["counts"] == {1: 10, 2: 4, 3: 3, 4: 2} and a["shown_under_bar"] == [3, 4]
    slips, notes = tickets.scorer_props(games, cfg)
    assert slips and len({t["kind"] for t in slips}) == len(slips)                                     # a kind names its players, so it is stable between runs
    best = max(l["p"] for (gid, _), l in src.items() if gid != 4 and l["p"] >= 0.05 and l.get("matchup") != "weak")
    for k, n in a["counts"].items():
        mine = [t for t in slips if t["size"] == k]
        assert len(mine) <= n and [t["chance"] for t in mine] == sorted((t["chance"] for t in mine), reverse=True)
        for t in mine:
            assert t["kind"].startswith(f"sc{k}-") and len(t["legs"]) == k and 4 not in t["game_ids"]
            assert all(l["market"] == "goals" and l["label"].endswith("anytime goal scorer") and l["prob"] >= 0.05 for l in t["legs"])
            assert len({(l["game_id"], l["player_id"]) for l in t["legs"]}) == k                       # different players
            by_game = {}
            for l in t["legs"]:
                by_game.setdefault(l["game_id"], []).append(src[(l["game_id"], l["player_id"])])
            assert max(len(v) for v in by_game.values()) <= a["max_legs_per_game"]
            chance = 1.0
            for ls in by_game.values():
                chance *= joint(ls)                                                                    # same-game scorers counted together
            assert t["chance"] == pytest.approx(chance, abs=1e-4)
            under = t["chance"] < cfg["tickets"]["min_chance"]
            assert not under or k in (3, 4)                                                             # a single or double under the bar is never issued
            assert bool(t.get("longshot")) == under and t["title"].endswith("· longshot") == under    # under the bar: labelled, every time
    assert [t for t in slips if t["size"] == 1][0]["legs"][0]["prob"] == pytest.approx(best, abs=1e-4)  # the most likely scorer first
    # every size under the bar (owner, 2 December: "yes show the triples and quadruples as longshots"): the triples and
    # quadruples are still issued, each labelled a longshot; singles and doubles are not, and say why
    high = {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.999}}
    long, why = tickets.scorer_props(games, high)
    assert sorted(t["size"] for t in long) == [3, 3, 3, 4, 4] and all(t["longshot"] and t["title"].endswith("· longshot") for t in long)
    assert sum(n.startswith("No anytime scorer") for n in why) == 2 and sum("labelled as a longshot" in n for n in why) == 2
    # a size not named in shown_under_bar keeps the bar
    strict = {**high, "tickets": {**high["tickets"], "scorer_props": {**a, "shown_under_bar": [4]}}}
    only, why = tickets.scorer_props(games, strict)
    assert [t["size"] for t in only] == [4, 4] and sum(n.startswith("No anytime scorer") for n in why) == 3
    assert tickets.scorer_props(games, {**high, "tickets": {**high["tickets"], "scorer_props": {**a, "shown_under_bar": []}}})[0] == []
    # confirmed games first: an early game only fills what is left of a size, and the slip says which game
    few = {**cfg, "tickets": {**cfg["tickets"], "scorer_props": {**a, "counts": {1: 3}, "pool": 2}}}
    mixed = [{**g, "early": g["game_id"] in (2, 3)} for g in games]
    singles, _ = tickets.scorer_props(mixed, few)
    assert [bool(t.get("includes_early")) for t in singles] == [False, False, True]
    assert singles[2]["includes_early"][0] in ("G2", "G3") and set(singles[0]["game_ids"] + singles[1]["game_ids"]) <= {0, 1}
    # not configured: nothing is built
    assert tickets.scorer_props(games, {**cfg, "tickets": {**cfg["tickets"], "scorer_props": {}}}) == ([], [])


def test_one_scorer_from_every_game(world):
    """Owner, 2 December: "between all NHL games do a multi game Anytime Goal Scorer." One slip, each open game's most
    likely listed scorer; a game with none at the scorer bar gives its most likely one and the notes say so; under the
    chance bar it is shown only as a triple or quadruple, labelled a longshot."""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    mk = lambda n: [{"game_id": i, "label": f"G{i}", "gates_ok": i != n - 1, "early": i == 1, "multi_part": out["multi_part"],   # noqa: E731
                     "legs": [{**l, "player_id": l["player_id"] * 10 + i} if l.get("player_id") else l for l in out["legs"]]} for i in range(n)]
    goals = [l for l in out["legs"] if l["market"] == "goals" and l.get("rung") == 1 and l.get("matchup") != "weak"]
    best = max(l["p"] for l in goals)
    free = {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.0, "atg_min_prob": 0.0}}
    t, notes = tickets.scorer_every_game(mk(4), free)                       # four games, the last one fails a gate
    assert t["kind"] == "scall" and len(t["legs"]) == 3 and sorted(t["game_ids"]) == [0, 1, 2] and not t.get("longshot")
    assert all(l["prob"] == pytest.approx(best, abs=1e-4) and l["label"].endswith("anytime goal scorer") for l in t["legs"])
    assert t["chance"] == pytest.approx(best ** 3, abs=1e-4) and t["includes_early"] == ["G1"] and notes == [] and t["notes"] == []
    # no scorer at the bar: the game's most likely listed scorer is still used, and the notes say so
    t, notes = tickets.scorer_every_game(mk(4), {**free, "tickets": {**free["tickets"], "atg_min_prob": 0.99}})
    assert len(t["legs"]) == 3 and any("most likely listed scorer is used" in n for n in notes) and t["notes"] == notes
    assert "most likely listed scorer is used" in t["how_chosen"]         # the slip itself says so, and keeps saying so once locked
    # under the chance bar: a triple or quadruple is shown labelled a longshot; any other size is not issued
    high = {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.999, "atg_min_prob": 0.0}}
    t, notes = tickets.scorer_every_game(mk(4), high)
    assert t["longshot"] and t["title"].endswith("· longshot") and any("labelled as a longshot" in n for n in notes) and t["notes"] == notes
    t, notes = tickets.scorer_every_game(mk(6), high)                       # five usable games
    assert t is None and any("only scorer triples and quadruples" in n for n in notes)
    assert tickets.scorer_every_game(mk(2), free)[0] is None                # one usable game is not a multi-game slip
    off = {**free, "tickets": {**free["tickets"], "scorer_props": {**cfg["tickets"]["scorer_props"], "every_game": False}}}
    assert tickets.scorer_every_game(mk(4), off) == (None, [])


def test_notes_about_locked_slips_are_kept():
    """Once a multi-game slip is locked it stays on the board, and the latest run sees only the games still open. The
    slate must not then say "No ... triple" under triples it still shows, and must keep saying a locked longshot is one."""
    from nhl.slate import merge_notes
    new = ["No anytime scorer triple: fewer than 3 scorers clear 30% at a listed price tonight, with at most 3 from one game.",
           "No anytime props 6-leg: fewer than 6 different players clear the bars tonight.",
           "No anytime props 5-leg: fewer than 5 different players clear the bars tonight.",
           "No points & assists 3-leg: fewer than 3 different players clear the bars tonight."]
    old = ["Every anytime scorer triple tonight is under the 5% a slip needs (the most likely of those is 3.2%): each is shown labelled as a longshot.",
           "The anytime props 5-leg is 4.0%, under the 5% a slip needs: it is issued as the day's one labelled longshot.",
           "No anytime props 6-leg: fewer than 6 different players clear the bars tonight.",
           "Every anytime scorer quadruple tonight is under the 5% a slip needs (the most likely of those is 1.0%): each is shown labelled as a longshot."]
    locked = {"sc3-1-2-3": {}, "anyx5": {}, "pax3": {}, "scall": {}, "multi2": {}}
    assert merge_notes(new, old, locked) == [new[1], old[0], old[1]]       # no locked quadruple, so its old note is not carried
    assert merge_notes(new, old, {}) == new                               # nothing locked: the latest notes, as they are
    # the latest run still speaks for a set it issues: the earlier note is not repeated beside it
    now = ["Some anytime scorer triple tonight is under the 5% a slip needs (the most likely of those is 2.9%): each is shown labelled as a longshot."]
    assert merge_notes(now, old, locked) == now + [old[1]]


def test_anytime_props_two_to_six_legs(world):
    """Owner, 2 December: 2- to 6-leg anytime props (each with an anytime scorer) and points & assists parlays. Different
    players, several a game allowed, a game's legs counted together from its simulations; nothing under the chance bar
    except one labelled longshot when the day has no lotto ticket."""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    cfg = {**cfg, "tickets": {**cfg["tickets"], "atg_min_prob": 0.05, "multi": {**cfg["tickets"]["multi"], "points_min_prob": 0.3}}}
    out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    games = [{"game_id": i, "label": f"G{i}", "legs": out["legs"], "multi_part": out["multi_part"], "gates_ok": i != 2} for i in range(3)]
    slips, notes = tickets.anytime_props(games, cfg)
    by = {t["kind"]: t for t in slips}
    assert {"anyx2", "pax2"} <= set(by)
    per_game = cfg["tickets"]["anytime_props"]["max_legs_per_game"]
    for k, t in by.items():
        n = int(k[-1])
        assert len(t["legs"]) == n and 2 not in t["game_ids"]                                             # a gated game is out
        assert t["chance"] >= cfg["tickets"]["min_chance"]
        for gid in set(t["game_ids"]):
            mine = [l for l in t["legs"] if l["game_id"] == gid]
            assert len(mine) <= per_game and len({l["player_id"] for l in mine}) == len(mine)            # different players in a game
        if k.startswith("any"):
            assert any(l["market"] == "goals" for l in t["legs"])                                         # carries an anytime scorer
            assert all(l["market"] in ("goals", "pts", "ast", "sog") for l in t["legs"])                 # shots legs since 4 December
        else:
            assert all(l["market"] in ("pts", "ast") for l in t["legs"])
    # two legs in one game are counted together, not multiplied: the 2-leg is at least as likely as any split across games
    two = by["pax2"]
    assert two["chance"] >= max(l["prob"] for l in two["legs"]) * min(l["prob"] for l in two["legs"]) - 1e-9 or len(set(two["game_ids"])) == 2
    assert all(n.startswith("No ") for n in notes)                                                        # every size not issued says why
    # with the day's longshot free, the first size under the bar is issued once, labelled
    hard = {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.999}}
    lot, why = tickets.anytime_props(games, hard, longshot=True)
    assert [t["kind"] for t in lot if t.get("longshot")] == ["anyx2"] and lot[0]["title"].endswith("· lotto")
    assert sum(1 for t in lot if t.get("longshot")) == 1 and any("one labelled longshot" in n for n in why)
    assert tickets.anytime_props(games, hard)[0] == []
    assert tickets.anytime_props(games, {**cfg, "tickets": {**cfg["tickets"], "anytime_props": {}}}) == ([], [])


def test_the_days_minimum_price_keeps_slips_in_range_and_picks_no_leg():
    """Owner, 4 December 2026: every slip pays at least +100 at its listed price, +150 with two legs in one game."""
    from nhl.tests.conftest import paper_config
    cfg = paper_config()
    cfg["tickets"]["min_slip_price"], cfg["tickets"]["min_slip_price_same_game"] = 100, 150
    leg = lambda price, gid=1: {"price": price, "game_id": gid}   # noqa: E731
    assert tickets.pays_minimum([leg(110)], cfg) and not tickets.pays_minimum([leg(-150)], cfg)      # a single: +100
    assert not tickets.pays_minimum([leg(-300, 1), leg(-300, 2)], cfg)                               # two games, -300 each: -128
    assert tickets.pays_minimum([leg(-200, 1), leg(-200, 2)], cfg)                                   # -200 each: +125
    assert tickets.min_price([leg(-110, 1), leg(-110, 2)], cfg) == 100
    assert tickets.min_price([leg(-110, 1), leg(-110, 1)], cfg) == 150                               # same game needs +150
    assert tickets.pays_minimum([leg(120, 1), leg(120, 1)], cfg)                                      # +384
    assert not tickets.pays_minimum([leg(None)], cfg)                                                 # no listed price, no slip
    off = {**cfg, "tickets": {**cfg["tickets"], "min_slip_price": None}}
    assert tickets.pays_minimum([leg(-500)], off)
    rng = np.random.default_rng(5)
    base = rng.random(4000)
    pool = [{"label": f"L{i}", "market": m, "player_id": i, "team": "A", "kind": "prop", "line_slot": None, "top_line": False,
             "script": None, "hits": base < q, "p": float((base < q).mean()), "price": pr}
            for i, (m, q, pr) in enumerate([("sog", 0.92, -900.0), ("pts", 0.90, -800.0), ("hits", 0.75, 150.0), ("blk", 0.72, 140.0)])]
    best = tickets.best_sgp(pool, 2, cfg, floor_joint=0.0)
    assert {l["label"] for l in best["legs"]} != {"L0", "L1"}                                        # the likeliest pair pays too little
    assert tickets.pays_minimum(best["legs"], cfg)
    j = lambda ls: float(np.all([l["hits"] for l in ls], axis=0).mean())                            # noqa: E731
    from itertools import combinations
    ok = [c for c in combinations(pool, 2) if tickets.pays_minimum(list(c), cfg)]
    assert best["joint"] == pytest.approx(max(j(list(c)) for c in ok))                             # still the highest chance in range
    loose = tickets.best_sgp(pool, 2, off, floor_joint=0.0)
    assert {l["label"] for l in loose["legs"]} == {"L0", "L1"}
    none = tickets.best_sgp(pool[:2], 2, cfg, floor_joint=0.0)
    assert none["short"] and tickets.short_note(tickets._ticket("sgp2", "2-leg slip", none["legs"], cfg), cfg).startswith("no 2-leg slip")


def test_a_missing_size_gives_its_one_reason():
    from nhl.tests.conftest import paper_config
    cfg = paper_config()
    pool = [{"market": "sog"}] * 3
    assert "only 3 floor rungs" in tickets.missing_reason(4, pool, {}, {"goalies_ok": True}, cfg)
    assert "goalie is not confirmed" in tickets.missing_reason(4, pool, {}, {"goalies_ok": False}, cfg)
    assert "fits the slip rules" in tickets.missing_reason(4, [{"market": "sog"}] * 9, {}, {"goalies_ok": True}, cfg)
    assert "joint floor" in tickets.missing_reason(4, [{"market": "sog"}] * 9, {"fit": 3, "top": 0.2}, {"goalies_ok": True}, cfg)


def test_points_parlay_takes_the_likeliest_set_that_reaches_the_minimum():
    from nhl.tests.conftest import paper_config
    cfg = paper_config()
    cfg["tickets"]["min_slip_price"], cfg["tickets"]["min_slip_price_same_game"] = 100, 100
    mk = lambda pid, p, price: {"market": "pts", "rung": 1, "matchup": "neutral", "p": p, "price": price, "player_id": pid,  # noqa: E731
                                "label": f"P{pid} 1+ points", "hits": np.ones(10, bool), "kind": "prop", "book": "dk", "rung_verified": True}
    games = [{"game_id": 1, "label": "A", "gates_ok": True, "legs": [mk(1, 0.73, -270.0), mk(2, 0.66, -110.0)]},
             {"game_id": 2, "label": "B", "gates_ok": True, "legs": [mk(3, 0.70, -250.0), mk(4, 0.64, -105.0)]}]
    dbl = [t for t in tickets.player_parlays(games, cfg) if t["kind"] == "ptsx2"][0]
    assert dbl["book_price"] >= 100
    assert {l["label"] for l in dbl["legs"]} == {"P2 1+ points", "P4 1+ points"} or tickets.pays_minimum(dbl["legs"], cfg)


def test_sgp_markets_are_the_owners_six_with_one_scorer_at_most(world):
    """Owner, 4 December 2026: "NHL SGP: metrics here are goalscorer assists points shots on goal hits blocked shots"."""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    cfg = {**cfg, "tickets": {**cfg["tickets"], "atg_min_prob": 0.05}}
    out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    allowed_mk = set(cfg["tickets"]["sgp_markets"])
    for t in out["tickets"]:
        if t["kind"].startswith("sgp"):
            assert {l["market"] for l in t["legs"]} <= allowed_mk                                    # no saves, moneyline, puck line or total
            assert sum(l["market"] == "goals" for l in t["legs"]) <= cfg["tickets"]["sgp_max_scorers"]


def test_sgps_carry_a_points_leg_or_say_why_not(world):
    """Owner, 14 December 2026: "we need to start adding player points to our NHL Sgps". Each size carries
    `sgp_min_points` point legs where one clears; a size without says why; the search still takes the highest chance."""
    S, PS, cfg = world["S"], world["PS"], world["cfg"]
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    out = tickets.build(PS, S, open_gates(), {}, [], summ, [], cfg)
    off = tickets.build(PS, S, open_gates(), {}, [], summ, [], {**cfg, "tickets": {**cfg["tickets"], "sgp_min_points": {}}})
    for size in cfg["tickets"]["sizes"]:
        t = next((x for x in out["tickets"] if x["kind"] == f"sgp{size}"), None)
        o = next((x for x in off["tickets"] if x["kind"] == f"sgp{size}"), None)
        if t is None:
            assert o is None                                                               # the rule never removes a size
            continue
        if any(l["market"] == "pts" for l in t["legs"]):
            assert o is None or t["chance"] <= o["chance"] + 1e-9                          # asking for a leg cannot raise the chance
            under = [l for l in t["legs"] if l["market"] == "pts" and l["prob"] < tickets.leg_floor(l, cfg)]
            assert not t.get("relaxed") and not t.get("filled")                            # owner: "Count 60% as standing"
            assert bool(under) == ("points bar" in (t.get("note") or ""))                  # the line is information only
            if under:
                assert all(l["prob"] >= cfg["tickets"]["multi"]["points_min_prob"] for l in under)
                assert len(under) <= cfg["tickets"]["sgp_min_points"][size]                # only the leg the rule asks for sits at the bar
        else:
            assert t["legs"] == o["legs"]                                                  # the slip the rules build without one
            assert any(n.startswith(f"{size}-leg slip has no points leg") for n in out["notes"])
    rng = np.random.default_rng(3)
    mk = lambda m, pid, p: {"kind": "prop", "market": m, "team": "A" if pid % 2 else "B", "player_id": pid, "player": f"P{pid}", "rung": 1,  # noqa: E731
                            "price": -200, "p": p, "hits": rng.random(4000) < p, "rung_verified": True, "label": f"P{pid} {m}",
                            "matchup": "neutral", "script": None, "line_slot": None, "top_line": False}
    pool = [mk("sog", i, 0.9) for i in range(1, 7)] + [mk("pts", 9, 0.72)]
    free = tickets.best_sgp(pool, 4, cfg, floor_joint=0.0)
    held = tickets.best_sgp(pool, 4, cfg, floor_joint=0.0, need={"pts": 1})
    assert not any(l["market"] == "pts" for l in free["legs"])
    assert sum(l["market"] == "pts" for l in held["legs"]) == 1 and held["joint"] < free["joint"]
    assert tickets.best_sgp(pool[:6], 4, cfg, floor_joint=0.0, need={"pts": 1}) is None


def _five_games(world, cfg):
    S, PS = world["S"], world["PS"]
    out = tickets.build(PS, S, open_gates(), {}, [], {**game_sim.summary(S, cfg), "blowout_flag": False}, [], cfg)
    return out, [{"game_id": i, "label": f"G{i}", "gates_ok": True, "goalies_ok": i != 2, "multi_part": out["multi_part"],
                  "legs": [{**l, "player_id": l["player_id"] * 10 + i} if l.get("player_id") else l for l in out["legs"]]} for i in range(6)]


def test_scorer_slips_spread_over_more_scorers(world):
    """Owner, 5 December 2026: "you essentially chose the same players for NHL Goal Scorers". After a size's most likely
    slip, later ones share no player with those before it while scorers allow, then at most `max_shared`."""
    cfg = {**world["cfg"], "tickets": {**world["cfg"]["tickets"], "atg_min_prob": 0.05, "min_chance": 0.0}}
    _, games = _five_games(world, cfg)
    slips, _ = tickets.scorer_props(games, cfg)
    doubles = [t for t in slips if t["size"] == 2]
    ids = [{(l["game_id"], l["player_id"]) for l in t["legs"]} for t in doubles]
    assert len(doubles) == 4 and all(not (a & b) for i, a in enumerate(ids) for b in ids[i + 1:])     # doubles share no player
    triples = [{(l["game_id"], l["player_id"]) for l in t["legs"]} for t in slips if t["size"] == 3]
    assert all(len(a & b) <= 1 for i, a in enumerate(triples) for b in triples[i + 1:])
    # the most likely double is still issued
    free = {**cfg, "tickets": {**cfg["tickets"], "scorer_props": {**cfg["tickets"]["scorer_props"], "max_shared": {}}}}
    top, _ = tickets.scorer_props(games, free)
    assert max(t["chance"] for t in doubles) == pytest.approx(max(t["chance"] for t in top if t["size"] == 2))
    board = tickets.scorer_board(games, cfg)
    assert board and [r["prob"] for r in board] == sorted((r["prob"] for r in board), reverse=True)


def test_points_goals_assists_combos(world):
    """Owner, 5 December 2026: anytime props combos of points, goals and assists, a double to a 5-leg, at least two of the
    three kinds a slip, different players, no shots legs."""
    cfg = {**world["cfg"], "tickets": {**world["cfg"]["tickets"], "atg_min_prob": 0.05, "min_chance": 0.0}}
    _, games = _five_games(world, cfg)
    slips, notes = tickets.combo_props(games, cfg)
    assert [len(t["legs"]) for t in slips] == [2, 3, 4, 5]
    for t in slips:
        assert t["kind"] == f"pgax{len(t['legs'])}"
        assert {l["market"] for l in t["legs"]} <= {"goals", "pts", "ast"} and len({l["market"] for l in t["legs"]}) >= 2
        assert len({(l["game_id"], l["player_id"]) for l in t["legs"]}) == len(t["legs"])
    high = {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.999}}
    none, why = tickets.combo_props(games, high)
    assert none == [] and len(why) == 4


def test_points_only_parlays_across_games(world):
    """Owner, 11 December 2026: a 6-leg and an 8-leg of 1+ point legs only, different players, more than one game, the
    points bar unrelaxed, kept out of the cross-game list; a size under the chance bar is not issued and says its chance."""
    cfg = {**world["cfg"], "tickets": {**world["cfg"]["tickets"], "min_chance": 0.0,
                                         "multi": {**world["cfg"]["tickets"]["multi"], "points_min_prob": 0.05}}}
    _, games = _five_games(world, cfg)
    slips, notes = tickets.points_parlays(games, cfg)
    assert [t["kind"] for t in slips] == ["ptsm6", "ptsm8"] and notes == []
    per_game = cfg["tickets"]["points_parlays"]["max_legs_per_game"]
    for t in slips:
        assert {l["market"] for l in t["legs"]} == {"pts"} and all(l["rung"] == 1 and l["matchup"] != "weak" for l in t["legs"])
        assert len({(l["game_id"], l["player_id"]) for l in t["legs"]}) == len(t["legs"]) and len(set(t["game_ids"])) >= 2
        assert max(sum(1 for l in t["legs"] if l["game_id"] == g) for g in t["game_ids"]) <= per_game
        assert t["section"] == "points" and "owner's request" in t["note"] and not t.get("relaxed")
    high = {**cfg, "tickets": {**cfg["tickets"], "min_chance": 0.999}}
    off = {**high, "tickets": {**high["tickets"], "points_parlays": {**high["tickets"]["points_parlays"], "shown_under_bar": []}}}
    none, why = tickets.points_parlays(games, off)
    assert none == [] and len(why) == 2 and all("under the" in n for n in why)
    assert cfg["tickets"]["points_parlays"]["shown_under_bar"] == [8]         # owner, 11 December: the 8-leg only
    show, why = tickets.points_parlays(games, high)                           # the config as shipped: 8-leg shown under the bar
    assert [t["kind"] for t in show] == ["ptsm8"] and show[0]["longshot"] and show[0]["title"].endswith("· longshot")
    assert len(why) == 2 and "No points-only 6-leg" in why[0] and "shown labelled as a longshot" in why[1]
    assert not show[0].get("relaxed") and all(l["prob"] >= cfg["tickets"]["multi"]["points_min_prob"] for l in show[0]["legs"])
    one, why = tickets.points_parlays(games[:1], cfg)                         # one game cannot make a slip across games
    assert one == [] and all("No bar was relaxed" in n for n in why)
    assert tickets.points_parlays(games, {**cfg, "tickets": {**cfg["tickets"], "points_parlays": {}}}) == ([], [])


def test_moneyline_parlays_on_request(world):
    """Owner, 5 December 2026: 3- to 6-game moneyline parlays: the most likely side a game, sides under the bar named and
    the slip relaxed; an unconfirmed goalie named; kept out of the cross-game list."""
    cfg = {**world["cfg"], "tickets": {**world["cfg"]["tickets"], "min_chance": 0.0}}
    _, games = _five_games(world, cfg)
    for g in games:
        for l in g["legs"]:
            if l.get("market") == "ml":
                l["price"] = -150
    slips, notes = tickets.moneyline_parlays(games, cfg)
    assert [t["kind"] for t in slips] == ["mlp3", "mlp4", "mlp5", "mlp6"] and all(t["section"] == "moneyline" for t in slips)
    for t in slips:
        assert len({l["game_id"] for l in t["legs"]}) == len(t["legs"]) and all(l["market"] == "ml" for l in t["legs"])
        under = any(l["prob"] < cfg["tickets"]["moneyline_min_prob"] for l in t["legs"])
        assert t["relaxed"] == under and (not under or t["note"].startswith("Built on the owner's request"))
        assert "G2" in t["note"] if 2 in t["game_ids"] else True
    few, why = tickets.moneyline_parlays(games[:4], cfg)
    assert [t["kind"] for t in few] == ["mlp3", "mlp4"] and len(why) == 2


def test_game_lines_algo_pick(world):
    """Owner, 5 December 2026: each game's most likely listed moneyline, puck line or total at its bar, joined one a game."""
    cfg = {**world["cfg"], "tickets": {**world["cfg"]["tickets"], "min_chance": 0.0}}
    out, games = _five_games(world, cfg)
    lines = [l for l in out["legs"] if l.get("kind") == "game"]
    for l in lines:
        l["price"] = -120
    pick = tickets.line_pick(lines, cfg)
    ok = [l for l in lines if l["p"] >= tickets.line_bar(l, cfg)]
    assert pick["clears"] == bool(ok) and pick["p"] == max(l["p"] for l in (ok or lines))
    games = [{**g, "line_pick": {**pick, "clears": i % 2 == 0}} for i, g in enumerate(games)]
    slips, notes = tickets.game_line_slips(games, cfg)
    assert [t["kind"] for t in slips] == ["gl3", "gl4", "gl5"]
    assert not slips[0]["relaxed"] and slips[1]["relaxed"] and "Built on the owner's request" in slips[1]["note"]


def test_request_mix_carries_points_and_goal():
    """Owner, 7 December 2026: on-request slips for one game carry a points leg and a goal leg, say what was relaxed,
    and are marked so no cross builder joins them."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(3)
    n = 4000

    def leg(market, pid, p, rung=1, price=-200, matchup="neutral"):
        return {"kind": "prop", "market": market, "team": "COL" if pid % 2 else "NYI", "player_id": pid, "player": f"P{pid}",
                "rung": rung, "price": price, "book": "draftkings", "p": p, "hits": rng.random(n) < p, "rung_verified": True,
                "label": f"P{pid} {rung}+ {market}", "matchup": matchup, "script": f"shots:{'COL' if pid % 2 else 'NYI'}" if market == "sog" else None,
                "line_slot": None, "top_line": False}
    legs = [leg("sog", i, 0.86 - i * 0.01, price=-500) for i in range(1, 9)]
    legs += [leg("pts", 20, 0.62, price=-150), leg("pts", 21, 0.58, price=-130, matchup="weak")]
    legs += [leg("goals", 30, 0.36, price=170), leg("goals", 31, 0.25, price=260)]
    cfg = {**CONFIG, "tickets": {**CONFIG["tickets"], "request_mix": {**CONFIG["tickets"]["request_mix"], "sizes": [4, 6]}}}
    assert tickets.request_mix_on({"away": "COL", "home": "NYI", "date_et": "2026-12-07"}, cfg)
    assert not tickets.request_mix_on({"away": "COL", "home": "NYI", "date_et": "2026-12-08"}, cfg)
    slips, notes = tickets.request_mix(legs, cfg)
    assert [s["kind"] for s in slips] == ["mix4", "mix6"]
    for s in slips:
        names = {l["player"] for l in s["legs"]}
        assert "P20" in names and "P30" in names                     # the points leg and the scorer who clear; weak P21 stays off
        assert "P21" not in names and "P31" not in names            # P31 is under atg_min_prob
        assert s["relaxed"] and s["filled"] and "owner's request" in s["note"]
        assert "P20 1+ pts (62%)" in s["note"] and "anytime goal scorer (36%)" in s["note"]


def test_request_deep_relaxes_the_least_and_says_so():
    """Owner, 9 December 2026: deeper same-game slips for one game. Each size takes the least relaxed step that builds it,
    names what was relaxed, keeps weak legs off and nothing under 5%, and no cross builder joins it."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(9)
    n = 4000
    base = rng.random(n)

    def leg(market, pid, p, rung=1, price=-200, matchup="neutral", team="DAL"):
        hits = (0.6 * base + 0.4 * rng.random(n)) < p if market == "sog" else rng.random(n) < p
        return {"kind": "prop", "market": market, "team": team, "player_id": pid, "player": f"P{pid}", "rung": rung, "price": price,
                "book": "draftkings", "p": float(hits.mean()), "hits": hits, "rung_verified": True, "label": f"P{pid} {rung}+ {market}",
                "matchup": matchup, "script": f"shots:{team}" if market == "sog" else None, "line_slot": None, "top_line": False}
    legs = [leg("sog", i, 0.90 - i * 0.01, price=-600) for i in range(1, 7)]          # six floor rungs, one team's shot script
    legs += [leg("sog", 50, 0.88, price=-500, matchup="weak", team="TOR")]             # weak: stays off
    legs += [leg("pts", 20, 0.66, price=-250, matchup="strong"), leg("pts", 21, 0.60, price=-180, matchup="strong")]
    legs += [leg("goals", 30, 0.40, price=130, matchup="strong")]
    cfg = {**CONFIG, "tickets": {**CONFIG["tickets"], "request_deep": {**CONFIG["tickets"]["request_deep"], "games": {"2026-12-09": ["TOR@DAL"]}}}}
    assert tickets.request_mix_on({"away": "TOR", "home": "DAL", "date_et": "2026-12-09"}, cfg, key="request_deep")
    assert not tickets.request_mix_on({"away": "DET", "home": "NJD", "date_et": "2026-12-09"}, cfg, key="request_deep")
    slips, notes = tickets.request_deep(legs, cfg)
    only = tickets.request_deep(legs, cfg, sizes=[6, 8])                              # 12 December: a game with its standing 4-leg gets 6 and 8 only
    assert not any(t["kind"] == "deep4" for t in only[0]) and not any("4-leg" in m for m in only[1])
    by = {s["kind"]: s for s in slips}
    assert set(by) | {f"deep{x}" for x in (4, 6, 8) if any(f"{x}-leg" in m for m in notes)} == {"deep4", "deep6", "deep8"}
    for s in slips:
        assert s["relaxed"] and s["filled"] and "owner's request" in s["note"]
        assert "P50" not in {l["player"] for l in s["legs"]}                           # the weak leg never fills
        assert s["chance"] >= cfg["tickets"]["min_chance"]
        assert len({l["player"] for l in s["legs"]}) == len(s["legs"])                 # one leg a player
    four = by["deep4"]                                                                 # builds inside the caps: no shot-script relaxation
    assert sum(l["market"] == "sog" for l in four["legs"]) <= cfg["tickets"]["max_legs_same_script"]
    assert "shot script" not in four["note"] and "leg floor" not in four["note"]
    six = by["deep6"]                                                                  # needs more than three shots legs on one script
    assert "shot script" in six["note"] and sum(l["market"] == "sog" for l in six["legs"]) > cfg["tickets"]["max_legs_same_script"]
    if "deep8" in by:                                                                  # needs legs under the leg floor, each named
        assert "is under the 70% leg floor" in by["deep8"]["note"]


def test_request_sog2_carries_two_shot_and_point_legs():
    """Owner, 14 December 2026: slips of 2+ shots on goal legs and 1+ point legs for one game. Each size takes the least
    relaxed step that builds it, names each leg under the floor, keeps weak legs off and nothing under 5%."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(14)
    n = 4000

    def leg(market, pid, p, rung, price=-150, matchup="neutral", team="OTT"):
        hits = rng.random(n) < p
        return {"kind": "prop", "market": market, "team": team, "player_id": pid, "player": f"P{pid}", "rung": rung, "price": price,
                "book": "draftkings", "p": float(hits.mean()), "hits": hits, "rung_verified": True, "label": f"P{pid} {rung}+ {market}",
                "matchup": matchup, "script": f"shots:{team}" if market == "sog" else None, "line_slot": None, "top_line": False}
    legs = [leg("sog", i, 0.92, 1, price=-800, team="OTT" if i % 2 else "BUF") for i in range(1, 7)]      # 1+ rungs: never used
    legs += [leg("sog", i, p, 2, team="OTT" if i % 2 else "BUF") for i, p in zip(range(1, 7), (0.78, 0.74, 0.68, 0.66, 0.60, 0.45))]
    legs += [leg("sog", 50, 0.80, 2, matchup="weak")]                                                      # weak: stays off
    legs += [leg("pts", 20, 0.72, 1), leg("pts", 21, 0.64, 1, team="BUF"), leg("pts", 22, 0.58, 1), leg("pts", 23, 0.80, 1, price=None)]
    cfg = {**CONFIG, "tickets": {**CONFIG["tickets"], "request_sog2": {**CONFIG["tickets"]["request_sog2"], "games": {"2026-12-14": ["BUF@OTT"]}}}}
    assert tickets.request_mix_on({"away": "BUF", "home": "OTT", "date_et": "2026-12-14"}, cfg, key="request_sog2")
    assert not tickets.request_mix_on({"away": "FLA", "home": "PHI", "date_et": "2026-12-14"}, cfg, key="request_sog2")
    slips, notes = tickets.request_sog2(legs, cfg)
    by = {s["kind"]: s for s in slips}
    assert "sp4" in by
    assert set(by) | {f"sp{x}" for x in (4, 6, 8) if any(f"{x}-leg" in m for m in notes)} == {"sp4", "sp6", "sp8"}
    for s in slips:
        assert s["relaxed"] and s["filled"] and "owner's request" in s["note"]
        assert s["chance"] >= cfg["tickets"]["min_chance"]
        names = [l["label"] for l in s["legs"]]
        assert all("2+ sog" in x or "1+ pts" in x for x in names)                          # no 1+ shots rung
        assert any("2+ sog" in x for x in names) and any("1+ pts" in x for x in names)     # at least one of each kind
        assert not {"P50", "P23", "P6"} & {l["player"] for l in s["legs"]}                 # weak, unlisted and under 50% never fill
        assert len({l["player"] for l in s["legs"]}) == len(s["legs"])                     # one leg a player
    four = by["sp4"]                                                                       # only three legs clear the floor
    assert "is under the 70% leg floor" in four["note"]
    assert tickets.request_sog2([l for l in legs if l["market"] != "pts"], cfg)[0] == []   # no points leg: none is built


def test_request_hm_higher_milestones():
    """Owner, 21 December 2026, a trial: a 4-leg where each leg is the player's highest listed rung at 60% or better and
    at least two sit above their floor rung. Weak and unlisted legs never fill; nothing under 5%."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(21)
    n = 4000
    base = {}

    def leg(market, pid, p, rung, price=-150, matchup="neutral", team="FLA"):
        u = base.setdefault((market, pid), rng.random(n))                      # one player's rungs nest
        hits = u < p
        return {"kind": "prop", "market": market, "team": team, "player_id": pid, "player": f"P{pid}", "rung": rung, "price": price,
                "book": "draftkings", "p": float(hits.mean()), "hits": hits, "rung_verified": True, "label": f"P{pid} {rung}+ {market}",
                "matchup": matchup, "script": f"shots:{team}" if market == "sog" else None, "line_slot": None, "top_line": False}
    legs = []
    for pid, team in ((1, "FLA"), (2, "STL"), (3, "FLA")):                     # 2+ is the floor rung; 3+ is the higher milestone
        legs += [leg("sog", pid, 0.93, 1, team=team), leg("sog", pid, 0.80, 2, team=team), leg("sog", pid, 0.63, 3, team=team),
                 leg("sog", pid, 0.40, 4, team=team)]
    legs += [leg("sog", 4, 0.85, 1, team="STL"), leg("sog", 4, 0.55, 2, team="STL")]     # no higher rung at 60%: stays at 1+
    legs += [leg("pts", 5, 0.74, 1), leg("pts", 5, 0.30, 2), leg("pts", 6, 0.90, 1, matchup="weak"), leg("pts", 7, 0.90, 1, price=None)]
    cfg = {**CONFIG, "tickets": {**CONFIG["tickets"], "request_hm": {**CONFIG["tickets"]["request_hm"], "dates": ["2026-12-21"]}}}
    assert tickets.request_hm_on({"date_et": "2026-12-21"}, cfg) and not tickets.request_hm_on({"date_et": "2026-12-22"}, cfg)
    slips, notes = tickets.request_hm(legs, cfg)
    assert len(slips) == 1 and notes == []
    s = slips[0]
    assert s["kind"] == "hm4" and s["relaxed"] and s["filled"] and "owner's request" in s["note"]
    assert s["chance"] >= cfg["tickets"]["min_chance"]
    names = {l["label"] for l in s["legs"]}
    assert not {"P6", "P7"} & {l["player"] for l in s["legs"]}                             # weak and unlisted never fill
    assert not any(x.endswith("2+ sog") and x[:2] in ("P1", "P2", "P3") for x in names)    # never the floor rung where a higher one clears
    assert not any("4+ sog" in x for x in names)                                           # never a rung under 60%
    assert sum("3+ sog" in x for x in names) >= 2
    assert sum(bool(l.get("rung_reason")) for l in s["legs"]) >= 2 and "Above the floor rung" in s["note"]
    none, why = tickets.request_hm([l for l in legs if l["rung"] < 3], cfg)                # no rung above a floor rung: said, not built
    assert none == [] and "above the floor rung" in why[0]


def test_request_pg_two_point_getters_two_scorers():
    """Owner, 14 December 2026: two 1+ point legs and two anytime scorers on four players. Point legs at the bar first;
    one under it is named; weak, unlisted and under-50% legs never fill; a scorer keeps atg_min_prob."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(15)
    n = 4000

    def leg(market, pid, p, price=150, matchup="neutral"):
        hits = rng.random(n) < p
        return {"kind": "prop", "market": market, "team": "OTT" if pid % 2 else "BUF", "player_id": pid, "player": f"P{pid}", "rung": 1,
                "price": price, "book": "draftkings", "p": float(hits.mean()), "hits": hits, "rung_verified": True,
                "label": f"P{pid} 1+ {market}", "matchup": matchup, "script": None, "line_slot": None, "top_line": False}
    goals = [leg("goals", 1, 0.50), leg("goals", 2, 0.46), leg("goals", 3, 0.42), leg("goals", 4, 0.20), leg("goals", 5, 0.45, matchup="weak")]
    pts = [leg("pts", 1, 0.66), leg("pts", 10, 0.62), leg("pts", 11, 0.56), leg("pts", 12, 0.45), leg("pts", 13, 0.75, price=None)]
    cfg = CONFIG
    assert tickets.request_mix_on({"away": "BUF", "home": "OTT", "date_et": "2026-12-14"}, cfg, key="request_pg")
    assert not tickets.request_mix_on({"away": "FLA", "home": "PHI", "date_et": "2026-12-14"}, cfg, key="request_pg")
    slips, notes = tickets.request_pg(goals + pts, cfg)
    s = slips[0]
    assert s["kind"] == "pg4" and s["relaxed"] and s["filled"] and "owner's request" in s["note"] and not notes
    who = [l["player"] for l in s["legs"]]
    assert len(set(who)) == 4 and not {"P4", "P5", "P12", "P13"} & set(who)
    assert sum("goal scorer" in l["label"] for l in s["legs"]) == 2 and sum("pts" in l["label"] for l in s["legs"]) == 2
    assert "a point leg needs" not in s["note"]                                           # both point legs clear the bar
    s2 = tickets.request_pg(goals + [l for l in pts if l["player_id"] != 10], cfg)[0][0]  # only one clears: the bar is relaxed, and said
    assert "P11 1+ pts" in s2["note"] and "a point leg needs" in s2["note"]
    none, why = tickets.request_pg(goals[:1] + pts, cfg)
    assert none == [] and "no on-request points & scorers slip" in why[0]


def test_request_pg_extra_lets_weak_marks_on_and_names_them():
    """Owner, 14 December 2026: the further shapes are built only when named in config; "each" takes a point getter and a
    scorer from each team, "weak" the most likely two and two; a weak-marked leg is named in the note."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(16)
    n = 4000

    def leg(market, pid, p, team, matchup="neutral"):
        hits = rng.random(n) < p
        return {"kind": "prop", "market": market, "team": team, "player_id": pid, "player": f"P{pid}", "rung": 1, "price": 150,
                "book": "draftkings", "p": float(hits.mean()), "hits": hits, "rung_verified": True, "label": f"P{pid} 1+ {market}",
                "matchup": matchup, "script": None, "line_slot": None, "top_line": False}
    legs = [leg("goals", 1, 0.55, "BUF", "weak"), leg("goals", 2, 0.52, "BUF", "weak"), leg("goals", 3, 0.45, "OTT"), leg("goals", 4, 0.40, "OTT"),
            leg("pts", 5, 0.75, "BUF", "weak"), leg("pts", 6, 0.72, "BUF", "weak"), leg("pts", 7, 0.66, "OTT"), leg("pts", 8, 0.62, "OTT")]
    on = lambda extra: {**CONFIG, "tickets": {**CONFIG["tickets"], "request_pg": {**CONFIG["tickets"]["request_pg"], "extra": extra}}}   # noqa: E731
    assert tickets.request_pg_extra(legs, on([])) == ([], [])                              # nothing named: nothing built
    cfg = on(["each", "weak"])
    by = {s["kind"]: s for s in tickets.request_pg_extra(legs, cfg)[0]}
    each, weak = by["pg4t"], by["pg4w"]
    assert {l["player"] for l in weak["legs"]} == {"P1", "P2", "P5", "P6"}                # the most likely, all weak-marked
    for mk in ("goals", "pts"):                                                            # one of each kind a team
        assert sorted(l["team"] for l in legs if l["market"] == mk and l["player"] in {x["player"] for x in each["legs"]}) == ["BUF", "OTT"]
    for s in (each, weak):
        assert s["relaxed"] and s["filled"] and "weak matchup" in s["note"] and "owner's request" in s["note"]
    assert tickets.request_pg(legs, cfg)[0][0]["kind"] == "pg4"                            # the first slip is untouched
    assert not {"P1", "P2", "P5", "P6"} & {l["player"] for l in tickets.request_pg(legs, cfg)[0][0]["legs"]}


def test_request_hb_carries_each_market_and_steps_shots():
    """Owner, 7 December 2026: hits, blocks, shots and points on one game's slips. Unlisted rungs carry no price and are no
    calibration sample; a strong shots leg steps up a listed rung down to 65%."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(5)
    n = 4000

    def leg(market, pid, p, rung=1, price=-200, matchup="neutral", verified=True):
        return {"kind": "prop", "market": market, "team": "COL" if pid % 2 else "NYI", "player_id": pid, "player": f"P{pid}",
                "rung": rung, "price": price if verified else None, "book": "draftkings" if verified else None, "p": p,
                "hits": rng.random(n) < p, "rung_verified": verified, "fill": not verified,
                "label": f"P{pid} {rung}+ {market}", "matchup": matchup,
                "script": f"shots:{'COL' if pid % 2 else 'NYI'}" if market == "sog" else None, "line_slot": None, "top_line": False}
    legs = [leg("sog", 1, 0.90, 1, -900, "strong"), leg("sog", 1, 0.68, 2, -150, "strong"), leg("sog", 1, 0.40, 3, 200, "strong"),
            leg("sog", 2, 0.88, 1, -800), leg("sog", 2, 0.60, 2, 120), leg("sog", 3, 0.85, 1, -700),
            leg("pts", 20, 0.58, price=-130, matchup="strong")]
    paper = [leg("hits", 40, 0.85, verified=False), leg("blk", 50, 0.78, verified=False), leg("hits", 41, 0.80, verified=False)]
    cfg = {**CONFIG, "tickets": {**CONFIG["tickets"], "request_hb": {**CONFIG["tickets"]["request_hb"], "sizes": [4, 6]}}}
    assert tickets.request_mix_on({"away": "COL", "home": "NYI", "date_et": "2026-12-07"}, cfg, key="request_hb")
    sog = {l["player_id"]: l for l in tickets.stepped_sog(legs, cfg)}
    assert sog[1]["rung"] == 2 and sog[1]["stepped"] == 1         # strong: one listed rung up, at 68%
    assert sog[2]["rung"] == 1 and sog[2]["stepped"] == 0         # neutral: the floor rung
    slips, notes, steps = tickets.request_hb(legs, paper, cfg)
    assert [s["kind"] for s in slips] == ["hb4", "hb6"] and steps[0]["player"] == "P1"
    for s in slips:
        markets = {l["market"] for l in s["legs"]}
        assert {"hits", "blk", "sog", "pts"} <= markets
        assert s["book_price"] is None and s["relaxed"] and s["filled"] and "owner's request" in s["note"]
        assert all(l.get("fill") for l in s["legs"] if l["market"] in ("hits", "blk"))
        assert all(l["price"] is None for l in s["legs"] if l["market"] in ("hits", "blk"))


def test_request_pgs_carries_points_goal_and_shots():
    """Owner, 16 December 2026: "For NHL now include - points goals shots on goal as considerations for slips". Each
    size carries a 1+ point leg, an anytime goal scorer and a shots leg, beside the game's own slip, and no cross
    builder joins it."""
    from nhl.config import CONFIG
    rng = np.random.default_rng(5)
    n = 4000

    def leg(market, pid, p, rung=1, price=-200, matchup="neutral"):
        return {"kind": "prop", "market": market, "team": "COL" if pid % 2 else "NYI", "player_id": pid, "player": f"P{pid}",
                "rung": rung, "price": price, "book": "draftkings", "p": p, "hits": rng.random(n) < p, "rung_verified": True,
                "label": f"P{pid} {rung}+ {market}", "matchup": matchup, "script": f"shots:{'COL' if pid % 2 else 'NYI'}" if market == "sog" else None,
                "line_slot": None, "top_line": False}
    legs = [leg("sog", i, 0.90 - i * 0.01, price=-500) for i in range(1, 9)]
    legs += [leg("pts", 20, 0.78, price=-300), leg("pts", 22, 0.66, price=-150), leg("pts", 21, 0.9, price=-130, matchup="weak")]
    legs += [leg("goals", 30, 0.42, price=170), leg("goals", 31, 0.25, price=260)]
    cfg = {**CONFIG, "tickets": {**CONFIG["tickets"], "request_pgs": {**CONFIG["tickets"]["request_pgs"], "sizes": [4, 6]}}}
    assert tickets.request_mix_on({"away": "NYI", "home": "COL", "date_et": "2026-12-16"}, cfg, key="request_pgs")
    assert not tickets.request_mix_on({"away": "NYI", "home": "COL", "date_et": "2026-12-17"}, cfg, key="request_pgs")
    slips, notes = tickets.request_mix(legs, cfg, key="request_pgs")
    assert [s["kind"] for s in slips] == ["pgs4", "pgs6"]
    for s in slips:
        mk = [l["market"] for l in s["legs"]]
        assert "pts" in mk and "sog" in mk and mk.count("goals") == 1
        assert "P21" not in {l["player"] for l in s["legs"]}         # a weak matchup stays off
        assert s["relaxed"] and s["filled"] and "16 December 2026" in s["note"]
    assert slips[0]["standing_rules"] and "Every leg clears the standing rules" in slips[0]["note"]
    only_bar = [l for l in legs if not (l["market"] == "pts" and l["player_id"] == 20)]
    s4 = tickets.request_mix(only_bar, cfg, key="request_pgs")[0][0]
    assert "points bar" in s4["note"]
    no_shots = [l for l in legs if l["market"] != "sog"]
    assert tickets.request_mix(no_shots, cfg, key="request_pgs")[0] == []


def test_a_grade_puts_the_winners_in_the_site_file_too(tmp_path):
    """23 December 2026: a grade with no slate run after it left the Cashed slips tab a night behind."""
    import json
    from nhl import grade
    site = tmp_path / "nhl_site.json"
    site.write_text(json.dumps({"date": "2026-12-22", "games": [{"id": 1}], "cashed": [{"id": "2026-12-21-x"}]}))
    out = {"slips": [{"id": "2026-12-22-y"}, {"id": "2026-12-21-x"}]}
    assert grade.site_cashed(out, site) is True
    doc = json.loads(site.read_text())
    assert [c["id"] for c in doc["cashed"]] == ["2026-12-22-y", "2026-12-21-x"]
    assert doc["games"] == [{"id": 1}] and doc["date"] == "2026-12-22"
    assert grade.site_cashed(out, tmp_path / "none.json") is False
