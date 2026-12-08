"""Legs, tickets and cards for one game, built from the simulations.

Candidate legs are only ever rungs and lines the book offers tonight (rows from the odds table).
The backtest has no book prices, so it passes a fixed calibration grid instead and says so.
"""
import numpy as np
import pandas as pd

from common import tickets as tk
from common.odds_math import decimal_to_american, fair_american, to_decimal
from nba import calibrate
from nba import game_sim as gs
from nba import player_sim as ps
from nba import props
from nba.config import CONFIG

WORDS = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3m": "Threes Made", "stl": "Steals", "blk": "Blocks",
         "pra": "Points, Rebounds & Assists", "pr": "Points & Rebounds", "pa": "Points & Assists",
         "dd": "To Record a Double Double", "td": "To Record a Triple Double"}
PROP_MARKETS = ["pts", "reb", "ast", "fg3m", "stl", "blk", "pra", "pr", "pa"]
STAT_ITEMS = {"pts": {"fg2a", "fg3a", "fta", "fg2m", "fg3m"}, "reb": {"reb"}, "ast": {"ast"}, "fg3m": {"fg3a", "fg3m"},
              "stl": {"stl"}, "blk": {"blk"}}


def grid_offers(players: pd.DataFrame, cfg=CONFIG) -> pd.DataFrame:
    """Backtest only: a fixed grid of thresholds for every player. These are NOT book lines."""
    rows = []
    for p in players.itertuples():
        for m, ks in cfg["calibration_grid"].items():
            rows += [{"market": m, "player_id": p.player_id, "player_name": p.name, "side": "over", "line": k - 0.5,
                      "price": None, "book": "grid", "known_at": None} for k in ks]
    return pd.DataFrame(rows)


def label(o, both_sides: bool, team_names: dict) -> str:
    if o.market in ("dd", "td"):
        return f"{o.player_name} {WORDS[o.market]}"
    if o.market == "ml":
        return f"{team_names.get(o.player_id, o.player_name)} Money Line"
    if o.market == "spread":
        return f"{team_names.get(o.player_id, o.player_name)} {o.line:+g} Spread"
    if o.market == "total":
        return f"{o.side.title()} {o.line:g} Total Points"
    if both_sides or o.side == "under":
        return f"{o.player_name} {o.side.title()} {o.line:g} {WORDS[o.market]}"
    return f"{o.player_name} {int(o.line + 0.5)}+ {WORDS[o.market]}"


def reason_for(row, market: str) -> str:
    """One line for the slip, taken from the itemised adjustments (or the role note)."""
    stats = set().union(*(STAT_ITEMS.get(s, set()) for s in (ps.COMBOS.get(market) or (market,))))
    names = {"fg2a": "two-point attempts", "fg3a": "three-point attempts", "fta": "free throws", "reb": "rebounds",
             "ast": "assists", "stl": "steals", "blk": "blocks", "fg2m": "two-point accuracy", "fg3m": "three-point accuracy"}
    items = sorted((i for i in row["items"] if i[0] in stats), key=lambda x: -abs(x[2]))
    if row.get("role_change_reason"):
        lead = f"role: {row['role_change_reason']}"
    else:
        lead = ""
    if items:
        s, g, v = items[0]
        txt = f"{names[s]} {np.expm1(v):+.0%} from {props.LABEL[g]}"
        return f"{lead}; {txt}" if lead else txt
    return lead or "at baseline: no adjustment above 1%"


def matchup_mark(row, market: str, cfg=CONFIG, pace: float = 1.0) -> tuple[str, float, str]:
    """Steps 1 and 2: how far tonight's opponent moves this player's projection for the stat behind the leg.
    Points has three channels (two-point, three-point, free throws); the factor is the average of their moves.
    Returns (strong | neutral | weak, factor, the reason in words)."""
    groups = set(cfg["matchup_groups"])
    items = [i for i in (row["items"] if "items" in row else []) if i[1] in groups]
    chans = {"pts": [{"fg2a", "fg2m"}, {"fg3a", "fg3m"}, {"fta"}], "fg3m": [{"fg3a", "fg3m"}], "reb": [{"reb"}], "ast": [{"ast"}],
             "stl": [{"stl"}], "blk": [{"blk"}]}
    parts = []
    for m in (ps.COMBOS.get(market) or (market,)):
        for ch in chans.get(m, [{m}]):
            parts.append(sum(v for s, g, v in items if s in ch))
    factor = float(np.exp(np.mean(parts))) if parts else 1.0
    if cfg.get("matchup_pace") and market in ("pts", "reb", "ast", "fg3m", "pra", "pr", "pa"):
        factor *= pace                         # more possessions tonight than his team usually plays: more chances
    mark = "strong" if factor >= cfg["matchup_strong"] else ("weak" if factor <= cfg["matchup_weak"] else "neutral")
    top = sorted((i for i in items if any(i[0] in ch for m in (ps.COMBOS.get(market) or (market,)) for ch in chans.get(m, [{m}]))),
                 key=lambda x: -abs(x[2]))
    why = f"matchup {mark}: opponent and pace move this stat {factor - 1:+.0%}"
    if cfg.get("matchup_pace") and abs(pace - 1) >= 0.01:
        why += f" (pace {pace - 1:+.0%} vs his team's usual)"
    if top:
        why += f" (largest: {props.LABEL[top[0][1]]} {np.expm1(top[0][2]):+.0%})"
    return mark, factor, why


def leg_floor(market: str, cfg=CONFIG) -> float:
    return cfg.get("sgp_leg_floor_by_market", {}).get(market, cfg["sgp_leg_floor"])


def build_legs(offers: pd.DataFrame, sims, players, gate: pd.DataFrame | None, team_names: dict, cfg=CONFIG,
               cal: dict | None = None, pace: dict | None = None) -> list[dict]:
    """`pace`: {team_id: tonight's projected pace / that team's season pace}, for the matchup mark."""
    """Every offered rung with its model probability from the simulations and its eligibility checks."""
    legs = []
    if offers is None or offers.empty:
        return legs
    P = players.players.set_index("player_id") if players is not None else None
    ok_ids = None if gate is None else set(gate[gate.ticket_eligible == 1].player_id)
    game_blow = float((sims.blowout(cfg) != 0).mean())
    flagged = game_blow >= cfg["blowout_flag_prob"]
    pairs = set(zip(offers.market, offers.player_id, offers.line, offers.side))
    rank = {}
    for (m, pid), d in offers[offers.side == "over"].groupby(["market", "player_id"]):
        for i, l in enumerate(sorted(d.line.unique())):
            rank[(m, pid, l)] = i + 1
    for o in offers.itertuples():
        if o.market in ("ml", "spread", "total"):
            side = ("home" if o.player_id == sims.home_id else "away") if o.market != "total" else o.side
            hits = gs.leg_hits(sims, o.market, float(o.line), side)
            both = False
            act = None
            leg = {"kind": "game", "player_id": None, "team_id": o.player_id if o.market != "total" else None, "starter": False,
                   "gate_ok": True, "eligible_player": True, "rung_rank": 1}
        else:
            if P is None or o.player_id not in P.index:
                continue
            r = P.loc[o.player_id]
            hits = players.hits(o.player_id, o.market, float(o.line), o.side)
            act = players.active(o.player_id)
            both = (o.market, o.player_id, o.line, "under" if o.side == "over" else "over") in pairs
            g_ok = True
            if o.side == "over" and o.market in ("pts", "pra", "pr", "pa"):
                g_ok = bool(r.gate_pts)
            if o.side == "over" and o.market == "fg3m":
                g_ok = bool(r.gate_fg3m)
            leg = {"kind": "dd" if o.market in ("dd", "td") else "prop", "player_id": o.player_id, "team_id": r.team_id,
                   "starter": r.role == "starter", "gate_ok": g_ok, "eligible_player": ok_ids is None or o.player_id in ok_ids,
                   "rung_rank": rank.get((o.market, o.player_id, o.line), 1), "reason": reason_for(r, o.market),
                   "name": r["name"]}
            mark, factor, why = matchup_mark(r, o.market, cfg, (pace or {}).get(r.team_id, 1.0))
            leg.update({"matchup": mark, "matchup_factor": factor, "reason": f"{why}; {leg['reason']}", "min_mean": float(r.e_min)})
        sp = ps.split_prob(players, hits, act) if players is not None else {"all": float(hits.mean()), "blowout": None, "close": None}
        gap = cfg["script_dependence_gap"]
        script = None
        if sp["blowout"] is not None and sp["close"] is not None:
            script = "needs close game" if sp["close"] - sp["blowout"] > gap else ("needs blowout" if sp["blowout"] - sp["close"] > gap else None)
        leg["game_blowout_prob"] = game_blow
        leg.update({"market": o.market, "line": float(o.line), "side": o.side, "p": sp["all"], "p_blowout": sp["blowout"],
                    "p_close": sp["close"], "price": None if pd.isna(o.price) else float(o.price), "book": o.book,
                    "price_seen_at": o.known_at, "hits": hits, "active": act, "script": script, "flagged_game": bool(flagged),
                    "label": label(o, both, team_names)})
        leg["p_raw"] = leg["p"]
        shift = (cal or {}).get(o.market, {}).get("shift", 0.0) if leg["kind"] == "prop" else 0.0
        if shift:                                # calibration fitted on graded slates (nba/calibrate.py)
            sgn = shift if o.side == "over" else -shift
            for k in ("p", "p_blowout", "p_close"):
                if leg[k] is not None:
                    leg[k] = calibrate.apply(leg[k], sgn)
            leg["cal_ratio"] = leg["p"] / leg["p_raw"] if leg["p_raw"] > 0 else 1.0
        leg["id"] = f"{sims.game_id}|{o.market}|{o.player_id}|{o.side}|{o.line:g}"
        legs.append(leg)
    return legs


def sgp_eligible(leg: dict, cfg=CONFIG, require_price=True) -> tuple[bool, str]:
    """The standing rules for a same-game parlay leg, with the reason when a leg fails."""
    if leg["kind"] != "prop" or leg["market"] not in cfg.get("sgp_markets", PROP_MARKETS):
        return False, "not a props-ticket market"
    if require_price and leg["price"] is None:
        return False, "no book price"
    if not leg["eligible_player"]:
        return False, "player not confirmed in"
    if leg.get("matchup") == "weak":
        wp = cfg.get("weak_min_prob")               # only set on a fill step (owner, 2 December): a weak leg at a safer chance
        if wp is None or leg["p"] < wp:
            return False, "weak matchup: kept off the slip"
    floor = leg_floor(leg["market"], cfg)
    if leg.get("matchup") == "strong" and leg["side"] == "over":
        floor = min(floor, cfg.get("strong_rung_prob", floor))     # a strong mismatch may step one rung up (floor_rungs keeps it to one)
    if leg["p"] < floor:
        return False, f"model probability {leg['p']:.0%} against a {floor:.0%} minimum is under the floor"
    if not leg["gate_ok"]:
        return False, "fails the shooting gate"
    gap = cfg.get("max_model_edge_vs_book")
    if gap is not None and leg.get("price") is not None:
        implied = 1.0 / to_decimal(leg["price"])
        if leg["p"] - implied > gap:
            return False, f"model {leg['p']:.0%} is more than {gap:.0%} above the book's {implied:.0%}"
    if leg["flagged_game"]:
        if leg["p_blowout"] is not None and leg["p_blowout"] < floor:
            return False, "under the floor inside blowout simulations"
        if leg["starter"] and leg["side"] == "over" and leg["rung_rank"] > cfg["upper_rung_rank"]:
            return False, "starter's upper rung in a blowout-flagged game"
    return True, ""


def big_slip_ok(leg: dict, cfg=CONFIG) -> tuple[bool, str]:
    """Extra rules for the 6-leg and price-band slips (owner, 28 November)."""
    if leg.get("game_blowout_prob", 0) >= cfg["big_slip_blowout_prob"]:
        if leg.get("p_blowout") is None or leg["p_blowout"] < leg_floor(leg["market"], cfg):
            return False, "under its floor inside the blowout simulations of a likely blowout"
    if leg["market"] == "pts" and leg.get("min_mean", 99) < cfg["big_slip_min_points_minutes"]:
        return False, f"points leg on a player projected under {cfg['big_slip_min_points_minutes']:.0f} minutes"
    return True, ""


def floor_rungs(legs: list, cfg=CONFIG) -> list:
    """Step 3: for each player and market, the floor rung is the highest rung at the leg floor. A strong mismatch may take a
    higher listed rung, any number of rungs up, while the model still gives it strong_rung_prob (owner, 4 December: "add higher
    milestones when the algorithm clears the props for the player"); a neutral one keeps the floor rung. With no price minimum
    the strong leg takes its highest such rung. With a minimum on, the floor rung and every stepped rung are offered and the
    search takes the highest-chance set that reaches it (never two rungs of one player's market on a slip)."""
    best, above = {}, {}
    for l in legs:
        k = (l["player_id"], l["market"], l["side"])
        if l["p"] >= leg_floor(l["market"], cfg):
            cur = best.get(k)
            if cur is None or (l["line"] > cur["line"] if l["side"] == "over" else l["line"] < cur["line"]):
                best[k] = l
        else:
            above.setdefault(k, []).append(l)
    out = []
    for k, l in best.items():
        up = sorted((x for x in above.get(k, []) if x["side"] == "over" and x["line"] > l["line"]), key=lambda x: x["line"])
        ok = [(i + 1, x) for i, x in enumerate(up) if x["p"] >= cfg.get("strong_rung_prob", 1.0)] if l.get("matchup") == "strong" else []
        step = lambda n, x: {**x, "stepped_from": l["label"], "reason": x["reason"] + f"; strong matchup: {n} rung{'s' if n > 1 else ''} "
                             f"above the floor rung ({l['label']}, {l['p']:.0%})"}
        if not ok:
            out.append(l)
        elif cfg.get("slip_min_price") is not None:
            out.append(l)
            out += [step(n, x) for n, x in ok]
        else:
            out.append(step(*ok[-1]))
    return out


def script_card(card: dict, sims, players, cfg=CONFIG) -> dict:
    g, pred = card["game"], card["pred"]
    b, close, m = sims.blowout(cfg), sims.close(cfg), sims.margin
    H, A = g.home_abbr, g.away_abbr
    cls = np.select([b == 1, b == -1, close, m > 0], [0, 1, 2, 3], 4)
    names = [f"{H} control from the second half and lead big; starters rest in the fourth",
             f"{A} control from the second half and lead big; starters rest in the fourth",
             "Close game decided in the last five minutes; starters play heavy fourth-quarter minutes",
             f"{H} win comfortably without a blowout; normal rotations",
             f"{A} win comfortably without a blowout; normal rotations"]
    effects = ["bench scorers and deep reserves gain minutes; starters on both sides lose fourth-quarter volume; "
               "ball handlers lose late assists; rebounders lose the least",
               "bench scorers and deep reserves gain minutes; starters on both sides lose fourth-quarter volume; "
               "ball handlers lose late assists; rebounders lose the least",
               "starters and primary ball handlers gain (late possessions, free throws); bench scorers lose minutes",
               "everyone near baseline; winning side's starters may sit the last minutes",
               "everyone near baseline; winning side's starters may sit the last minutes"]
    scripts = []
    S = ps.summary(players) if players is not None else None
    for i in np.argsort(-np.bincount(cls, minlength=5))[:3]:
        sel = cls == i
        if sel.mean() < 0.02:
            continue
        who = ""
        if S is not None and sel.sum() >= 30:
            d = players.data["min"][sel].mean(0) - players.data["min"].mean(0)
            nm = players.players.name.to_numpy()
            up, dn = np.argsort(-d)[:2], np.argsort(d)[:2]
            who = ("gain: " + ", ".join(f"{nm[j]} {d[j]:+.1f} min" for j in up if d[j] > 0.5) +
                   " | lose: " + ", ".join(f"{nm[j]} {d[j]:+.1f} min" for j in dn if d[j] < -0.5))
        scripts.append({"script": names[i], "probability": float(sel.mean()), "who": effects[i], "players": who})
    pb = float((b != 0).mean())
    out = {"game_id": g.game_id, "matchup": f"{A} @ {H}", "date": g.date_et,
           "pace": {"ours": round(float(pred.model_poss), 1)},
           "margin_home": {"ours": round(float(pred.model_margin), 1), "market": None if pd.isna(pred.market_margin) else float(pred.market_margin),
                           "blend": round(float(pred.blend_margin), 1), "simulated": round(float(m.mean()), 1)},
           "total": {"ours": round(float(pred.model_total), 1), "market": None if pd.isna(pred.market_total) else float(pred.market_total),
                     "blend": round(float(pred.blend_total), 1), "simulated": round(float(sims.total.mean()), 1)},
           "market_weight": float(pred.market_weight),
           "win_prob_home": float((m > 0).mean()), "blowout_prob": pb,
           "blowout_prob_home": float((b == 1).mean()), "blowout_prob_away": float((b == -1).mean()),
           "close_prob": float(close.mean()), "scripts": scripts, "blowout_warning": pb >= cfg["blowout_flag_prob"]}
    if S is not None:
        st = S[S.role == "starter"]
        out["starter_q4_minutes"] = {r["name"]: round(float(r.q4_min), 1) for _, r in st.iterrows()}
        out["blowout_exposure"] = {r["name"]: round(float(r.blowout_exposure), 2) for _, r in S[S.e_min >= 15].iterrows()}
    return out


def short_of_min(use: list, size: int, cfg=CONFIG) -> str:
    """The chance and listed price of the best slip the range limit stopped, for the no-bet note."""
    t = tk.best_ticket(use, size, {**cfg, "slip_min_price": None}) if len(use) >= size else None
    return "" if t is None or not t.get("decimal") else f"{t['joint']:.0%} at {decimal_to_american(t['decimal']):+d}"


def fill_cfg(step: dict, size: int, cfg=CONFIG) -> dict:
    """The config one fill step builds under: only what the step names is relaxed, everything else is the standing config."""
    c = {**cfg, "sgp_leg_floor": step["floor"], "strong_rung_prob": step["floor"],
         "sgp_leg_floor_by_market": {m: min(v, step["floor"]) for m, v in cfg.get("sgp_leg_floor_by_market", {}).items()},
         "weak_min_prob": step.get("weak_min_prob"),
         "ticket_min_joint": {**cfg["ticket_min_joint"], size: cfg["sgp_fill_min_joint"]},
         "sgp_candidate_pool_min_price": cfg.get("sgp_fill_candidate_pool", cfg.get("sgp_candidate_pool_min_price"))}
    if not step.get("team_cap", True):
        c["max_legs_per_team_by_size"] = {}
    return c


def fill_note(step: dict, cfg=CONFIG) -> str:
    parts = [f"leg floor {step['floor']:.0%} instead of {cfg['sgp_leg_floor']:.0%}"]
    if step.get("weak_min_prob") is not None:
        parts.append(f"weak-matchup legs allowed at {step['weak_min_prob']:.0%} or better")
    if not step.get("team_cap", True):
        parts.append("no cap on legs from one team")
    why = (f"no combination cleared the standing rules at the {cfg['slip_min_price_same_game']:+d} minimum price"
           if cfg.get("slip_min_price") is not None else "no combination cleared the standing rules")
    return ("Filled on the owner's request (every game carries a 4, 6 and 8-leg): " + why + ", "
            "so this slip is built with " + ", ".join(parts) + ". Lower confidence than a standing-rule slip.")


def fill_ticket(legs: list, size: int, cfg=CONFIG, require_price=True) -> dict | None:
    """Owner, 2 December: every game carries a 4, 6 and 8-leg. When the standing rules build none, walk the fill ladder
    and take the first step that builds one. Confirmed players, listed rungs, the shooting gate, the rebound rules, the
    big-slip guards and the minimum slip chance all stay. The slip carries a note saying what was relaxed."""
    for i, step in enumerate(cfg.get("sgp_fill_ladder") or []):
        c = fill_cfg(step, size, cfg)
        use = floor_rungs([l for l in legs if sgp_eligible(l, c, require_price)[0]
                           and (size < c["big_slip_size"] or big_slip_ok(l, c)[0])], c)
        t = tk.best_ticket(use, size, c, require_price) if len(use) >= size else None
        if t is not None:
            t["note"] = fill_note(step, cfg)
            t["fill_step"] = i + 1
            return t
    return None


def build_tickets(legs: list, sims, card: dict, cfg=CONFIG, require_price=True, sgp_prices: dict | None = None) -> dict:
    """All tickets for one game. `sgp_prices` may hold the book's real same-game price per ticket type."""
    sgp_prices = sgp_prices or {}
    pool = floor_rungs([l for l in legs if sgp_eligible(l, cfg, require_price)[0]], cfg)
    out = {"tickets": [], "notes": []}
    pool_for = {}                                    # the pool each big slip size was searched in, for the no-bet note
    gl = [l for l in legs if l["kind"] == "game" and l.get("price") is not None]
    if gl:                                           # every main game line with the model's chance next to the book's price
        order = {"ml": 0, "spread": 1, "total": 2}
        out["notes"].append("Game lines, model chance at the book's price: " + "; ".join(
            f"{l['label']} {int(l['price']):+d} {l['p']:.0%}" for l in sorted(gl, key=lambda l: (order.get(l["market"], 9), -l["p"]))))

    def finish(kind, t):
        if t is None:
            n = len(pool_for.get(kind, pool))
            players_n = len({l["player_id"] for l in pool_for.get(kind, pool)})
            msg = (f"{kind}: no bet (no combination clears the rules; {n} legs on {players_n} players cleared "
                   f"every leg rule{' and the big-slip guards' if kind in pool_for else ''})")
            if cfg.get("slip_min_price") is not None and require_price:
                short = short_of_min(pool_for.get(kind, pool), int(kind.split("_")[1][0]), cfg)
                if short:
                    msg = (f"{kind}: no bet (no combination reaches the minimum price of "
                           f"{cfg['slip_min_price_same_game']:+d}; the best that fell short: {short})")
            out["notes"].append(msg)
            return None
        real = sgp_prices.get(kind)
        if real:
            t.update(tk.score(t["legs"], real))
        t["type"] = kind
        t["fair_price"] = fair_american(t["joint"])
        t["book_price"] = decimal_to_american(t["decimal"]) if t["decimal"] else None
        out["tickets"].append(t)
        return t

    four = None
    for size in cfg["sgp_sizes"]:
        # big slips: the guards apply before the floor rung is chosen (as on the star slips), so a rung that fails the
        # blowout check gives way to the player's lower rung that passes, instead of dropping the player
        use = (floor_rungs([l for l in legs if sgp_eligible(l, cfg, require_price)[0] and big_slip_ok(l, cfg)[0]], cfg)
               if size >= cfg["big_slip_size"] else pool)
        if size >= cfg["big_slip_size"]:
            pool_for[f"props_{size}"] = use
        t = tk.best_ticket(use, size, cfg, require_price) if len(use) >= size else None
        if t is None and cfg.get("sgp_fill_every_size"):
            t = fill_ticket(legs, size, cfg, require_price)
        t = finish(f"props_{size}", t)
        if size == 4:
            four = t
            if cfg.get("second_four_leg") and t is not None:
                used = {l["player_id"] for l in t["legs"]}
                rest = [l for l in pool if l["player_id"] not in used]
                finish("props_4b", tk.best_ticket(rest, 4, cfg, require_price) if len(rest) >= 4 else None)
    # game-script variant: the 4-leg ticket plus one game leg that fits the likely scripts and adds value
    if four is not None and cfg.get("game_script_ticket", True):
        top = card["scripts"][0]["script"] if card.get("scripts") else ""
        best = None
        for gl in [l for l in legs if l["kind"] == "game" and l["p"] >= cfg["sgp_leg_floor"] and (l["price"] is not None or not require_price)]:
            s = tk.score(four["legs"] + [gl])
            if s["joint"] < cfg["ticket_min_joint"].get(5, 0):
                continue
            gain = (s["ev"] - four["ev"]) if (s["ev"] is not None and four["ev"] is not None) else None
            if require_price and (gain is None or gain <= 0):
                continue
            key = s["ev"] if s["ev"] is not None else s["joint"]
            if best is None or key > best[0]:
                best = (key, {"legs": four["legs"] + [gl], **s})
        if best:
            finish("game_script", best[1])
        else:
            out["notes"].append("game_script: no game leg qualifies")
    dd = [l for l in legs if l["kind"] == "dd" and l["eligible_player"] and l["p"] >= cfg["sgp_leg_floor"]
          and (l["price"] is not None or not require_price)]
    pub = cfg["dd_publish_min_prob"]
    dd = [l for l in dd if l["p"] >= (pub if l["market"] == "dd" else cfg["td_publish_min_prob"])]
    if dd:
        dd = sorted(dd, key=lambda l: -l["p"])[:cfg["dd_ticket_max_legs"]]
        s = tk.score(dd)
        finish("double_double", {"legs": dd, **s})
    else:
        out["notes"].append("double_double: no bet (no published double-double or triple-double leg clears 70%)")
    out["singles"] = (tk.singles([l for l in legs if l["eligible_player"] and l["p"] < cfg["sgp_leg_floor"]], cfg)
                      if require_price and cfg.get("singles_enabled", True) else [])
    return out


def slip_text(card: dict, built: dict, gate: pd.DataFrame | None) -> str:
    """The printed card: game script first, then tickets in the book's wording, then risk notes."""
    L = [f"=== {card['matchup']}  {card['date']} ===", "GAME SCRIPT"]
    mm, tt = card["margin_home"], card["total"]
    mk = lambda v: "n/a" if v is None else f"{v:+.1f}"
    L.append(f"  Margin (home): ours {mm['ours']:+.1f} | market {mk(mm['market'])} | blend {mm['blend']:+.1f}")
    L.append(f"  Total: ours {tt['ours']:.1f} | market {'n/a' if tt['market'] is None else tt['market']} | blend {tt['blend']:.1f}"
             f"   Pace: {card['pace']['ours']} possessions")
    L.append(f"  Home win {card['win_prob_home']:.0%} | blowout {card['blowout_prob']:.0%} | close game {card['close_prob']:.0%}")
    if mm["market"] is None:
        L.append("  No market line was available: the blend is our number alone.")
    for s in card["scripts"]:
        L.append(f"  {s['probability']:.0%}  {s['script']}")
        L.append(f"        {s['who']}" + (f"  [{s['players']}]" if s["players"] else ""))
    if card["blowout_warning"]:
        L.append("  ** BLOWOUT WARNING: starters' upper rungs are excluded and every leg must clear 70% inside blowout simulations **")
    L.append("TICKETS")
    for t in built["tickets"]:
        price = f"{t['book_price']:+d}" if t["book_price"] is not None else "no price"
        est = " (product of leg prices, not the book's same-game price)" if t.get("price_is_estimate") and t["book_price"] is not None else ""
        ev = f"{t['ev']:+.1%}" if t["ev"] is not None else "n/a"
        L.append(f"  [{t['type']}] joint {t['joint']:.1%} | book {price}{est} | fair {t['fair_price']:+d} | EV {ev}")
        for l in t["legs"]:
            p = f"{l['price']:+.0f}" if l["price"] is not None else "-"
            L.append(f"     {l['label']:<48} model {l['p']:.0%}  book {p}  {l.get('reason', '')}")
    for n in built["notes"]:
        L.append(f"  {n}")
    if built.get("singles"):
        L.append("SINGLES (edge rungs, straight bets only)")
        for s in built["singles"][:10]:
            L.append(f"     {s['label']:<48} model {s['p']:.0%}  book {s['price']:+.0f}  EV {s['ev']:+.1%}  stake {s['kelly_stake']:.2%} of bankroll")
    L.append("RISK NOTES")
    L.append(f"  Blowout probability {card['blowout_prob']:.0%}.")
    if gate is not None and len(gate):
        q = gate[gate.status.isin(["questionable", "doubtful", "unknown"]) & gate.player_id.notna()]
        used = {l.get("team_id") for t in built["tickets"] for l in t["legs"]}
        for r in q.itertuples():
            if r.team_id in used or not built["tickets"]:
                L.append(f"  {r.name} is {r.status}: a change re-runs this game and can change the tickets.")
    return "\n".join(L)
