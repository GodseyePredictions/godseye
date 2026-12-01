"""Calibration from graded slates.

The ledger keeps every leg's raw model probability and its result. For each market this fits one shift on
the log-odds scale so that forecasts match what happened, shrinks it toward zero in proportion to sample
size (standing rule 8) and caps it. Only legs already graded are used, so nothing from tonight's games
can leak in (rule 7). Several rungs on one player in one game count as a single sample.
"""
import math

import numpy as np
import pandas as pd

from nba.config import CONFIG


def apply(p: float, shift: float) -> float:
    """Move a probability by `shift` on the log-odds scale."""
    if not shift or p <= 0.0 or p >= 1.0:
        return p
    return 1.0 / (1.0 + math.exp(-(math.log(p / (1.0 - p)) + shift)))


def _fit_shift(p: np.ndarray, hit: np.ndarray) -> float:
    """Maximum-likelihood shift s for hit ~ sigmoid(logit(p) + s), by Newton steps."""
    z, s = np.log(p / (1 - p)), 0.0
    for _ in range(25):
        q = 1 / (1 + np.exp(-(z + s)))
        grad, hess = float((hit - q).sum()), float((q * (1 - q)).sum())
        if hess <= 0:
            break
        step = grad / hess
        s += step
        if abs(step) < 1e-6:
            break
    return s


def fit(con, cfg=CONFIG, before: str | None = None) -> dict:
    """{market: {shift, measured, samples, legs, forecast, hit_rate}} from graded over legs. `before` limits
    the fit to legs graded earlier than that time."""
    if not cfg.get("calibration_on"):
        return {}
    L = pd.read_sql("SELECT run_id, run_at, game_id, leg_id, player_id, market, side, COALESCE(model_prob_raw, model_prob) p, result, graded_at "
                    "FROM nba_legs WHERE (kind='prop' OR (kind='game' AND market='ml')) AND side='over' AND result IN ('won','lost')", con)
    if before:
        L = L[L.graded_at < before]
    if cfg.get("cal_fit_on", "all_legs") == "slip_legs":
        # only legs that made an issued slip: choosing the highest-rated legs chooses the over-rated ones, and an all-legs
        # fit does not see that (owner, 1 December)
        import json
        T = pd.read_sql("SELECT run_id, leg_ids FROM nba_tickets WHERE status IN ('proposed','placed')", con)
        on = {(r.run_id, i) for r in T.itertuples() for i in json.loads(r.leg_ids or "[]")}
        L = L[[(r.run_id, r.leg_id) in on for r in L.itertuples()]]
    if L.empty:
        return {}
    L = L.sort_values("run_at").drop_duplicates(["game_id", "leg_id"], keep="last")       # the last run of each game
    L = L[(L.p >= cfg["cal_min_prob"]) & (L.p <= cfg["cal_max_prob"]) & L.market.isin(cfg["calibration_markets"])]
    out = {}
    for m, d in L.groupby("market"):
        n = int(d.groupby(["game_id", "player_id"]).ngroups)
        if n < cfg["cal_min_n"]:
            continue
        hit = (d.result == "won").to_numpy(float)
        measured = _fit_shift(d.p.to_numpy(float), hit)
        shift = measured * n / (n + cfg["cal_shrink_n"])
        shift = float(np.clip(shift, -cfg["cal_max_shift"], cfg["cal_max_shift"]))
        out[m] = {"shift": round(shift, 4), "measured": round(float(measured), 4), "samples": n, "legs": int(len(d)),
                  "forecast": round(float(d.p.mean()), 3), "hit_rate": round(float(hit.mean()), 3)}
    return out


def describe(cal: dict) -> str:
    """One line for the slip notes: what the step does to a 75% forecast in each market."""
    if not cal:
        return ""
    words = {"pts": "points", "reb": "rebounds", "ast": "assists", "fg3m": "threes", "ml": "moneyline"}
    parts = [f"{words.get(m, m)} 75% reads {apply(0.75, c['shift']):.0%} ({c['samples']} graded samples)" for m, c in sorted(cal.items())]
    return "Calibration from graded slates (fitted on legs that made issued slips): " + "; ".join(parts)


def script_bias(con, cfg=CONFIG, before: str | None = None) -> dict:
    """How far the model's own totals and home margins have missed in recent graded games (actual minus the model's
    number, before any correction), shrunk by sample size and capped. A run of low-scoring nights pulls totals down."""
    if not cfg.get("script_bias_on"):
        return {}
    C = pd.read_sql("SELECT c.game_id, c.run_at, c.card_json, g.home_pts, g.away_pts, g.date_et FROM nba_game_cards c "
                    "JOIN games g USING(game_id) WHERE g.home_pts IS NOT NULL", con)
    if before:
        C = C[C.run_at < before]
    if C.empty:
        return {}
    C = C.sort_values("run_at").drop_duplicates("game_id", keep="last").sort_values("date_et").tail(cfg["script_bias_games"])
    import json
    card = [json.loads(x) for x in C.card_json]
    tot = np.array([c["total"]["ours"] for c in card], float)
    mar = np.array([c["margin_home"]["ours"] for c in card], float)
    act_t = (C.home_pts + C.away_pts).to_numpy(float)
    act_m = (C.home_pts - C.away_pts).to_numpy(float)
    n = len(C)
    k = n / (n + cfg["script_bias_shrink_n"])
    mt, mm = float(np.mean(act_t - tot)), float(np.mean(act_m - mar))
    return {"total": round(float(np.clip(mt * k, -cfg["script_bias_cap_total"], cfg["script_bias_cap_total"])), 2),
            "margin": round(float(np.clip(mm * k, -cfg["script_bias_cap_margin"], cfg["script_bias_cap_margin"])), 2),
            "games": n, "measured_total": round(mt, 2), "measured_margin": round(mm, 2),
            "from": str(C.date_et.iloc[0]), "to": str(C.date_et.iloc[-1])}


def log_update(con, slate_date: str, cfg=CONFIG) -> dict:
    """After a night is graded: refit every market's shift and the game-script check from all graded games and log them
    with a timestamp (table nba_learning). The next slate uses the same fit, so the log shows what it will apply."""
    from datetime import datetime, timezone
    import json
    con.execute("CREATE TABLE IF NOT EXISTS nba_learning (logged_at TEXT, slate_date TEXT, markets_json TEXT, script_json TEXT)")
    upd = {"markets": fit(con, cfg), "script": script_bias(con, cfg)}
    con.execute("INSERT INTO nba_learning VALUES (?,?,?,?)", [datetime.now(timezone.utc).isoformat(timespec="seconds"), slate_date,
                                                           json.dumps(upd["markets"]), json.dumps(upd["script"])])
    con.commit()
    return upd


def describe_script(sb: dict) -> str:
    if not sb:
        return ""
    return (f"Game-script check from {sb['games']} graded games ({sb['from']} to {sb['to']}): totals {sb['total']:+.1f} points, "
            f"home margin {sb['margin']:+.1f} (measured {sb['measured_total']:+.1f} and {sb['measured_margin']:+.1f}, shrunk and capped)")
