"""Phase 4 build and check: start probabilities, substitution curves and roles, against what actually happened.

    python3 -m soccer.backtest_lineups     # writes output/lineups_report.json and output/lineup_models.json

Walk-forward by season: each test season is predicted by models fitted on the seasons before it, from what was
known before each match (the last squads, loads, rest, importance). The report gives, per league: the share of the
actual starting XI the predicted XI called, beside the share a plain "same XI as last time" calls; how honest the
start chances are; predicted against actual minutes for starters; and how often a bench player came on against the
chance given. The models fitted on everything are saved for the simulator, and the role table is rebuilt.
"""
import json

import numpy as np
import pandas as pd

from soccer import lineups, minutes, roles, store
from soccer.config import CONFIG

OUT = store.HERE / "output"


def log(*a):
    print(*a, flush=True)


def load_inputs(con, cfg) -> dict:
    intl = set(cfg["competitions"].get("international", []))
    lu = store.read(con, """SELECT l.match_id, l.club_id, l.player_id, l.starter, l.pos, l.date_utc, p.minutes, p.min_on, p.min_off, p.red
                            FROM lineups l LEFT JOIN player_match_stats p ON p.match_id = l.match_id AND p.player_id = l.player_id AND p.source = 'espn'""")
    spots = store.read(con, "SELECT * FROM schedule_spots")
    played = store.read(con, "SELECT player_id, date_utc, minutes, started FROM player_match_stats WHERE source = 'espn'")
    leagues = {v["espn"]: k for k, v in cfg["leagues"].items()}
    fx = store.read(con, "SELECT match_id, comp, season, date_utc, home_id, away_id FROM fixtures WHERE state = 'final'")
    return {"lineups": lu[lu.match_id.isin(set(spots.match_id))], "spots": spots, "played": played, "leagues": leagues, "fixtures": fx,
            "reds": set(zip(lu[lu.red > 0].match_id, lu[lu.red > 0].player_id)), "intl": intl}


def club_habit(subs: pd.DataFrame, spots: pd.DataFrame, window: int, full: float) -> tuple[dict, float]:
    """{(match_id, club_id): how early the club has been making its first change, over its last `window` matches,
    as a share of the match; 1.0 would be "never"}. Only earlier matches count. Also the overall average."""
    first = subs.groupby(["match_id", "club_id"]).minute.min().to_dict()
    out, every = {}, []
    for club, g in spots.sort_values(["date_utc", "match_id"]).groupby("club_id", sort=False):
        past: list[float] = []
        for r in g.itertuples():
            if past:
                out[(r.match_id, club)] = float(np.mean(past[-window:]))
            v = first.get((r.match_id, club))
            if v is not None:
                past.append(min(v, full) / full)
                every.append(min(v, full) / full)
    return out, float(np.mean(every)) if every else 0.65


def players_frame(inp: dict, frame: pd.DataFrame, habit: dict, habit_avg: float, starters: bool) -> pd.DataFrame:
    """League-match starters (or bench players) with what the minutes models need."""
    lu = inp["lineups"]
    lg = inp["spots"][inp["spots"].comp.isin(inp["leagues"])][["match_id", "club_id", "comp", "season"]].drop_duplicates()
    p = lu[lu.starter == (1 if starters else 0)].merge(lg, on=["match_id", "club_id"])
    f = frame[["match_id", "player_id", "group", "load_7", "long_layoff", "start_share"]].rename(columns={"group": "usual", "start_share": "regular"})
    p = p.merge(f, on=["match_id", "player_id"], how="left")
    today = p.pos.map(lineups.group)
    p["group"] = today.where(today.notna(), p.usual) if starters else p.usual
    p["group"] = p.group.fillna("M")
    p[["load_7", "long_layoff", "regular"]] = p[["load_7", "long_layoff", "regular"]].fillna(0.0)
    p["club_habit"] = [habit.get((m, c), habit_avg) for m, c in zip(p.match_id, p.club_id)]
    p["sent_off"] = (p.red.fillna(0) > 0).astype(int)
    return p


def all_curves(players: pd.DataFrame, model: dict, ends: list, mix: list[dict]) -> np.ndarray:
    """[players, stretches] chance of the event in each stretch given it has not happened, mixed over the score."""
    n, k = len(players), len(ends)
    base = players.loc[players.index.repeat(k)].assign(slice=np.tile(np.arange(k), n), booked=0)
    h = np.zeros(n * k)
    for st in minutes.STATE:
        w = np.array([mix[j].get(st, 0.0) for j in range(k)])
        if w.sum() == 0:
            continue
        h += minutes.hazard(base.assign(state=st), model, ends) * np.tile(w, n)
    return h.reshape(n, k)


def summarise(h: np.ndarray, ends: list, kind: str, mids: list, full: float) -> tuple[np.ndarray, np.ndarray]:
    alive, mins = np.ones(len(h)), np.zeros(len(h))
    for j in range(h.shape[1]):
        mins += alive * h[:, j] * (mids[j] if kind == "off" else full - mids[j])
        alive *= 1 - h[:, j]
    return (mins + alive * full, alive) if kind == "off" else (mins, alive)


def bins_table(p: np.ndarray, y: np.ndarray, edges) -> list[dict]:
    cut = pd.cut(p, edges, right=False)
    return [{"band": f"{iv.left:.0%} to {min(iv.right, 1):.0%}", "n": int(len(g)), "model": round(float(g.p.mean()), 4), "actual": round(float(g.y.mean()), 4)}
            for iv, g in pd.DataFrame({"p": p, "y": y}).groupby(cut, observed=True)]


def prepare(con, cfg) -> dict:
    """Everything the lineup and minutes models are fitted on, built once: the pool rows, league starters and bench
    players, their person-stretch rows, and the stretch midpoints."""
    lc, mc = cfg["lineups"], cfg["minutes"]
    ends, full, edges = mc["slices"], float(mc["match_minutes"]), cfg["backtest"]["bins"]
    inp = load_inputs(con, cfg)
    log("lineups: building the pool rows")
    frame = lineups.frame(inp["lineups"], inp["spots"], inp["played"], inp["reds"], set(inp["leagues"]), cfg)
    frame["league"] = frame.comp.map(inp["leagues"])
    subs = store.read(con, "SELECT match_id, club_id, minute FROM substitutions")
    habit, habit_avg = club_habit(subs, inp["spots"], mc["club_sub_window"], full)
    goals: dict = {}
    for m, minute, club in con.execute("SELECT match_id, minute, club_id FROM plays WHERE (kind = 'shot' AND result = 'goal') OR kind = 'own_goal' ORDER BY minute"):
        goals.setdefault(m, []).append((minute, club))
    yellows: dict = {}
    for m, p, minute in con.execute("SELECT match_id, player_id, MIN(minute) FROM match_events WHERE kind = 'yellow-card' AND player_id IS NOT NULL GROUP BY 1, 2"):
        yellows[(m, p)] = minute
    starters = players_frame(inp, frame, habit, habit_avg, True)
    bench = players_frame(inp, frame, habit, habit_avg, False)
    log(f"minutes: {len(starters)} starters and {len(bench)} bench players in league matches")
    off_rows = minutes.person_slices(starters, goals, yellows, ends, "off").merge(starters[["match_id", "player_id", "season", "comp"]], on=["match_id", "player_id"])
    on_rows = minutes.person_slices(bench, goals, yellows, ends, "on").merge(bench[["match_id", "player_id", "season", "comp"]], on=["match_id", "player_id"])
    first_half_off = starters[(starters.min_off < ends[0]) & (starters.sent_off == 0)].min_off
    mids = [round(float(first_half_off.mean()), 1) if len(first_half_off) else ends[0] / 2] + [(a + b) / 2 for a, b in zip(ends[:-1], ends[1:])]

    return {"inp": inp, "frame": frame, "starters": starters, "bench": bench, "off_rows": off_rows, "on_rows": on_rows, "mids": mids,
            "habit_avg": habit_avg, "ends": ends, "full": full}


def run(con, cfg) -> dict:
    lc, mc = cfg["lineups"], cfg["minutes"]
    edges = cfg["backtest"]["bins"]
    d = prepare(con, cfg)
    inp, frame, starters, bench, off_rows, on_rows, mids, habit_avg, ends, full = (d[k] for k in ("inp", "frame", "starters", "bench", "off_rows", "on_rows", "mids", "habit_avg", "ends", "full"))
    report = {"test_seasons": lc["test_seasons"], "leagues": {}, "stretch_midpoints": mids}
    per = {k: {"xi": [], "base": [], "p": [], "y": [], "st_pred": [], "st_act": [], "fin_p": [], "fin_y": [], "on_p": [], "on_y": [],
               "on_pred": [], "on_act": [], "grp": {}} for k in cfg["leagues"]}
    for season in lc["test_seasons"]:
        train = frame[frame.season < season]
        test = frame[(frame.season == season) & frame.started.notna()]
        if train.started.notna().sum() < 1000 or test.empty:
            continue
        probs = lineups.start_probs(test, lineups.fit(train, cfg))
        for (mid, club), g in probs.groupby(["match_id", "club_id"]):
            actual = set(g[g.started == 1].player_id)
            real = set(inp_xi(inp, mid, club))
            if len(real) != 11:
                continue
            k = per[g.league.iloc[0]]
            k["xi"].append(len(lineups.predicted_xi(g) & real) / 11)
            k["base"].append(len(set(g[g.started_last == 1].player_id) & real) / 11)
        for lg, g in probs.groupby("league"):
            per[lg]["p"] += list(g.p_start)
            per[lg]["y"] += list(g.started)
        off_model = minutes.fit(off_rows[off_rows.season < season], ends, "off", mc["ridge"])
        on_model = minutes.fit(on_rows[on_rows.season < season], ends, "on", mc["ridge"])
        mix = minutes.state_mix(off_rows[off_rows.season < season], ends)
        st = starters[(starters.season == season) & (starters.sent_off == 0)].reset_index(drop=True)
        pred, fin = summarise(all_curves(st, off_model, ends, mix), ends, "off", mids, full)
        act = np.where(st.min_off.isna(), full, np.minimum(st.min_off.fillna(full), full))
        bn = bench[bench.season == season].reset_index(drop=True)
        on_min, stay = summarise(all_curves(bn, on_model, ends, mix), ends, "on", mids, full)
        came = bn.min_on.notna().to_numpy()
        for lg in cfg["leagues"]:
            m = (st.comp.map(inp["leagues"]) == lg).to_numpy()
            b = (bn.comp.map(inp["leagues"]) == lg).to_numpy()
            k = per[lg]
            k["st_pred"] += list(pred[m]); k["st_act"] += list(act[m]); k["fin_p"] += list(fin[m]); k["fin_y"] += list((st.min_off.isna().to_numpy())[m].astype(int))
            k["on_p"] += list(1 - stay[b]); k["on_y"] += list(came[b].astype(int))
            k["on_pred"] += list(on_min[b]); k["on_act"] += list(np.where(came[b], full - np.minimum(bn.min_on.fillna(full).to_numpy()[b], full), 0.0))
            for grp in minutes.GRP:
                gm = m & (st.group == grp).to_numpy()
                d = k["grp"].setdefault(grp, {"pred": [], "act": []})
                d["pred"] += list(pred[gm]); d["act"] += list(act[gm])
    for lg, k in per.items():
        if not k["xi"]:
            continue
        sp, sa = np.array(k["st_pred"]), np.array(k["st_act"])
        report["leagues"][lg] = {
            "sides": len(k["xi"]), "starters_called": round(float(np.mean(k["xi"])), 4), "same_xi_as_last_time": round(float(np.mean(k["base"])), 4),
            "start_chance_bands": bins_table(np.array(k["p"]), np.array(k["y"]), edges),
            "starter_minutes": {"players": int(len(sp)), "predicted": round(float(sp.mean()), 2), "actual": round(float(sa.mean()), 2),
                                "mean_abs_error": round(float(np.abs(sp - sa).mean()), 2),
                                "by_position": {g: {"predicted": round(float(np.mean(d["pred"])), 1), "actual": round(float(np.mean(d["act"])), 1), "players": len(d["pred"])}
                                                for g, d in k["grp"].items() if d["pred"]}},
            "finishes_the_match_bands": bins_table(np.array(k["fin_p"]), np.array(k["fin_y"]), edges),
            "bench": {"players": len(k["on_p"]), "chance_to_come_on": round(float(np.mean(k["on_p"])), 4), "came_on": round(float(np.mean(k["on_y"])), 4),
                      "minutes_predicted": round(float(np.mean(k["on_pred"])), 2), "minutes_actual": round(float(np.mean(k["on_act"])), 2),
                      "bands": bins_table(np.array(k["on_p"]), np.array(k["on_y"]), edges)}}
    # models on everything, for the simulator
    models = {"start": lineups.fit(frame, cfg), "off": minutes.fit(off_rows, ends, "off", mc["ridge"]), "on": minutes.fit(on_rows, ends, "on", mc["ridge"]),
              "state_mix": minutes.state_mix(off_rows, ends), "stretch_midpoints": mids, "club_habit_average": round(habit_avg, 4), "slices": ends}
    OUT.mkdir(exist_ok=True)
    (OUT / "lineup_models.json").write_text(json.dumps(models, indent=1))
    (OUT / "lineups_report.json").write_text(json.dumps(report, indent=1))
    # role table as of now
    now = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
    pms = store.read(con, "SELECT match_id, player_id, club_id, date_utc, minutes, shots, sot, xg, xa, key_passes, fouls, offsides FROM player_match_stats WHERE source = 'espn'")
    team = store.read(con, "SELECT match_id, club_id, date_utc, shots, sot, xg, fouls, offsides FROM team_match_stats WHERE source = 'espn'")
    shots = store.read(con, "SELECT s.match_id, s.club_id, s.player_id, s.player2_id, s.situation, s.xg, s.date_utc FROM shot_xg s")
    st_rows = store.read(con, "SELECT player_id, pos, date_utc FROM lineups WHERE starter = 1")
    role = roles.build(pms, team, shots, st_rows, now, cfg)
    role.to_sql("roles", con, if_exists="replace", index=False)
    con.commit()
    report["roles_rows"] = int(len(role))
    return report


_XI_CACHE: dict = {}


def inp_xi(inp: dict, match_id: str, club: str) -> list:
    if not _XI_CACHE:
        lu = inp["lineups"]
        for (m, c), g in lu[lu.starter == 1].groupby(["match_id", "club_id"]):
            _XI_CACHE[(m, c)] = list(g.player_id)
    return _XI_CACHE.get((match_id, club), [])


def summary(report: dict) -> str:
    L = ["PHASE 4 CHECK", f"each of {report['test_seasons']} predicted by models fitted on the seasons before it", "",
         f"{'league':12s}{'sides':>7s}{'XI called':>11s}{'same XI':>9s}{'min pred':>10s}{'min act':>9s}{'abs err':>9s}{'bench on':>10s}{'came on':>9s}"]
    for k, v in report["leagues"].items():
        s, b = v["starter_minutes"], v["bench"]
        L.append(f"{k:12s}{v['sides']:>7d}{v['starters_called']:>11.1%}{v['same_xi_as_last_time']:>9.1%}{s['predicted']:>10.1f}{s['actual']:>9.1f}"
                 f"{s['mean_abs_error']:>9.1f}{b['chance_to_come_on']:>10.1%}{b['came_on']:>9.1%}")
    return "\n".join(L)


if __name__ == "__main__":
    con = store.connect()
    rep = run(con, CONFIG)
    log(summary(rep))
