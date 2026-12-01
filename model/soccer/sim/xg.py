"""The engine's own expected goals: the chance a shot is scored, from where and how it was taken.

Fitted on ESPN's shot list (`plays`): distance and angle to goal, header or foot, the kind of move (open play,
corner, set piece, fast break, direct free kick) and how it was set up (cross, through ball). A penalty is its own
case: the share of penalties scored. Own goals are not shots.

The build plan named Understat as the xG source. Understat was down when this phase was built (1 December 2026), so
the engine fits its own model on the shot positions ESPN publishes. It also covers cups and Europe, which Understat
does not. If Understat comes back, its numbers load into `shots` and can be compared with these.

A shot's xG is always worked out by a model fitted only on earlier seasons (the first season on file is the one
exception, and is marked), so no rating built from xG has seen the matches it is used to predict.
"""
import numpy as np
import pandas as pd

GOAL = 7.32     # the width of a goal in metres, by the laws of the game
SITUATIONS = ("corner", "set_piece", "fast_break", "direct_free_kick")
COLS = ["one", "dist", "angle", "dist_x_angle", "head", "head_x_dist", "other_body", *SITUATIONS, "cross", "through_ball", "unassisted"]


def metres(shots: pd.DataFrame, cfg) -> pd.DataFrame:
    """Each shot's position in metres: `dx` out from the goal line, `dy` across from the middle of the goal.

    ESPN has published shot positions two ways. Until late May 2026: x is the distance out from the goal line as a
    share of half the pitch (0 to 1) and y the share of the way across. Since then: x and y run 0 to 100 with the
    attack toward x = 100. Both are read; which one a shot uses is told from its size. The length scale of each is set
    so that the middle penalty kick sits 11 metres out, since the spot is the one place whose distance is known. A shot
    recorded at exactly (0, 0) in the old form has no position."""
    c = cfg["xg"]
    x, y = shots.x.to_numpy(float), shots.y.to_numpy(float)
    old = (x <= 1.0) & (y <= 1.0)
    pens = (shots.situation == "penalty").to_numpy()
    def scale(mask, out_from_line, fallback):
        v = out_from_line[mask & pens & ~np.isnan(x)]
        v = v[v > 0]
        return c["penalty_spot_m"] / float(np.median(v)) if len(v) >= c["min_penalties"] else fallback
    k_old = scale(old, x, c["old_format_half_pitch_m"])
    k_new = scale(~old, 100.0 - x, c["pitch_length_m"] / 100.0)
    dx = np.where(old, x * k_old, (100.0 - x) * k_new)
    dy = np.where(old, (y - 0.5) * c["pitch_width_m"], (y - 50.0) / 100.0 * c["pitch_width_m"])
    missing = np.isnan(x) | np.isnan(y) | (old & (x == 0) & (y == 0))
    return shots.assign(dx=np.where(missing, np.nan, dx), dy=np.where(missing, np.nan, dy))


def geometry(dx, dy) -> tuple[np.ndarray, np.ndarray]:
    """Distance to the middle of the goal (metres) and the angle the goal mouth fills (radians)."""
    dx, dy = np.asarray(dx, float), np.asarray(dy, float)
    dist = np.sqrt(dx ** 2 + dy ** 2)
    ang = np.arctan2(GOAL * dx, dx ** 2 + dy ** 2 - (GOAL / 2) ** 2)
    return dist, np.where(ang < 0, ang + np.pi, ang)


def features(shots: pd.DataFrame) -> np.ndarray:
    dist, ang = geometry(shots.dx, shots.dy)
    head = (shots.body == "head").to_numpy(float)
    cols = {"one": np.ones(len(shots)), "dist": dist / 10.0, "angle": ang, "dist_x_angle": dist / 10.0 * ang, "head": head,
            "head_x_dist": head * dist / 10.0, "other_body": (shots.body == "other").to_numpy(float),
            **{s: (shots.situation == s).to_numpy(float) for s in SITUATIONS},
            "cross": (shots.assist == "cross").to_numpy(float), "through_ball": (shots.assist == "through_ball").to_numpy(float),
            "unassisted": shots.assist.isna().to_numpy(float)}
    return np.column_stack([cols[c] for c in COLS])


def fit_logistic(X: np.ndarray, y: np.ndarray, ridge: float, rounds: int = 40) -> np.ndarray:
    """Logistic regression by Newton's method with a small ridge penalty (not on the constant)."""
    w = np.zeros(X.shape[1])
    pen = np.eye(X.shape[1]) * ridge
    pen[0, 0] = 0.0
    for _ in range(rounds):
        p = 1.0 / (1.0 + np.exp(-(X @ w)))
        grad = X.T @ (y - p) - pen @ w
        hess = (X * (p * (1 - p))[:, None]).T @ X + pen
        step = np.linalg.solve(hess, grad)
        w += step
        if np.abs(step).max() < 1e-8:
            break
    return w


def usable(shots: pd.DataFrame) -> pd.Series:
    return shots.dx.notna() & shots.dy.notna() & (shots.situation != "penalty")


def fit(shots: pd.DataFrame, cfg) -> dict:
    """A model from shots with a known outcome: {weights, penalty, mean, shots}."""
    c = cfg["xg"]
    ok = usable(shots)
    goal = (shots.result == "goal").to_numpy(float)
    pens = shots.situation == "penalty"
    w = fit_logistic(features(shots[ok]), goal[ok.to_numpy()], c["ridge"])
    return {"weights": dict(zip(COLS, [round(float(v), 5) for v in w])),
            "penalty": round(float(goal[pens.to_numpy()].mean()), 4) if pens.sum() >= c["min_penalties"] else c["penalty_fallback"],
            "mean": round(float(goal[ok.to_numpy()].mean()), 4), "shots": int(ok.sum()), "penalties": int(pens.sum())}


def predict(shots: pd.DataFrame, model: dict) -> np.ndarray:
    """xG for each shot. A shot with no position gets the model's average; a penalty the penalty rate."""
    out = np.full(len(shots), model["mean"], float)
    ok = usable(shots).to_numpy()
    if ok.any():
        w = np.array([model["weights"][c] for c in COLS])
        out[ok] = 1.0 / (1.0 + np.exp(-(features(shots[ok]) @ w)))
    out[(shots.situation == "penalty").to_numpy()] = model["penalty"]
    return out


def season_of(date_utc: pd.Series, start_month: int) -> pd.Series:
    d = pd.to_datetime(date_utc, utc=True)
    return (d.dt.year - (d.dt.month < start_month)).astype(int)


def build(shots: pd.DataFrame, cfg) -> tuple[pd.DataFrame, dict]:
    """xG for every shot, each season scored by a model fitted on the seasons before it. Returns (shots with `xg`
    and `xg_model`, a report: the models and how the numbers held up on each season they had not seen)."""
    shots = metres(shots, cfg).assign(season=season_of(shots.date_utc, cfg["sources"]["season_start_month"])).reset_index(drop=True)
    seasons = sorted(shots.season.unique())
    xg, label, report = np.zeros(len(shots)), np.empty(len(shots), object), {"seasons": {}}
    for s in seasons:
        past = shots[shots.season < s]
        own = len(past) < cfg["xg"]["min_shots_to_fit"]
        model = fit(shots[shots.season == s] if own else past, cfg)
        idx = np.flatnonzero((shots.season == s).to_numpy())
        xg[idx] = predict(shots.iloc[idx], model)
        label[idx] = f"fit on {s}" if own else f"fit before {s}"
        goals = (shots.iloc[idx].result == "goal").to_numpy(float)
        bins = pd.qcut(xg[idx], 10, duplicates="drop")
        cal = pd.DataFrame({"xg": xg[idx], "goal": goals}).groupby(bins, observed=True).agg(shots=("goal", "size"), xg=("xg", "mean"), scored=("goal", "mean"))
        report["seasons"][int(s)] = {"fitted_on": "its own shots (no earlier season on file)" if own else "earlier seasons", "shots": int(len(idx)),
                                     "goals": int(goals.sum()), "xg_total": round(float(xg[idx].sum()), 1), "penalty_rate": model["penalty"],
                                     "by_tenth": [{"shots": int(r.shots), "xg": round(float(r.xg), 3), "scored": round(float(r.scored), 3)} for r in cal.itertuples()]}
    report["latest_model"] = fit(shots, cfg)
    return shots.assign(xg=np.round(xg, 4), xg_model=label), report


def team_match(shots: pd.DataFrame, fixtures: pd.DataFrame) -> pd.DataFrame:
    """One row per (match, club): xG for and against, shots for and against, from shots carrying `xg`."""
    f = fixtures.set_index("match_id")
    agg = shots.groupby(["match_id", "club_id"]).agg(xg=("xg", "sum"), shots=("xg", "size")).reset_index()
    rows = []
    for mid, g in agg.groupby("match_id"):
        if mid not in f.index:
            continue
        fx = f.loc[mid]
        got = {r.club_id: r for r in g.itertuples()}
        for club, opp, is_home, gf, ga in ((fx.home_id, fx.away_id, 1, fx.home_goals, fx.away_goals), (fx.away_id, fx.home_id, 0, fx.away_goals, fx.home_goals)):
            mine, theirs = got.get(club), got.get(opp)
            rows.append({"match_id": mid, "club_id": club, "opp_id": opp, "is_home": is_home, "comp": fx.comp, "season": fx.season,
                         "date_utc": fx.date_utc, "known_at": fx.known_at, "goals": gf, "goals_against": ga,
                         "xg": round(float(mine.xg), 3) if mine else 0.0, "xga": round(float(theirs.xg), 3) if theirs else 0.0,
                         "shots": int(mine.shots) if mine else 0, "shots_against": int(theirs.shots) if theirs else 0})
    return pd.DataFrame(rows)
