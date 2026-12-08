"""Expected goals for a European match between two clubs of the five leagues (owner request, 8 December 2026).

Each club's attack and defence come from its own league's ratings (sim/ratings.py, as used for league matches), and
the gap between the two leagues from the engine's own Elo (sim/elo.py):

    log home goals = a_home + log(home attack) + log(away defence) + (log home-league rate + log away-league rate) / 2
                     + beta * (home league Elo - away league Elo) / 400
    away goals likewise, with the sign of the league gap turned.

A league's Elo is the mean Elo of its clubs before the match. a_home, a_away and beta are fitted (Poisson) on earlier
European matches between clubs of the five leagues. No price is used anywhere. `check` scores the model walk-forward
on whole seasons it was not fitted on, against base rates alone and against the same model with no league gap, and
the slate uses the model only when it beats base rates (`cross_league.check` in output/cross_league_report.json).
A club outside the five leagues has no league rating on file and is not rated: such a match stays unrated.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from math import lgamma

from soccer import backtest, store
from soccer.sim import ratings

OUT = Path(__file__).resolve().parent / "output"
REPORT = OUT / "cross_league_report.json"


class Domestic:
    """League ratings as of a day, cached per (league, day)."""

    def __init__(self, con, cfg, report: dict):
        self.con, self.cfg, self.rep = con, cfg, report
        self.m, self.cache = {}, {}
        lg = store.read(con, "SELECT home_id, away_id, comp, date_utc FROM fixtures WHERE league IS NOT NULL ORDER BY date_utc")
        self.club_league = {}
        for r in lg.itertuples():
            self.club_league[r.home_id] = self.club_league[r.away_id] = r.comp   # latest league wins

    def league_of(self, club: str) -> str | None:
        return self.club_league.get(club)

    def fit(self, slug: str, day: pd.Timestamp) -> tuple[dict, dict]:
        key = (slug, day.strftime("%Y-%m-%d"))
        if key not in self.cache:
            if slug not in self.m:
                self.m[slug] = backtest.league_matches(self.con, slug)
            m = self.m[slug]
            p = {"rounds": self.cfg["ratings"]["rounds"], "promoted_min_clubs": self.cfg["ratings"]["promoted_min_clubs"]} | self.rep["settings"]
            past = m[m.date < day]
            season = int(past.season.max()) if len(past) else int(m.season.min())
            clubs = backtest.season_clubs(m)
            pooled = self.rep["promoted_prior_by_season"].get(str(season))
            pri = backtest.priors_for(season, m, clubs, tuple(pooled) if pooled else None, p)
            self.cache[key] = (ratings.fit(m, day, p, pri), pri)
        return self.cache[key]

    def club(self, slug: str, club: str, day: pd.Timestamp) -> dict | None:
        r, pri = self.fit(slug, day)
        if not r["clubs"] and club not in pri:
            return None
        att, de = (r["clubs"][club]["attack"], r["clubs"][club]["defence"]) if club in r["clubs"] else pri.get(club, (1.0, 1.0))
        return {"attack": att, "defence": de, "rate": (r["home"] + r["away"]) / 2}


def league_elo(con, day: str) -> dict:
    """Mean Elo of each league's clubs from their latest rating before `day`."""
    e = store.read(con, "SELECT e.club_id, e.elo, e.date_utc FROM elo_own e WHERE e.date_utc < ?", [day])
    last = e.sort_values("date_utc").groupby("club_id").elo.last()
    lg = store.read(con, "SELECT DISTINCT home_id AS club_id, comp FROM fixtures WHERE league IS NOT NULL AND season = "
                         "(SELECT MAX(season) FROM fixtures WHERE league IS NOT NULL AND date_utc < ?)", [day])
    lg["elo"] = lg.club_id.map(last)
    return lg.dropna().groupby("comp").elo.mean().to_dict()


def features(dom: Domestic, con, fx: dict, elo_cache: dict) -> dict | None:
    """The model's inputs for one match, or None when a club is not in the five leagues or has no rating."""
    day = pd.Timestamp(fx["date_utc"]).tz_convert("UTC") if pd.Timestamp(fx["date_utc"]).tzinfo else pd.Timestamp(fx["date_utc"], tz="UTC")
    day = day.normalize()
    lh, la = dom.league_of(fx["home_id"]), dom.league_of(fx["away_id"])
    if not lh or not la:
        return None
    h, a = dom.club(lh, fx["home_id"], day), dom.club(la, fx["away_id"], day)
    if not h or not a:
        return None
    k = day.strftime("%Y-%m-%d")
    if k not in elo_cache:
        elo_cache[k] = league_elo(con, k)
    le = elo_cache[k]
    if lh not in le or la not in le:
        return None
    gap = (le[lh] - le[la]) / 400.0
    base = 0.5 * (np.log(h["rate"]) + np.log(a["rate"]))
    return {"home_league": lh, "away_league": la, "gap": gap, "home": h, "away": a,
            "xh": np.log(h["attack"]) + np.log(a["defence"]) + base, "xa": np.log(a["attack"]) + np.log(h["defence"]) + base}


def goals(theta, f: dict) -> tuple[float, float]:
    ah, aa, beta = theta
    return float(np.exp(ah + f["xh"] + beta * f["gap"])), float(np.exp(aa + f["xa"] - beta * f["gap"]))


def fit(rows: list[tuple[dict, int, int]], gap: bool = True, base_only: bool = False) -> np.ndarray:
    """Poisson regression with an offset (IRLS): home and away goals of every row, parameters (a_home, a_away, beta)."""
    X, off, y = [], [], []
    for f, hg, ag in rows:
        X += [[1.0, 0.0, f["gap"] if gap else 0.0], [0.0, 1.0, -f["gap"] if gap else 0.0]]
        off += [0.0 if base_only else f["xh"], 0.0 if base_only else f["xa"]]
        y += [hg, ag]
    X, off, y = np.array(X), np.array(off), np.array(y, float)
    k = 3 if gap else 2
    X = X[:, :k]
    t = np.zeros(k)
    for _ in range(50):
        mu = np.exp(X @ t + off)
        step = np.linalg.solve(X.T @ (X * mu[:, None]) + 1e-9 * np.eye(k), X.T @ (y - mu))
        t += step
        if np.abs(step).max() < 1e-8:
            break
    return np.append(t, 0.0) if not gap else t


def _pmf(n: np.ndarray, lam: float) -> np.ndarray:
    return np.exp(n * np.log(lam) - lam - np.array([lgamma(x + 1) for x in n]))


def result_probs(lh: float, la: float, n: int = 11) -> np.ndarray:
    m = np.outer(_pmf(np.arange(n), lh), _pmf(np.arange(n), la))
    return np.array([np.tril(m, -1).sum(), np.trace(m), np.triu(m, 1).sum()])


def history(con, cfg, dom: Domestic) -> list[tuple[dict, int, int, int]]:
    top = set(dom.club_league)
    comps = tuple(cfg["competitions"]["europe"])
    e = store.read(con, f"SELECT * FROM fixtures WHERE comp IN {comps} AND home_goals IS NOT NULL ORDER BY date_utc")
    e = e[e.home_id.isin(top) & e.away_id.isin(top)]
    out, cache = [], {}
    for r in e.to_dict("records"):
        f = features(dom, con, r, cache)
        if f:
            out.append((f, int(r["home_goals"]), int(r["away_goals"]), int(r["season"])))
    return out


def check(con, cfg) -> dict:
    """Walk-forward: each test season is predicted by a model fitted on the seasons before it. Writes the report."""
    rep = json.loads((OUT / "backtest_report.json").read_text())
    dom = Domestic(con, cfg, rep)
    rows = history(con, cfg, dom)
    seasons = sorted({s for *_, s in rows})
    res = {"matches": len(rows), "by_season": {s: sum(1 for *_, x in rows if x == s) for s in seasons}, "tests": []}
    tot = {"model": [], "no_gap": [], "base": []}
    for s in seasons[1:]:
        train = [(f, h, a) for f, h, a, x in rows if x < s]
        test = [(f, h, a) for f, h, a, x in rows if x == s]
        if len(train) < 60 or not test:
            continue
        th = {"model": fit(train), "no_gap": fit(train, gap=False), "base": fit(train, gap=False, base_only=True)}
        ll = {}
        for k, t in th.items():
            v = []
            for f, h, a in test:
                g = dict(f, xh=0.0, xa=0.0) if k == "base" else f
                p = result_probs(*goals(t, g))
                v.append(-np.log(max(p[0 if h > a else 1 if h == a else 2], 1e-9)))
            ll[k] = float(np.mean(v))
            tot[k] += v
        res["tests"].append({"season": s, "matches": len(test), "log_loss": {k: round(v, 4) for k, v in ll.items()}})
    res["log_loss"] = {k: round(float(np.mean(v)), 4) for k, v in tot.items() if v}
    res["passes"] = bool(res["log_loss"] and res["log_loss"]["model"] < res["log_loss"]["base"])
    final = fit([(f, h, a) for f, h, a, _ in rows])
    res["theta"] = {"a_home": float(final[0]), "a_away": float(final[1]), "beta": float(final[2])}
    res["note"] = ("1X2 log loss on seasons the model was not fitted on. 'base' is base rates alone; 'no_gap' uses each club's league "
                   "rating with no league gap. The slate uses the model only when it beats base rates.")
    OUT.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(res, indent=1, default=float))
    return res
