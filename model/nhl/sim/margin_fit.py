"""Fit the end of the sim to real final margins: the goalie-pull window, the deficits a side pulls at and the
extra attacker's scoring rate.

Owner, 28 November 2026: puck-line +1.5 legs ran 64% against a 77% call, and four of nine losses were the
+1.5 side losing by exactly two. The empty-net minutes decide how often a one-goal game ends as a two-goal
game, so those settings are fitted here to how this season's and last season's games actually ended.

Each game is priced with only what was known before its date, as the backtest does. The team scoring rates are
built once per game; then every setting in the grid is simulated on the same games with the same seeds, and the
setting with the lowest log loss over the final-margin bins (lose by 3+, 2, 1; win by 1, 2, 3+) is reported,
along with each setting's share of two-goal finishes and how +1.5 legs at the slip's floor would have hit.

    python3 -m nhl.sim.margin_fit [N_SIMS] [FIRST_SEASON]

Writes output/margin_fit.json. The chosen values go into config.yaml by hand, with the fit's numbers beside them.
"""
import itertools
import json
import sys
import time
from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd

from nhl import context, store
from nhl.config import CONFIG
from nhl.sim import game_sim

OUT = Path(__file__).resolve().parents[1] / "output" / "margin_fit.json"
BINS = (-3, -2, -1, 1, 2, 3)          # home margin, 3 meaning 3 or more


def margin_bins(m: np.ndarray) -> np.ndarray:
    """Share of games in each bin of home margin (ties cannot happen: overtime or the shootout settles them)."""
    m = np.clip(np.asarray(m), -3, 3)
    return np.array([(m == b).mean() for b in BINS])


def log_loss(pred: np.ndarray, actual_bin: int, eps: float = 1e-4) -> float:
    p = np.clip(pred, eps, 1)
    return float(-np.log(p[actual_bin] / p.sum()))


def actual_bin(margin: int) -> int:
    return BINS.index(int(np.clip(margin, -3, 3)))


def grid(cfg) -> list[dict]:
    g = cfg["sim"]["margin_fit_grid"]
    keys = list(g)
    return [dict(zip(keys, v)) for v in itertools.product(*(g[k] for k in keys))]


def game_inputs(con, cfg, first_season: int, log=print) -> list[dict]:
    """The scoring rates of every game from first_season on, each from what was known before its date."""
    tables = context.Tables.load(con, cfg)
    games = tables.frames["games"].sort_values("start_utc")
    tg = tables.frames["team_game"].set_index(["game_id", "team"])
    out, t0 = [], time.time()
    for (season, day), G in games[games.season >= first_season].groupby(["season", "date_et"], sort=True):
        try:
            ctx = context.build(tables, G.start_utc.min().replace("Z", "+00:00"), int(season), cfg)
        except Exception:
            continue
        have = set(ctx["team_rates"].team)
        gp = ctx["team_rates"].drop_duplicates("team").set_index("team").gp
        for g in G.itertuples():
            h, a = g.home, g.away
            if h not in have or a not in have or min(gp[h], gp[a]) < 10:
                continue
            try:
                gk = {t: context.goalie_input(ctx, None if pd.isna(tg.at[(g.game_id, t), "starter_id"])
                                              else int(tg.at[(g.game_id, t), "starter_id"])) for t in (h, a)}
                gctx = {**ctx, "goalies": gk, "crew_factor": 1.0, "spots": context.spots_for(tables, g.game_id), "absent": {}}
                lam = game_sim.team_lambdas(h, a, gctx, cfg)
            except Exception:
                continue
            out.append({"game_id": int(g.game_id), "season": int(season), "home": h, "away": a, "lam": lam, "K": ctx["K"],
                        "margin": int(g.home_goals - g.away_goals)})
        if len(out) and len(out) % 300 < len(G):
            log(f"  {day}: {len(out)} games in {time.time() - t0:.0f}s")
    return out


def score(inputs: list[dict], cfg, setting: dict, n_sims: int, floor: float) -> dict:
    c = deepcopy(cfg)
    c["sim"].update(setting)
    loss, pred_sum, two_pred = 0.0, np.zeros(len(BINS)), 0.0
    pl_n, pl_hit, pl_p = 0, 0, 0.0
    for g in inputs:
        S = game_sim.simulate(g["lam"], g["home"], g["away"], g["K"], c, n=n_sims, seed=g["game_id"] % 1_000_003)
        m = S.margin()
        p = margin_bins(m)
        loss += log_loss(p, actual_bin(g["margin"]))
        pred_sum += p
        two_pred += float((np.abs(m) == 2).mean())
        for sgn in (1, -1):                       # +1.5 on either side, where the model would put it on a slip
            q = float((sgn * m > -1.5).mean())
            if q >= floor:
                pl_n += 1; pl_p += q; pl_hit += int(sgn * g["margin"] > -1.5)
    n = len(inputs)
    return {**setting, "log_loss": round(loss / n, 5), "two_goal_pred": round(two_pred / n, 4),
            "bins_pred": [round(x, 4) for x in pred_sum / n],
            "plus_1_5_at_floor": {"legs": pl_n, "hit": round(pl_hit / pl_n, 4) if pl_n else None,
                                  "model": round(pl_p / pl_n, 4) if pl_n else None}}


def run(con, cfg, n_sims: int | None = None, first_season: int | None = None, log=print) -> dict:
    n_sims = n_sims or cfg["sim"]["margin_fit_sims"]
    first_season = first_season or cfg["sim"]["margin_fit_first_season"]
    inputs = game_inputs(con, cfg, first_season, log)
    actual = np.array([actual_bin(g["margin"]) for g in inputs])
    current = {k: cfg["sim"][k] for k in cfg["sim"]["margin_fit_grid"]}
    rows = [score(inputs, cfg, s, n_sims, cfg["tickets"]["floor_prob"]) for s in grid(cfg)]
    rows.sort(key=lambda r: r["log_loss"])
    base = score(inputs, cfg, current, n_sims, cfg["tickets"]["floor_prob"])
    rep = {"made_at": pd.Timestamp.utcnow().isoformat(timespec="seconds"), "games": len(inputs), "first_season": first_season,
           "sims_per_game": n_sims, "bins": ["lose 3+", "lose 2", "lose 1", "win 1", "win 2", "win 3+"],
           "bins_actual": [round(float((actual == i).mean()), 4) for i in range(len(BINS))],
           "two_goal_actual": round(float(np.isin(actual, [1, 4]).mean()), 4),
           "current": base, "best": rows[0], "grid": rows}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(rep, indent=1))
    return rep


if __name__ == "__main__":
    a = sys.argv[1:]
    r = run(store.connect(), CONFIG, int(a[0]) if a else None, int(a[1]) if len(a) > 1 else None)
    print(json.dumps({k: r[k] for k in ("games", "bins_actual", "two_goal_actual", "current", "best")}, indent=1))
