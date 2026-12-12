"""Candidate inputs beside the Phase 3 goals model (owner, 12 December 2026). Nothing here feeds a probability or a slip.

    python3 -m soccer.candidates            # rest and weather candidates, written to output/candidates_check.json
    python3 -m soccer.candidates rest       # one of them

The owner asked the engine to consider fatigue from cup and European games and the weather. Each is built here as a
candidate beside the Phase 3 model, never in place of it. A candidate takes the Phase 3 walk-forward predictions
(`backtest_predictions`: every match priced from ratings fitted only on matches before its day) and multiplies each
side's expected goals by exp(x . beta), where x holds the candidate's inputs for that match and beta is fitted by a
Poisson regression on the first test season. It is then judged on the second test season, which the fit never saw,
with the Phase 3 check (the model's 70% calls must hit within the tolerance) and log loss, beside the Phase 3 model
on the same matches. Whether a candidate replaces anything is the owner's decision.

Rest inputs come from the fixture list (`schedule_spots`), which is public before kick-off. Weather is the observed
hourly weather at the ground at kick-off (Open-Meteo's archive, a reanalysis). Observed weather stands in for the
forecast a live run would have, so a weather result here is an upper bound on what a forecast could add.
"""
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from common import http
from soccer import store
from soccer.backtest import calibration, result_log_loss, selections
from soccer.config import CONFIG

OUT = store.HERE / "output"
WEATHER_RAW = store.RAW / "weather"
FIT_SEASON, TEST_SEASON = 2025, 2026
CLIENT = "weather-client/1.0"   # generic: nothing about the user or the project goes to the weather service


# ------------------------------------------------------------------ fitting
def fit_poisson(x: np.ndarray, y: np.ndarray, offset: np.ndarray, l2: float = 1.0, iters: int = 50) -> np.ndarray:
    """beta for y ~ Poisson(exp(offset + x . beta)), with a light ridge penalty so a rare input cannot run away."""
    beta = np.zeros(x.shape[1])
    for _ in range(iters):
        mu = np.exp(offset + x @ beta)
        grad = x.T @ (y - mu) - l2 * beta
        hess = (x * mu[:, None]).T @ x + l2 * np.eye(x.shape[1])
        step = np.linalg.solve(hess, grad)
        beta += step
        if np.abs(step).max() < 1e-8:
            break
    return beta


def long_form(pred: pd.DataFrame, feats: pd.DataFrame, own: list[str], opp: list[str], match: list[str]) -> tuple:
    """One row per side: its goals, its Phase 3 expected goals, and the inputs that may move them."""
    rows = []
    for side, other in (("home", "away"), ("away", "home")):
        d = pred[["match_id", f"lam_{side}", f"goals_{side}", f"{side}_id", f"{other}_id"]].rename(
            columns={f"lam_{side}": "lam", f"goals_{side}": "goals", f"{side}_id": "club", f"{other}_id": "opp"})
        d["side"] = side
        if own or opp:
            f = feats.set_index(["match_id", "club_id"])
            for c in own:
                d["own_" + c] = f[c].reindex(list(zip(d.match_id, d.club))).to_numpy()
            for c in opp:
                d["opp_" + c] = f[c].reindex(list(zip(d.match_id, d.opp))).to_numpy()
        if match:
            m = feats.drop_duplicates("match_id").set_index("match_id")
            for c in match:
                d["m_" + c] = m[c].reindex(d.match_id).to_numpy()
        rows.append(d)
    out = pd.concat(rows, ignore_index=True)
    cols = ["own_" + c for c in own] + ["opp_" + c for c in opp] + ["m_" + c for c in match]
    out[cols] = out[cols].fillna(0.0).astype(float)
    return out, cols


def judge(pred: pd.DataFrame, lf: pd.DataFrame, cols: list[str], cfg, name: str) -> dict:
    """Fit on FIT_SEASON, apply to TEST_SEASON, score both models on the same test matches."""
    fit = lf[lf.match_id.isin(pred[pred.season == FIT_SEASON].match_id)]
    beta = fit_poisson(fit[cols].to_numpy(), fit.goals.to_numpy(), np.log(fit.lam.to_numpy()))
    test_ids = set(pred[pred.season == TEST_SEASON].match_id)
    t = lf[lf.match_id.isin(test_ids)].copy()
    t["lam_new"] = t.lam * np.exp(t[cols].to_numpy() @ beta)
    base = pred[pred.season == TEST_SEASON].copy()
    new = base.copy()
    adj = t.set_index(["match_id", "side"]).lam_new
    new["lam_home"] = adj.reindex(list(zip(new.match_id, ["home"] * len(new)))).to_numpy()
    new["lam_away"] = adj.reindex(list(zip(new.match_id, ["away"] * len(new)))).to_numpy()

    def score(p: pd.DataFrame) -> dict:
        sel, ll, n = [], 0.0, 0
        for lg, g in p.groupby("league"):
            rho = float(g.rho.iloc[0])
            sel.append(selections(g, rho, cfg))
            ll += result_log_loss(g, rho, cfg) * len(g)
            n += len(g)
        s = pd.concat(sel)
        lam = np.concatenate([p.lam_home, p.lam_away])
        k = np.concatenate([p.goals_home, p.goals_away])
        pois = float(np.mean(lam - k * np.log(lam)))   # Poisson log loss up to a constant: lower is better
        return {"result_log_loss": round(ll / n, 5), "team_goals_poisson_loss": round(pois, 5),
                "check": calibration(s, cfg)["calls_70"],
                "by_market": {mk: calibration(g, cfg)["calls_70"] for mk, g in s.groupby("market")}}

    b, c = score(base), score(new)
    moved = t[t[cols].abs().sum(axis=1) > 0]
    return {"candidate": name, "inputs": cols, "fit_season": FIT_SEASON, "test_season": TEST_SEASON,
            "fit_sides": int(len(fit)), "test_matches": int(len(base)), "test_sides_with_an_input": int(len(moved)),
            "beta": {k: round(float(v), 4) for k, v in zip(cols, beta)},
            "multiplier": {k: round(float(np.exp(v)), 3) for k, v in zip(cols, beta)},
            "phase3": b, "candidate_model": c,
            "better_log_loss": bool(c["result_log_loss"] < b["result_log_loss"]),
            "better_goals_loss": bool(c["team_goals_poisson_loss"] < b["team_goals_poisson_loss"]),
            "passes_check": bool(c["check"]["pass"])}


# ------------------------------------------------------------------ rest (fatigue from cup and European games)
EUROPE = ("uefa.",)


def rest_inputs(con) -> pd.DataFrame:
    s = store.read(con, "SELECT match_id, club_id, rest_days, prev_comp, matches_last_14 FROM schedule_spots")
    s["short_rest"] = (s.rest_days.notna() & (s.rest_days <= 3.5)).astype(float)
    s["prev_europe"] = s.prev_comp.fillna("").str.startswith(EUROPE).astype(float)
    s["congested"] = (s.matches_last_14.fillna(0) >= 4).astype(float)
    return s


def rest(con, cfg) -> dict:
    pred = store.read(con, "SELECT * FROM backtest_predictions")
    lf, cols = long_form(pred, rest_inputs(con), ["short_rest", "prev_europe", "congested"], ["short_rest", "prev_europe", "congested"], [])
    return judge(pred, lf, cols, cfg, "rest: short rest (3 days or fewer), a European previous match, 4+ matches in 14 days, for each club and its opponent")


# ------------------------------------------------------------------ weather
def _opener(req, timeout=40):
    return urllib.request.urlopen(urllib.request.Request(req.full_url, headers={"User-Agent": CLIENT}), timeout=timeout)


def weather_inputs(con, pred: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    fx = store.read(con, "SELECT match_id, venue, date_utc FROM fixtures")
    st = store.read(con, "SELECT venue, lat, lon FROM stadiums WHERE lat IS NOT NULL")
    m = pred[["match_id"]].merge(fx, on="match_id", how="left").merge(st, on="venue", how="left")
    m["t"] = pd.to_datetime(m.date_utc, utc=True)
    rows, missing, failed = [], int(m.lat.isna().sum()), []
    for (lat, lon), g in m.dropna(subset=["lat"]).groupby(["lat", "lon"]):
        start = (g.t.min() - timedelta(days=1)).strftime("%Y-%m-%d")
        end = (g.t.max() + timedelta(days=1)).strftime("%Y-%m-%d")
        url = (f"https://archive-api.open-meteo.com/v1/archive?latitude={lat:.4f}&longitude={lon:.4f}&start_date={start}&end_date={end}"
               "&hourly=temperature_2m,precipitation,wind_speed_10m&timezone=UTC")
        try:
            body, _ = http.get(url, WEATHER_RAW, min_interval=0.5, opener=_opener)
        except http.FetchError as e:
            failed.append(str(e))
            continue
        h = json.loads(body)["hourly"]
        idx = {t: i for i, t in enumerate(h["time"])}
        for x in g.itertuples():
            k = x.t.floor("h").strftime("%Y-%m-%dT%H:%M")
            i = idx.get(k)
            if i is None:
                continue
            win = range(i, min(i + 2, len(h["time"])))   # kick-off hour and the next: the match is played over both
            rain = sum((h["precipitation"][j] or 0) for j in win)
            wind = max((h["wind_speed_10m"][j] or 0) for j in win)
            temp = h["temperature_2m"][i]
            rows.append({"match_id": x.match_id, "club_id": None, "rain_mm": rain, "wind_kmh": wind, "temp_c": temp})
    w = pd.DataFrame(rows)
    w["rain"] = (w.rain_mm >= 1.0).astype(float)
    w["windy"] = (w.wind_kmh >= 30).astype(float)
    w["cold"] = (w.temp_c.notna() & (w.temp_c <= 3)).astype(float)
    w["hot"] = (w.temp_c.notna() & (w.temp_c >= 28)).astype(float)
    return w, {"matches_without_ground_coordinates": missing, "requests_failed": len(failed), "matches_with_weather": int(len(w))}


def weather(con, cfg) -> dict:
    pred = store.read(con, "SELECT * FROM backtest_predictions")
    w, cover = weather_inputs(con, pred)
    lf, cols = long_form(pred, w, [], [], ["rain", "windy", "cold", "hot"])
    out = judge(pred, lf, cols, cfg, "weather at the ground at kick-off: rain 1 mm or more, wind 30 km/h or more, 3 C or colder, 28 C or hotter")
    shares = {c: round(float(w[w.match_id.isin(pred[pred.season == TEST_SEASON].match_id)][c].mean()), 3) for c in ("rain", "windy", "cold", "hot")}
    return out | {"coverage": cover, "share_of_test_matches": shares,
                  "note": "Observed weather stands in for the forecast a live run would have, so this is an upper bound on what a forecast adds."}


def run(which: list[str]) -> dict:
    con = store.connect()
    path = OUT / "candidates_check.json"
    report = json.loads(path.read_text()) if path.exists() else {}
    for name in which:
        report[name] = {"built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")} | {"rest": rest, "weather": weather}[name](con, CONFIG)
    OUT.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=1, default=str))
    return report


if __name__ == "__main__":
    which = sys.argv[1:] or ["rest", "weather"]
    r = run(which)
    for k in which:
        v = r[k]
        print(k, json.dumps({x: v[x] for x in ("multiplier", "better_log_loss", "better_goals_loss", "passes_check")}),
              "phase3", v["phase3"]["result_log_loss"], v["phase3"]["check"], "candidate", v["candidate_model"]["result_log_loss"], v["candidate_model"]["check"])
