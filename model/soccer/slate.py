"""The day's slips: every league match not yet started, from data to priced slips, in the order the platform sets.

For one match:
1. Team strength and volumes as of today (Phase 3 ratings; shots, corners, fouls and offsides from the same machinery).
2. The squad: start chances from Phase 4, or the official XI if ESPN has posted it (then the slip is final).
3. Each player's expected counts over a full match (Phase 5), and his substitution curve.
4. The match is simulated (`sim/match_sim.py`).
5. Matchups, marks, rungs and prices (`tickets.py`): a leg is a rung a book lists, at its price.
6. A 4-leg and a 6-leg slip, the likeliest scorer on his own slip, and slips across matches.

Timing (owner, 1 December 2026): picks are set early and are provisional (drawn lineups, legs only on likely
starters, void if he does not start); the same command run 90 minutes before kick-off picks up team news through
refreshed data; and once the official XI is posted the match's slips are rebuilt on it and marked final. A leg on
a player not in the XI cannot be built then.

Writes output/soccer_slate.json (everything) and output/soccer_site.json (the site's shape, as the NHL engine's).
Soccer slips are test slips until validated, as NHL: no stake is suggested.
"""
import json
import re
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from common.http import FetchError
from soccer import cross_league, league_request, min_price, request_parlays
from soccer import backtest, backtest_lineups as bl, backtest_props as bp, correlation, explain, lineups, minutes, store, tickets
from soccer.ingest import espn
from soccer.props import base, cards, goals, offsides, shots, sot
from soccer.sim import match_sim, ratings, state_fit

OUT = store.HERE / "output"
PROP_MARKETS = ("shots", "sot", "offsides", "assists", "cards")      # markets a book lists as rungs; which may go on slips is decided by the backtest


def log(*a):
    print(*a, flush=True)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ models
def fit_effects(con, cfg) -> dict:
    """Score and clock multipliers from the store (sim/state_fit.py); written to output/sim_effects.json."""
    fx = store.read(con, "SELECT match_id, home_id, away_id FROM fixtures WHERE league IS NOT NULL AND state = 'final'")
    pl = store.read(con, "SELECT match_id, minute, kind, club_id, result FROM plays")
    cd = store.read(con, "SELECT match_id, minute, 'card' kind, club_id, NULL result FROM match_events WHERE kind IN ('yellow-card', 'red-card') AND minute IS NOT NULL")
    cd["minute"] = cd.minute.clip(upper=89.9)
    n = cfg["minutes"]["match_minutes"] // 5
    counts = state_fit.slice_counts(pd.concat([pl, cd]), fx, n, 5)
    exp = {}
    for s in ("shots", "corners", "fouls", "offsides"):
        v = bp.team_volumes(con, cfg, s)
        exp[s] = {r.match_id: (r.exp_home, r.exp_away) for r in v.itertuples()}
    pred = store.read(con, "SELECT match_id, lam_home, lam_away FROM backtest_predictions")
    exp["goals"] = {r.match_id: (r.lam_home, r.lam_away) for r in pred.itertuples()}
    avg = float(store.read(con, "SELECT AVG(COALESCE(yellow, 0) + COALESCE(red, 0)) a FROM team_match_stats t JOIN fixtures f ON f.match_id = t.match_id "
                                "WHERE t.source = 'espn' AND f.league IS NOT NULL").a[0])
    exp["cards"] = {m: (avg, avg) for m in counts}
    eff = state_fit.fit(counts, exp, n)
    OUT.mkdir(exist_ok=True)
    (OUT / "sim_effects.json").write_text(json.dumps(eff, indent=1))
    return eff


def load_models(con, cfg) -> dict:
    need = ["lineup_models.json", "prop_models.json", "markets_status.json", "backtest_report.json"]
    missing = [f for f in need if not (OUT / f).exists()]
    if missing:
        raise SystemExit(f"missing {missing}: run the phase 3, 4 and 5 backtests first")
    m = {f.split(".")[0]: json.loads((OUT / f).read_text()) for f in need}
    m["effects"] = json.loads((OUT / "sim_effects.json").read_text()) if (OUT / "sim_effects.json").exists() else fit_effects(con, cfg)
    return m


def stat_frame(con, slug: str, stat: str) -> pd.DataFrame:
    t = store.read(con, f"SELECT t.match_id, t.is_home, t.{stat} v, f.season, f.date_utc, f.home_id, f.away_id FROM team_match_stats t "
                        "JOIN fixtures f ON f.match_id = t.match_id WHERE t.source = 'espn' AND f.comp = ? AND f.state = 'final'", [slug]).dropna(subset=["v"])
    h, a = t[t.is_home == 1], t[t.is_home == 0]
    m = h.merge(a[["match_id", "v"]].rename(columns={"v": "va"}), on="match_id").rename(columns={"v": "vh"})
    return m.assign(xg_home=m.vh, xg_away=m.va, goals_home=m.vh, goals_away=m.va, date=pd.to_datetime(m.date_utc, utc=True)).sort_values("date")


def form_clock(day: str) -> str:
    """The moment a slate's form weights are counted back from: the end of its match day (UTC). The training rows count
    back from each match's own kick-off; a slate has one history for the day's matches, so it uses the day. Counted
    back from the run's own clock, the weights moved with the second a run started: a re-run on the same inputs gave
    each player's rates a different ninth figure, and now and then that was enough to send the simulation's draws
    another way (8 December 2026)."""
    return (pd.Timestamp(day, tz="UTC") + pd.Timedelta(days=1)).isoformat()


def prepare(con, cfg, as_of: str, day: str | None = None) -> dict:
    """Everything shared by the day's matches: each player's history as it stands, the pool rows, habits, names.
    `day` is the slate's match day (default: the day of `as_of`)."""
    rows = bp.player_rows(con, cfg)
    cur = base.current(rows, cfg["props"]["half_life_days"], as_of, float(cfg["minutes"]["match_minutes"]),
                       form_clock(day or as_of[:10])).set_index("player_id")
    d = bl.prepare(con, cfg)
    subs = store.read(con, "SELECT match_id, club_id, minute FROM substitutions")
    habit, habit_avg = bl.club_habit(subs, d["inp"]["spots"], cfg["minutes"]["club_sub_window"], d["full"])
    names = dict(con.execute("SELECT player_id, name FROM players").fetchall())
    return {"cur": cur, "frame": d["frame"], "habit": habit, "habit_avg": habit_avg, "names": names, "ends": d["ends"], "full": d["full"], "mids": d["mids"],
            "frames": {}, "xg": {}}


# ------------------------------------------------------------------ one match
def team_numbers(con, cfg, prep: dict, models: dict, fx: dict) -> dict:
    """Expected goals and volumes for both sides tonight, and each side's usual level (against an average opponent)."""
    if fx.get("cross"):
        return cross_numbers(con, cfg, prep, models, fx)
    slug, day = fx["comp"], pd.Timestamp(fx["date_utc"]).normalize()
    rc, pc = cfg["ratings"], cfg["props"]
    rep = models["backtest_report"]
    if slug not in prep["xg"]:
        prep["xg"][slug] = backtest.league_matches(con, slug)
    m = prep["xg"][slug]
    p = {"rounds": rc["rounds"], "promoted_min_clubs": rc["promoted_min_clubs"]} | rep["settings"]
    clubs = backtest.season_clubs(m)
    pooled = rep["promoted_prior_by_season"].get(str(fx["season"]))
    pri = backtest.priors_for(int(fx["season"]), m, clubs | {int(fx["season"]): clubs.get(int(fx["season"]), set()) | {fx["home_id"], fx["away_id"]}},
                              tuple(pooled) if pooled else None, p)
    r = ratings.fit(m, day, p, pri)
    lam = ratings.expected_goals(r, fx["home_id"], fx["away_id"], pri)
    out = {"goals": {"home": lam[0], "away": lam[1]}, "rho": rep["leagues"][fx["league"]]["rho"], "usual": {}, "vol": {}}
    vp = {"half_life_days": pc["team_half_life_days"], "prior_matches": pc["team_prior_matches"], "goal_mix": 0.0, "rounds": rc["rounds"]}
    for stat in ("shots", "corners", "fouls", "offsides"):
        key = (slug, stat)
        if key not in prep["frames"]:
            prep["frames"][key] = stat_frame(con, slug, stat)
        rr = ratings.fit(prep["frames"][key], day, vp)
        e = ratings.expected_goals(rr, fx["home_id"], fx["away_id"])
        mid = (rr["home"] + rr["away"]) / 2
        att = lambda c: rr["clubs"].get(c, {"attack": 1.0})["attack"]
        out["vol"][stat] = {"home": e[0], "away": e[1]}
        out["usual"][stat] = {"home": mid * att(fx["home_id"]), "away": mid * att(fx["away_id"])}
        out.setdefault("league_avg", {})[stat] = mid
    return out


def cross_numbers(con, cfg, prep: dict, models: dict, fx: dict) -> dict:
    """A European match between clubs of two leagues (soccer/cross_league.py). Expected goals from each club's own league
    rating joined by the league gap; each side's volumes are its usual volume in its own league, scaled by how far
    tonight's expected goals sit from its usual goals in that league."""
    f, th = fx["cross"], prep["cross_theta"]
    lam = cross_league.goals((th["a_home"], th["a_away"], th["beta"]), f)
    day = pd.Timestamp(fx["date_utc"]).normalize()
    rep = models["backtest_report"]["leagues"]
    out = {"goals": {"home": lam[0], "away": lam[1]}, "rho": (rep[fx["league_of"]["home"]]["rho"] + rep[fx["league_of"]["away"]]["rho"]) / 2,
           "usual": {}, "vol": {}, "league_avg": {}}
    vp = {"half_life_days": cfg["props"]["team_half_life_days"], "prior_matches": cfg["props"]["team_prior_matches"], "goal_mix": 0.0, "rounds": cfg["ratings"]["rounds"]}
    ratio = {s: lam[i] / max(f[s]["rate"] * f[s]["attack"], 1e-9) for i, s in enumerate(("home", "away"))}
    for stat in ("shots", "corners", "fouls", "offsides"):
        mids = []
        for side in ("home", "away"):
            slug = cfg["leagues"][fx["league_of"][side]]["espn"]
            key = (slug, stat)
            if key not in prep["frames"]:
                prep["frames"][key] = stat_frame(con, slug, stat)
            rr = ratings.fit(prep["frames"][key], day, vp)
            mid = (rr["home"] + rr["away"]) / 2
            usual = mid * rr["clubs"].get(fx[f"{side}_id"], {"attack": 1.0})["attack"]
            out["usual"].setdefault(stat, {})[side] = usual
            out["vol"].setdefault(stat, {})[side] = usual * (ratio[side] if stat in ("shots", "corners") else 1.0)
            mids.append(mid)
        out["league_avg"][stat] = float(np.mean(mids))
    return out


def squad_order(probs: pd.DataFrame) -> pd.DataFrame:
    """A squad in one order, whatever order its pool came in. The simulator deals its random draws player by player, so
    the same seed on the same inputs must meet the same players in the same places. The pool is built from a set of
    player ids, whose order changes from one run to the next: until 8 December 2026 a re-run on the same inputs was a
    different random sample, and two legs within a point of each other could change places."""
    return probs.sort_values("player_id", kind="stable")


def side_players(con, cfg, prep: dict, models: dict, fx: dict, side: str, team: dict, xi: dict) -> tuple[list[dict], bool]:
    """The squad of one side with everything the simulator needs. Returns (players, whether the XI is confirmed)."""
    club = fx[f"{side}_id"]
    pc, sc = cfg["props"], cfg["slips"]
    f = prep["frame"]
    pool = f[(f.match_id == fx.get("pool_from", {}).get(side, fx["match_id"])) & (f.club_id == club)]
    if pool.empty and club not in xi:
        return [], False
    probs = lineups.start_probs(pool, models["lineup_models"]["start"]) if len(pool) else pool.assign(p_start=[])
    confirmed = club in xi
    if confirmed:
        probs = lineups.apply_confirmed(probs, {club: xi[club]})
        probs = probs[probs.club_id == club]
    probs = probs[(probs.p_start >= sc["pool_min_start_prob"]) | (probs.get("regular", 0) > 0)].copy() if not confirmed else probs.copy()
    probs = squad_order(probs)
    probs["group"] = probs.group.fillna("M")
    pre = prep["cur"].reindex(probs.player_id).fillna(0.0).reset_index()
    pre["group"] = probs.group.to_numpy()
    pri = models["prop_models"]["priors"]
    n = len(pre)
    vol_shots = np.full(n, team["vol"]["shots"][side])
    cfg["props"]["xa_share_of_xg"] = pri["xa_share_of_xg"]
    means = {"shots": shots.mean90(pre, vol_shots, pri["shots"], cfg), "sot_rate": sot.on_target_rate(pre, pri["sot_rate"], pc["sot_prior_shots"]),
             "goals": goals.mean90(pre, np.full(n, team["goals"][side]), pri["xg"], cfg),
             "xa_weight": base.share(pre, "xa", "xg", pri["xa"], pc["share_prior_matches"], pc["team_per_match"]["xg"]),
             "offsides": offsides.mean90(pre, np.full(n, team["vol"]["offsides"][side]), pri["offsides"], cfg),
             "cards": cards.mean90(pre, 1.0, 1.0, team["vol"]["fouls"][side] / max(team["league_avg"]["fouls"], 1e-9), pri["card_rate"], cfg),
             "shot_share": base.share(pre, "shots", "shots", pri["shots"], pc["share_prior_matches"], pc["team_per_match"]["shots"])}
    lm = models["lineup_models"]
    cur = probs.assign(club_habit=prep["habit"].get((fx["match_id"], club), prep["habit_avg"]),
                       load_7=probs.get("load_7", pd.Series(0.0, index=probs.index)).fillna(0.0),
                       long_layoff=probs.get("long_layoff", pd.Series(0, index=probs.index)).fillna(0),
                       regular=probs.get("start_share", pd.Series(0.0, index=probs.index)).fillna(0.0)).reset_index(drop=True)
    ends, mids, full = prep["ends"], lm["stretch_midpoints"], prep["full"]
    curves = bl.all_curves(cur, lm["off"], ends, lm["state_mix"])
    exp_start, _ = bl.summarise(curves, ends, "off", mids, full)
    leave, finish = base.leave_probs(curves)
    sizes = models["prop_models"]["sizes"]
    model_p = {(mk, k): base.leg_prob(k, means["shots"] * (means["sot_rate"] if mk == "sot" else 1.0), sizes.get(mk), leave, finish, mids, full)
               for mk in ("shots", "sot") for k in (1, 2, 3)}
    on_min, _ = bl.summarise(bl.all_curves(cur, lm["on"], ends, lm["state_mix"]), ends, "on", mids, full)
    players = []
    for i, r in enumerate(cur.itertuples()):
        players.append({"player_id": r.player_id, "name": prep["names"].get(r.player_id, r.player_id), "club_id": club, "group": r.group,
                        "p_start": float(r.p_start), "club_habit": float(r.club_habit), "load_7": float(r.load_7), "long_layoff": float(r.long_layoff),
                        "regular": float(r.regular), "exp_minutes_start": float(exp_start[i]), "exp_minutes_bench": float(on_min[i]),
                        "model_p": {f"{mk}:{k}": float(v[i]) for (mk, k), v in model_p.items()},
                        **{k: float(v[i]) for k, v in means.items()}})
    return players, confirmed


def latest_prices(con, fx: dict, cfg) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The most recent listed price for every rung and match market of this match, per book, no older than allowed."""
    cut = (now_utc() - timedelta(hours=cfg["slips"]["price_max_age_hours"])).isoformat(timespec="seconds")
    where = "(match_id = ? OR (match_id IS NULL AND home = ? AND away = ?)) AND known_at >= ? AND is_close = 0"
    args = [fx["match_id"], fx["home"], fx["away"], cut]
    props = store.read(con, f"SELECT * FROM odds_props WHERE {where}", args)
    main = store.read(con, f"SELECT * FROM odds_main WHERE {where}", args)
    props = props.sort_values("known_at").groupby(["book", "market", "player", "line"], as_index=False).last() if len(props) else props
    main = main.sort_values("known_at").groupby(["book", "market", "side", "line"], as_index=False).last() if len(main) else main
    return props, main


def btts_legs(main: pd.DataFrame, ml: dict, fx: dict, lam: dict, names: dict) -> list[dict]:
    """Both teams to score, yes and no, at every book that lists it, with the simulation's chance: for slips asked
    for by name (owner, 8 December 2026). These legs are never in the pool, so the slate's own slips do not carry
    the market. A book whose two prices the feed could not tie to a side (`first`, `second`) still lists the market:
    its legs carry no price and read "price in app"."""
    out = []
    rows = main[main.market == "btts"] if len(main) else main
    for book in (sorted(set(rows.book)) if len(rows) else []):
        mine = rows[rows.book == book]
        mine = mine[mine.known_at == mine.known_at.max()]                  # one reading of the market: the latest
        price = {r.side: float(r.price) for r in mine.itertuples()}
        if not ({"yes", "no"} <= set(price) or {"first", "second"} <= set(price)):
            continue
        feed = bool((mine.source == "espn").all())
        for side in ("yes", "no"):
            hits = ml[("btts", side, 0.0)]
            leg = {"kind": "match", "market": "btts", "side": side, "line": 0.0, "p": correlation.chance(hits), "price": price.get(side), "book": book,
                   "book_name": names.get(book, book), "label": explain.match_label("btts", side, 0.0, fx["home"], fx["away"]), "hits": hits, "active": None,
                   "home": fx["home"], "away": fx["away"], "lam_home": lam["home"], "lam_away": lam["away"], "why": "the simulation's chance for this listed market"}
            if leg["price"] is None:
                leg["price_in_app"] = True
            elif feed:
                leg["price_by_order"] = True                               # the feed's yes-first order, checked on the match's half-time rows (ingest/espn_odds.py)
            leg["breakdown"] = explain.match_breakdown(leg)
            out.append(leg)
    return out


TEAM_MARKETS = {"team_goals": ("team_goals", "goals"), "team_corners": ("corners", "corners")}


def team_legs(main: pd.DataFrame, sim: dict, fx: dict, team: dict, names: dict) -> list[dict]:
    """Team goals and team corners, over and under, at every line a book lists, with the simulation's chance
    (owner, 11 December 2026). A line whose two prices the feed could not tie to a side (`home_row1`, `home_row2`:
    ingest/espn_odds.py) still lists the market: its legs carry no price and read "price in app". For slips asked
    for by name; never in the slate's own pool."""
    out = []
    rows = main[main.market.isin(list(TEAM_MARKETS))] if len(main) else main
    for (book, market), mine in (rows.groupby(["book", "market"]) if len(rows) else []):
        mine = mine[mine.known_at == mine.known_at.max()]
        stat, word = TEAM_MARKETS[market]
        exp = {"home": team["goals"]["home"], "away": team["goals"]["away"]} if market == "team_goals" else team["vol"]["corners"]
        seen = {}
        for r in mine.itertuples():
            side, how = r.side.split("_", 1)
            if side not in ("home", "away"):
                continue
            ou = how if how in ("over", "under") else None
            for o in ((ou,) if ou else ("over", "under")):
                key = (side, o, float(r.line))
                if key in seen:
                    continue
                count = sim[side][stat]
                hits = count > r.line if o == "over" else count < r.line
                p = correlation.chance(hits)
                price = float(r.price) if ou else None
                leg = {"kind": "match", "market": market, "side": f"{side}_{o}", "line": float(r.line), "p": p, "price": price, "book": book,
                       "book_name": names.get(book, book), "label": f"{fx[side]} {o} {float(r.line):g} {word}", "hits": hits, "active": None,
                       "team_name": None, "why": "the simulation's chance for this listed line",
                       "breakdown": [f"{fx[side]} expected {exp[side]:.2f} {word} against {fx['away' if side == 'home' else 'home']}, from the engine's own ratings.",
                                     f"Simulated chance: {p:.1%}.",
                                     f"Listed by {names.get(book, book)} at {price:+.0f}." if price is not None else
                                     f"Listed by {names.get(book, book)}; price in app: the feed gives this line's two prices without saying which side each is."]}
                if price is None:
                    leg["price_in_app"] = True
                seen[key] = leg
        out += list(seen.values())
    return out


def build_match(con, cfg, prep: dict, models: dict, fx: dict) -> dict:
    sc = cfg["slips"]
    label = f"{fx['home']} v {fx['away']}"
    game = {"match_id": fx["match_id"], "label": label, "league": fx["league"], "home": fx["home"], "away": fx["away"], "start_utc": fx["date_utc"],
            "venue": fx.get("venue"), "notes": [], "tickets": [], "pool": [], "skipped": []}
    try:
        xi = lineups.confirmed_xi(espn.summary(fx["comp"], fx["match_id"].split(":")[1], store.RAW, cfg, recent=True))
    except FetchError as e:
        xi = {}
        game["notes"].append(f"official lineups could not be checked ({e})")
    team = team_numbers(con, cfg, prep, models, fx)
    sides, conf = {}, {}
    for side in ("home", "away"):
        sides[side], conf[side] = side_players(con, cfg, prep, models, fx, side, team, xi)
    if not sides["home"] or not sides["away"]:
        game["notes"].append("no squad on file for one side: no slips")
        return game
    game["lineups_confirmed"] = bool(conf["home"] and conf["away"])
    game["status"] = "final" if game["lineups_confirmed"] else "provisional"
    game["expected_goals"] = {k: round(v, 2) for k, v in team["goals"].items()}
    cfg["sim"]["assisted_share"] = models["prop_models"]["priors"]["assisted_share"]
    match = {s: {"goals": team["goals"][s], "corners": team["vol"]["corners"][s], "confirmed": conf[s], "players": sides[s]} for s in ("home", "away")}
    sim = match_sim.simulate(match, models["lineup_models"], models["effects"], cfg)
    props, main = latest_prices(con, fx, cfg)
    status = models["markets_status"]
    floor_of = lambda mk: cfg["props"]["floor"].get(mk, cfg["props"]["floor"]["default"])
    names = sc["book_names"]
    scorers, check = [], []
    for side, opp in (("home", "away"), ("away", "home")):
        ratio = team["vol"]["shots"][side] / max(team["usual"]["shots"][side], 1e-9)
        the_mark = tickets.mark(ratio, cfg)
        for i, p in enumerate(sides[side]):
            if not (p["p_start"] >= sc["min_start_prob"]):
                continue
            mine = props[props.player_id == p["player_id"]] if len(props) else props
            if mine.empty and len(props):
                mine = props[props.player.map(espn_norm) == espn_norm(p["name"])]
            started = sim[side]["started"][:, i]
            exp_min = float(sim[side]["minutes"][:, i][started].mean()) if started.any() else 0.0
            common = {"player_id": p["player_id"], "club_id": p["club_id"], "player": p["name"], "team_name": fx[side], "opponent": fx[opp],
                      "venue": "at home" if side == "home" else "away", "mark": the_mark, "mark_ratio": ratio, "team_volume": team["vol"]["shots"][side],
                      "team_usual": team["usual"]["shots"][side], "volume_of": "shots", "share": p["shot_share"], "exp_minutes": exp_min,
                      "p_start": p["p_start"], "confirmed": conf[side], "kind": "prop"}
            for market in ("shots", "sot"):
                hits_of = {}
                ladders = mine[mine.market == market]
                for rung in sorted({int(r) for r in ladders.rung.dropna()}):
                    hits_of[rung] = correlation.player_leg(sim[side], i, market, rung)
                probs = {r: correlation.chance(h, a) for r, (h, a) in hits_of.items()}
                check += [{"market": market, "rung": r, "sim": pr, "model": p["model_p"][f"{market}:{r}"]} for r, pr in probs.items() if r <= 3]
                if market == "sot" and the_mark != "weak":         # for slips asked for by name: the lowest listed rung, under the floor if need be
                    for book in sc["book_priority"]:
                        lad = [r for r in ladders[ladders.book == book].itertuples() if r.rung == r.rung and int(r.rung) in hits_of]
                        if lad:
                            r0 = min(lad, key=lambda r: r.rung)
                            h, a = hits_of[int(r0.rung)]
                            leg = common | {"market": "sot", "rung": int(r0.rung), "p": probs[int(r0.rung)], "price": float(r0.price), "book": book,
                                            "book_name": names.get(book, book), "label": explain.player_label(p["name"], "sot", int(r0.rung)),
                                            "why": "the lowest rung the book lists, on the owner's request", "mean90": p["shots"] * p["sot_rate"], "hits": h, "active": a}
                            leg["breakdown"] = explain.player_breakdown(leg)
                            game.setdefault("sot_all", []).append(leg)
                            break
                if not status.get(market, {}).get("on_slips"):
                    continue
                for book in sc["book_priority"]:
                    ladder = [{"rung": int(r.rung), "price": float(r.price), "book": book} for r in ladders[ladders.book == book].itertuples() if r.rung == r.rung]
                    if not ladder:
                        continue
                    pick, why = tickets.choose_rung(ladder, probs, the_mark, floor_of(market), cfg)
                    if pick is None:
                        game["skipped"].append(f"{p['name']} {market} ({names.get(book, book)}): {why}")
                        continue
                    h, a = hits_of[pick["rung"]]
                    leg = common | {"market": market, "rung": pick["rung"], "p": pick["p"], "why": pick["why"], "price": pick["price"], "book": book,
                                    "book_name": names.get(book, book), "label": explain.player_label(p["name"], market, pick["rung"]),
                                    "mean90": p["shots"] * (p["sot_rate"] if market == "sot" else 1.0), "hits": h, "active": a}
                    leg["breakdown"] = explain.player_breakdown(leg)
                    game["pool"].append(leg)
            g = mine[mine.market == "goals"] if len(mine) else mine
            for book in sc["book_priority"]:
                row = g[g.book == book]
                if len(row):
                    h, a = correlation.player_leg(sim[side], i, "goals", 1)
                    scorers.append(common | {"market": "goals", "rung": 1, "p": correlation.chance(h, a), "why": "the likeliest scorer the book lists", "price": float(row.price.iloc[0]),
                                             "book": book, "book_name": names.get(book, book), "label": explain.player_label(p["name"], "goals", 1), "hits": h, "active": a,
                                             "mean90": p["goals"], "volume_of": "expected goals", "team_volume": team["goals"][side], "team_usual": team["goals"][side], "share": 0.0})
                    break
    # scorer reads: the likeliest scorers on each side among likely (or confirmed) starters, whether or not a book lists them.
    # A model read, not a slip: a player with no listed price cannot be a leg (step 4), but the engine's view of him is shown.
    game["scorer_reads"] = []
    for side in ("home", "away"):
        rows = []
        for i, p in enumerate(sides[side]):
            if not (p["p_start"] >= sc["min_start_prob"]) or p["group"] == "G":
                continue
            started = sim[side]["started"][:, i]
            if not started.any():
                continue
            g_, a_ = sim[side]["goals"][:, i], sim[side]["assists"][:, i]
            mine = props[(props.player_id == p["player_id"]) & (props.market == "goals")] if len(props) else props
            row = None
            for book in sc["book_priority"]:
                hit = mine[mine.book == book] if len(mine) else mine
                if len(hit):
                    row = hit.iloc[0]
                    break
            rows.append({"player": p["name"], "team": fx[side], "start": round(p["p_start"], 4), "score": round(float((g_[started] >= 1).mean()), 4),
                         "score_or_assist": round(float(((g_ + a_)[started] >= 1).mean()), 4), "listed": row is not None,
                         "price": None if row is None else float(row.price), "book": None if row is None else names.get(row.book, row.book)})
        game["scorer_reads"] += sorted(rows, key=lambda r: -r["score"])[:sc["scorer_reads_per_side"]]
    ml = correlation.match_legs(sim, cfg["ratings"]["total_lines"])
    for r in (main.itertuples() if len(main) else []):
        key = (r.market, r.side, float(r.line))
        if r.market not in sc["match_markets_on_slips"] or key not in ml:
            continue
        pr = correlation.chance(ml[key])
        game.setdefault("match_reads", []).append({"kind": "match", "market": r.market, "side": r.side, "line": float(r.line), "p": pr, "price": float(r.price), "book": r.book,
                                                   "book_name": names.get(r.book, r.book), "label": explain.match_label(r.market, r.side, float(r.line), fx["home"], fx["away"]),
                                                   "why": "the side the simulation rates likeliest", "breakdown": [f"Expected goals: {fx['home']} {team['goals']['home']:.2f}, {fx['away']} {team['goals']['away']:.2f}.",
                                                                                                                    f"Simulated chance: {pr:.1%}.", f"Listed by {names.get(r.book, r.book)} at {float(r.price):+.0f}."]})
        leg = {"kind": "match", "market": r.market, "side": r.side, "line": float(r.line), "p": pr, "price": float(r.price), "book": r.book,
               "book_name": names.get(r.book, r.book), "label": explain.match_label(r.market, r.side, float(r.line), fx["home"], fx["away"]), "hits": ml[key],
               "active": None, "home": fx["home"], "away": fx["away"], "lam_home": team["goals"]["home"], "lam_away": team["goals"]["away"], "why": "floor: the model's chance clears it"}
        leg["breakdown"] = explain.match_breakdown(leg)
        game.setdefault("match_legs", []).append(leg | {"why": "the simulation's chance for this listed line"})   # every listed line, for slips asked for by shape
        if pr >= floor_of(r.market):
            game["pool"].append(leg)
    game["btts_legs"] = btts_legs(main, ml, fx, team["goals"], names)
    game["team_legs"] = team_legs(main, sim, fx, team, names)
    # the simulation's read of the match result and double chance, with the listed price: shown for every match
    h_goals, a_goals = sim["home"]["team_goals"], sim["away"]["team_goals"]
    game["sim"] = {"home_goals": round(float(h_goals.mean()), 2), "away_goals": round(float(a_goals.mean()), 2),
                   "home_win": round(correlation.chance(ml[("ml", "home", 0.0)]), 4), "draw": round(correlation.chance(ml[("ml", "draw", 0.0)]), 4),
                   "away_win": round(correlation.chance(ml[("ml", "away", 0.0)]), 4)}

    def read(market: str, sides: dict) -> dict:
        side = max(sides, key=lambda k: correlation.chance(ml[(market, k, 0.0)]))
        pr = correlation.chance(ml[(market, side, 0.0)])
        row = None
        for book in sc["book_priority"]:
            hit = main[(main.market == market) & (main.side == side) & (main.book == book)] if len(main) else main
            if len(hit):
                row = hit.iloc[0]
                break
        return {"side": sides[side], "p": round(pr, 4), "price": None if row is None else float(row.price), "book": None if row is None else names.get(row.book, row.book),
                "pick": False, "status": "the simulation's read; singles on the match result or double chance are not issued by this engine"
                + ("" if row is not None else "; no listed price")}
    game["moneyline"] = read("ml", {"home": f"{fx['home']} to win", "draw": "Draw", "away": f"{fx['away']} to win"})
    game["double_chance"] = read("double_chance", {"1X": f"{fx['home']} or draw", "X2": f"Draw or {fx['away']}", "12": f"{fx['home']} or {fx['away']}"})
    game["lineups_ok"] = {"home": bool(conf["home"]), "away": bool(conf["away"])}
    for size in sc["sizes"] + sc["optional_sizes"]:
        slip, fell = None, []
        for book in sc["book_priority"]:
            slip = tickets.best_slip([l for l in game["pool"] if l["book"] == book], size, cfg, fell=fell)
            if slip:
                break
        if slip:
            game["tickets"].append({"kind": f"sgp{size}", "title": f"{size}-leg same-game slip", **slip})
        elif size in sc["sizes"] and fell:                             # a minimum price is on and no slip of this size reaches it
            top = max(fell, key=lambda f: f["chance"])
            game["notes"].append("no " + min_price.short(f"{size}-leg slip", min_price.setting(cfg, same_game=True), top["chance"], top["price_decimal"]))
        elif size in sc["sizes"]:
            game["notes"].append(f"no {size}-leg slip: not enough legs clear the rules at one book")
    for x in scorers:
        x["breakdown"] = [f"His share of {x['team_name']}'s chances gives {x['mean90']:.2f} expected goals over a full match "
                          f"({x['team_name']} expected {x['team_volume']:.2f}).", f"Simulated chance to score: {x['p']:.1%}.",
                          f"Listed by {x['book_name']} at {x['price']:+.0f}."]
    game["scorers_all"] = list(scorers)
    scorers = [x for x in scorers if x["p"] >= sc["scorer_slip_min_prob"]]
    if not scorers:
        game["notes"].append(f"No scorer slip: no likely starter with a listed price has a {sc['scorer_slip_min_prob']:.0%} chance to score.")
    game["scorers"] = sorted(scorers, key=lambda l: -l["p"])
    if scorers:
        top = max(scorers, key=lambda l: l["p"])
        top["breakdown"] = [f"His share of {top['team_name']}'s chances gives {top['mean90']:.2f} expected goals over a full match "
                            f"({top['team_name']} expected {top['team_volume']:.2f}).", f"Simulated chance to score: {top['p']:.1%}.",
                            f"Listed by {top['book_name']} at {top['price']:+.0f}."]
        four = next((t for t in game["tickets"] if t["size"] == 4), None)
        joined, why = tickets.with_scorer(four, top, floor_of("goals"), cfg)
        game["notes"].append(f"Scorer leg: {why}.")
        if joined:
            game["tickets"].append({"kind": "sgp4_scorer", "title": "4-leg same-game slip with a scorer", **joined})
        else:
            game["tickets"].append({"kind": "scorer", "title": "Anytime scorer", "legs": [top], "chance": top["p"], "size": 1, "book": top["book"],
                                    "price_decimal": tickets.product_decimal([top])})
    game["sim_check"] = check
    game["sims"] = cfg["sim"]["runs"]
    return game


def keep_issued(site: dict, path) -> dict:
    """A slip locks at its first start (platform rule). The site file is rebuilt on every run from matches still to
    start, so what was issued for a match that has since kicked off is carried over from the previous file, unchanged
    and marked started and locked; and a multi-match slip with a match that has kicked off stays exactly as it was
    issued, marked locked, instead of being rebuilt from the later matches under the same name."""
    for g in site["games"]:
        g["started"] = g["locked"] = False
    for m in site["multi"]:
        m.setdefault("locked", False)
    if not path.exists():
        return site
    prev = json.loads(path.read_text())
    if prev.get("date") != site["date"]:
        return site
    now = site["made_at"][:16]
    current = {g["id"] for g in site["games"]}
    started = {g["label"] for g in prev.get("games", []) if g["start_utc"][:16] <= now}
    for g in prev.get("games", []):
        if g["id"] not in current:
            site["games"].append(g | {"started": True, "locked": True})
    site["games"].sort(key=lambda g: (g["start_utc"], g["label"]))
    held = [m | {"locked": True} for m in prev.get("multi", []) if m.get("locked") or any(x in started for x in (m.get("games") or []))]
    kinds = {family(m) for m in held}
    site["multi"] = held + [m for m in site["multi"] if family(m) not in kinds]
    site["notes"] = [n for n in site.get("notes", []) if not said_missing(n, held)]                # a slip held as issued is not also said to be missing
    heldp = [m | {"locked": True} for m in prev.get("parlays", []) if m.get("locked") or any(x in started for x in (m.get("games") or []))]
    kp = {m["kind"] for m in heldp}
    site["parlays"] = sorted(heldp + [m for m in site.get("parlays", []) if m["kind"] not in kp], key=lambda m: m["slot"])
    site["parlay_notes"] = [n for n in site.get("parlay_notes", []) if not any(n.startswith(f"Slip {m['slot']} ") for m in heldp)]
    said = {"ucl_all": "Slip across all games", "ucl_locks": "Algo Locks parlay", "ucl_btts": "Both teams to score parlay"}      # how each slip's "not issued" note starts
    site["parlay_notes"] = [n for n in site["parlay_notes"] if not any(n.startswith(said[k]) for k in kp if k in said)]         # a slip held as issued is not also said to be missing
    was = [l | {"locked": True} for l in (prev.get("locks") or {}).get("legs", []) if l.get("locked") or l.get("game") in started]
    if was:                                                            # a lock in a match that has kicked off stays on the board as issued
        board = site.get("locks") or {k: v for k, v in prev["locks"].items() if k != "legs"} | {"legs": []}
        site["locks"] = board | {"legs": sorted(was + board["legs"], key=lambda l: -l["prob"])}
    for sec in (site.get("asked") or {}).get("sections", []):          # the owner's league-day request: a slip with a match that has kicked off stays as issued
        before = next((x for x in (prev.get("asked") or {}).get("sections", []) if x["id"] == sec["id"]), None)
        if before:
            held = [m | {"locked": True} for m in before["slips"] if m.get("locked") or any(x in started for x in (m.get("games") or []))]
            kh = {m["kind"] for m in held}
            sec["slips"] = held + [m for m in sec["slips"] if m["kind"] not in kh]
            sec["notes"] = [n for n in sec.get("notes") or [] if not said_missing(n, held)]
            site["asked"]["notes"] = [n for n in site["asked"].get("notes") or [] if not said_missing(n, held)]
    if "unrated" in site:                                              # an unrated match that has kicked off is still named, with its reason
        named = {unrated_match(u) for u in site["unrated"]} | {g["label"] for g in site["games"]}
        site["unrated"] = [u for u in prev.get("unrated", []) if unrated_match(u) not in named] + site["unrated"]
    return site


def family(slip: dict) -> str:
    """The slip a kind names across runs. Parlay B (sot13) and the double chance slip across every match ("Double
    chance: all 10", dc10) carry their count of matches, which drops when the matches that have kicked off leave them,
    so each is one slip whatever its count."""
    kind = slip["kind"]
    if kind.startswith("sot"):
        return "sot"
    if (slip.get("title") or "").startswith("Double chance: all"):
        return "dc_all"
    return kind


def said_missing(note: str, held: list[dict]) -> bool:
    """Whether a note says that one of the slips held as issued was not issued. Notes start with the slip's title
    ("2-match slip: ...") or, for the owner's parlays by size, "Moneyline parlay of 4: ..." for "Moneyline parlay: 4 matches"."""
    for m in held:
        title = m.get("title") or ""
        heads = [f"{title}:"]
        size = re.search(r"(\d+)$", m.get("kind") or "")
        if ":" in title and size:
            heads.append(f"{title.split(':')[0]} of {size.group(1)}:")
        if any(note.startswith(h) for h in heads):
            return True
    return False


def unrated_match(note: str) -> str:
    """The match an unrated note names: the note reads "Home v Away: not rated, ..."."""
    return note.split(": not rated")[0]


def likeliest_clearing(legs: list[dict], bar: float) -> list[dict]:
    """The likeliest legs of a one-leg-a-match parlay, dropping the least likely until the chance clears `bar`.
    The chance is the legs' chances multiplied (one leg a match). Fewer than two legs left means no parlay."""
    keep = sorted(legs, key=lambda l: -l["p"])
    while len(keep) >= 2 and float(np.prod([l["p"] for l in keep])) < bar:
        keep = keep[:-1]
    return keep if len(keep) >= 2 else []


def owner_parlays(games: list[dict], cfg) -> list[dict]:
    """Parlays across the day's matches from named sets of markets (`slips.parlays` in config): for each set and each
    book, the likeliest passing leg from every match that has one. One leg a match, so the matches being independent
    the slip's chance is the legs' chances multiplied. Nothing is added that did not pass the floor with a listed price;
    a market with nothing to offer says why. A scorer never clears the floor, so where a set names scorers the slip is
    shown without one and, separately, what it would be with the day's likeliest listed scorer added."""
    out = []
    floor = cfg["props"]["floor"]["default"]
    for spec in cfg["slips"].get("parlays", []):
        passed = {m: 0 for m in spec["markets"]}
        for g in games:
            for l in g["pool"]:
                if l["market"] in passed:
                    passed[l["market"]] += 1
        why = {}
        for m in spec["markets"]:
            if m == "btts":
                why[m] = "no leg: the feed lists both sides of this market without saying which is which, so no price can be tied to a side"
            elif m == "goals":
                best = max((sc["p"] for g in games for sc in g.get("scorers", [])), default=None)
                why[m] = f"no leg at the {floor:.0%} floor: the likeliest listed scorer today is at {best:.0%}" if best is not None else "no scorer has a listed price"
            elif passed[m] == 0:
                why[m] = f"no leg: nothing cleared the {floor:.0%} floor with a listed price"
        for book in cfg["slips"]["book_priority"]:
            legs = []
            for g in games:
                mine = [l for l in g["pool"] if l["market"] in spec["markets"] and l["book"] == book]
                if mine:
                    best = max(mine, key=lambda l: l["p"])
                    legs.append(best | {"match": g["label"], "lineup_confirmed": bool(g.get("lineups_confirmed"))})
            if not legs:
                out.append({"name": spec["name"], "book": book, "legs": [], "note": "no passing leg at this book", "not_passed": why})
                continue
            legs.sort(key=lambda l: -l["p"])
            slip = {"name": spec["name"], "title": spec["title"], "book": book, "matches": len(legs), "chance": float(np.prod([l["p"] for l in legs])),
                    "price_decimal": tickets.product_decimal(legs), "legs": [clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in legs],
                    "not_passed": why, "passed_by_market": passed}
            top4 = legs[:4]
            slip["best_four"] = {"chance": float(np.prod([l["p"] for l in top4])), "price_decimal": tickets.product_decimal(top4), "legs": [l["label"] for l in top4]}
            mp = min_price.setting(cfg)
            if mp is not None and len(legs) > 4 and not min_price.reaches(top4, mp):    # the minimum is on: the likeliest four that reach it
                groups = [[l | {"match": g["label"], "lineup_confirmed": bool(g.get("lineups_confirmed"))}
                           for l in g["pool"] if l["market"] in spec["markets"] and l["book"] == book] for g in games]
                four = min_price.pick(groups, 4, mp)
                slip["best_four"] = ({"chance": float(np.prod([l["p"] for l in four])), "price_decimal": tickets.product_decimal(four), "legs": [l["label"] for l in four],
                                      "set": [clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in sorted(four, key=lambda l: -l["p"])]}
                                     if four else {"short": min_price.short(f"{spec['title']}: best four", mp, slip["best_four"]["chance"], slip["best_four"]["price_decimal"])})
            if "goals" in spec["markets"]:
                used = {l["match"] for l in legs}
                sc = [x | {"match": g["label"]} for g in games for x in g.get("scorers", []) if x["book"] == book]
                free = [x for x in sc if x["match"] not in used] or sc
                if free:
                    top = max(free, key=lambda l: l["p"])
                    same = [l for l in legs if l["match"] == top["match"]]
                    rest = float(np.prod([l["p"] for l in legs if l["match"] != top["match"]]))
                    joint_here = tickets.joint(same + [top]) if same else top["p"]
                    slip["with_scorer"] = {"scorer": clean_leg(top) | {"match": top["match"]}, "chance": rest * joint_here,
                                           "price_decimal": tickets.product_decimal(legs + [top]),
                                           "note": f"the scorer leg is under the {floor:.0%} floor; shown so the owner can choose"}
            out.append(slip)
    return out


def long_parlays(games: list[dict], cfg) -> list[dict]:
    """Longer parlays across leagues at one book (`slips.long_parlay` in config): for each size, the allocation of
    legs to matches with the highest chance. Inside a match the legs are counted together from that match's
    simulation; across matches the chances multiply. Every leg already passed the floor with a listed price. A size
    that cannot be built, or falls under the minimum chance, is reported with the reason."""
    spec = cfg["slips"].get("long_parlay")
    if not spec:
        return []
    book, cap = spec["book"], spec["max_legs_per_match"]
    quiet = cfg | {"slips": cfg["slips"] | {"min_slip_chance": {}, "min_price_same_game": None}}
    per = []                                             # per match: {k legs: best sub-slip}
    for g in games:
        pool = [l for l in g["pool"] if l["book"] == book and l["market"] in spec["markets"]]
        best = {}
        for k in range(1, cap + 1):
            sub = tickets.best_slip(pool, k, quiet)
            if sub:
                best[k] = sub
        if best:
            per.append({"label": g["label"], "league": g["league"], "start_utc": g["start_utc"], "confirmed": bool(g.get("lineups_confirmed")), "best": best})
    out = []
    leagues = sorted({m["league"] for m in per})
    for size in spec["sizes"]:
        # best[(legs used, leagues covered)] = (chance, picks)
        state = {(0, frozenset()): (1.0, [])}
        for m in per:
            nxt = dict(state)
            for (n, cov), (ch, picks) in state.items():
                for k, sub in m["best"].items():
                    if n + k > size:
                        continue
                    key = (n + k, cov | {m["league"]})
                    val = ch * sub["chance"]
                    if key not in nxt or val > nxt[key][0]:
                        nxt[key] = (val, picks + [(m, sub)])
            state = nxt
        need = frozenset(spec["leagues_required"])
        hits = [(v, k) for k, v in state.items() if k[0] == size and need <= k[1]]
        if not hits:
            most = max((k[0] for k in state if need <= k[1]), default=0)
            out.append({"name": f"long{size}", "book": book, "size": size, "legs": [],
                        "note": f"cannot be built: only {sum(max(m['best']) for m in per)} legs clear the rules at {cfg['slips']['book_names'].get(book, book)} "
                                f"({cap} a match at most); the longest slip spanning the required leagues is {most} legs"})
            continue
        (chance, picks), _ = max(hits, key=lambda h: h[0][0])
        legs = [l | {"match": m["label"], "lineup_confirmed": m["confirmed"]} for m, sub in picks for l in sub["legs"]]
        mp = min_price.setting(cfg)
        if mp is not None and not min_price.reaches(legs, mp):          # the minimum is on: the likeliest allocation that reaches it
            groups = [[sub | {"_m": m, "_k": k} for k, sub in m["best"].items()] for m in per]
            got = min_price.pick(groups, size, mp, weight=lambda x: x["_k"], cover=lambda x: x["_m"]["league"], need=need)
            if not got:
                out.append({"name": f"long{size}", "book": book, "size": size, "legs": [],
                            "note": min_price.short(f"{size}-leg parlay across leagues", mp, chance, min_price.price(legs))})
                continue
            picks = [(x["_m"], x) for x in got]
            chance = float(np.prod([x["chance"] for x in got]))
            legs = [l | {"match": m["label"], "lineup_confirmed": m["confirmed"]} for m, sub in picks for l in sub["legs"]]
        row = {"name": f"long{size}", "title": f"{size}-leg parlay across leagues", "book": book, "size": size, "matches": len(picks), "chance": float(chance),
               "price_decimal": tickets.product_decimal(legs), "locks_at": min(m["start_utc"] for m, _ in picks),
               "legs": [clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in legs]}
        if chance < spec["min_chance"]:
            row["note"] = f"under the {spec['min_chance']:.0%} minimum: not issued, shown for information"
        out.append(row)
    out.append({"name": "long_pool", "book": book, "legs_available_by_match": {m["label"]: max(m["best"]) for m in per}, "leagues_with_legs": leagues})
    return out


def lotto(games: list[dict], cfg, day: str) -> dict | None:
    """The day's one longshot (`slips.lotto` in config): match markets only, one leg a match, at one book, each leg the
    side the simulation rates likeliest in its market. It is the only slip allowed legs under the floor. Among every
    such combination it is the likeliest one whose FAIR price, from the model's own chance, is at least the set length
    (the NHL lotto's rule: the model's chance sets the length, never the book's price), with a match from every
    required league and never under the minimum chance. The book's prices only say what it pays."""
    from itertools import product as cartesian
    spec = cfg["slips"].get("lotto")
    if not spec:
        return None
    pin = OUT / f"soccer_lotto_{day}.json"
    if pin.exists():
        return pinned_lotto(json.loads(pin.read_text()), games, cfg)
    ceiling = 1.0 / spec["min_fair_decimal"]
    best = None
    notes = []
    for book in cfg["slips"]["book_priority"]:
        options = []
        for g in games:
            mine = [None]
            for market in spec["markets"]:
                c = [l for l in g.get("match_reads", []) if l["market"] == market and l["book"] == book]
                if c:
                    mine.append(max(c, key=lambda l: l["p"]) | {"match": g["label"], "match_id": g["match_id"], "league": g["league"],
                                                                "lineup_confirmed": bool(g.get("lineups_confirmed")), "start_utc": g["start_utc"]})
            options.append(mine)
        if not all(any(o is not None and o["league"] == lg for opts in options for o in opts) for lg in spec["leagues_required"]):
            notes.append(f"{cfg['slips']['book_names'].get(book, book)} lists no usable match market in every required league today")
            continue
        # Every combination is 4 to the power of the matches, too many on a full day. Instead the matches are walked
        # once, keeping for each (chance to the nearest 0.2% in log terms, matches used up to the minimum, required
        # leagues covered) the likeliest set that reaches it. Sets under the minimum chance are dropped as they appear.
        need = frozenset(spec["leagues_required"])
        state = {(0, 0, frozenset()): (1.0, None)}
        for opts in options:
            nxt = dict(state)
            for (_, n, cov), (ch, chain) in state.items():
                for o in opts:
                    if o is None:
                        continue
                    val = ch * o["p"]
                    if val < spec["min_chance"]:
                        continue
                    key = (int(round(-np.log(val) / 0.002)), min(n + 1, spec["min_matches"]), cov | ({o["league"]} & need))
                    if key not in nxt or val > nxt[key][0]:
                        nxt[key] = (val, (o, chain))
            state = nxt
        for (_, n, cov), (ch, chain) in state.items():
            if n >= spec["min_matches"] and cov == need and ch <= ceiling and (best is None or ch > best["chance"]):
                legs = []
                while chain:
                    legs.append(chain[0])
                    chain = chain[1]
                best = {"legs": legs, "chance": float(ch), "book": book}
        if best:
            break
    if not best:
        return {"name": "lotto", "legs": [], "note": "no lotto today: " + ("; ".join(notes) or "no combination lands between the minimum chance and the set length")}
    legs = sorted(best["legs"], key=lambda l: l["start_utc"])
    OUT.mkdir(exist_ok=True)
    pin.write_text(json.dumps({"issued_at": now_utc().isoformat(timespec="seconds"), "book": best["book"], "legs": [
        {"match_id": l["match_id"], "match": l["match"], "market": l["market"], "side": l["side"], "line": l["line"], "label": l["label"], "p": l["p"],
         "price": l["price"], "book": l["book"], "book_name": l["book_name"], "start_utc": l["start_utc"]} for l in legs]}, indent=1))
    return {"name": "lotto", "title": "Lotto parlay", "book": best["book"], "size": len(legs), "matches": len(legs), "chance": best["chance"],
            "price_decimal": tickets.product_decimal(legs), "locks_at": legs[0]["start_utc"],
            "legs": [clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in legs],
            "how_chosen": f"A longshot with legs under the floor. Match markets only, one leg a match, each the side the simulation rates likeliest. "
                          f"The likeliest such combination whose fair price from the model's own chance is {spec['min_fair_decimal'] - 1:.0f} to 1 or longer. "
                          "Both teams to score is left off: the feed does not say which price is yes and which is no. " + " ".join(n.rstrip(".") + "." for n in notes)}


def pinned_lotto(pin: dict, games: list[dict], cfg) -> dict:
    """The day's lotto once issued: the same legs for the rest of the day. A later run only refreshes each leg's
    chance and listed price while its match has not started; a leg whose match has kicked off keeps the numbers it
    was issued with. The slip is locked from its first kick-off."""
    live = {(g["match_id"], r["market"], r["side"], r["line"], r["book"]): (r, g) for g in games for r in g.get("match_reads", [])}
    now, legs = now_utc().isoformat(timespec="seconds"), []
    for l in pin["legs"]:
        hit = live.get((l["match_id"], l["market"], l["side"], l["line"], l["book"]))
        cur = dict(l)
        if hit:
            cur |= {"p": hit[0]["p"], "price": hit[0]["price"], "breakdown": hit[0].get("breakdown", [])}
        legs.append(cur | {"kind": "match", "lineup_confirmed": bool(hit and hit[1].get("lineups_confirmed")), "why": "the side the simulation rates likeliest",
                           "refreshed": bool(hit)})
    first = min(l["start_utc"] for l in legs)
    return {"name": "lotto", "title": "Lotto parlay", "book": pin["book"], "size": len(legs), "matches": len(legs), "chance": float(np.prod([l["p"] for l in legs])),
            "price_decimal": tickets.product_decimal(legs), "locks_at": first, "locked": now[:16] >= first[:16], "issued_at": pin["issued_at"],
            "legs": [clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in legs],
            "how_chosen": f"A longshot with legs under the floor. Match markets only, one leg a match, each the side the simulation rates likeliest. "
                          f"Chosen once for the day at {pin['issued_at'][11:16]} UTC as the likeliest such combination whose fair price from the model's own chance was "
                          f"{cfg['slips']['lotto']['min_fair_decimal'] - 1:.0f} to 1 or longer; it is not re-chosen on later runs, which only refresh its chances and prices. "
                          "Both teams to score is left off: the feed does not say which price is yes and which is no."}


def espn_norm(name: str) -> str:
    from soccer.ingest.espn_plays import norm
    return norm(name or "")


# ------------------------------------------------------------------ the day
def clean_leg(l: dict) -> dict:
    keep = ("label", "market", "rung", "side", "line", "p", "price", "price_in_app", "book", "book_name", "mark", "why", "breakdown", "player", "team_name", "confirmed", "p_start", "kind",
            "match", "lineup_confirmed")
    out = {k: (round(float(l[k]), 4) if k in ("p", "p_start") and l.get(k) is not None else l[k]) for k in keep if k in l}
    return out


def clean_ticket(t: dict) -> dict:
    dec = t.get("price_decimal")
    return {"kind": t["kind"], "title": t.get("title"), "size": t["size"], "chance": round(float(t["chance"]), 4), "miss": round(1 - float(t["chance"]), 4),
            "book": t["book"], "price_decimal": dec, "price_note": "leg prices multiplied; the book's own same-game price will differ",
            "games": t.get("games"), "legs": [clean_leg(l) for l in t["legs"]], **{k: t[k] for k in ("how_chosen", "relaxed", "filled") if k in t}}


def europe_fixtures(con, cfg, day: str, now: str) -> tuple[pd.DataFrame, list[str]]:
    """The day's matches in the competition the owner asked for (`slips.europe_request`), each rated by the cross-league
    model when both clubs are in the five leagues and the model passed its check; the rest are named as unrated."""
    spec = cfg["slips"]["europe_request"]
    rep = json.loads(cross_league.REPORT.read_text()) if cross_league.REPORT.exists() else {}
    fx = store.read(con, "SELECT * FROM fixtures WHERE comp = ? AND state != 'final' AND substr(date_utc, 1, 10) = ? ORDER BY date_utc", [spec["comp"], day])
    fx = fx[fx.date_utc > now[:16]]
    if not rep.get("passes"):
        return fx.iloc[0:0], [f"{r.home} v {r.away}: not rated, the cross-league model has not passed its check" for r in fx.itertuples()]
    dom = cross_league.Domestic(con, cfg, json.loads((OUT / "backtest_report.json").read_text()))
    slug_key = {v["espn"]: k for k, v in cfg["leagues"].items()}
    keep, unrated, cache = [], [], {}
    for r in fx.to_dict("records"):
        f = cross_league.features(dom, con, r, cache)
        if f is None:
            out = [r[s] for s in ("home", "away") if not dom.league_of(r[f"{s}_id"])]
            unrated.append(f"{r['home']} v {r['away']}: not rated, {' and '.join(out) or 'a club'} {'is' if len(out) < 2 else 'are'} not in the five leagues, so the engine has no rating or squad on file")
            continue
        nxt = {}
        for side in ("home", "away"):
            row = con.execute("SELECT match_id FROM fixtures WHERE league IS NOT NULL AND date_utc > ? AND (home_id = ? OR away_id = ?) ORDER BY date_utc LIMIT 1",
                              [r["date_utc"], r[f"{side}_id"], r[f"{side}_id"]]).fetchone()
            nxt[side] = row[0] if row else None
        keep.append(r | {"cross": f, "league": spec["key"], "league_of": {s: slug_key[f[f"{s}_league"]] for s in ("home", "away")}, "pool_from": nxt})
    return pd.DataFrame(keep), unrated


def run(con, cfg, day: str | None = None, europe: bool = False) -> dict:
    day = day or now_utc().date().isoformat()
    now = now_utc().isoformat(timespec="seconds")
    models = load_models(con, cfg)
    if europe:
        return run_europe(con, cfg, day, now, models)
    fx = store.read(con, "SELECT * FROM fixtures WHERE league IS NOT NULL AND state != 'final' AND substr(date_utc, 1, 10) = ? ORDER BY date_utc", [day])
    fx = fx[fx.date_utc > now[:16]]
    out = {"date": day, "made_at": now, "status": "test slips", "games": [], "multi": [], "sims": cfg["sim"]["runs"], "floor": cfg["props"]["floor"]["default"],
           "book_names": cfg["slips"]["book_names"], "league_names": {k: v["name"] for k, v in cfg["leagues"].items()}, "build_notes": cfg["slips"]["site_notes"]}
    if fx.empty:
        out["notes"] = [f"no league match still to kick off on {day}"]
        return write(out, [])
    log(f"slate {day}: {len(fx)} matches; preparing player histories and squads")
    prep = prepare(con, cfg, now, day)
    games = []
    for r in fx.to_dict("records"):
        g = build_match(con, cfg, prep, models, r)
        games.append(g)
        log(f"  {g['label']}: {g.get('status', 'no slips')}, {len(g['pool'])} legs in the pool, {len(g['tickets'])} slips")
    for spec in cfg["slips"]["multi_game"]:
        m = tickets.multi_game([g for g in games if g["pool"]], spec["games"], spec["legs_each"], cfg)
        if m and m.get("short"):                                       # a minimum price is on and no set reaches it
            out["build_notes"] = list(out["build_notes"]) + [m["short"]]
        elif m:
            out["multi"].append(clean_ticket(m | {"kind": f"multi{spec['games']}", "title": f"{spec['games']}-match slip"}))
    out["parlays"] = owner_parlays(games, cfg) + long_parlays(games, cfg)
    lot = lotto(games, cfg, day)
    mp = min_price.setting(cfg)
    if lot and lot.get("legs") and mp is not None and not min_price.reaches(lot["legs"], mp):
        lot = {"name": "lotto", "legs": [], "note": min_price.short("Lotto parlay", mp, lot["chance"], min_price.price(lot["legs"]))}
    if lot:
        out["parlays"].append(lot)
    out["request_parlays"], out["request_notes"] = request_parlays.build(games, cfg)
    if games and not any(g.get("match_legs") or g.get("scorers_all") for g in games):
        out["request_notes"] = ["The four slips asked for by shape are not issued: no book lists prices for this day's matches yet."]
    for p in out["request_parlays"]:
        p["legs"] = [clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]} for l in p["legs"]]
    if day in {str(d) for d in (cfg["slips"].get("league_request") or {}).get("dates", [])}:      # owner, 11 December 2026
        out["asked"] = league_request.build(games, cfg, request_checks())
        tidy = lambda l: clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]}
        for sec in out["asked"]["sections"]:
            for t in sec["slips"]:
                t["legs"] = [tidy(l) for l in t["legs"]]
        log("request probe (not issued): " + json.dumps(out["asked"].pop("probe")))
        board = out["asked"].pop("locks")                               # Algo Locks on the league day (owner, 11 December 2026)
        out["locks"] = board | {"legs": [tidy(l) | {"listed": l["listed"]} for l in board["legs"]]}
        for t in out["asked"].pop("lock_slips"):
            t["legs"] = [tidy(l) for l in t["legs"]]
            out["request_parlays"].append(t)
        out["request_notes"] = list(out.get("request_notes") or []) + out["asked"].pop("lock_notes")
        for g in games:
            g["tickets"] += g.pop("request_tickets", [])
    return write(held_to_min(out, games, cfg), games, cfg["slips"]["min_chance"])


def request_checks() -> dict:
    """What each market the owner's league-day request uses says when its calls have not passed the engine's backtest
    check (output/team_markets_check.json, from `backtest.team_check`)."""
    path = OUT / "team_markets_check.json"
    if not path.exists():
        return {m: {"note": f"{m}: untested, its check has not been run."} for m in ("btts", "team_goals", "ml")}
    rep = json.loads(path.read_text())
    out = {}
    pooled = rep["match_markets_pooled"]                               # the figures go to the owner in chat, not on the slip
    if not pooled["btts"]["pass"]:
        out["btts"] = {"note": "Both teams to score is untested: its calls did not pass the engine's backtest check."}
    if not pooled["result"]["pass"]:
        out["ml"] = {"note": "The moneyline is labelled untested: in the engine's backtest its calls hit more often than it called them, outside the check's tolerance."}
    tg = rep["team_goals"]
    failed = sorted(k for k, v in tg["by_league"].items() if not v["pass"])
    if failed or not tg["all_leagues"]["pass"]:
        names = {"epl": "the Premier League", "laliga": "La Liga", "bundesliga": "the Bundesliga", "seriea": "Serie A", "ligue1": "Ligue 1"}
        where = "every league" if not tg["all_leagues"]["pass"] else ", ".join(names.get(k, k) for k in failed)
        out["team_goals"] = {"failed_leagues": None if not tg["all_leagues"]["pass"] else failed,
                             "note": f"Team goals is untested in {where}: its calls there did not pass the engine's backtest check."}
    return out


STANDING_NOTE = re.compile(r"no \d+-leg slip:|Scorer leg:|No scorer slip:")


def request_notes(notes: list[str]) -> list[str]:
    """A match's notes without the ones about the slate's own slips (the 4-leg, the 6-leg, the scorer slip): a day
    built on request issues none of those, so a note about one would describe a slip that is not there."""
    return [n for n in notes if not STANDING_NOTE.match(n)]


def europe_request(games: list[dict], cfg, unrated: list[str]) -> tuple[list[dict], list[str], dict]:
    """The slips across a Champions League day's rated games (each game's own slip is put on the game), the notes on
    what was not issued, and the Algo Locks board, each leg tidied for output."""
    parlays, notes = request_parlays.europe(games, cfg, unrated)
    locks, more, why = request_parlays.europe_extras(games, cfg, len(parlays))               # Algo Locks and the both-teams-to-score parlay
    tidy = lambda l: clean_leg(l) | {"match": l["match"], "lineup_confirmed": l["lineup_confirmed"]}
    for p in parlays + more:
        p["legs"] = [tidy(l) for l in p["legs"]]
    return parlays + more, notes + why, locks | {"legs": [tidy(l) | {"listed": l["listed"]} for l in locks["legs"]]}


def run_europe(con, cfg, day: str, now: str, models: dict) -> dict:
    """The owner's Champions League request (8 December 2026): one same-game slip per rated match and one slip across
    the day's rated matches. No other slip is built for these matches."""
    spec = cfg["slips"]["europe_request"]
    fx, unrated = europe_fixtures(con, cfg, day, now)
    out = {"date": day, "made_at": now, "status": "test slips", "games": [], "multi": [], "sims": cfg["sim"]["runs"], "floor": cfg["props"]["floor"]["default"],
           "book_names": cfg["slips"]["book_names"], "league_names": {spec["key"]: spec["name"]}, "competition": spec["name"],
           "build_notes": cfg["slips"]["site_notes"] + spec["notes"], "unrated": unrated}
    games = []
    if len(fx):
        prep = prepare(con, cfg, now, day)
        prep["cross_theta"] = json.loads(cross_league.REPORT.read_text())["theta"]
        for r in fx.to_dict("records"):
            g = build_match(con, cfg, prep, models, r)
            g["tickets"] = []
            g["notes"] = request_notes(g["notes"])
            games.append(g)
    out["request_parlays"], out["request_notes"], out["locks"] = europe_request(games, cfg, unrated)
    for g in games:
        g["tickets"] = [t for t in g.pop("europe_tickets", [])]
        log(f"  {g['label']}: {g.get('status', 'no slips')}, {len(g['tickets'])} slips")
    return write(held_to_min(out, games, cfg), games, cfg["slips"]["min_chance"])


def held_to_min(out: dict, games: list[dict], cfg) -> dict:
    """With a minimum price on (`min_price.py`), the last check before anything is written: a slip that does not reach
    it at its listed prices multiplied is not issued, and its note says so. The builders already search among the sets
    that reach it where their shape allows another set; this catches the rest (a slip whose set is fixed by its rule,
    and a slip with a leg priced in the app). Off, it changes nothing."""
    mp, sg = min_price.setting(cfg), min_price.setting(cfg, same_game=True)
    if mp is None and sg is None:
        return out
    out["min_price"] = {k: cfg["slips"].get(k) for k in ("min_price", "min_price_same_game")}      # read again when the site file is written
    def ok(t: dict) -> bool:
        one = len({l.get("match") for l in t["legs"]}) <= 1
        return len(t["legs"]) < 2 or min_price.reaches(t["legs"], sg if one else mp)
    def why(t: dict) -> str:
        one = len({l.get("match") for l in t["legs"]}) <= 1
        return min_price.short(t.get("title") or t.get("kind"), sg if one else mp, t.get("chance"), min_price.price(t["legs"]))
    app = (f"An app prices legs from the same match together and shows a shorter price than the listed prices multiplied, so it may show "
           f"this slip under {min_price.american(mp or sg)}.")
    def said(t: dict) -> dict:
        """A slip with two legs or more in one match says how an app prices those legs."""
        ms = [l.get("match") for l in t["legs"]]
        if len(ms) > 1 and len(set(ms)) < len(ms) and app not in (t.get("how_chosen") or ""):
            t["how_chosen"] = " ".join(x for x in (t.get("how_chosen"), app) if x)
        return t
    for g in games:
        for key in ("tickets", "europe_tickets", "request_tickets"):
            if g.get(key):
                g["notes"] += [why(t) for t in g[key] if not ok(t)]
                g[key] = [said(t) for t in g[key] if ok(t)]
    out["build_notes"] = list(out.get("build_notes") or []) + [n for n in (
        [why(t) for t in out.get("multi", []) if not ok(t)])] + [
        f"Minimum price: every slip issued pays {min_price.american(mp or sg)} or longer at its listed prices multiplied, one book. Each is still the "
        "highest-chance set its rules allow among those that reach it; the price picks no leg. An app prices legs from the same match together "
        "and shows a shorter price than the legs multiplied."]
    out["multi"] = [said(t) for t in out.get("multi", []) if ok(t)]
    if out.get("request_parlays"):
        out["request_notes"] = list(out.get("request_notes") or []) + [why(t) for t in out["request_parlays"] if not ok(t)]
        out["request_parlays"] = [said(t) for t in out["request_parlays"] if ok(t)]
    for sec in (out.get("asked") or {}).get("sections", []):
        out["asked"]["notes"] = list(out["asked"].get("notes") or []) + [why(t) for t in sec["slips"] if not ok(t)]
        sec["slips"] = [said(t) for t in sec["slips"] if ok(t)]
    return out


def write(out: dict, games: list[dict], cfg_bar: float = 0.05) -> dict:
    check = [c for g in games for c in g.get("sim_check", [])]
    out["sim_check"] = {}
    for mk in sorted({c["market"] for c in check}):
        rows = [c for c in check if c["market"] == mk]
        sim_avg, model_avg = float(np.mean([c["sim"] for c in rows])), float(np.mean([c["model"] for c in rows]))
        out["sim_check"][mk] = {"legs": len(rows), "simulated": round(sim_avg, 4), "phase_5_model": round(model_avg, 4), "gap_points": round((sim_avg - model_avg) * 100, 2),
                                "within_1_point": bool(abs(sim_avg - model_avg) <= 0.01)}
    for g in games:
        out["games"].append({k: g.get(k) for k in ("match_id", "label", "league", "home", "away", "start_utc", "venue", "status", "lineups_confirmed", "expected_goals", "notes",
                                                   "sim", "moneyline", "double_chance", "lineups_ok", "scorer_reads")}
                            | {"tickets": [clean_ticket(t) for t in g["tickets"]], "legs_in_pool": len(g["pool"]), "skipped": g["skipped"][:40]})
    OUT.mkdir(exist_ok=True)
    (OUT / "soccer_slate.json").write_text(json.dumps(out, indent=1, default=float))
    site_market = {"goals": "atg", "double_chance": "dc"}
    site_kind = {"scorer": "atg", "sgp4_scorer": "sgp4"}

    def site_ticket(t: dict, gid: str) -> dict:
        return {"id": f"{gid}:{t['kind']}", "kind": site_kind.get(t["kind"], t["kind"]), "title": t["title"], "chance": t["chance"], "miss": t["miss"],
                "book_price": t["price_decimal"], "book": out["book_names"].get(t["book"], t["book"]), "lift": None, "games": t.get("games"),
                **{k: t[k] for k in ("how_chosen", "relaxed", "filled") if k in t},
                **({"early": not all(l.get("lineup_confirmed") for l in t["legs"])} if gid == "multi" else {}),
                "legs": [{"label": l["label"], "market": site_market.get(l["market"], l["market"]), "team": l.get("team_name"), **({"game": l["match"]} if l.get("match") else {}),
                          "prob": l["p"], "price": l["price"], **({"price_in_app": True} if l.get("price_in_app") else {}),
                          "book": l["book_name"], "matchup": l.get("mark"), "why": l.get("breakdown", [])} for l in t["legs"]]}
    def site_leg(l: dict) -> dict:
        return {"label": l["label"], "market": site_market.get(l["market"], l["market"]), "team": l.get("team_name"), "game": l["match"], "prob": l["p"],
                "price": l["price"], **({"price_in_app": True} if l.get("price_in_app") else {}), "book": l["book_name"], "matchup": l.get("mark"),
                "why": l.get("breakdown", [])}

    def site_parlay(p: dict, kind: str, title: str, how: str, legs: list | None = None, chance=None, price=None) -> dict:
        legs = p["legs"] if legs is None else legs
        return {"id": f"multi:{kind}", "kind": kind, "title": title, "chance": round(float(p["chance"] if chance is None else chance), 4),
                "miss": round(1 - float(p["chance"] if chance is None else chance), 4), "book_price": p.get("price_decimal") if price is None else price,
                "book": out["book_names"].get(p["book"], p["book"]), "lift": None, "games": sorted({l["match"] for l in legs}), "how_chosen": how,
                "early": not all(l.get("lineup_confirmed") for l in legs),
                "legs": [site_leg(l) for l in legs]}
    extra, held = [], []
    bar = cfg_bar
    mp = min_price.setting({"slips": out.get("min_price") or {}})             # the minimum price the slate was built under, if any
    for p in out.get("parlays", []):
        if not p.get("legs"):
            continue
        one = "One leg a match, so the slip's chance is the legs' chances multiplied. Every leg clears the floor with a listed price."
        if p["name"] == "A" and len(p["legs"]) >= 2:
            four = p["legs"][:4]
            def named(legs):                                       # the title follows the legs
                if all(l["market"] == "double_chance" for l in legs):
                    return "dc", "Double chance", "double-chance legs", "likeliest double chance clears"
                return "mm", "Match markets across the day", "match-market legs (result, double chance or total goals)", "likeliest result, double chance or total-goals line clears"
            if len(p["legs"]) > 4 and p["best_four"].get("short"):              # a minimum price is on and no four reach it
                held.append(p["best_four"]["short"])
            elif len(p["legs"]) > 4:
                four = p["best_four"].get("set", four)
                k, t, what, _ = named(four)
                extra.append(site_parlay(p, f"{k}4", f"{t}: best four", f"The four likeliest {what} of the day, one a match"
                                         + (f", among the sets that pay {min_price.american(mp)} or longer" if "set" in p["best_four"] else "") + ". " + one, four,
                                         p["best_four"]["chance"], p["best_four"]["price_decimal"]))
            if mp is not None and p["chance"] >= bar and not min_price.reaches(p["legs"], mp):
                held.append(min_price.short(f"{named(p['legs'])[1]}: all {len(p['legs'])}", mp, p["chance"], min_price.price(p["legs"])))
            elif p["chance"] >= bar:                               # nothing under the bar is issued (platform rule)
                k, t, _, clears = named(p["legs"])
                extra.append(site_parlay(p, f"{k}{len(p['legs'])}", f"{t}: all {len(p['legs'])}", f"Every match whose {clears} the floor. " + one))
        elif p["name"] == "B" and p["book"] == "draftkings" and len(p["legs"]) >= 2:
            only = all(l["market"] == "sot" for l in p["legs"])
            title = "Shots on target across matches" if only else "Shots on target and results across matches"
            keep = likeliest_clearing(p["legs"], bar)              # nothing under the bar is issued (platform rule)
            if not keep:
                held.append(f"{title}: not issued. Even its two likeliest legs come to under {bar:.0%}.")
                continue
            if mp is not None and not min_price.reaches(keep, mp):
                held.append(min_price.short(title, mp, float(np.prod([l["p"] for l in keep])), min_price.price(keep)))
                continue
            cut = (f" It covers the likeliest {len(keep)} of the {len(p['legs'])} matches with a leg: the least likely were dropped until the slip "
                   f"cleared {bar:.0%}." if len(keep) < len(p["legs"]) else "")
            chance = float(np.prod([l["p"] for l in keep]))
            extra.append(site_parlay(p, f"sot{len(keep)}", title,
                                     ("The likeliest shots-on-target leg from each match that has one. " if only else
                                      "From each match that has one, the likeliest leg that clears the floor among shots on target, the match result and double chance. ")
                                     + one + cut, keep, chance, tickets.product_decimal(keep)))
        elif p["name"].startswith("long") and p["name"] != "long_pool" and not p.get("note"):
            extra.append(site_parlay(p, p["name"], p["title"], "The allocation of floor legs to matches with the highest chance, at most three a match and two a player, "
                                     "with a match from each league. Legs in one match are counted together from its simulation; across matches the chances multiply."))
        elif p["name"] == "lotto":
            extra.append(site_parlay(p, "lotto", "Lotto parlay", p["how_chosen"]))
    early = any(g.get("status") != "final" for g in out["games"])
    site = {"date": out["date"], "made_at": out["made_at"], "status": out["status"], "early": early, "sims": out["sims"], "floor": out["floor"],
            "notes": out["build_notes"] + held,
            "games": [{"id": g["match_id"], "league": out["league_names"].get(g["league"], g["league"]), "label": g["label"], "home": g["home"], "away": g["away"],
                       "start_utc": g["start_utc"], "early": g.get("status") != "final", "lineups_ok": g.get("lineups_ok") or {"home": False, "away": False},
                       "notes": g["notes"], "sim": g.get("sim"), "moneyline": g.get("moneyline"), "double_chance": g.get("double_chance"),
                       "scorer_reads": g.get("scorer_reads") or [],
                       "tickets": [site_ticket(t, g["match_id"]) for t in g["tickets"]]} for g in out["games"]],
            "multi": [site_ticket(t, "multi") | {"how_chosen": "The two likeliest allowed legs from each of the matches the engine reads best."} for t in out["multi"]] + extra,
            "parlays": [site_parlay(p, p["kind"], p["title"], p["how_chosen"]) | {"id": f"parlay:{p['kind']}", "slot": p["slot"], "shape": p["shape"],
                                                                                   "relaxed": bool(p.get("relaxed", True))}
                        for p in out.get("request_parlays", [])],
            "parlay_notes": out.get("request_notes", []),
            # the owner's league-day request (11 December 2026): slips across matches, moneyline and double chance parlays
            **({"asked": {"title": out["asked"]["title"], "notes": out["asked"]["notes"],
                          "sections": [{"id": sec["id"], "title": sec["title"], "sub": sec["sub"], "notes": sec["notes"],
                                        "slips": [site_parlay(t, t["kind"], t["title"], t["how_chosen"]) | {"id": f"asked:{t['kind']}", "relaxed": False}
                                                  for t in sec["slips"]]} for sec in out["asked"]["sections"]]}} if out.get("asked") else {}),
            # Algo Locks (owner, 8 December 2026): the day's surest listed legs, each with every book that lists it in the price range
            **({"locks": {"min_prob": out["locks"]["min_prob"], "min_price": out["locks"]["min_price"], "notes": out["locks"]["notes"],
                          "legs": [site_leg(l) | {"listed": l["listed"]} for l in out["locks"]["legs"]]}} if out.get("locks") else {}),
            **({"competition": out["competition"], "unrated": out.get("unrated", [])} if out.get("competition") else {}),
            "cashed": [],
            "skipped": [f"{g['label']}: {n}" for g in out["games"] for n in g["notes"] if n.startswith("no ") or n.startswith("No ")]}
    dated = OUT / f"soccer_site_{out['date']}.json"
    seen = set()                                                       # two books can give a parlay of one kind: each slip keeps its own id
    for m in site["multi"]:
        if m["id"] in seen:
            m["id"] = f"{m['id']}:{str(m.get('book') or '').lower().replace(' ', '')}"
        seen.add(m["id"])
    site = keep_issued(site, dated)
    dated.write_text(json.dumps(site, indent=1, default=float))        # one file a day, so a round over several days can be shown day by day
    rp = OUT / "soccer_round.json"                                     # the round, one entry a date, for the site's day tabs
    days = {}
    if rp.exists():
        try:
            days = {d["date"]: d for d in json.loads(rp.read_text()).get("days", [])}
        except Exception:
            days = {}
    days[site["date"]] = site
    today = now_utc().date().isoformat()
    keep = [days[k] for k in sorted(days)]                             # days already issued stay on the page as issued
    rp.write_text(json.dumps({"made_at": site.get("made_at"), "days": keep}, indent=1, default=float))
    if out["date"] == now_utc().date().isoformat() or not (OUT / "soccer_site.json").exists():
        (OUT / "soccer_site.json").write_text(json.dumps(site, indent=1, default=float))    # the current day's slate
    return out
