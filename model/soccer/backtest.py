"""Phase 3 build and walk-forward backtest: xG, Elo, ratings and the score matrix, judged against results.

    python3 -m soccer.backtest            # fit xG, tune the ratings, score them, write output/backtest_report.json
    python3 -m soccer.backtest --no-tune  # use the settings under ratings.chosen in config.yaml

Walk-forward: every match is priced from ratings fitted only on league matches played before its day, with each
shot's xG from a model fitted on earlier seasons. The rating settings are chosen on the tuning seasons and judged on
the test seasons, which they never saw. The report gives, per league, log loss and a calibration table for the match
result, double chance, total goals and both teams to score, and whether "the model's 70% calls" hit within the
tolerance.

Closing prices from football-data.co.uk are scored beside the model as a diagnostic only. They are never an input.
"""
import json
import sys
from itertools import product

import numpy as np
import pandas as pd

from common.odds_math import implied_prob
from soccer import names, store
from soccer.config import CONFIG
from soccer.sim import elo, ratings, score_matrix, xg

OUT = store.HERE / "output"


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ build: xG and Elo into the store
def build_xg(con, cfg) -> dict:
    shots = store.read(con, "SELECT * FROM plays WHERE kind = 'shot'")
    scored, report = xg.build(shots, cfg)
    fx = store.read(con, "SELECT * FROM fixtures WHERE state = 'final'")
    team = xg.team_match(scored, fx)
    scored[["match_id", "play_id", "club_id", "player_id", "player2_id", "minute", "result", "situation", "xg", "xg_model", "date_utc", "known_at"]] \
        .to_sql("shot_xg", con, if_exists="replace", index=False)
    team.to_sql("team_xg", con, if_exists="replace", index=False)
    con.execute("CREATE INDEX IF NOT EXISTS team_xg_match ON team_xg(match_id, club_id)")
    con.execute("CREATE INDEX IF NOT EXISTS shot_xg_match ON shot_xg(match_id)")
    # the player and team stat lines: xG, xA (the xG of shots a player set up) and key passes (shots he set up)
    own = scored.groupby(["match_id", "player_id"]).xg.sum().round(3)
    made = scored.dropna(subset=["player2_id"]).groupby(["match_id", "player2_id"]).xg.agg(["sum", "size"])
    con.execute("UPDATE player_match_stats SET xg = 0, xa = 0, key_passes = 0 WHERE source = 'espn' AND match_id IN (SELECT DISTINCT match_id FROM shot_xg)")
    con.executemany("UPDATE player_match_stats SET xg = ? WHERE match_id = ? AND player_id = ? AND source = 'espn'",
                    [(float(v), m, p) for (m, p), v in own.items()])
    con.executemany("UPDATE player_match_stats SET xa = ?, key_passes = ? WHERE match_id = ? AND player_id = ? AND source = 'espn'",
                    [(round(float(r["sum"]), 3), int(r["size"]), m, p) for (m, p), r in made.iterrows()])
    con.executemany("UPDATE team_match_stats SET xg = ? WHERE match_id = ? AND club_id = ? AND source = 'espn'",
                    [(float(r.xg), r.match_id, r.club_id) for r in team.itertuples()])
    con.commit()
    return report | {"shots": int(len(scored)), "team_rows": int(len(team))}


def build_elo(con, cfg) -> int:
    intl = set(cfg["competitions"].get("international", []))
    fx = store.read(con, "SELECT * FROM fixtures WHERE state = 'final'")
    fx = fx[~fx.comp.isin(intl)]
    top = set(store.read(con, "SELECT club_id FROM clubs").club_id)
    rows = elo.run(fx, top, cfg)
    rows.to_sql("elo_own", con, if_exists="replace", index=False)
    con.execute("CREATE INDEX IF NOT EXISTS elo_own_match ON elo_own(match_id, club_id)")
    con.commit()
    return len(rows)


# ------------------------------------------------------------------ walk-forward predictions
def league_matches(con, slug: str) -> pd.DataFrame:
    """One row per finished league match with both sides' xG, in date order."""
    t = store.read(con, "SELECT * FROM team_xg WHERE comp = ?", [slug])
    h, a = t[t.is_home == 1], t[t.is_home == 0]
    m = h.merge(a[["match_id", "xg"]].rename(columns={"xg": "xg_away"}), on="match_id")
    m = m.rename(columns={"club_id": "home_id", "opp_id": "away_id", "xg": "xg_home", "goals": "goals_home", "goals_against": "goals_away"})
    m = m.dropna(subset=["goals_home", "goals_away"])
    m["date"] = pd.to_datetime(m.date_utc, utc=True)
    return m.sort_values(["date", "match_id"]).reset_index(drop=True)


def season_clubs(m: pd.DataFrame) -> dict:
    return {int(s): set(g.home_id) | set(g.away_id) for s, g in m.groupby("season")}


def priors_for(season: int, m: pd.DataFrame, clubs: dict, pooled: tuple | None, p: dict) -> dict:
    """Priors for the clubs new to the league this season: what promoted clubs showed before, else the league average."""
    if season - 1 not in clubs or pooled is None:
        return {}
    return {c: pooled for c in clubs[season] - clubs[season - 1]}


def walk(m: pd.DataFrame, p: dict, seasons: list[int], promoted: dict, cfg) -> pd.DataFrame:
    """Price every match of `seasons` from ratings fitted on the matches before its day. `promoted`: {season: prior}."""
    clubs = season_clubs(m)
    days = m.date.dt.normalize()
    rows = []
    played: dict[str, int] = {}
    need = cfg["backtest"]["min_club_matches"]
    for day, g in m.groupby(days, sort=True):
        season = int(g.season.iloc[0])
        if season in seasons:
            pri = priors_for(season, m, clubs, promoted.get(season), p)
            r = ratings.fit(m, day, p, pri)
            for x in g.itertuples():
                lam = ratings.expected_goals(r, x.home_id, x.away_id, pri)
                if lam is None or played.get(x.home_id, 0) < need or played.get(x.away_id, 0) < need:
                    continue
                rows.append({"match_id": x.match_id, "season": season, "date_utc": x.date_utc, "home_id": x.home_id, "away_id": x.away_id,
                             "lam_home": lam[0], "lam_away": lam[1], "goals_home": int(x.goals_home), "goals_away": int(x.goals_away)})
        for x in g.itertuples():
            played[x.home_id] = played.get(x.home_id, 0) + 1
            played[x.away_id] = played.get(x.away_id, 0) + 1
    return pd.DataFrame(rows)


def promoted_priors(leagues: dict, p: dict) -> dict:
    """{season: (attack, defence)} from every league's earlier promoted clubs pooled; a season with too few has none."""
    out = {}
    seasons = sorted({s for m in leagues.values() for s in m.season.unique()})
    for s in seasons:
        att, de = [], []
        for m in leagues.values():
            clubs = season_clubs(m)
            for prev in [x for x in clubs if x < s and x - 1 in clubs]:
                new = clubs[prev] - clubs[prev - 1]
                end = m[m.season == prev].date.max() + pd.Timedelta(days=1)
                r = ratings.fit(m[m.season == prev], end, p | {"prior_matches": 0.0})
                for c in new:
                    if c in r["clubs"]:
                        att.append(r["clubs"][c]["attack"])
                        de.append(r["clubs"][c]["defence"])
        if len(att) >= p["promoted_min_clubs"]:
            out[int(s)] = (round(float(np.mean(att)), 4), round(float(np.mean(de)), 4))
    return out


# ------------------------------------------------------------------ scoring
def selections(pred: pd.DataFrame, rho: float, cfg) -> pd.DataFrame:
    """One row per priced selection per match: market, selection, the model's chance, whether it happened."""
    lines = cfg["ratings"]["total_lines"]
    rows = []
    for x in pred.itertuples():
        mk = score_matrix.markets(score_matrix.matrix(x.lam_home, x.lam_away, rho, cfg["ratings"]["max_goals"]), lines)
        h, a = x.goals_home, x.goals_away
        hit = {"home": h > a, "draw": h == a, "away": a > h, "home_or_draw": h >= a, "draw_or_away": a >= h, "home_or_away": h != a,
               "btts": h > 0 and a > 0, **{f"over_{l}": h + a > l for l in lines}}
        market = {"home": "result", "draw": "result", "away": "result", "home_or_draw": "double_chance", "draw_or_away": "double_chance",
                  "home_or_away": "double_chance", "btts": "btts"}
        for sel, pr in mk.items():
            rows.append({"match_id": x.match_id, "season": x.season, "market": market.get(sel, "total_goals"), "selection": sel, "p": pr, "hit": int(hit[sel])})
            if sel.startswith("over_") or sel == "btts":
                other = sel.replace("over_", "under_") if sel != "btts" else "btts_no"
                rows.append({"match_id": x.match_id, "season": x.season, "market": market.get(sel, "total_goals"), "selection": other, "p": 1 - pr, "hit": int(not hit[sel])})
    return pd.DataFrame(rows)


def result_log_loss(pred: pd.DataFrame, rho: float, cfg) -> float:
    ll = 0.0
    for x in pred.itertuples():
        mk = score_matrix.markets(score_matrix.matrix(x.lam_home, x.lam_away, rho, cfg["ratings"]["max_goals"]), ())
        p = mk["home"] if x.goals_home > x.goals_away else mk["draw"] if x.goals_home == x.goals_away else mk["away"]
        ll -= np.log(max(p, 1e-12))
    return ll / max(1, len(pred))


def quick_loss(pred: pd.DataFrame) -> float:
    """Result log loss with plain Poisson, vectorised: used to compare settings in the tuning search."""
    if pred.empty:
        return np.inf
    k = np.arange(11)
    fact = np.cumprod(np.concatenate([[1.0], np.arange(1, 11)]))
    ph = np.exp(-pred.lam_home.to_numpy()[:, None]) * pred.lam_home.to_numpy()[:, None] ** k / fact
    pa = np.exp(-pred.lam_away.to_numpy()[:, None]) * pred.lam_away.to_numpy()[:, None] ** k / fact
    joint = ph[:, :, None] * pa[:, None, :]
    home = np.tril(joint, -1).sum((1, 2))
    draw = np.trace(joint, axis1=1, axis2=2)
    away = np.triu(joint, 1).sum((1, 2))
    tot = home + draw + away
    h, a = pred.goals_home.to_numpy(), pred.goals_away.to_numpy()
    p = np.where(h > a, home, np.where(h == a, draw, away)) / tot
    return float(-np.log(np.clip(p, 1e-12, None)).mean())


def calibration(sel: pd.DataFrame, cfg) -> dict:
    b = cfg["backtest"]
    bins = pd.cut(sel.p, b["bins"], right=False)
    table = [{"band": f"{iv.left:.0%} to {min(iv.right, 1):.0%}", "selections": int(len(g)), "model": round(float(g.p.mean()), 4),
              "hit": round(float(g.hit.mean()), 4)} for iv, g in sel.groupby(bins, observed=True)]
    lo, hi = b["call_band"]
    calls = sel[(sel.p >= lo) & (sel.p < hi)]
    gap = float(calls.hit.mean() - calls.p.mean()) if len(calls) else None
    return {"table": table, "calls_70": {"selections": int(len(calls)), "model": None if gap is None else round(float(calls.p.mean()), 4),
                                         "hit": None if gap is None else round(float(calls.hit.mean()), 4),
                                         "gap": None if gap is None else round(gap, 4),
                                         "pass": bool(gap is not None and abs(gap) <= b["call_tolerance"])}}


def market_diagnostic(con, pred: pd.DataFrame, cfg) -> dict:
    """Closing match-result prices (football-data.co.uk, Pinnacle then bet365) scored on the same matches as the
    model. A diagnostic of how far the model is from the market; never an input."""
    odds = store.read(con, "SELECT * FROM odds_main WHERE source = 'football-data' AND market = 'ml' AND is_close = 1")
    if odds.empty or pred.empty:
        return {"matches": 0}
    clubs = store.read(con, "SELECT DISTINCT home_id AS id, home AS name FROM fixtures WHERE league IS NOT NULL")
    aliases = {(r.source, r.name): r.club_id for r in store.read(con, "SELECT * FROM club_aliases").itertuples()}
    find = names.matcher(dict(zip(clubs.id, clubs.name)), aliases)
    cache: dict = {}
    def club(n):
        if n not in cache:
            cache[n] = find("football-data", n)
        return cache[n]
    odds = odds.assign(h=[club(n) for n in odds.home], a=[club(n) for n in odds.away], day=odds.known_at.str[:10])
    book = {}
    for bk in ("pinnacle", "bet365"):
        for (day, h, a), g in odds[odds.book == bk].groupby(["day", "h", "a"]):
            if (day, h, a) not in book and {"home", "draw", "away"} <= set(g.side):
                pr = {s: implied_prob(float(g[g.side == s].price.iloc[0])) for s in ("home", "draw", "away")}   # stored American
                tot = sum(pr.values())
                book[(day, h, a)] = {s: v / tot for s, v in pr.items()}
    ll, n = 0.0, 0
    matched = []
    for x in pred.itertuples():
        day = x.date_utc[:10]
        fair = book.get((day, x.home_id, x.away_id))
        if fair is None:      # football-data dates are UK local: try the day before
            prev = (pd.Timestamp(day) - pd.Timedelta(days=1)).date().isoformat()
            fair = book.get((prev, x.home_id, x.away_id))
        if fair is None:
            continue
        res = "home" if x.goals_home > x.goals_away else "draw" if x.goals_home == x.goals_away else "away"
        ll -= np.log(fair[res])
        n += 1
        matched.append(x.match_id)
    return {"matches": n, "closing_log_loss": round(ll / n, 4) if n else None, "match_ids": matched}


# ------------------------------------------------------------------ the run
def run(con, cfg, tune: bool = True) -> dict:
    b, rc = cfg["backtest"], cfg["ratings"]
    log("xG: fitting on ESPN shot positions")
    xg_report = build_xg(con, cfg)
    log(f"xG: {xg_report['shots']} shots scored; Elo rows: {build_elo(con, cfg)}")
    leagues = {k: league_matches(con, v["espn"]) for k, v in cfg["leagues"].items()}
    base = {"rounds": rc["rounds"], "promoted_min_clubs": rc["promoted_min_clubs"]}
    chosen, search = dict(rc["chosen"]), []
    if tune:
        for hl, pm, gm in product(rc["grid"]["half_life_days"], rc["grid"]["prior_matches"], rc["grid"]["goal_mix"]):
            p = base | {"half_life_days": hl, "prior_matches": pm, "goal_mix": gm}
            promoted = promoted_priors(leagues, p)
            pred = pd.concat([walk(m, p, b["tune_seasons"], promoted, cfg) for m in leagues.values()])
            search.append({"half_life_days": hl, "prior_matches": pm, "goal_mix": gm, "matches": int(len(pred)), "log_loss": round(quick_loss(pred), 5)})
        best = min(search, key=lambda s: s["log_loss"])
        chosen = {k: best[k] for k in ("half_life_days", "prior_matches", "goal_mix")}
        log(f"tuned on {b['tune_seasons']}: {chosen} (log loss {best['log_loss']})")
    p = base | chosen
    promoted = promoted_priors(leagues, p)
    report = {"settings": chosen, "tuned": tune, "tune_seasons": b["tune_seasons"], "test_seasons": b["test_seasons"],
              "promoted_prior_by_season": {str(k): v for k, v in promoted.items()}, "leagues": {}, "search": sorted(search, key=lambda s: s["log_loss"])[:10],
              "xg": xg_report}
    all_sel, all_pred = [], []
    for key, m in leagues.items():
        tune_pred = walk(m, p, b["tune_seasons"], promoted, cfg)
        rho = score_matrix.fit_rho(tune_pred[["lam_home", "lam_away"]].to_numpy(), tune_pred[["goals_home", "goals_away"]].to_numpy(), rc["rho_grid"]) if len(tune_pred) else 0.0
        test = walk(m, p, b["test_seasons"], promoted, cfg)
        sel = selections(test, rho, cfg)
        diag = market_diagnostic(con, test, cfg)
        on_same = test[test.match_id.isin(set(diag.pop("match_ids", [])))]
        last = ratings.fit(m, m.date.max() + pd.Timedelta(days=1), p, priors_for(int(m.season.max()), m, season_clubs(m), promoted.get(int(m.season.max())), p))
        report["leagues"][key] = {
            "rho": rho, "test_matches": int(len(test)), "result_log_loss": round(result_log_loss(test, rho, cfg), 4),
            "goals_per_match": round(float((test.goals_home + test.goals_away).mean()), 3) if len(test) else None,
            "expected_goals_per_match": round(float((test.lam_home + test.lam_away).mean()), 3) if len(test) else None,
            "home_rate": round(last["home"], 3), "away_rate": round(last["away"], 3),
            "calibration": calibration(sel, cfg),
            "by_market": {mk: calibration(g, cfg)["calls_70"] for mk, g in sel.groupby("market")},
            "closing_prices_diagnostic": diag | {"model_log_loss_same_matches": round(result_log_loss(on_same, rho, cfg), 4) if len(on_same) else None},
            "ratings_now": {c: {k: round(v, 3) for k, v in r.items()} for c, r in sorted(last["clubs"].items(), key=lambda kv: -kv[1]["attack"] / kv[1]["defence"])
                            if c in season_clubs(m)[int(m.season.max())]}}
        all_sel.append(sel.assign(league=key))
        all_pred.append(test.assign(league=key, rho=rho))
    pooled = pd.concat(all_sel)
    report["all_leagues"] = calibration(pooled, cfg)
    report["check"] = {k: v["calibration"]["calls_70"] for k, v in report["leagues"].items()}
    report["check_pass"] = all(v["pass"] for v in report["check"].values())
    OUT.mkdir(exist_ok=True)
    (OUT / "backtest_report.json").write_text(json.dumps(report, indent=1, default=str))
    pd.concat(all_pred).to_sql("backtest_predictions", con, if_exists="replace", index=False)
    con.commit()
    return report



# ------------------------------------------------------------------ team goals (owner, 11 December 2026)
TEAM_LINES = (0.5, 1.5, 2.5)


def team_selections(pred: pd.DataFrame, cfg) -> pd.DataFrame:
    """Each side's goals over and under 0.5, 1.5 and 2.5, from the same score matrix as the match markets: one row
    per selection per match, with the model's chance and whether it happened. `pred` carries each match's own rho."""
    rows = []
    for x in pred.itertuples():
        m = score_matrix.matrix(x.lam_home, x.lam_away, x.rho, cfg["ratings"]["max_goals"])
        for side, marg, got in (("home", m.sum(axis=1), x.goals_home), ("away", m.sum(axis=0), x.goals_away)):
            k = np.arange(len(marg))
            for line in TEAM_LINES:
                over = float(marg[k > line].sum())
                rows.append({"match_id": x.match_id, "league": x.league, "selection": f"{side}_over_{line}", "p": over, "hit": int(got > line)})
                rows.append({"match_id": x.match_id, "league": x.league, "selection": f"{side}_under_{line}", "p": 1 - over, "hit": int(got < line)})
    return pd.DataFrame(rows)


def team_check(con, cfg) -> dict:
    """The Phase 3 check run on team goals and, pooled over the five leagues, on each match market: the walk-forward
    predictions stored by `run` (test seasons only), scored the same way (calls in `call_band` must hit within
    `call_tolerance`). Nothing is refitted. Written to output/team_markets_check.json."""
    pred = store.read(con, "SELECT * FROM backtest_predictions")
    if pred.empty:
        raise SystemExit("no stored backtest predictions: run the backtest first")
    team = team_selections(pred, cfg)
    floor = cfg["props"]["floor"]["default"]
    at_floor = lambda g: {"selections": int((g.p >= floor).sum()), "model": round(float(g.p[g.p >= floor].mean()), 4) if (g.p >= floor).any() else None,
                          "hit": round(float(g.hit[g.p >= floor].mean()), 4) if (g.p >= floor).any() else None}
    report = {"source": "backtest_predictions (walk-forward, test seasons)", "matches": int(len(pred)), "lines": list(TEAM_LINES),
              "team_goals": {"all_leagues": calibration(team, cfg)["calls_70"] | {"at_floor": at_floor(team)},
                             "by_league": {lg: calibration(g, cfg)["calls_70"] for lg, g in team.groupby("league")}}}
    sels = []
    for lg, g in pred.groupby("league"):
        sels.append(selections(g, float(g.rho.iloc[0]), cfg).assign(league=lg))
    sel = pd.concat(sels)
    report["match_markets_pooled"] = {mk: calibration(g, cfg)["calls_70"] | {"at_floor": at_floor(g)} for mk, g in sel.groupby("market")}
    report["team_goals"]["pass"] = bool(report["team_goals"]["all_leagues"]["pass"] and all(v["pass"] for v in report["team_goals"]["by_league"].values()))
    OUT.mkdir(exist_ok=True)
    path = OUT / "team_markets_check.json"
    keep = {k: v for k, v in (json.loads(path.read_text()) if path.exists() else {}).items() if k == "team_corners"}     # backtest_props.team_corner_check
    path.write_text(json.dumps(report | keep, indent=1))
    return report


def summary(report: dict, club_names: dict) -> str:
    L = ["PHASE 3 BACKTEST", f"settings {report['settings']}  tuned on {report['tune_seasons']}, judged on {report['test_seasons']}", "",
         f"{'league':12s}{'matches':>8s}{'log loss':>10s}{'close*':>8s}{'70% calls':>10s}{'model':>8s}{'hit':>8s}{'gap':>8s}  pass"]
    for k, v in report["leagues"].items():
        c, d = v["calibration"]["calls_70"], v["closing_prices_diagnostic"]
        L.append(f"{k:12s}{v['test_matches']:>8d}{v['result_log_loss']:>10.4f}{(d.get('closing_log_loss') or 0):>8.4f}{c['selections']:>10d}"
                 f"{(c['model'] or 0):>8.3f}{(c['hit'] or 0):>8.3f}{(c['gap'] or 0):>+8.3f}  {'yes' if c['pass'] else 'NO'}")
    L += ["* closing prices: a diagnostic only, never an input", "", "All leagues, every priced selection:"]
    L += [f"  {r['band']:12s} {r['selections']:>7d}  model {r['model']:.3f}  hit {r['hit']:.3f}" for r in report["all_leagues"]["table"]]
    return "\n".join(L)


if __name__ == "__main__":
    con = store.connect()
    rep = run(con, CONFIG, tune="--no-tune" not in sys.argv)
    log(summary(rep, {}))
