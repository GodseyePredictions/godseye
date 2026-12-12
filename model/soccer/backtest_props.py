"""Phase 5 build and check: every market model, walk-forward, per market and league.

    python3 -m soccer.backtest_props     # writes output/props_report.json, output/prop_models.json, output/markets_status.json

For every starter in every league match of the test seasons, each market's chance of each rung is worked out from
what was known before the match: the team's expected volume from earlier matches, the player's share from his
earlier matches, the minutes curve from a model fitted on earlier seasons. The spread of each count market is fitted
on the tuning seasons. A starter is taken as known (the confirmed-XI gate); how long he plays is not.

The report gives, per market and league, a calibration table and the 70%+ check: the legs the model put at or above
the market's floor, what it said, and how often they hit. A market whose floor legs hit more than the allowed gap
under the call, or that has too few to judge, is marked off slips in output/markets_status.json.
"""
import json

import numpy as np
import pandas as pd

from soccer import backtest_lineups as bl, lineups, minutes, store
from soccer.config import CONFIG
from soccer.props import assists, base, cards, corners, goals, offsides, shots, sot
from soccer.sim import ratings

OUT = store.HERE / "output"


def log(*a):
    print(*a, flush=True)


def player_rows(con, cfg) -> pd.DataFrame:
    """One row per player per club match with his line and his team's totals."""
    intl = tuple(cfg["competitions"].get("international", []))
    q = f"""SELECT p.match_id, p.player_id, p.club_id, p.comp, p.date_utc, p.minutes, p.shots, p.sot, p.goals, p.assists, p.xg, p.xa,
                   p.fouls, p.offsides, p.yellow, p.red, f.season, f.league, f.home_id, l.starter, l.pos,
                   t.shots team_shots, t.sot team_sot, t.fouls team_fouls, t.offsides team_offsides, t.xg team_xg, t.goals team_goals
            FROM player_match_stats p JOIN fixtures f ON f.match_id = p.match_id
            JOIN lineups l ON l.match_id = p.match_id AND l.player_id = p.player_id
            LEFT JOIN team_match_stats t ON t.match_id = p.match_id AND t.club_id = p.club_id AND t.source = 'espn'
            WHERE p.source = 'espn' AND p.comp NOT IN ({','.join('?' * len(intl))})"""
    rows = store.read(con, q, list(intl))
    rows["group"] = rows.pos.map(lineups.group)
    return rows


def team_volumes(con, cfg, stat: str) -> pd.DataFrame:
    """Each league match's expected count of `stat` for the home and the away side, from earlier matches only.
    Columns: match_id, home_id, away_id, exp_home, exp_away, act_home, act_away, season, league."""
    c = cfg["props"]
    p = {"half_life_days": c["team_half_life_days"], "prior_matches": c["team_prior_matches"], "goal_mix": 0.0, "rounds": cfg["ratings"]["rounds"]}
    out = []
    for key, lg in cfg["leagues"].items():
        t = store.read(con, f"SELECT t.match_id, t.club_id, t.is_home, t.{stat} v, f.season, f.date_utc, f.home_id, f.away_id FROM team_match_stats t "
                            "JOIN fixtures f ON f.match_id = t.match_id WHERE t.source = 'espn' AND f.comp = ? AND f.state = 'final'", [lg["espn"]]).dropna(subset=["v"])
        h, a = t[t.is_home == 1], t[t.is_home == 0]
        m = h.merge(a[["match_id", "v"]].rename(columns={"v": "va"}), on="match_id").rename(columns={"v": "vh"})
        m = m.assign(xg_home=m.vh, xg_away=m.va, goals_home=m.vh, goals_away=m.va, date=pd.to_datetime(m.date_utc, utc=True)).sort_values("date")
        for day, g in m.groupby(m.date.dt.normalize(), sort=True):
            r = ratings.fit(m, day, p)
            for x in g.itertuples():
                lam = ratings.expected_goals(r, x.home_id, x.away_id)
                if lam is not None:
                    out.append({"match_id": x.match_id, "home_id": x.home_id, "away_id": x.away_id, "exp_home": lam[0], "exp_away": lam[1],
                                "act_home": x.vh, "act_away": x.va, "season": x.season, "league": key})
    return pd.DataFrame(out)


def calib(p: np.ndarray, y: np.ndarray, floor: float, cfg) -> dict:
    edges = cfg["backtest"]["bins"]
    cut = pd.cut(p, edges, right=False)
    table = [{"band": f"{iv.left:.0%} to {min(iv.right, 1):.0%}", "legs": int(len(g)), "model": round(float(g.p.mean()), 4), "hit": round(float(g.y.mean()), 4)}
             for iv, g in pd.DataFrame({"p": p, "y": y}).groupby(cut, observed=True)]
    m = p >= floor
    n = int(m.sum())
    gap = float(y[m].mean() - p[m].mean()) if n else None
    return {"legs": int(len(p)), "table": table,
            "floor": {"floor": floor, "legs": n, "model": round(float(p[m].mean()), 4) if n else None, "hit": round(float(y[m].mean()), 4) if n else None,
                      "gap": round(gap, 4) if n else None}}



def team_corner_check(con, cfg) -> dict:
    """The corner check above pooled team and match lines. This splits out team lines alone, at the lines checked
    there and at the kind of lines DraftKings lists for a club (owner, 11 December 2026: team corners on the request
    slips), on the same test seasons and fitted size. Written into output/team_markets_check.json."""
    rep = json.loads((OUT / "props_report.json").read_text())
    size, test = rep["markets"]["corners"]["size"], rep["test_seasons"]
    v = team_volumes(con, cfg, "corners")
    te = v[v.season.isin(test)]
    lo, hi = cfg["backtest"]["call_band"]
    out = {"size": size, "test_seasons": test, "matches": int(len(te))}
    for name, lines in (("checked_team_lines", cfg["props"]["corner_lines"]["team"]), ("listed_style_team_lines", [2.5, 3.5, 4.5, 5.5, 6.5, 7.5])):
        P, Y = [], []
        for line in lines:
            for exp, act in ((te.exp_home, te.act_home), (te.exp_away, te.act_away)):
                p = corners.team_over(line, exp.to_numpy(float), size)
                y = (act.to_numpy() > line).astype(int)
                P += [p, 1 - p]
                Y += [y, 1 - y]
        P, Y = np.concatenate(P), np.concatenate(Y)
        band = (P >= lo) & (P < hi)
        gap = float(Y[band].mean() - P[band].mean())
        out[name] = {"lines": lines, "at_floor": calib(P, Y, cfg["props"]["floor"]["default"], cfg)["floor"],
                     "calls_70": {"selections": int(band.sum()), "model": round(float(P[band].mean()), 4), "hit": round(float(Y[band].mean()), 4),
                                  "gap": round(gap, 4), "pass": bool(abs(gap) <= cfg["backtest"]["call_tolerance"])}}
    path = OUT / "team_markets_check.json"
    whole = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps(whole | {"team_corners": out}, indent=1))
    return out


def status(floor: dict, cfg) -> dict:
    c = cfg["props"]
    if floor["legs"] < c["min_floor_legs"]:
        return {"on_slips": False, "reason": f"only {floor['legs']} legs at or above the floor in the backtest: too few to judge"}
    if floor["gap"] < -c["off_slip_gap"]:
        return {"on_slips": False, "reason": f"floor legs hit {abs(floor['gap']) * 100:.1f} points under the call"}
    return {"on_slips": True, "reason": f"{floor['legs']} floor legs, called {floor['model']:.1%}, hit {floor['hit']:.1%}"}


def run(con, cfg) -> dict:
    c = cfg["props"]
    tune, test = c["tune_seasons"], c["test_seasons"]
    full = float(cfg["minutes"]["match_minutes"])
    log("props: reading every player line and running each player's history")
    rows = base.running(player_rows(con, cfg), c["half_life_days"], full)
    lg_rows = rows[rows.league.notna() & (rows.starter == 1) & rows.group.notna()].copy()
    lg_rows["is_home"] = (lg_rows.club_id == lg_rows.home_id).astype(int)
    log("props: team volumes from earlier matches")
    vol = {s: team_volumes(con, cfg, s) for s in ("shots", "corners", "fouls", "offsides")}
    for s in ("shots", "fouls", "offsides"):
        v = vol[s].set_index("match_id")
        lg_rows[f"vol_{s}"] = np.where(lg_rows.is_home == 1, lg_rows.match_id.map(v.exp_home), lg_rows.match_id.map(v.exp_away))
    pred = store.read(con, "SELECT match_id, lam_home, lam_away, rho FROM backtest_predictions").set_index("match_id")
    lg_rows["team_goals"] = np.where(lg_rows.is_home == 1, lg_rows.match_id.map(pred.lam_home), lg_rows.match_id.map(pred.lam_away))
    lg_rows["closeness"] = 1 - (lg_rows.match_id.map(pred.lam_home) - lg_rows.match_id.map(pred.lam_away)).abs().clip(upper=1.5) / 1.5
    imp = store.read(con, "SELECT match_id, club_id, importance FROM match_importance").set_index(["match_id", "club_id"]).importance.to_dict()
    lg_rows["importance"] = [imp.get((m, cl)) for m, cl in zip(lg_rows.match_id, lg_rows.club_id)]

    # referees: who had the match, and what he and the league had shown before it
    refs = dict(con.execute("SELECT match_id, MIN(name) FROM officials WHERE source = 'espn' AND role IN ('referee', 'main referee', 'official') GROUP BY match_id").fetchall())
    tot = store.read(con, "SELECT t.match_id, SUM(COALESCE(t.yellow, 0) + COALESCE(t.red, 0)) cards, f.league, f.date_utc FROM team_match_stats t "
                          "JOIN fixtures f ON f.match_id = t.match_id WHERE t.source = 'espn' AND f.league IS NOT NULL GROUP BY t.match_id").sort_values("date_utc")
    ref_factor, seen_ref, seen_lg = {}, {}, {}
    for r in tot.itertuples():
        ref = refs.get(r.match_id)
        lg = seen_lg.setdefault(r.league, [0.0, 0])
        if ref and lg[1] >= 50:
            rc = seen_ref.get(ref, [0.0, 0])
            ref_factor[r.match_id] = cards.referee_factor(rc[0], rc[1], lg[0] / lg[1], c["cards"]["referee_prior_matches"])
        lg[0] += r.cards
        lg[1] += 1
        if ref:
            rc = seen_ref.setdefault(ref, [0.0, 0])
            rc[0] += r.cards
            rc[1] += 1
    lg_rows["ref_factor"] = lg_rows.match_id.map(ref_factor)
    lg_fouls = vol["fouls"].groupby("league").apply(lambda g: float((g.act_home.sum() + g.act_away.sum()) / (2 * len(g))), include_groups=False).to_dict()
    lg_rows["foul_factor"] = lg_rows.vol_fouls / lg_rows.league.map(lg_fouls)

    log("minutes: curves for every league starter")
    d = bl.prepare(con, cfg)
    st = d["starters"][["match_id", "player_id", "club_habit", "load_7", "long_layoff", "sent_off"]]
    lg_rows = lg_rows.merge(st, on=["match_id", "player_id"], how="inner")

    report = {"tune_seasons": tune, "test_seasons": test, "markets": {}, "leagues": list(cfg["leagues"])}
    models = {"sizes": {}, "priors": {}, "stretch_midpoints": d["mids"]}
    tune_rows = lg_rows[lg_rows.season.isin(tune)]
    # priors and rates from the tuning seasons (the test seasons never feed them)
    pri = {"shots": base.group_share(tune_rows, "shots", "shots"), "xg": base.group_share(tune_rows, "xg", "xg"), "xa": base.group_share(tune_rows, "xa", "xg"),
           "offsides": base.group_share(tune_rows, "offsides", "offsides"), "sot_rate": sot.group_rate(tune_rows), "card_rate": cards.group_rate(tune_rows)}
    t_all = rows[rows.season.isin(tune) & rows.league.notna()]
    team_goals_sum = t_all.drop_duplicates(["match_id", "club_id"]).team_goals.sum()
    assisted = float(t_all.assists.sum() / max(1.0, team_goals_sum))
    xa_share = float(t_all.xa.sum() / max(1e-9, t_all.xg.sum()))
    cfg["props"]["xa_share_of_xg"] = xa_share
    models["priors"] = pri | {"assisted_share": round(assisted, 4), "xa_share_of_xg": round(xa_share, 4)}

    def means(f: pd.DataFrame) -> dict:
        m = {"shots": shots.mean90(f, f.vol_shots.to_numpy(float), pri["shots"], cfg),
             "sot": sot.mean90(f, f.vol_shots.to_numpy(float), pri["shots"], pri["sot_rate"], cfg),
             "offsides": offsides.mean90(f, f.vol_offsides.to_numpy(float), pri["offsides"], cfg),
             "goals": goals.mean90(f, f.team_goals.to_numpy(float), pri["xg"], cfg),
             "assists": assists.mean90(f, f.team_goals.to_numpy(float), pri["xa"], assisted, cfg),
             "cards": cards.mean90(f, f.ref_factor.to_numpy(float), np.array([cards.heat(i, cl if cl == cl else c["cards"]["closeness_mid"], cfg)
                                                                              for i, cl in zip(f.importance, f.closeness)]), f.foul_factor.to_numpy(float), pri["card_rate"], cfg)}
        m["score_or_assist"] = assists.score_or_assist_mean(m["goals"], m["assists"])
        return m

    actual = {"shots": "shots", "sot": "sot", "offsides": "offsides", "goals": "goals", "assists": "assists", "cards": None, "score_or_assist": None}
    tm = means(tune_rows)
    for mk in ("shots", "sot", "offsides"):
        ok = np.isfinite(tm[mk]) & tune_rows[actual[mk]].notna().to_numpy() & (tune_rows.minutes.to_numpy() > 0)
        models["sizes"][mk] = base.fit_size(tm[mk][ok] * tune_rows.minutes.to_numpy(float)[ok] / full, tune_rows[actual[mk]].to_numpy()[ok], c["size_grid"])
    for mk in ("goals", "assists", "cards", "score_or_assist"):
        models["sizes"][mk] = None

    per: dict = {mk: {lg: {"p": [], "y": []} for lg in cfg["leagues"]} for mk in actual}
    no_ref = 0
    for season in test:
        f = lg_rows[lg_rows.season == season].reset_index(drop=True)
        if f.empty:
            continue
        off_model = minutes.fit(d["off_rows"][d["off_rows"].season < season], d["ends"], "off", cfg["minutes"]["ridge"])
        mix = minutes.state_mix(d["off_rows"][d["off_rows"].season < season], d["ends"])
        leave, finish = base.leave_probs(bl.all_curves(f, off_model, d["ends"], mix))
        m = means(f)
        count = {"shots": f.shots, "sot": f.sot, "offsides": f.offsides, "goals": f.goals, "assists": f.assists,
                 "cards": f.yellow.fillna(0) + f.red.fillna(0), "score_or_assist": f.goals.fillna(0) + f.assists.fillna(0)}
        no_ref += int(f.ref_factor.isna().sum())
        for mk in actual:
            for k in c["rungs"][mk]:
                ok = np.isfinite(m[mk]) & count[mk].notna().to_numpy()
                p = base.leg_prob(k, m[mk][ok], models["sizes"][mk], leave[ok], finish[ok], d["mids"], full)
                y = (count[mk].to_numpy()[ok] >= k).astype(int)
                for lg in cfg["leagues"]:
                    sel = (f.league.to_numpy()[ok] == lg)
                    per[mk][lg]["p"].append(np.column_stack([np.full(sel.sum(), k), p[sel], y[sel]]))
    status_all = {}
    for mk, by in per.items():
        floor = c["floor"].get(mk, c["floor"]["default"])
        allp = np.vstack([np.vstack(v["p"]) for v in by.values() if v["p"]])
        whole = calib(allp[:, 1], allp[:, 2], floor, cfg)
        report["markets"][mk] = {"size": models["sizes"][mk], "all_leagues": whole,
                                 "by_rung": {f"{int(k)}+": calib(allp[allp[:, 0] == k][:, 1], allp[allp[:, 0] == k][:, 2], floor, cfg)["floor"] | {
                                     "base_rate": round(float(allp[allp[:, 0] == k][:, 2].mean()), 4)} for k in sorted(set(allp[:, 0]))},
                                 "by_league": {lg: calib(np.vstack(v["p"])[:, 1], np.vstack(v["p"])[:, 2], floor, cfg)["floor"] for lg, v in by.items() if v["p"]}}
        status_all[mk] = status(whole["floor"], cfg)
    report["markets"]["cards"]["starters_without_a_referee_on_file"] = no_ref

    # corners: team and match lines
    v = vol["corners"]
    tv = v[v.season.isin(tune)]
    size = base.fit_size(np.concatenate([tv.exp_home, tv.exp_away]), np.concatenate([tv.act_home, tv.act_away]).astype(int), c["size_grid"])
    models["sizes"]["corners"] = size
    te = v[v.season.isin(test)]
    P, Y = [], []
    for line in c["corner_lines"]["team"]:
        for exp, act in ((te.exp_home, te.act_home), (te.exp_away, te.act_away)):
            p = corners.team_over(line, exp.to_numpy(float), size)
            y = (act.to_numpy() > line).astype(int)
            P += [p, 1 - p]
            Y += [y, 1 - y]
    for line in c["corner_lines"]["match"]:
        p = np.array([corners.match_over(line, a, b, size) for a, b in zip(te.exp_home, te.exp_away)])
        y = ((te.act_home + te.act_away).to_numpy() > line).astype(int)
        P += [p, 1 - p]
        Y += [y, 1 - y]
    whole = calib(np.concatenate(P), np.concatenate(Y), c["floor"]["default"], cfg)
    report["markets"]["corners"] = {"size": size, "all_leagues": whole, "matches": int(len(te))}
    status_all["corners"] = status(whole["floor"], cfg)
    if not status_all["cards"]["on_slips"] or True:
        status_all["cards"]["needs"] = "a referee assigned before kick-off: no source supplies one, so no card leg can be built whatever the backtest says"
    report["status"] = status_all
    OUT.mkdir(exist_ok=True)
    (OUT / "props_report.json").write_text(json.dumps(report, indent=1, default=float))
    (OUT / "prop_models.json").write_text(json.dumps(models, indent=1, default=float))
    (OUT / "markets_status.json").write_text(json.dumps(status_all, indent=1))
    return report


def summary(report: dict) -> str:
    L = ["PHASE 5 CHECK", f"spreads fitted on {report['tune_seasons']}, every market judged on {report['test_seasons']}", "",
         f"{'market':17s}{'legs':>8s}{'floor':>7s}{'floor legs':>11s}{'model':>8s}{'hit':>8s}{'gap':>8s}  on slips"]
    for mk, v in report["markets"].items():
        f, s = v["all_leagues"]["floor"], report["status"][mk]
        L.append(f"{mk:17s}{v['all_leagues']['legs']:>8d}{f['floor']:>7.0%}{f['legs']:>11d}{(f['model'] or 0):>8.3f}{(f['hit'] or 0):>8.3f}{(f['gap'] or 0):>+8.3f}  "
                 f"{'yes' if s['on_slips'] else 'NO: ' + s['reason']}")
    return "\n".join(L)


if __name__ == "__main__":
    con = store.connect()
    rep = run(con, CONFIG)
    log(summary(rep))
