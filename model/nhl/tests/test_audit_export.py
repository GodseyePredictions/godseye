"""The export "Build Your SGP" reads: listed rungs only, the engine's own chances, and pair correlations that give
back what the game's simulations counted."""
import json

import numpy as np
import pytest
from scipy.stats import multivariate_normal, norm

from nhl import audit_export, explain, tickets
from nhl.sim import game_sim
from nhl.tests.conftest import copy_config
from nhl.tests.test_engine import open_gates, world  # noqa: F401  (the simulated game)


def test_the_copula_correlation_gives_back_the_pair_chance():
    for pa, pb, r in [(0.9, 0.7, 0.4), (0.35, 0.6, -0.3), (0.8, 0.8, 0.0), (0.3, 0.92, 0.75)]:
        both = float(multivariate_normal(mean=[0, 0], cov=[[1, r], [r, 1]]).cdf([norm.ppf(pa), norm.ppf(pb)]))
        assert float(audit_export.copula_corr(np.array([pa]), np.array([pb]), np.array([both]))[0]) == pytest.approx(r, abs=0.005)
    # legs that always hit together are capped, not sent to 1
    assert float(audit_export.copula_corr(np.array([0.5]), np.array([0.5]), np.array([0.5]))[0]) == pytest.approx(0.95, abs=0.001)


def listed_game(world, cfg):
    S, PS = world["S"], world["PS"]
    P = PS.players
    a, b = int(P.player_id.iloc[0]), int(P.player_id.iloc[1])
    row = lambda pid, market, line, price: {"player_id": pid, "market": market, "side": "over", "line": line, "price": price, "book": "draftkings"}
    rows = [row(a, "sog", 0.5, -450.0), row(a, "sog", 1.5, -150.0), row(a, "sog", 2.5, 140.0), row(a, "pts", 0.5, -120.0),
            row(a, "atg", 0.5, 250.0), row(b, "sog", 0.5, -400.0), row(b, "ast", 0.5, 180.0), row(b, "saves", 19.5, -200.0)]
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    ex = explain.Explainer(PS, S, world["lam"], world["ctx"], {}, [], summ, S.n)
    T = tickets.build(PS, S, open_gates(), {}, rows, summ, [], cfg, explain=ex)
    game = {"game_id": 7, "label": "BOS @ NYR", "home": "NYR", "away": "BOS", "start_utc": "2026-12-31T00:00:00Z", "early": True, "sims": S.n,
            "gates": {"goalies": {"NYR": {"goalie": "NYR Goalie", "status": "Confirmed", "ok": True}, "BOS": {"goalie": None, "status": None, "ok": False}},
                      "lines": {"NYR": {"ok": True}, "BOS": {"ok": False}}}}
    return game, T, ex, (a, b)


def test_only_listed_rungs_in_the_sgp_markets_are_exported(world):
    cfg = copy_config()                                              # the live setting: a leg needs a rung a book lists
    game, T, ex, (a, b) = listed_game(world, cfg)
    out = audit_export.game_audit(game, T["legs"], cfg, ex)
    got = {(l["player_id"], l["market"], l["rung"]) for l in out["legs"]}
    assert got <= {(a, "sog", 1), (a, "sog", 2), (a, "sog", 3), (a, "pts", 1), (a, "goals", 1), (b, "sog", 1), (b, "ast", 1)}
    assert (a, "sog", 2) in got and not any(l["market"] == "saves" for l in out["legs"])       # saves are not an SGP market
    by = {(l["player_id"], l["market"], l["rung"]): l for l in T["legs"] if l.get("kind") == "prop"}
    for l in out["legs"]:
        src = by[(l["player_id"], l["market"], l["rung"])]
        assert l["verified"] and l["price"] == src["price"] and l["book"] == "draftkings"
        assert l["p"] == round(src["p"], 4) and l["p_raw"] == round(src.get("p_raw", src["p"]), 4) and l["matchup"] == src["matchup"]
        assert l["why"] and all(isinstance(out["lines"][i], str) for i in l["why"])              # the engine's own breakdown, stored once
    assert not any(s.endswith("; floor rung") for s in out["lines"])
    assert out["early"] is True and out["goalies"]["BOS"]["ok"] is False and out["lines_ok"] == {"NYR": True, "BOS": False}
    json.dumps(out)                                                  # plain data: nothing but what the page may read


def test_pair_correlations_match_the_simulated_games(world):
    cfg = copy_config()
    cfg["audit_export"] = {"min_corr": 0.0, "corr_places": 4}
    game, T, ex, (a, b) = listed_game(world, cfg)
    out = audit_export.game_audit(game, T["legs"], cfg, ex)
    by = {audit_export.leg_key(l): l for l in audit_export.offered(T["legs"], cfg)}
    assert out["corr"] and not any(k.split("|")[0].rsplit(":", 1)[0] == k.split("|")[1].rsplit(":", 1)[0] for k in out["corr"])
    for k, r in out["corr"].items():
        x, y = (by[s] for s in k.split("|"))
        assert k.split("|") == sorted(k.split("|"))
        pa, pb = x["hits"].mean(), y["hits"].mean()
        both = float((x["hits"] & y["hits"]).mean())                 # what the engine counts for the two legs together
        if abs(r) >= 0.9499:
            continue                                                 # capped
        model = float(multivariate_normal(mean=[0, 0], cov=[[1, r], [r, 1]]).cdf([norm.ppf(pa), norm.ppf(pb)]))
        assert model == pytest.approx(both, abs=0.004)
    # a weak pair is left out of the file at the default setting
    small = audit_export.game_audit(game, T["legs"], copy_config(), ex)
    assert all(abs(v) >= 0.05 for v in small["corr"].values()) and len(small["corr"]) <= len(out["corr"])


def test_paper_rungs_are_marked_not_verified_and_carry_no_price(world):
    S, PS, cfg = world["S"], world["PS"], world["cfg"]              # paper mode: no book ladder in hand
    summ = {**game_sim.summary(S, cfg), "blowout_flag": False}
    T = tickets.build(PS, S, open_gates(), {}, [], summ, [], cfg)
    out = audit_export.game_audit({"game_id": 7, "label": "x", "home": "NYR", "away": "BOS", "start_utc": "x"}, T["legs"], cfg)
    assert out["legs"] and all(not l["verified"] and l["price"] is None for l in out["legs"])
    live = copy_config()
    assert audit_export.offered(T["legs"], live) == []              # with the live setting an unlisted rung is not offered


def test_a_started_game_keeps_its_entry_and_the_file_is_written_beside_the_site_file(tmp_path):
    slate = {"date": "2026-12-18", "made_at": "t2", "games": [{"game_id": 1}, {"game_id": 2}, {"game_id": 3}]}
    (tmp_path / "a.json").write_text(json.dumps({"date": "2026-12-18", "made_at": "t1", "games": [{"id": "1", "label": "kept"}, {"id": "2", "label": "old"}]}))
    out = audit_export.write(slate, {2: {"id": "2", "label": "new"}}, tmp_path / "a.json")
    assert [g["label"] for g in out["games"]] == ["kept", "new"] and out["made_at"] == "t2"      # game 3 has no entry: nothing is made up
    assert json.loads((tmp_path / "a.json").read_text()) == out
    other = audit_export.export({**slate, "date": "2026-12-19"}, {}, out)
    assert other["games"] == []                                      # another day's entries are never carried over
