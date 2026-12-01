"""Match importance: how much a match matters to each club, worked out and not hand-labelled (SPEC.md, Layer 2).

League matches and the table stage of a European competition: the rest of the table is simulated from the standings
as they were before kick-off, and a club's leverage is how far a win instead of a loss moves its chance of each
prize (title, Champions League place, any European place, relegation; or, in Europe, going straight through and
reaching the play-off). A match that moves nothing late in a season is a dead rubber.

Knockout matches (domestic cups, European ties): importance comes from rules. Later rounds matter more (the round is
read from how many ties the competition plays that week); the second leg of a tie matters less the bigger the lead
from the first leg; a cup tie against a club outside the five leagues matters less.

Team strength here is points per game, shrunk toward the table's average, until the Phase 3 ratings exist. The
three numbers that turn two strengths into win, draw and loss chances (strength slope, home edge, draw rate) are
fitted on finished seasons in the store by `fit`, never typed in.

Only results that kicked off before the match are used. No price is used anywhere.
"""
from itertools import product

import numpy as np
import pandas as pd


# ------------------------------------------------------------------ strength and outcome chances
def table(results: pd.DataFrame, clubs: list) -> dict:
    """{club: [points, played]} from finished matches (home_id, away_id, home_goals, away_goals)."""
    t = {c: [0, 0] for c in clubs}
    for r in results.itertuples():
        hp = 3 if r.home_goals > r.away_goals else 1 if r.home_goals == r.away_goals else 0
        ap = 3 if r.away_goals > r.home_goals else 1 if r.home_goals == r.away_goals else 0
        for c, p in ((r.home_id, hp), (r.away_id, ap)):
            if c in t:
                t[c][0] += p
                t[c][1] += 1
    return t


def strengths(tbl: dict, prior_matches: float, prior_ppg: float) -> dict:
    """Points per game, shrunk toward `prior_ppg` as if every club had played `prior_matches` more at that rate."""
    return {c: (p + prior_matches * prior_ppg) / (n + prior_matches) for c, (p, n) in tbl.items()}


def probs(s_home, s_away, params: dict):
    """(home win, draw, away win) chances from two strengths. A draw is likelier the closer the sides are."""
    wh = params["home"] * np.exp(params["slope"] * np.asarray(s_home, float))
    wa = np.exp(params["slope"] * np.asarray(s_away, float))
    wd = params["draw"] * np.sqrt(wh * wa)
    tot = wh + wd + wa
    return wh / tot, wd / tot, wa / tot


def fit(samples: pd.DataFrame, grid: dict) -> dict:
    """The slope, home edge and draw rate that make past results most likely. `samples`: s_home, s_away (each side's
    strength before the match) and result (0 home win, 1 draw, 2 away win)."""
    sh, sa, res = samples.s_home.to_numpy(float), samples.s_away.to_numpy(float), samples.result.to_numpy(int)
    best, best_ll = None, -np.inf
    for slope, home, draw in product(grid["slope"], grid["home"], grid["draw"]):
        p = np.stack(probs(sh, sa, {"slope": slope, "home": home, "draw": draw}))
        ll = float(np.log(p[res, np.arange(len(res))]).sum())
        if ll > best_ll:
            best, best_ll = {"slope": slope, "home": home, "draw": draw}, ll
    return best | {"matches": int(len(res)), "log_loss": round(-best_ll / max(1, len(res)), 4)}


def fit_samples(seasons: list[pd.DataFrame], cfg) -> pd.DataFrame:
    """Before-the-match strengths and the result, for every finished match of each league season given."""
    c = cfg["context"]["importance"]
    rows = []
    for fx in seasons:
        done = fx[fx.state == "final"].dropna(subset=["home_goals", "away_goals"]).sort_values("date_utc")
        clubs = sorted(set(fx.home_id) | set(fx.away_id))
        tbl = {x: [0, 0] for x in clubs}
        for day, g in done.groupby(done.date_utc.str[:10], sort=True):
            s = strengths(tbl, c["ppg_prior_matches"], c["ppg_prior"])
            for r in g.itertuples():
                rows.append({"s_home": s[r.home_id], "s_away": s[r.away_id],
                             "result": 0 if r.home_goals > r.away_goals else 1 if r.home_goals == r.away_goals else 2})
            for cl, (p, n) in table(g, clubs).items():
                tbl[cl][0] += p
                tbl[cl][1] += n
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ simulating a table
def simulate(tbl: dict, remaining: pd.DataFrame, params: dict, cfg, rng) -> tuple[np.ndarray, np.ndarray, list]:
    """Play the remaining matches `sims` times. Returns (outcomes [sims, matches]: 0 home win, 1 draw, 2 away win;
    final rank of every club [sims, clubs], 1 is top; the club order). Ties on points are broken at random: goal
    difference is not simulated."""
    c = cfg["context"]["importance"]
    clubs = list(tbl)
    idx = {x: i for i, x in enumerate(clubs)}
    s = strengths(tbl, c["ppg_prior_matches"], c["ppg_prior"])
    n = c["sims"]
    ph, pd_, _ = probs([s[h] for h in remaining.home_id], [s[a] for a in remaining.away_id], params)
    u = rng.random((n, len(remaining)))
    out = np.where(u < ph, 0, np.where(u < ph + pd_, 1, 2)).astype(np.int8)
    pts = np.tile(np.array([tbl[x][0] for x in clubs], float), (n, 1))
    hi = np.array([idx[h] for h in remaining.home_id])
    ai = np.array([idx[a] for a in remaining.away_id])
    np.add.at(pts, (slice(None), hi), np.where(out == 0, 3, np.where(out == 1, 1, 0)))
    np.add.at(pts, (slice(None), ai), np.where(out == 2, 3, np.where(out == 1, 1, 0)))
    order = np.argsort(-(pts + rng.random(pts.shape) * 0.5), axis=1)
    rank = np.empty_like(order)
    rank[np.arange(n)[:, None], order] = np.arange(1, len(clubs) + 1)
    return out, rank, clubs


def swings(out_col: np.ndarray, rank_col: np.ndarray, is_home: bool, targets: dict, min_sims: int) -> dict:
    """For one club in one match: for each prize, its chance after a win minus its chance after a loss.
    `targets`: {name: (lowest rank, highest rank)} that wins the prize. None when either outcome is too rare to say."""
    won = out_col == (0 if is_home else 2)
    lost = out_col == (2 if is_home else 0)
    res = {}
    for name, (lo, hi) in targets.items():
        got = (rank_col >= lo) & (rank_col <= hi)
        res[name] = None if won.sum() < min_sims or lost.sum() < min_sims else round(float(got[won].mean() - got[lost].mean()), 4)
    return res


def table_stage(fx: pd.DataFrame, targets: dict, params: dict, cfg, rng, kind: str, full_swing: float) -> list[dict]:
    """Leverage for every match of one table (a league season, or one European table or group). One simulation per
    match day, from the standings before that day."""
    c = cfg["context"]["importance"]
    fx = fx[~fx.state.isin(c["states_not_played"])].sort_values(["date_utc", "match_id"])
    clubs = sorted(set(fx.home_id) | set(fx.away_id))
    done = fx[fx.state == "final"].dropna(subset=["home_goals", "away_goals"])
    rows, n_matches = [], len(fx)
    for day, today in fx.groupby(fx.date_utc.str[:10], sort=True):
        before = done[done.date_utc.str[:10] < day]
        remaining = fx[fx.date_utc.str[:10] >= day].reset_index(drop=True)
        out, rank, order = simulate(table(before, clubs), remaining, params, cfg, rng)
        pos = {m: i for i, m in enumerate(remaining.match_id)}
        progress = len(before) / max(1, n_matches)
        for r in today.itertuples():
            for club, is_home in ((r.home_id, True), (r.away_id, False)):
                sw = swings(out[:, pos[r.match_id]], rank[:, order.index(club)], is_home, targets, c["min_sims_per_outcome"])
                known = [abs(v) * c["weights"].get(k, 1.0) for k, v in sw.items() if v is not None]
                lev = round(sum(known), 4) if known else None
                rows.append({"match_id": r.match_id, "club_id": club, "comp": r.comp, "season": r.season, "date_utc": r.date_utc,
                             "kind": kind, **{f"swing_{k}": v for k, v in sw.items()}, "leverage": lev,
                             "importance": None if lev is None else round(min(1.0, lev / full_swing), 4),
                             "dead_rubber": int(lev is not None and lev < c["dead_rubber_leverage"] and progress >= c["dead_rubber_after"])})
    return rows


def league_targets(lg: dict) -> dict:
    n = lg["clubs"]
    return {"title": (1, 1), "cl": (1, lg["cl_places"]), "europe": (1, lg["europe_places"]),
            "relegation": (n - lg["relegation_places"] + 1, n)}


def groups(fx: pd.DataFrame) -> list[set]:
    """Clubs that share a table: connected through the matches they play each other."""
    parent = {}

    def root(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for r in fx.itertuples():
        parent[root(r.home_id)] = root(r.away_id)
    out = {}
    for x in list(parent):
        out.setdefault(root(x), set()).add(x)
    return list(out.values())


# ------------------------------------------------------------------ knockout rules
def knockout(fx: pd.DataFrame, top_clubs: set, cfg, domestic: bool) -> list[dict]:
    """Importance by rule for knockout matches of one competition season."""
    c = cfg["context"]["importance"]["knockout"]
    fx = fx.sort_values(["date_utc", "match_id"]).reset_index(drop=True)
    days = pd.to_datetime(fx.date_utc, utc=True)
    pair = [tuple(sorted((h, a))) for h, a in zip(fx.home_id, fx.away_id)]
    rows = []
    for i, r in fx.iterrows():
        near = (days - days[i]).abs() <= pd.Timedelta(days=c["round_window_days"])
        ties = len({pair[j] for j in np.flatnonzero(near.to_numpy())})
        base = next(v for size, v in c["importance_by_round_ties"] if ties <= size)
        legs = [j for j in range(len(fx)) if pair[j] == pair[i] and abs((days[j] - days[i]).days) <= c["two_leg_gap_days"]]
        leg = (legs.index(i) + 1) if len(legs) == 2 else None
        first = fx.loc[legs[0]] if leg == 2 else None
        for club, opp in ((r.home_id, r.away_id), (r.away_id, r.home_id)):
            imp, lead = base, None
            if first is not None and first.state == "final" and pd.notna(first.home_goals):
                lead = int(first.home_goals - first.away_goals) * (1 if first.home_id == club else -1)
                imp *= next(v for margin, v in c["second_leg_by_margin"] if abs(lead) <= margin)
            lower = int(domestic and opp not in top_clubs)
            if lower:
                imp *= c["lower_division_factor"]
            rows.append({"match_id": r.match_id, "club_id": club, "comp": r.comp, "season": r.season, "date_utc": r.date_utc,
                         "kind": "knockout", "round_ties": ties, "leg": leg, "first_leg_lead": lead, "opp_lower_division": lower,
                         "leverage": None, "importance": round(float(imp), 4), "dead_rubber": 0})
    return rows


# ------------------------------------------------------------------ everything
def build(fixtures: pd.DataFrame, cfg, seed: int | None = None) -> tuple[pd.DataFrame, dict]:
    """Importance for every (match, club) in the fixture list. Returns (rows, the fitted outcome settings)."""
    c = cfg["context"]["importance"]
    rng = np.random.default_rng(c["seed"] if seed is None else seed)
    slug_league = {v["espn"]: k for k, v in cfg["leagues"].items()}
    europe = set(cfg["competitions"]["europe"])
    live = fixtures[~fixtures.state.isin(c["states_not_played"])]
    league_fx = live[live.comp.isin(slug_league)]
    samples = fit_samples([g for _, g in league_fx.groupby(["comp", "season"])], cfg)
    params = fit(samples, c["fit_grid"]) if len(samples) >= c["fit_min_matches"] else dict(c["fit_fallback"]) | {"matches": int(len(samples)), "fallback": True}
    top = {(s, x) for (comp, s), g in league_fx.groupby(["comp", "season"]) for x in set(g.home_id) | set(g.away_id)}
    rows = []
    for (comp, season), g in live.groupby(["comp", "season"]):
        if comp in slug_league:
            lg = cfg["leagues"][slug_league[comp]]
            rows += table_stage(g, league_targets(lg), params, cfg, rng, "league", c["league_full_swing"])
        elif comp in europe:
            md = c["europe_table_stage_end"].get(season, c["europe_table_stage_end"]["default"])
            end = f"{season if md >= '07' else season + 1}-{md}"     # a month from July on is in the season's first year
            stage = g[g.date_utc.str[:10] <= end]
            for members in groups(stage):
                tbl = stage[stage.home_id.isin(members)]
                shape = c["europe_league_phase"] if len(members) > c["europe_group_max_clubs"] else c["europe_group"]
                targets = {"direct": (1, shape["direct"]), "playoff": (1, shape["playoff"])}
                rows += table_stage(tbl, targets, params, cfg, rng, "table", c["europe_full_swing"])
            rows += knockout(g[g.date_utc.str[:10] > end], set(), cfg, domestic=False)
        else:
            rows += knockout(g, {x for s, x in top if s == season}, cfg, domestic=True)
    return pd.DataFrame(rows), params
