"""Ticket builder: milestone rungs, the ticket rules, one set of slips per game, then the multi-game slips.

Per game (owner, 24 November 2026): a 4-leg, a 6-leg and an 8-leg slip. Shots, points, assists, goals, hits,
blocks, saves, moneyline, puck line and total all go into one pool and the best legs are combined on one
slip. Every leg is a floor rung (70%+; saves 85%+). Also an anytime goal scorer slip and a game-line closer
when the sim's edge over the listed price clears the bar.

Across games: a 2-game slip and a 3-game slip from the games the model reads best, and one lotto ticket at
+5000 or longer built from longshot rungs. Games are independent, so a multi-game chance is each game's
counted chance multiplied across games; inside a game it is always counted from the simulated games.

Rules applied in the search: one leg per player, at most two points legs from one line, market caps so a
slip is not one market repeated, one side and one total at most, no saves leg with that goalie's own team to
win, the blowout guard, and at most one leg under 65%.
"""
from itertools import combinations

import numpy as np

from common.odds_math import expected_value, fair_american, kelly_stake
from common.tickets import allowed, joint, score
import zlib

from nhl import calibrate, correlation, gates as gates_mod
from nhl.sim import game_sim

LABEL = {"sog": "shots on goal", "pts": "points", "ast": "assists", "hits": "hits", "blk": "blocked shots", "saves": "saves", "goals": "goals"}
PROP_MARKETS = ("sog", "pts", "ast", "hits", "blk")
LATE_TOI = {"sog", "pts", "ast", "goals"}
SIDES = {"ml", "spread"}


def ladders(odds_rows: list, cfg) -> dict:
    """{(market, player_id): [(rung, price)]} from the book's rows, over side only (a milestone is one-sided)."""
    order = {b: i for i, b in enumerate(cfg["sources"].get("odds_books", []))}
    best = {}
    for r in odds_rows:
        pid = r.get("player_id")
        if pid is not None and pid == pid and r["side"] in ("over", "yes"):            # pid == pid: not NaN from the store
            market = "goals" if r["market"] == "atg" else r["market"]       # anytime scorer is "1+ goals"
            k = (market, int(r["player_id"]), int(r["line"] + 0.5))
            rank = order.get(r.get("book"), len(order))
            if k not in best or rank < best[k][0]:
                best[k] = (rank, r["price"], r.get("book"))
    out = {}
    for (market, pid, rung), (_, price, book) in best.items():
        out.setdefault((market, pid), []).append((rung, price, book))
    return out


def game_line_legs(S, gates: dict, odds_rows: list, cfg) -> tuple[list, list]:
    """Moneyline, puck line and total legs: the book's own lines with their prices, and the standard alternates."""
    c = cfg["tickets"]
    h, a = S.home, S.away
    order = {b: i for i, b in enumerate(cfg["sources"].get("odds_books", []))}
    listed = {}
    for r in odds_rows:
        if r["market"] in ("ml", "spread", "total"):
            side = r["player_name"] if r["side"] == "team" else r["side"]
            k = (r["market"], side, float(r["line"]))
            if k not in listed or order.get(r["book"], 99) < order.get(listed[k][1], 99):
                listed[k] = (r["price"], r["book"])
    want = [("ml", t, 0.0) for t in (h, a)]
    want += [("spread", t, float(l)) for t in (h, a) for l in c["paper_game_lines"]["spread"]]
    want += [("total", s, float(l)) for s in ("over", "under") for l in c["paper_game_lines"]["total"]]
    legs, removed = [], []
    for market, side, line in dict.fromkeys(list(listed) + want):
        hits = game_sim.hits_for(S, market, side, line)
        price, book = listed.get((market, side, line), (None, None))
        label = {"ml": f"{side} moneyline", "spread": f"{side} {line:+g} puck line", "total": f"{side.title()} {line:g} goals"}[market]
        leg = {"kind": "game", "market": market, "team": side if market != "total" else None, "player_id": None, "player": None,
               "side": side, "line": line, "rung": None, "price": price, "book": book, "p": float(hits.mean()), "hits": hits, "active": None,
               "rung_verified": price is not None, "label": label, "line_slot": None, "top_line": False, "script": None}
        calibrate.calibrate_leg(leg, cfg.get("calibration_state") or {}, zlib.crc32(f"{S.home}{S.away}{label}".encode()))
        ok, why = gates_mod.leg_passes(leg, gates, {}, cfg)
        if ok:
            ok, why = game_line_allowed(leg, cfg)
        (legs if ok else removed).append(leg if ok else {"label": label, "p": round(leg["p"], 4), "reason": why, "kind": "game", "market": market,
                                                         "side": side, "line": line, "price": price, "book": book, "p_raw": round(leg.get("p_raw", leg["p"]), 4)})
    return legs, removed


def game_line_allowed(leg: dict, cfg) -> tuple[bool, str]:
    """Owner, 28 November 2026, from the graded slates: totals stay off slips until a backtest shows they beat the
    base rate, and a plus puck line needs a higher floor (+1.5 legs ran 64% against a 77% call)."""
    c = cfg["tickets"]
    if leg["market"] == "total" and not c.get("totals_on_slips", True):
        return False, "totals are off slips: in backtest the model's totals did not beat the base rate"
    if leg["market"] == "spread" and leg["line"] > 0:
        need = (c.get("plus_spread_min_prob") or {}).get(float(leg["line"]))
        if need is not None and leg["p"] < need:
            return False, f"+{leg['line']:g} puck line needs {need:.0%} (graded +1.5 legs ran under their call)"
    return True, ""


def matchup_grade(factor: float, cfg) -> str:
    m = cfg["tickets"]["matchup"]
    return "strong" if factor >= m["strong"] else ("weak" if factor <= m["weak"] else "neutral")


def matchup_factors(PS, S, cfg) -> dict:
    """How far tonight's matchup moves each projection from the player's own baseline (his rates on his ice time):
    the opponent's allowance, the rink and the score script for shots, hits and blocks; his team's expected goals
    against the league's for goals, assists and points; the opponent's projected shots against the league's for saves."""
    out = {}
    for m in ("sog", "hits", "blk"):
        for e in PS.expected.get(m, []):
            f = 1.0
            for st in e["steps"]:
                f *= st.get("factor", 1.0)
            out[(m, e["player_id"])] = f
    lg_goals = float(np.mean([S.lam[t]["lam"] for t in (S.home, S.away)]))
    lg_goals = cfg["tickets"]["matchup"].get("league_goals", lg_goals)
    for r in PS.players.itertuples():
        f = S.lam[r.team]["lam"] / lg_goals
        for m in ("pts", "ast", "goals"):
            out[(m, int(r.player_id))] = f
    lg_sog = cfg["tickets"]["matchup"].get("league_sog", 28.5)
    for team in (S.home, S.away):
        opp = S.away if team == S.home else S.home
        out[("saves", team)] = float(S.sog[opp].mean()) / lg_sog
    return out


def build_legs(PS, S, gates: dict, flags: dict, odds_rows: list, summary: dict, cfg) -> tuple[list, list]:
    """Every candidate leg that passes the gates, and the ones removed with the reason."""
    c = cfg["tickets"]
    book = ladders(odds_rows, cfg)
    legs, removed = [], []
    P = PS.players
    fav = summary["favourite"]
    dog = S.away if fav == S.home else S.home

    def add(market, team, pid, name, counts, extra):
        rungs = book.get((market, pid))
        verified = rungs is not None
        if not verified:
            rungs = [(1, None, None)] if market == "goals" else [(r, None, None) for r in c["paper_ladders"].get(market, [])]
        grade = matchup_grade(extra.get("matchup_factor", 1.0), cfg)
        for rung, price, bk in sorted(rungs):
            hits = counts >= rung
            leg = {"kind": "prop", "market": market, "team": team, "player_id": pid, "player": name, "rung": rung, "price": price,
                   "book": bk, "p": float(hits.mean()), "hits": hits, "active": None, "rung_verified": verified, "mean": float(counts.mean()),
                   "label": f"{name} {rung}+ {LABEL[market]}", "matchup": grade, **extra}
            calibrate.calibrate_leg(leg, cfg.get("calibration_state") or {}, zlib.crc32(leg["label"].encode()))
            ok, why = gates_mod.leg_passes(leg, gates, flags, cfg)
            if ok and price is not None and price < c["leg_price_floor"]:
                ok, why = False, f"priced shorter than {c['leg_price_floor']}: adds nothing to a slip's price"
            if ok and summary["blowout_flag"]:
                if market == "saves" and team == dog and c["saves_cap_blowout"]:
                    ok, why = False, "blowout guard: saves on the goalie facing the favourite"
                elif market in LATE_TOI and team == fav and extra.get("top_line"):
                    ok, why = False, "blowout guard: late ice time on the favourite's top line"
            (legs if ok else removed).append(leg if ok else {"label": leg["label"], "p": round(leg["p"], 4), "reason": why})

    mf = matchup_factors(PS, S, cfg)
    for j, r in enumerate(P.itertuples()):
        for m in PROP_MARKETS + ("goals",):
            add(m, r.team, int(r.player_id), r.name, PS.data[m][:, j],
                {"line_slot": r.ev_slot, "top_line": bool(r.top_line), "script": f"shots:{r.team}" if m == "sog" else None,
                 "matchup_factor": mf.get((m, int(r.player_id)), 1.0)})
    for team, g in PS.goalies.items():
        if g.get("player_id") is None:
            continue
        opp = S.away if team == S.home else S.home
        add("saves", team, int(g["player_id"]), g["name"], g["saves"],
            {"line_slot": None, "top_line": False, "script": f"shots:{opp}", "matchup_factor": mf.get(("saves", team), 1.0)})
    gl, gr = game_line_legs(S, gates, odds_rows, cfg)
    return legs + gl, removed + gr


def leg_floor(leg: dict, cfg) -> float:
    c = cfg["tickets"]
    return c.get("floor_prob_by_market", {}).get(leg["market"], c["floor_prob"])


def floor_rungs(legs: list, cfg) -> list:
    """For each player and market the highest rung that still clears the floor (the floor rung), and for game
    lines the listed line when it clears the floor, else the tightest alternate that does."""
    best, strong = {}, {}
    sr = cfg["tickets"]["matchup"]["strong_rung_prob"]
    for l in legs:
        if l.get("kind") != "game" and l.get("matchup") == "weak":
            continue                                                    # a weak matchup stays off the slip
        if l.get("kind") != "game" and l.get("matchup") == "strong" and l["market"] != "goals" and l["p"] >= min(sr, leg_floor(l, cfg)):
            k = (l["market"], l["player_id"])
            if k not in strong or l["rung"] > strong[k]["rung"]:
                strong[k] = l                                           # a strong mismatch may take a higher listed rung
        if l["p"] < leg_floor(l, cfg):
            continue
        if l.get("kind") == "game":
            k = (l["market"], l["side"])
            cur = best.get(k)
            better = cur is None or (l["rung_verified"] and not cur["rung_verified"]) or \
                (l["rung_verified"] == cur["rung_verified"] and l["p"] < cur["p"])        # the tightest line that still clears
            if better:
                best[k] = l
        else:
            k = (l["market"], l["player_id"])
            if k not in best or l["rung"] > best[k]["rung"]:
                best[k] = l
    for k, l in strong.items():
        if k in best and l["rung"] > best[k]["rung"]:                  # only above a floor rung, never in place of one
            best[k] = {**l, "rung_reason": "strong matchup: one rung above the floor"}
    return list(best.values())


def nhl_allowed(combo, cfg) -> bool:
    c = cfg["tickets"]
    if sum(l["p"] < c["sub65_prob"] for l in combo) > c["max_sub65_legs"]:
        return False
    per_line, sides, totals, saves_teams, side_teams = {}, 0, 0, set(), set()
    for l in combo:
        if l["market"] in ("pts", "ast") and l.get("line_slot"):
            k = (l["team"], l["line_slot"])
            per_line[k] = per_line.get(k, 0) + 1
        if l["market"] in SIDES:
            sides += 1; side_teams.add(l["team"])
        elif l["market"] == "total":
            totals += 1
        elif l["market"] == "saves":
            saves_teams.add(l["team"])
    if sides > 1 or totals > 1 or sides + totals > c.get("max_game_line_legs", 2):
        return False
    if saves_teams & side_teams:                                        # a goalie's saves over and his own team to win pull apart
        return False
    return not per_line or max(per_line.values()) <= c["max_legs_same_line_points"]


def best_sgp(pool: list, size: int, cfg, floor_joint: float | None = None, diag: dict | None = None, keep: list | None = None,
             need: dict | None = None) -> dict | None:
    """The highest joint chance (ticket_rank "joint"); "ev" ranks by value against the price and is not used."""
    c = cfg["tickets"]
    # Odds never make a pick (owner, 25 November 2026): with ticket_rank "joint" the pool and the slip are chosen by
    # the model's chance alone; the price only confirms the rung is listed and says what the slip pays.
    priced = all(l.get("price") is not None for l in pool) and bool(pool) and c.get("ticket_rank", "joint") == "ev"
    rank = (lambda l: -(l["p"] * (1 + l["price"] / 100 if l["price"] > 0 else 1 + 100 / -l["price"]))) if priced else (lambda l: -l["p"])
    cap = c.get("max_legs_per_market", {})
    ranked, seen = [], {}
    for l in sorted(pool, key=rank):                                    # the pool is filled market by market, so every market gets a look
        if seen.get(l["market"], 0) < cap.get(l["market"], 4) + 2:
            ranked.append(l); seen[l["market"]] = seen.get(l["market"], 0) + 1
    pool = ranked[:c.get("sgp_candidate_pool_by_size", {}).get(size, c["sgp_candidate_pool"])]
    pool += [l for l in (keep or []) if l not in pool]                 # legs the search always looks at (an SGP's scorers)
    floor_joint = c["ticket_min_joint"].get(size, 0.0) if floor_joint is None else floor_joint
    rule = {**c, "max_legs_per_market": {**cap, **c.get("max_legs_per_market_by_size", {}).get(size, {})}, "max_legs_per_market_by_size": {}}
    stack = np.array([l["hits"] for l in pool]) if pool else np.zeros((0, 0), bool)
    best, key, short = None, None, None
    for idx in combinations(range(len(pool)), size):
        combo = [pool[i] for i in idx]
        if need and any(sum(l["market"] == m for l in combo) < n for m, n in need.items()):
            continue                                                    # `need`: a market the slip must carry (points, 14 December 2026)
        if not allowed(combo, rule, False, size) or not nhl_allowed(combo, cfg):
            continue
        j = float(stack[list(idx)].all(0).mean())
        if diag is not None:
            diag["fit"] = diag.get("fit", 0) + 1
            diag["top"] = max(diag.get("top", 0.0), j)
        if j < floor_joint:
            continue
        if not pays_minimum(combo, cfg):                               # the price keeps the slip in range; it picks no leg
            if short is None or j > short["joint"]:
                short = {"legs": combo, "joint": j}
            continue
        k = score(combo)["ev"] if priced else j
        if key is None or k > key:
            best, key = {"legs": combo, "joint": j}, k
    if best is None and short is not None:
        return {"legs": short["legs"], "joint": short["joint"], "short": True}     # for the note: the best that fell short
    return best


def leg_out(l: dict) -> dict:
    return {"label": l["label"], "kind": l.get("kind", "prop"), "market": l["market"], "team": l.get("team"), "player": l.get("player"),
            "player_id": l.get("player_id"), "rung": l.get("rung"), "side": l.get("side"), "line": l.get("line"), "prob": round(l["p"], 4),
            "prob_raw": round(l.get("p_raw", l["p"]), 4), "cal_shift": l.get("cal_shift", 0.0),
            "price": l.get("price"), "book": l.get("book"), "matchup": l.get("matchup"), "rung_reason": l.get("rung_reason"),
            "fair_price": fair_american(l["p"]), "rung_verified": bool(l.get("rung_verified", True)),
            "why": l.get("why", []), "game": l.get("game"), "game_id": l.get("game_id"), **({"fill": True} if l.get("fill") else {})}


def legs_price(prices: list) -> int | None:
    """The slip's price from the book's own leg prices, multiplied (the book's same-game price will differ)."""
    if not prices or any(p is None for p in prices):
        return None
    d = 1.0
    for p in prices:
        d *= 1 + p / 100 if p > 0 else 1 + 100 / -p
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def min_price(legs: list, cfg) -> int | None:
    """The shortest listed price a slip may pay (owner, 4 December 2026, through the master session: "minimum +100 odds").
    A slip with two or more legs in one game needs `min_slip_price_same_game`, because an app prices same-game legs
    together and shows a shorter price than the legs multiplied; any other slip needs `min_slip_price`. None: no minimum."""
    c = cfg["tickets"]
    if c.get("min_slip_price") is None:
        return None
    per_game = {}
    for l in legs:
        per_game[l.get("game_id")] = per_game.get(l.get("game_id"), 0) + 1
    same = any(n >= 2 for n in per_game.values())
    return c.get("min_slip_price_same_game", c["min_slip_price"]) if same else c["min_slip_price"]


def pays_minimum(legs: list, cfg) -> bool:
    """True when the legs' listed prices multiplied reach the slip's minimum. The price never picks a leg: it only keeps a
    slip in its range. A slip with an unlisted leg has no price, so it cannot show that it reaches the minimum."""
    need = min_price(legs, cfg)
    if need is None:
        return True
    got = legs_price([l.get("price") for l in legs])
    return got is not None and got >= need


def short_note(t: dict, cfg) -> str:
    need = min_price(t["legs"], cfg)
    got = t.get("book_price")
    return (f"no {t['title'].lower()}: the most likely one pays {('+' if got and got > 0 else '') + str(got) if got is not None else 'no listed price'} "
            f"({t['chance']:.1%}), under the +{need} a slip needs today")


def _ticket(kind, title, legs, cfg, extra=None) -> dict:
    j = joint(legs)
    prices = [l.get("price") for l in legs]
    return {"kind": kind, "title": title, "legs": [leg_out(l) for l in legs], "chance": round(j, 4), "miss": round(1 - j, 4),
            "fair_price": fair_american(j), "lift": round(correlation.lift(legs), 3) if len(legs) > 1 else 1.0,
            "pairs": correlation.pair_table(legs) if 1 < len(legs) <= 6 else [],
            "markets": sorted({l["market"] for l in legs}), "book_price": legs_price(prices),
            "priced": all(p is not None for p in prices), "rungs_verified": all(l.get("rung_verified", True) for l in legs), **(extra or {})}


def moneyline_read(legs: list, removed: list, gates: dict, cfg) -> dict | None:
    """The game's moneyline (owner, 1 December 2026): the side the model itself gives the higher win chance, its chance, the
    price a book lists for it, and whether it is issued as a pick. A pick needs `tickets.moneyline_min_prob`, a listed
    price and both starting goalies confirmed. Odds never choose the side: the price only says what it pays.
    Every game gets this read for the site's moneyline board, pick or not."""
    rows = [l for l in legs + removed if l.get("kind") == "game" and l.get("market") == "ml"]
    if not rows:
        return None
    best = max(rows, key=lambda l: l["p"])
    bar = cfg["tickets"]["moneyline_min_prob"]
    if best.get("price") is None:
        status = "no listed price"
    elif best["p"] < bar:
        status = f"under the {bar:.0%} a moneyline pick needs"
    elif not gates["goalies_ok"]:
        status = "withheld until both starting goalies are confirmed"
    else:
        status = "pick"
    return {"side": best["side"], "p": round(float(best["p"]), 4), "p_raw": round(float(best.get("p_raw", best["p"])), 4),
            "price": best.get("price"), "book": best.get("book"), "pick": status == "pick", "status": status}


def missing_reason(size: int, pool: list, diag: dict, gates: dict, cfg) -> str:
    """The one reason a size is not built (master session, 4 December 2026, for the owner): too few floor rungs, the
    slip rules leaving no combination, or the most likely combination under the joint floor."""
    c = cfg["tickets"]
    counts = {}
    for l in pool:
        counts[l["market"]] = counts.get(l["market"], 0) + 1
    listed = ", ".join(f"{n} {m}" for m, n in sorted(counts.items(), key=lambda x: -x[1])) or "none"
    held = "" if gates.get("goalies_ok", True) or cfg["gates"].get("preview") else "; a starting goalie is not confirmed, so saves, goal, point and game-line legs wait for him"
    if len(pool) < size:
        return f"no {size}-leg slip: only {len(pool)} floor rungs at a listed price ({listed}){held}"
    if not diag.get("fit"):
        cap = {**c.get("max_legs_per_market", {}), **c.get("max_legs_per_market_by_size", {}).get(size, {})}
        return (f"no {size}-leg slip: the {len(pool)} floor rungs ({listed}) make no {size} that fits the slip rules "
                f"(at most {cap.get('sog', '-')} shots legs, {c['max_legs_same_script']} on one team's shot script, one leg a player){held}")
    floor = c["ticket_min_joint"].get(size, 0)
    return (f"no {size}-leg slip: the most likely {size} that fits the slip rules is {diag['top']:.1%}, "
            f"under the {floor:.0%} joint floor{held}")


def stopped(kind: str, cfg) -> bool:
    """Owner, 21 December 2026: "Yes switch NFL and NHL to the trimmed card". A slip type listed under
    `tickets.trimmed_card.stopped` is not issued unless the owner asks for it by name. A scorer slip's kind carries its
    players (sc3-…), so the kind is read up to its first dash."""
    return kind.split("-")[0] in set((cfg["tickets"].get("trimmed_card") or {}).get("stopped") or [])


def issuable(ticket: dict, cfg) -> bool:
    """Owner, 1 December 2026: no slip the model gives less than `tickets.min_chance` is issued, except the day's one
    lotto ticket, which is a longshot by design and labelled as one."""
    return ticket["kind"] == "lotto" or ticket["chance"] >= cfg["tickets"].get("min_chance", 0.0)


def build(PS, S, gates: dict, flags: dict, odds_rows: list, summary: dict, game_lines: list, cfg, explain=None) -> dict:
    """All of one game's slips, what was removed and why, and the legs the multi-game slips draw on.
    `explain(leg)` returns the reasons for a leg; it is called only for legs that make a slip or the pool."""
    c = cfg["tickets"]
    legs, removed = build_legs(PS, S, gates, flags, odds_rows, summary, cfg)
    pool = floor_rungs(legs, cfg)
    if explain:
        for l in pool:
            l["why"] = explain(l)
    out = {"tickets": [], "removed": removed, "pool": [leg_out(l) for l in sorted(pool, key=lambda l: -l["p"])], "legs": legs}
    # owner, 4 December 2026: the SGP's markets are goal scorer, assists, points, shots on goal, hits and blocked shots
    markets = set(c.get("sgp_markets") or [])
    sgp_pool = [l for l in pool if not markets or l["market"] in markets]
    scorers_sgp = []
    if "goals" in markets:
        sgp_pool = [l for l in sgp_pool if l["market"] != "goals"]
        scorers_sgp = sorted([{**l, "label": f"{l['player']} anytime goal scorer", "why": explain(l) if explain else []}
                              for l in legs if l["market"] == "goals" and l["rung"] == 1 and l.get("matchup") != "weak"
                              and l["p"] >= c["atg_min_prob"] and l.get("price") is not None],
                             key=lambda l: -l["p"])[:c.get("sgp_scorer_candidates", 3)]
    sgp_cfg = {**cfg, "tickets": {**c, "max_legs_per_market": {**c.get("max_legs_per_market", {}), "goals": c.get("sgp_max_scorers", 1)}}}
    if markets and not any(l["market"] in ("hits", "blk") and l.get("price") is not None for l in legs):
        out.setdefault("notes", []).append("hits and blocked shots: no feed book lists a rung tonight, so neither can go on a slip")
    # owner, 14 December 2026: "we need to start adding player points to our NHL Sgps". Each size is the most likely set
    # with `sgp_min_points` point legs: at the leg floor it is a standing slip; with a 1+ point leg between the points bar
    # and the floor it says so and is still a standing slip (owner, 14 December: "Count 60% as standing"); with neither, the size keeps the slip the rules build without one.
    pts_ok = [l for l in legs if l.get("kind") == "prop" and l["market"] == "pts" and l["rung"] == 1 and l.get("price") is not None
              and l.get("rung_verified") and l.get("matchup") != "weak"]
    pts_floor = [l for l in sgp_pool if l["market"] == "pts"]
    pts_bar = sorted([{**l, "why": explain(l) if explain else []} for l in pts_ok
                      if c["multi"]["points_min_prob"] <= l["p"] < leg_floor(l, cfg) and not any(f["player_id"] == l["player_id"] for f in pts_floor)],
                     key=lambda l: -l["p"])[:c.get("sgp_points_candidates", 4)]
    for size in c["sizes"]:
        if stopped(f"sgp{size}", cfg):                                 # the trimmed card (owner, 21 December 2026)
            continue
        diag = {}
        want = (c.get("sgp_min_points") or {}).get(size, 0)
        t = None
        if want and "pts" in markets:
            t = best_sgp(sgp_pool, size, sgp_cfg, keep=scorers_sgp + pts_floor, need={"pts": want})
            if t and not t.get("short"):
                out["tickets"].append(_ticket(f"sgp{size}", f"{size}-leg slip", t["legs"], cfg))
                continue
            # only the point legs the rule asks for may sit at the bar: each set of `want` bar legs is tried on its own
            tries = [best_sgp(sgp_pool, size, sgp_cfg, keep=scorers_sgp + pts_floor + list(bar), need={"pts": want})
                     for n in range(1, want + 1) for bar in combinations(pts_bar, n)]
            t = max([x for x in tries if x and not x.get("short")], key=lambda x: x["joint"], default=None)
            if t and not t.get("short"):
                low = [l for l in t["legs"] if l["market"] == "pts" and l["p"] < leg_floor(l, cfg)]
                # owner, 14 December 2026: "Count 60% as standing". A standing-rule slip; the line is information.
                note = ("Points on every same-game slip (owner's rule of 14 December 2026): "
                        + "; ".join(f"{l['label']} ({l['p']:.0%}) is at the {c['multi']['points_min_prob']:.0%} points bar, "
                                    f"not the {leg_floor(l, cfg):.0%} leg floor" for l in low) + ". A standing-rule slip.")
                out["tickets"].append(_ticket(f"sgp{size}", f"{size}-leg slip", t["legs"], cfg, {"note": note}))
                continue
            top = max(pts_ok, key=lambda l: l["p"], default=None)
            why = ("no listed 1+ point leg has a matchup that is not weak" if top is None else
                   f"the likeliest listed 1+ point leg is {top['label']} at {top['p']:.0%}, under the {c['multi']['points_min_prob']:.0%} a point leg needs"
                   if top["p"] < c["multi"]["points_min_prob"] else
                   f"no {size}-leg set with {top['label']} ({top['p']:.0%}) or another point leg fits the slip rules and the size's joint floor")
            pts_note = f"{size}-leg slip has no points leg: {why}"
        t = best_sgp(sgp_pool, size, sgp_cfg, diag=diag, keep=scorers_sgp)
        if want and "pts" in markets and t and not t.get("short"):
            out.setdefault("notes", []).append(pts_note)
        if t and t.get("short"):
            out.setdefault("notes", []).append(short_note(_ticket(f"sgp{size}", f"{size}-leg slip", t["legs"], cfg), cfg))
        elif t:
            out["tickets"].append(_ticket(f"sgp{size}", f"{size}-leg slip", t["legs"], cfg))
        else:
            out.setdefault("notes", []).append(missing_reason(size, sgp_pool + scorers_sgp, diag, gates, cfg))
    nomin = {**cfg, "tickets": {**c, "min_slip_price": None}}       # a part of a multi-game slip: the whole slip is checked
    trio = best_sgp(pool, c["multi"]["legs_per_game"], nomin, floor_joint=0.0)
    out["multi_part"] = trio
    # ordered by the model's chance alone, weak matchups left out (odds never pick a scorer)
    goals = [l for l in legs if l["market"] == "goals" and l["rung"] == 1 and l.get("matchup") != "weak"]
    scorers = sorted([l for l in goals if l["p"] >= c["atg_min_prob"]], key=lambda l: -l["p"]) or sorted(goals, key=lambda l: -l["p"])
    if scorers and not stopped("atg", cfg):
        pick = [{**l, "label": f"{l['player']} anytime goal scorer", "why": explain(l) if explain else []} for l in scorers[:c["atg_legs"]]]
        out["tickets"].append(_ticket("atg", "Anytime goal scorer", pick, cfg))
    # Odds never make a pick (owner, 25 November 2026): the closer is the listed side or total the model itself rates most
    # likely, if that clears the bar. The book's line only confirms the line exists and says what it pays.
    listed = [l for l in legs if l.get("kind") == "game" and l.get("rung_verified") and l["market"] in c["closer_markets"]
              and (l["market"] == "ml" or abs(l["line"]) in c["closer_spreads"])]
    closers = sorted([l for l in listed if l["p"] >= c["closer_min_prob"]], key=lambda l: -l["p"])
    if closers and gates["goalies_ok"]:
        leg = {**closers[0], "why": explain(closers[0]) if explain else []}
        out["tickets"].append(_ticket("closer", "Game-line closer", [leg], cfg, {"book": leg.get("book")}))
    elif closers:
        out.setdefault("notes", []).append("game-line closer withheld: starting goalie not confirmed")
    # Moneyline pick (owner, 1 December 2026): the side the model gives the higher win chance, as a single, when it clears
    # the bar, a book lists it and both goalies are confirmed. The read itself goes on the board for every game.
    out["moneyline"] = moneyline_read(legs, removed, gates, cfg)
    if cfg["tickets"].get("game_line_picks"):                      # owner, 5 December 2026: the game-lines Algo Pick
        out["line_pick"] = line_pick(line_candidates(S, legs, removed, cfg), cfg)
    if out["moneyline"] and out["moneyline"]["pick"]:
        side = next(l for l in legs if l.get("kind") == "game" and l["market"] == "ml" and l["side"] == out["moneyline"]["side"])
        leg = {**side, "why": explain(side) if explain else []}
        out["tickets"].append(_ticket("ml", "Moneyline", [leg], cfg, {"book": leg.get("book")}))
    elif out["moneyline"] and "withheld" in out["moneyline"]["status"]:
        out.setdefault("notes", []).append(f"moneyline pick ({out['moneyline']['side']}, {out['moneyline']['p']:.0%}) {out['moneyline']['status']}")
    for t in [t for t in out["tickets"] if not pays_minimum(t["legs"], cfg)]:
        out["tickets"].remove(t)
        out.setdefault("notes", []).append(short_note(t, cfg))
    for t in [t for t in out["tickets"] if not issuable(t, cfg)]:
        out["tickets"].remove(t)
        out.setdefault("notes", []).append(f"no {t['title'].lower()}: the model gives it {t['chance']:.1%}, "
                                           f"under the {c.get('min_chance', 0):.0%} a slip needs")
    return out


# ------------------------------------------------------------------ across games
def _multi_ticket(kind: str, title: str, parts: list, extra=None) -> dict:
    """parts: [(game dict, legs)]. Chance = each game's counted chance, multiplied across the (independent) games."""
    chance, legs = 1.0, []
    for game, ls in parts:
        chance *= joint(ls)
        legs += [{**leg_out(l), "game": game["label"], "game_id": game["game_id"]} for l in ls]
    return {"kind": kind, "title": title, "legs": legs, "chance": round(chance, 5), "miss": round(1 - chance, 5),
            "fair_price": fair_american(chance), "book_price": legs_price([l["price"] for l in legs]), "games": [g["label"] for g, _ in parts], "game_ids": [g["game_id"] for g, _ in parts],
            "markets": sorted({l["market"] for l in legs}), "priced": all(l["price"] is not None for l in legs),
            "rungs_verified": all(l["rung_verified"] for l in legs), "lift": 1.0, **(extra or {})}


def multi_game(games: list, cfg) -> list:
    """The 2-game and 3-game slips: the games whose best three-leg combination the model rates highest.
    games: [{"game_id", "label", "multi_part", "gates_ok"}]. A game that failed a gate is not used."""
    c = cfg["tickets"]["multi"]
    ranked = sorted([g for g in games if g.get("multi_part") and g.get("gates_ok")], key=lambda g: -g["multi_part"]["joint"])
    out = []
    for n in c["games"]:
        if len(ranked) >= n:
            # the highest-chance set of games whose joined slip reaches the day's minimum price, if one is set
            best = None
            for sel in combinations(ranked, n):
                parts = [(g, g["multi_part"]["legs"]) for g in sel]
                t = _multi_ticket(f"multi{n}", f"{n}-game slip", parts,
                                  {"how_chosen": f"the {n} games whose best {c['legs_per_game']}-leg combination has the highest counted chance"
                                                 + (" among sets that reach the day's minimum price" if cfg["tickets"].get("min_slip_price") is not None else "")})
                if pays_minimum(t["legs"], cfg) and (best is None or t["chance"] > best["chance"]):
                    best = t
            if best is None:                                              # the slate's price check gives the note
                best = _multi_ticket(f"multi{n}", f"{n}-game slip", [(g, g["multi_part"]["legs"]) for g in ranked[:n]], {})
            if issuable(best, cfg):
                out.append(best)
    return out


SCORER_WORDS = {1: "single", 2: "double", 3: "triple", 4: "quadruple"}


def player_parlays(games: list, cfg) -> list:
    """Owner, 1 December 2026: a points & assists single, double, triple and quadruple. One player per game, so the
    games are independent; players are ordered by the model's chance alone: each game's most likely listed 1+ point or
    1+ assist leg at `multi.points_min_prob`. Weak matchups stay off; the price only has to be listed and no shorter
    than the leg price floor. (The anytime-scorer single to quadruple that was built here is `scorer_props` since
    2 December.)"""
    c, m = cfg["tickets"], cfg["tickets"]["multi"]
    out, best = [], []
    for g in games:
        if not g.get("gates_ok"):
            continue
        cands = [l for l in g["legs"] if l["market"] in ("pts", "ast") and l.get("rung") == 1 and l.get("matchup") != "weak" and l["p"] >= m["points_min_prob"]
                 and (l.get("price") is not None or not cfg["gates"].get("require_book_rung"))
                 and (l.get("price") is None or l["price"] >= c.get("leg_price_floor", -1e9))]
        if cands:
            best.append((g, sorted(cands, key=lambda l: -l["p"])[:4]))
    best.sort(key=lambda x: -x[1][0]["p"])
    for n, word in SCORER_WORDS.items():
        if len(best) >= n:
            # one leg a game, by the model's chance alone; with a minimum price set, the most likely set that reaches it
            pick = [(g, ls[0]) for g, ls in best[:n]]
            if not pays_minimum([{**l, "game_id": g["game_id"]} for g, l in pick], cfg):
                top = None
                for sel in combinations(best[:8], n):
                    for legs in __import__("itertools").product(*[ls for _, ls in sel]):
                        trial = [(g, l) for (g, _), l in zip(sel, legs)]
                        if not pays_minimum([{**l, "game_id": g["game_id"]} for g, l in trial], cfg):
                            continue
                        ch = float(np.prod([l["p"] for _, l in trial]))
                        if top is None or ch > top[0]:
                            top = (ch, trial)
                pick = top[1] if top else pick
            t = _multi_ticket(f"ptsx{n}", f"Points & assists {word}", [(g, [l]) for g, l in pick],
                              {"how_chosen": f"the {n} most likely 1+ point or 1+ assist legs on the board, one per game, by the model's chance alone"
                                             + (" among sets that reach the day's minimum price" if cfg["tickets"].get("min_slip_price") is not None else "")})
            if issuable(t, cfg):
                out.append(t)
    return out


def scorer_props(games: list, cfg) -> tuple[list, list]:
    """Owner, 2 December 2026: "Any Time Goal Scorer Props for NHL: singles doubles triples quadruples."

    The board's most likely listed anytime goal scorers as singles, doubles, triples and quadruples: several of each,
    most likely first (`scorer_props.counts`). Every scorer clears `atg_min_prob`, is not a weak matchup and has a listed
    price no shorter than the leg price floor. A set is different players; up to `max_legs_per_game` may share a game,
    and those are counted together from that game's simulations before the games are multiplied. Sets are ranked by the
    model's chance alone.

    Sets on confirmed games come first. A game flagged `early` (goalies or lines not confirmed) only fills what is left
    of a size, and a slip that uses one says so (`includes_early`).

    The chance bar: a single or double under `min_chance` is not issued. A scorer goes in about one game in three, so
    triples and quadruples sit under the bar; the owner asked for them all the same (2 December: "yes show the triples
    and quadruples as longshots"), so a size in `scorer_props.shown_under_bar` is issued under the bar too, each slip
    labelled a longshot. These do not use the day's one labelled-longshot place. Returns (slips, notes on each size)."""
    from itertools import combinations
    c, a = cfg["tickets"], cfg["tickets"].get("scorer_props") or {}
    counts = {int(k): int(v) for k, v in (a.get("counts") or {}).items()}
    if not counts:
        return [], []
    per_game, width, bar = a.get("max_legs_per_game", 3), a.get("pool", 8), c.get("min_chance", 0.0)
    shown = set(a.get("shown_under_bar") or [])
    shared = {int(k): int(v) for k, v in (a.get("max_shared") or {}).items()}
    firm, soft = scorer_candidates(games, cfg)
    cands = firm[:width] + soft[:width]
    cache = {}

    def chance(combo):                                         # games multiply; one game's scorers are counted together
        out = 1.0
        by = {}
        for g, l in combo:
            by.setdefault(g["game_id"], []).append(l)
        for gid, ls in by.items():
            if len(ls) == 1:
                out *= ls[0]["p"]
            else:
                key = (gid,) + tuple(sorted(l["player_id"] for l in ls))
                if key not in cache:
                    cache[key] = joint(ls)
                out *= cache[key]
        return out

    out, notes, short_of = [], [], {}
    for k in sorted(counts):
        word, ranked = SCORER_WORDS.get(k, f"{k}-leg"), []
        for combo in combinations(cands, k):
            n_game = {}
            for g, _ in combo:
                n_game[g["game_id"]] = n_game.get(g["game_id"], 0) + 1
            if max(n_game.values()) > per_game:
                continue
            ranked.append((any(g.get("early") for g, _ in combo), -chance(combo), combo))
        ranked.sort(key=lambda x: (x[0], x[1]))                   # confirmed games first, then the model's chance
        how = ("the board's most likely listed anytime goal scorers" if k == 1 else
               f"the most likely sets of {k} listed anytime goal scorers; scorers in one game are counted together from its simulations")
        if k > 1 and shared:
            how += (f". After the most likely set, each later {word} shares at most {shared.get(k, k)} "
                    f"player{'s' if shared.get(k, k) != 1 else ''} with the ones before it, so the slips spread over more of the scorers who clear")

        def ticket(combo):
            by_game = {}
            for g, l in combo:
                by_game.setdefault(g["game_id"], (g, []))[1].append(l)
            ids = "-".join(str(x) for x in sorted(l["player_id"] for _, l in combo))
            t = _multi_ticket(f"sc{k}-{ids}", f"Anytime scorer {word}", list(by_game.values()),
                              {"how_chosen": f"{how}, by the model's chance alone", "size": k})
            early = sorted({g["label"] for g, _ in combo if g.get("early")})
            return {**t, "includes_early": early} if early else t

        # the most likely set first; then, by chance, sets that share no player with those taken, then at most
        # `max_shared` (owner, 5 December 2026: "you essentially chose the same players ... go deeper")
        take, seen = [], []
        for limit in ([0, shared[k]] if k in shared else [k]):
            for _, neg, combo in ranked:
                if len(take) >= counts[k]:
                    break
                if -neg < bar and k not in shown:
                    continue
                ids = {l["player_id"] for _, l in combo}
                if ids in seen or (take and any(len(ids & s_) > limit for s_ in seen)):
                    continue
                t = ticket(combo)
                if not pays_minimum(t["legs"], cfg):
                    short_of[k] = max(short_of.get(k, t), t, key=lambda x: x["chance"])
                    continue
                take.append(t)
                seen.append(ids)
        if not take and k in short_of:
            notes.append(short_note(short_of[k], cfg)[0].upper() + short_note(short_of[k], cfg)[1:] + ".")
            continue
        if not ranked:
            notes.append(f"No anytime scorer {word}: fewer than {k} scorers clear {c['atg_min_prob']:.0%} at a listed price tonight"
                         + (f", with at most {per_game} from one game." if k > 1 else "."))
            continue
        take.sort(key=lambda t: (bool(t.get("includes_early")), -t["chance"]))
        long = [t for t in take if t["chance"] < bar]
        out += [{**t, "title": f"{t['title']} · longshot", "longshot": True} if t["chance"] < bar else t for t in take]
        if long:
            top = max(t["chance"] for t in long)
            notes.append(f"{'Every' if len(long) == len(take) else 'Some'} anytime scorer {word} tonight is under the {bar:.0%} a slip needs "
                         f"(the most likely of those is {top:.1%}): each is shown labelled as a longshot.")
        elif not take:
            notes.append(f"No anytime scorer {word}: the most likely one is {-ranked[0][1]:.1%}, under the {bar:.0%} a slip needs.")
    return out, notes


def scorer_candidates(games: list, cfg) -> tuple[list, list]:
    """Every listed anytime goal scorer who clears `atg_min_prob` with no weak matchup, one leg a player, most likely
    first: (confirmed games, early games)."""
    c = cfg["tickets"]
    firm, soft = [], []
    for g in games:
        if not g.get("gates_ok"):
            continue
        best = {}                                                 # one anytime-scorer leg a player
        for l in g["legs"]:
            if (l["market"] == "goals" and l.get("rung") == 1 and l.get("matchup") != "weak" and l["p"] >= c["atg_min_prob"]
                    and (l.get("price") is not None or not cfg["gates"].get("require_book_rung"))
                    and (l.get("price") is None or l["price"] >= c.get("leg_price_floor", -1e9))
                    and l["p"] > best.get(l["player_id"], {"p": 0.0})["p"]):
                best[l["player_id"]] = l
        (soft if g.get("early") else firm).extend((g, {**l, "label": f"{l['player']} anytime goal scorer"}) for l in best.values())
    return sorted(firm, key=lambda x: -x[1]["p"]), sorted(soft, key=lambda x: -x[1]["p"])


def scorer_board(games: list, cfg) -> list:
    """Owner, 5 December 2026: the whole board of scorers who clear, each with his chance and listed price."""
    firm, soft = scorer_candidates(games, cfg)
    return [{"player": l["player"], "team": l.get("team"), "game": g["label"], "game_id": g["game_id"], "prob": round(l["p"], 4),
             "prob_raw": round(l.get("p_raw", l["p"]), 4), "price": l.get("price"), "book": l.get("book"), "matchup": l.get("matchup"),
             "early": bool(g.get("early"))} for g, l in sorted(firm + soft, key=lambda x: -x[1]["p"])]


def scorer_every_game(games: list, cfg) -> tuple[dict | None, list]:
    """Owner, 2 December 2026: "between all NHL games do a multi game Anytime Goal Scorer."

    One slip with one anytime goal scorer from every game that has not started: each game's most likely listed scorer,
    by the model's chance alone, never a weak matchup, at a listed price no shorter than the leg price floor. A game
    with no scorer at `atg_min_prob` still gives its most likely listed scorer, as its own anytime-scorer slip does,
    and the notes say so; a game that lists no usable scorer is left out and the notes say that too. Different games,
    so the chances are multiplied.

    Under the chance bar it is issued only when it is a size the owner allows under it (`scorer_props.shown_under_bar`:
    triples and quadruples), labelled a longshot. Returns (slip or None, notes); the slip carries its own notes."""
    c, a = cfg["tickets"], cfg["tickets"].get("scorer_props") or {}
    if not a.get("every_game"):
        return None, []
    bar, shown = c.get("min_chance", 0.0), set(a.get("shown_under_bar") or [])
    parts, notes, low, none = [], [], [], []
    for g in games:
        if not g.get("gates_ok"):
            continue
        cands = [l for l in g["legs"] if l["market"] == "goals" and l.get("rung") == 1 and l.get("matchup") != "weak"
                 and (l.get("price") is not None or not cfg["gates"].get("require_book_rung"))
                 and (l.get("price") is None or l["price"] >= c.get("leg_price_floor", -1e9))]
        if not cands:
            none.append(g["label"])
            continue
        l = max(cands, key=lambda l: l["p"])
        if l["p"] < c["atg_min_prob"]:
            low.append(f"{g['label']} ({l['player']}, {l['p']:.1%})")
        parts.append((g, [{**l, "label": f"{l['player']} anytime goal scorer"}]))
    if none:
        notes.append(f"Every-game anytime scorer slip: {', '.join(none)} lists no anytime scorer it can use, so that game is not covered.")
    if len(parts) < 2:
        notes.append("No every-game anytime scorer slip: fewer than two games that have not started list a scorer it can use.")
        return None, notes
    how = "one anytime goal scorer from every game that has not started: each game's most likely listed scorer, by the model's chance alone"
    if low:
        under = f"no listed scorer clears {c['atg_min_prob']:.0%} in {'; '.join(low)}, so that game's most likely listed scorer is used"
        how += f". Tonight {under}"
        notes.append(f"Every-game anytime scorer slip: {under}.")
    t = _multi_ticket("scall", "Anytime scorer · every game", parts, {"how_chosen": how, "size": len(parts)})
    early = sorted(g["label"] for g, _ in parts if g.get("early"))
    if early:
        t["includes_early"] = early
    if t["chance"] < bar:
        if len(parts) not in shown:
            notes.append(f"No every-game anytime scorer slip: with {len(parts)} games it is {t['chance']:.2%}, under the {bar:.0%} a slip needs, and only scorer triples and quadruples are shown under it.")
            return None, notes
        notes.append(f"The every-game anytime scorer slip is {t['chance']:.1%}, under the {bar:.0%} a slip needs: it is shown labelled as a longshot.")
        t = {**t, "title": f"{t['title']} · longshot", "longshot": True}
    t["notes"] = list(notes)                                   # carried on the slip: the slate still says them once it is locked
    return t, notes


def anytime_props(games: list, cfg, longshot: bool = False) -> tuple[list, list]:
    """Owner, 2 December 2026: "a 2 leg 3leg 4 leg 5 leg 6 leg considering Anytime Goal Scorer consider points or
    assists" (the site's "Anytime Props" tab). Two ladders of 2 to 6 legs:

      anyx2 .. anyx6   every slip carries at least one anytime goal scorer; the other legs are anytime scorers, 1+ point
                       or 1+ assist legs, whichever the model rates highest
      pax2 .. pax6     1+ point and 1+ assist legs only

    Each is the highest-chance set of different players. Unlike the single-to-quadruple above, several players may come
    from one game (a three-game night has no other way to six legs), so a game's legs are counted together from its own
    simulations and the games are then multiplied. Every leg clears the same bars as the single-to-quadruple: a scorer
    `atg_min_prob`, a point or assist leg `multi.points_min_prob`, weak matchups off, a listed price no shorter than the
    leg price floor. Chosen by the model's chance alone. Returns (slips, why a size was not issued).
    `longshot`: the day has no lotto ticket, so the first anytime props size under the chance bar is issued as the
    day's one labelled longshot (the 5% rule's one exception a day)."""
    from itertools import combinations
    c, m, a = cfg["tickets"], cfg["tickets"]["multi"], cfg["tickets"].get("anytime_props") or {}
    sizes, per_game, width = a.get("sizes", []), a.get("max_legs_per_game", 3), a.get("pool_per_game", 10)
    if not sizes:
        return [], []

    def listed(l):
        return ((l.get("price") is not None or not cfg["gates"].get("require_book_rung"))
                and (l.get("price") is None or l["price"] >= c.get("leg_price_floor", -1e9)))

    # per game: the best set of k legs, with and without a scorer among them
    tables = {"any": [], "pa": []}
    for g in games:
        if not g.get("gates_ok"):
            continue
        ok = [l for l in g["legs"] if l.get("rung") == 1 and l.get("matchup") != "weak" and listed(l)]
        scorers = [{**l, "label": f"{l['player']} anytime goal scorer", "_scorer": True} for l in ok
                   if l["market"] == "goals" and l["p"] >= c["atg_min_prob"]]
        points = [{**l, "_scorer": False} for l in ok if l["market"] in ("pts", "ast") and l["p"] >= m["points_min_prob"]]
        shots = []
        if a.get("shots_legs"):                                   # owner, 4 December: a player's shots floor rung, too
            floor = {}
            for l in g["legs"]:
                if (l["market"] == "sog" and l.get("matchup") != "weak" and listed(l) and l["p"] >= leg_floor(l, cfg)
                        and l.get("rung", 0) > floor.get(l["player_id"], {"rung": 0})["rung"]):
                    floor[l["player_id"]] = l
            shots = [{**l, "_scorer": False} for l in floor.values()]
        top = lambda ls, n: sorted(ls, key=lambda l: -l["p"])[:n]  # noqa: E731
        # scorers are kept beside the point and assist legs, which are the more likely and would otherwise fill the pool
        for name, cands in (("any", top(scorers, max(per_game, width // 2)) + top(points + shots, width)), ("pa", top(points, width))):
            best = {}
            for k in range(1, per_game + 1):
                for combo in combinations(cands, k):
                    if len({l["player_id"] for l in combo}) < k:
                        continue
                    j, has = joint(list(combo)), any(l["_scorer"] for l in combo)
                    if j > best.get((k, has), (0.0, None))[0]:
                        best[(k, has)] = (j, combo)
            if best:
                tables[name].append((g, best))
    out, notes = [], []
    bars = f"a scorer needs {c['atg_min_prob']:.0%}, a point or assist leg {m['points_min_prob']:.0%}, each at a listed price"
    for name, title, need_scorer, how in (
            ("any", "Anytime props", True, "at least one anytime goal scorer, then the anytime scorer, 1+ point, 1+ assist or shots-on-goal floor legs the model rates highest"),
            ("pa", "Points & assists", False, "the 1+ point and 1+ assist legs the model rates highest")):
        # across games: states[(legs, has a scorer)] = (chance, [(game, legs)])
        states = {(0, False): (1.0, [])}
        for g, best in tables[name]:
            nxt = dict(states)
            for (n, has), (ch, parts) in states.items():
                for (k, h), (j, combo) in best.items():
                    key = (n + k, has or h)
                    if key[0] <= max(sizes) and ch * j > nxt.get(key, (0.0, None))[0]:
                        nxt[key] = (ch * j, parts + [(g, [{x: v for x, v in l.items() if x != "_scorer"} for l in combo])])
            states = nxt
        for n in sizes:
            found = states.get((n, True)) if need_scorer else max((states[k] for k in ((n, False), (n, True)) if k in states), key=lambda s: s[0], default=None)
            if not found:
                notes.append(f"No {title.lower()} {n}-leg: fewer than {n} different players clear the bars tonight ({bars}).")
                continue
            t = _multi_ticket(f"{name}x{n}", f"{title} {n}-leg", found[1],
                              {"how_chosen": f"{how}: the highest-chance {n} different players, same-game legs counted together from the simulations"})
            if issuable(t, cfg):
                out.append(t)
            elif longshot and need_scorer:
                longshot = False
                out.append({**t, "title": f"{title} {n}-leg · lotto", "longshot": True})
                notes.append(f"The {title.lower()} {n}-leg is {t['chance']:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs: "
                             "it is issued as the day's one labelled longshot.")
            else:
                notes.append(f"No {title.lower()} {n}-leg: the most likely one is {t['chance']:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs.")
    return out, notes


def _decimal(price) -> float:
    return 1 + price / 100 if price > 0 else 1 + 100 / -price


def lotto(games: list, cfg) -> dict | None:
    """One longshot ticket at +5000 or longer on the book's own leg prices multiplied, from the strongest longshot rungs
    on the board: each leg is a listed rung, the player's most likely one in the longshot band, never a weak matchup.
    The price keeps the ticket in its range; it never chooses a leg (the model's chance orders them)."""
    c = cfg["tickets"]["multi"]
    lo, hi = c["lotto_leg_prob"]
    cands = []
    for g in games:
        if not g.get("gates_ok"):
            continue
        best = {}
        for l in g["legs"]:
            if l["market"] not in c["lotto_markets"] or not (lo <= l["p"] <= hi) or l.get("matchup") == "weak":
                continue
            if cfg["gates"].get("require_book_rung") and l.get("price") is None:
                continue
            k = l["player_id"] if l.get("player_id") is not None else ("side", l["market"])
            if k not in best or l["p"] > best[k]["p"]:
                best[k] = l                                             # one leg per player: his most likely longshot rung
        cands += [(g, l) for l in best.values()]
    cands.sort(key=lambda x: -x[1]["p"])
    priced = cfg["gates"].get("require_book_rung")
    picked, per_game = [], {}

    def chance(sel):
        by = {}
        for g, l in sel:
            by.setdefault(g["game_id"], []).append(l)
        return float(np.prod([joint(ls) for ls in by.values()]))

    def price(sel):                                                     # the range check: book prices when we have them
        return float(np.prod([_decimal(l["price"]) for _, l in sel])) if priced else 1 / max(chance(sel), 1e-9)

    for g, l in cands:
        if per_game.get(g["game_id"], 0) >= c["lotto_max_legs_per_game"] or len(picked) >= c["lotto_legs"][1]:
            continue
        same = [x for gg, x in picked if gg["game_id"] == g["game_id"]]
        if same and not nhl_allowed(same + [l], cfg | {"tickets": {**cfg["tickets"], "max_sub65_legs": 99}}):
            continue
        trial = picked + [(g, l)]
        if price(trial) > c["lotto_max_decimal"]:
            continue
        picked = trial
        per_game[g["game_id"]] = per_game.get(g["game_id"], 0) + 1
        if price(picked) >= c["lotto_min_decimal"] and len(picked) >= c["lotto_legs"][0] and len(per_game) >= c["lotto_min_games"]:
            break
    if not picked or price(picked) < c["lotto_min_decimal"] or len(per_game) < c["lotto_min_games"]:
        return None
    by = {}
    for g, l in picked:
        by.setdefault(g["game_id"], (g, []))[1].append(l)
    basis = "the book's leg prices multiplied" if priced else "the model's fair price"
    return _multi_ticket("lotto", "Lotto ticket", list(by.values()),
                         {"how_chosen": f"each player's most likely listed longshot rung ({lo:.0%} to {hi:.0%}), strongest first, at most "
                                        f"{c['lotto_max_legs_per_game']} a game, until {basis} passes +{round((c['lotto_min_decimal'] - 1) * 100)}"})


# ------------------------------------------------------------------ owner, 5 December 2026
KIND_OF = {"goals": "goal", "pts": "point", "ast": "assist"}


def combo_props(games: list, cfg) -> tuple[list, list]:
    """Owner, 5 December 2026: "Create an Anytime Props combos ( Points - Goals - Assists ) double triple Qua dand 5 legs".

    A double, triple, quadruple and 5-leg whose legs are anytime goal scorer, 1+ point and 1+ assist legs (no shots legs),
    each slip carrying at least `min_kinds` of the three kinds, on different players. The bars are the anytime props': a
    scorer `atg_min_prob`, a point or assist leg `multi.points_min_prob`, weak matchups off, a listed price. Several
    players may come from one game; a game's legs are counted together from its simulations and the games multiplied.
    Each size is the highest-chance set that qualifies. Nothing under `min_chance`. Returns (slips, notes)."""
    c, m, a = cfg["tickets"], cfg["tickets"]["multi"], cfg["tickets"].get("combo_props") or {}
    sizes, per_game, width, need = a.get("sizes", []), a.get("max_legs_per_game", 3), a.get("pool_per_game", 10), a.get("min_kinds", 2)
    if not sizes:
        return [], []
    tables = []
    for g in games:
        if not g.get("gates_ok"):
            continue
        ok = [l for l in g["legs"] if l.get("rung") == 1 and l.get("matchup") != "weak" and l["market"] in KIND_OF
              and (l.get("price") is not None or not cfg["gates"].get("require_book_rung"))
              and (l.get("price") is None or l["price"] >= c.get("leg_price_floor", -1e9))
              and l["p"] >= (c["atg_min_prob"] if l["market"] == "goals" else m["points_min_prob"])]
        ok = [{**l, "label": f"{l['player']} anytime goal scorer"} if l["market"] == "goals" else l for l in ok]
        scorers = sorted([l for l in ok if l["market"] == "goals"], key=lambda l: -l["p"])[:max(per_game, width // 2)]
        points = sorted([l for l in ok if l["market"] != "goals"], key=lambda l: -l["p"])[:width]
        best = {}
        for k in range(1, per_game + 1):
            for combo in combinations(scorers + points, k):
                if len({l["player_id"] for l in combo}) < k:
                    continue
                kinds = frozenset(l["market"] for l in combo)
                j = joint(list(combo))
                if j > best.get((k, kinds), (0.0, None))[0]:
                    best[(k, kinds)] = (j, combo)
        if best:
            tables.append((g, best))
    states = {(0, frozenset()): (1.0, [])}
    for g, best in tables:
        nxt = dict(states)
        for (n, kinds), (ch, parts) in states.items():
            for (k, kk), (j, combo) in best.items():
                key = (n + k, kinds | kk)
                if key[0] <= max(sizes) and ch * j > nxt.get(key, (0.0, None))[0]:
                    nxt[key] = (ch * j, parts + [(g, list(combo))])
        states = nxt
    out, notes, bar = [], [], c.get("min_chance", 0.0)
    for n in sizes:
        found = max((v for (k, kinds), v in states.items() if k == n and len(kinds) >= need), key=lambda v: v[0], default=None)
        if not found:
            notes.append(f"No points, goals & assists {n}-leg: fewer than {n} different players clear the bars tonight with at least "
                         f"{need} of the three kinds (a scorer needs {c['atg_min_prob']:.0%}, a point or assist leg {m['points_min_prob']:.0%}).")
            continue
        t = _multi_ticket(f"pgax{n}", f"Points, goals & assists {n}-leg", found[1],
                          {"how_chosen": f"the highest-chance {n} different players from anytime goal scorer, 1+ point and 1+ assist legs, "
                                         f"at least {need} of the three kinds on the slip; same-game legs counted together from the simulations"})
        if issuable(t, cfg):
            out.append(t)
        else:
            notes.append(f"No points, goals & assists {n}-leg: the most likely one is {t['chance']:.1%}, under the {bar:.0%} a slip needs.")
    return out, notes


POINTS_NOTE = ("Built on the owner's request (11 December 2026): 1+ point legs only, on different players, across more than one "
               "game. Every leg clears the standing points bar; nothing was relaxed.")


def points_parlays(games: list, cfg) -> tuple[list, list]:
    """Owner, 11 December 2026: "Do 1 Nhl Anytime Points only across multi games 6 - 8 leg parlay for this."

    A 6-leg and an 8-leg of 1+ point legs only (no assists, scorers or shots), on different players, from at least
    `min_games` games. The bars are the points & assists ladder's and none is relaxed: `multi.points_min_prob`, no weak
    matchup, a listed price no shorter than the leg price floor. Legs that share a game are counted together from that
    game's simulations and the games multiplied. Each size is the highest-chance set, by the model's chance alone.
    Nothing under `min_chance`: a size under it is not issued and its note gives the chance, except a size in
    `shown_under_bar` (owner, 11 December: "yes show the 8 leg as a longshot"), which is shown labelled a longshot and
    does not use the day's one labelled-longshot place. The slips carry `section`
    "points", so they are exported apart from `multi` and no cross-game or cross-sport builder, ladder or tier reads
    them. Returns (slips, notes)."""
    c, m, a = cfg["tickets"], cfg["tickets"]["multi"], cfg["tickets"].get("points_parlays") or {}
    sizes, per_game, width, min_games = a.get("sizes", []), a.get("max_legs_per_game", 3), a.get("pool_per_game", 10), a.get("min_games", 2)
    if not sizes:
        return [], []
    tables = []
    for g in games:
        if not g.get("gates_ok"):
            continue
        ok = [l for l in g["legs"] if l["market"] == "pts" and l.get("rung") == 1 and l.get("matchup") != "weak" and l["p"] >= m["points_min_prob"]
              and (l.get("price") is not None or not cfg["gates"].get("require_book_rung"))
              and (l.get("price") is None or l["price"] >= c.get("leg_price_floor", -1e9))]
        one = {}
        for l in sorted(ok, key=lambda l: -l["p"]):
            one.setdefault(l["player_id"], l)                    # one leg a player
        cands = list(one.values())[:width]
        best = {}
        for k in range(1, min(per_game, len(cands)) + 1):
            for combo in combinations(cands, k):
                j = joint(list(combo))
                if j > best.get(k, (0.0, None))[0]:
                    best[k] = (j, combo)
        if best:
            tables.append((g, best))
    states = {(0, 0): (1.0, [])}                                 # (legs, games) -> (chance, [(game, legs)])
    for g, best in tables:
        nxt = dict(states)
        for (n, ng), (ch, parts) in states.items():
            for k, (j, combo) in best.items():
                key = (n + k, ng + 1)
                if key[0] <= max(sizes) and ch * j > nxt.get(key, (0.0, None))[0]:
                    nxt[key] = (ch * j, parts + [(g, list(combo))])
        states = nxt
    out, notes, bar = [], [], c.get("min_chance", 0.0)
    for n in sizes:
        found = max((v for (k, ng), v in states.items() if k == n and ng >= min_games), key=lambda v: v[0], default=None)
        if not found:
            have = sum(max(best) for _, best in tables)
            notes.append(f"No points-only {n}-leg: {have} different players in {len(tables)} {'game' if len(tables) == 1 else 'games'} clear the bar "
                         f"(a 1+ point leg needs {m['points_min_prob']:.0%}, no weak matchup, a listed price; at most {per_game} a game, "
                         f"from {min_games} games or more). No bar was relaxed.")
            continue
        t = _multi_ticket(f"ptsm{n}", f"Points only {n}-leg", found[1],
                          {"how_chosen": f"the highest-chance {n} different players' 1+ point legs from {min_games} games or more, by the model's chance "
                                         "alone; same-game legs counted together from the simulations",
                           "note": POINTS_NOTE, "section": "points", "size": n})
        if issuable(t, cfg):
            out.append(t)
        elif n in (a.get("shown_under_bar") or []):               # owner, 11 December: "yes show the 8 leg as a longshot"
            out.append({**t, "title": f"{t['title']} · longshot", "longshot": True})
            notes.append(f"The points-only {n}-leg is {t['chance']:.1%}, under the {bar:.0%} a slip needs: it is shown labelled as a longshot, "
                         "on the owner's request. No other bar was relaxed.")
        else:
            notes.append(f"No points-only {n}-leg: the most likely one is {t['chance']:.1%}, under the {bar:.0%} a slip needs.")
    return out, notes


ON_REQUEST = "Built on the owner's request (5 December 2026)"


def moneyline_parlays(games: list, cfg) -> tuple[list, list]:
    """Owner, 5 December 2026: "For Money Line tab add slips - 3 game ML 4 game ML - 5 game Ml - 6 leg ML".

    One side a game: the side the simulation gives the higher win chance, at a listed price. Each size takes the games
    whose side is most likely, so the sides at the `moneyline_min_prob` bar come first and the highest joint chance wins
    (the games are independent, so the chances multiply). Too few sides clear the bar for these sizes, so a slip that
    carries a side under it names that side, says it was built on the owner's request and is flagged `relaxed`. A side
    whose starting goalies are not both confirmed is named too. Nothing under `min_chance`. Returns (slips, notes)."""
    c, a = cfg["tickets"], cfg["tickets"].get("moneyline_parlays") or {}
    sizes, bar, floor = a.get("sizes", []), c["moneyline_min_prob"], c.get("min_chance", 0.0)
    sides = []
    for g in games:
        ml = [l for l in g["legs"] if l.get("kind") == "game" and l["market"] == "ml" and l.get("price") is not None]
        if ml:
            sides.append((g, max(ml, key=lambda l: l["p"])))
    sides.sort(key=lambda x: -x[1]["p"])
    out, notes = [], []
    for n in sizes:
        if len(sides) < n:
            notes.append(f"No {n}-game moneyline parlay: only {len(sides)} games list a moneyline the algorithm can use.")
            continue
        pick = sides[:n]
        under = [f"{l['side']} {l['p']:.0%}" for _, l in pick if l["p"] < bar]
        unconf = [g["label"] for g, _ in pick if not g.get("goalies_ok")]
        said = []
        if under:
            said.append(f"{ON_REQUEST}: only {sum(l['p'] >= bar for _, l in sides)} sides clear the {bar:.0%} a moneyline pick needs, "
                        f"so it carries {', '.join(under)}, under that bar")
        if unconf:
            said.append(f"starting goalies not both confirmed in {', '.join(unconf)}: rebuilt before puck drop")
        t = _multi_ticket(f"mlp{n}", f"{n}-game moneyline parlay", [(g, [l]) for g, l in pick],
                          {"how_chosen": f"one side a game, the side the simulation gives the higher win chance; the {n} most likely sides, "
                                         "sides at the bar first; odds never choose a side", "relaxed": bool(under), "section": "moneyline",
                           "note": "; ".join(said), "includes_early": sorted(g["label"] for g, _ in pick if g.get("early"))})
        if t["chance"] < floor:
            notes.append(f"No {n}-game moneyline parlay: the most likely one is {t['chance']:.1%}, under the {floor:.0%} a slip needs.")
            continue
        out.append(t)
    return out, notes


def line_bar(leg: dict, cfg) -> float:
    """The bar a game line needs to be an Algo Pick (owner, 5 December 2026), per `tickets.game_line_picks.bars`."""
    b = cfg["tickets"]["game_line_picks"]["bars"]
    if leg["market"] == "spread":
        return b["spread_plus"] if leg["line"] > 0 else b["spread_minus"]
    return b[leg["market"]]


def line_candidates(S, legs: list, removed: list, cfg) -> list:
    """Every listed moneyline, puck line and total for the game with the model's chance (calibrated), for the game-lines
    Algo Pick. Totals are off slips (28 November); the owner asked to see total goals here (5 December), so a listed
    total that the slip rules removed is rated again from the simulated games for this pick only."""
    gl = cfg["tickets"].get("game_line_picks") or {}
    out = [l for l in legs if l.get("kind") == "game" and l["market"] in ("ml", "spread", "total") and l.get("price") is not None]
    have = {(l["market"], l["side"], l["line"]) for l in out}
    for r in removed:
        # a listed line the slip rules took off (a total, or a +1.5 under its 80%) is rated again from the simulated games
        # for this pick, where it still has to clear its own bar or be named as under it
        if r.get("kind") != "game" or r.get("price") is None or r.get("market") not in ("ml", "spread", "total") or r.get("line") is None:
            continue
        if r["market"] == "total" and not gl.get("totals"):
            continue
        key = (r["market"], r["side"], float(r["line"]))
        if key in have:
            continue
        leg = {"kind": "game", "market": r["market"], "team": r["side"] if r["market"] != "total" else None, "player_id": None, "player": None,
               "side": r["side"], "line": float(r["line"]), "rung": None, "price": r["price"], "book": r.get("book"),
               "hits": game_sim.hits_for(S, r["market"], r["side"], float(r["line"])), "active": None, "rung_verified": True,
               "label": r["label"], "line_slot": None, "top_line": False, "script": None}
        leg["p"] = float(leg["hits"].mean())
        calibrate.calibrate_leg(leg, cfg.get("calibration_state") or {}, zlib.crc32(f"{S.home}{S.away}{leg['label']}".encode()))
        out.append(leg)
        have.add(key)
    return out


def line_pick(cands: list, cfg) -> dict | None:
    """The game's most likely listed game line that clears its bar, else its most likely listed line (`clears` false)."""
    if not cands:
        return None
    ok = [l for l in cands if l["p"] >= line_bar(l, cfg)]
    best = max(ok or cands, key=lambda l: l["p"])
    return {**best, "bar": line_bar(best, cfg), "clears": bool(ok)}


def game_line_slips(games: list, cfg) -> tuple[list, list]:
    """Owner, 5 December 2026: "I want to see slips for Spreads ML or Total Goals for NHL under Algo Picks for Core Card -
    make this an Algo Pick". Each game's pick (`line_pick`), one a game, joined at each size in
    `game_line_picks.sizes`: the lines that clear their bar first, most likely first. A slip that carries a line under its
    bar says so and is `relaxed`; a total says it is shown on request and not yet backtested; an unconfirmed goalie is
    named. Nothing under `min_chance`. Returns (slips, notes)."""
    c, a = cfg["tickets"], cfg["tickets"].get("game_line_picks") or {}
    floor = c.get("min_chance", 0.0)
    picks = [(g, g["line_pick"]) for g in games if g.get("line_pick")]
    picks.sort(key=lambda x: (not x[1]["clears"], -x[1]["p"]))
    out, notes = [], []
    n_clear = sum(p["clears"] for _, p in picks)
    for n in a.get("sizes", []):
        if len(picks) < n:
            notes.append(f"No {n}-leg game-lines pick: only {len(picks)} games list a game line.")
            continue
        sel = picks[:n]
        under = [f"{l['label']} {l['p']:.0%} (needs {l['bar']:.0%})" for _, l in sel if not l["clears"]]
        said = []
        if under:
            said.append(f"{ON_REQUEST}: only {n_clear} games have a listed line that clears its bar, so it carries {', '.join(under)}")
        if any(l["market"] == "total" for _, l in sel):
            said.append("total goals are shown on the owner's request and have not been backtested; they stay off the SGPs")
        unconf = [g["label"] for g, _ in sel if not g.get("goalies_ok")]
        if unconf:
            said.append(f"starting goalies not both confirmed in {', '.join(unconf)}: rebuilt before puck drop")
        t = _multi_ticket(f"gl{n}", f"Game lines · {n} games", [(g, [l]) for g, l in sel],
                          {"how_chosen": "each game's most likely listed moneyline, puck line or total that clears its bar (moneyline 70%, "
                                         "-1.5 puck line 70%, +1.5 puck line 80%, total 70%), one a game, the likeliest games first",
                           "relaxed": bool(under), "section": "lines", "note": "; ".join(said),
                           "includes_early": sorted(g["label"] for g, _ in sel if g.get("early"))})
        if t["chance"] < floor:
            notes.append(f"No {n}-leg game-lines pick: the most likely one is {t['chance']:.1%}, under the {floor:.0%} a slip needs.")
            continue
        out.append(t)
    return out, notes


# ------------------------------------------------------------------ on request, one game
def request_mix_on(game: dict, cfg, key: str = "request_mix") -> bool:
    """Owner, 7 December 2026, for COL @ NYI only: "For this game add hits blocked shots points goals"."""
    rm = cfg["tickets"].get(key) or {}
    return f"{game['away']}@{game['home']}" in (rm.get("games") or {}).get(str(game["date_et"]), [])


def g_ok(sel):
    """The slip's one anytime goal scorer, which a standing same-game slip may carry under the leg floor."""
    return next((l for l in sel if l["market"] == "goals"), None)


REQUEST_NOTE = "Built on the owner's request (7 December 2026) for this game: the most likely slip that carries a points leg and a goal leg."


PGS_NOTE = ("Built on the owner's request (16 December 2026): the most likely slip that carries a 1+ point leg, an anytime goal "
            "scorer and a shots-on-goal leg. It stands beside the game's own slip of this size.")


def request_mix(legs: list, cfg, explain=None, key: str = "request_mix") -> tuple[list, list]:
    """On-request slips for one game (owner, 7 December 2026: "For this game add hits blocked shots points goals").
    Each size is the highest-chance set of the game's listed legs that carries at least one 1+ point leg and one anytime
    goal scorer, the other legs from the standing SGP pool. Hits and blocked shots go on only at a listed rung. A points or
    goal leg may be under the 70% leg floor and the slip may carry one more leg under 65% than the standing rule allows;
    the note names each such leg. Weak matchups stay off. The slips carry `relaxed` and `filled`, so no cross-game or
    cross-sport builder joins them. Returns (slips, notes)."""
    c, rm = cfg["tickets"], cfg["tickets"][key]
    shots = key == "request_pgs"     # owner, 16 December 2026: "include - points goals shots on goal as considerations for slips"
    what = "a points leg, a goal leg and a shots leg" if shots else "a points leg and a goal leg"
    listed = lambda l: l.get("price") is not None and l.get("rung_verified") and l.get("matchup") != "weak"  # noqa: E731
    markets = set(c.get("sgp_markets") or [])
    base = [l for l in floor_rungs(legs, cfg) if l["market"] in markets and l["market"] != "goals" and l.get("price") is not None]
    base = sorted(base, key=lambda l: -l["p"])[:rm.get("base_pool", 14)]
    pts = sorted([l for l in legs if l["market"] == "pts" and l["rung"] == 1 and listed(l)], key=lambda l: -l["p"])[:rm.get("pts_candidates", 4)]
    goals = sorted([{**l, "label": f"{l['player']} anytime goal scorer"} for l in legs if l["market"] == "goals" and l["rung"] == 1
                    and listed(l) and l["p"] >= c["atg_min_prob"]], key=lambda l: -l["p"])[:rm.get("goal_candidates", 3)]
    notes = []
    if not pts or not goals:
        return [], [f"on-request slips: no listed {'1+ point' if not pts else 'anytime goal scorer'} leg clears the bars, so none is built"]
    rule = {**c, "max_legs_per_market": {**c.get("max_legs_per_market", {}), "goals": c.get("sgp_max_scorers", 1)}}
    relax = {**cfg, "tickets": {**c, "max_sub65_legs": rm.get("max_sub65_legs", 2)}}
    out = []
    for size in rm.get("sizes", [4, 6, 8]):
        best = None
        for p in pts:
            for g in goals:
                rest = [l for l in base if l["player_id"] not in (p["player_id"], g["player_id"])]
                for combo in combinations(rest, size - 2):
                    sel = [p, g, *combo]
                    if shots and not any(l["market"] == "sog" for l in combo):
                        continue
                    if not allowed(sel, rule, False, size) or not nhl_allowed(sel, relax):
                        continue
                    j = float(np.array([l["hits"] for l in sel]).all(0).mean())
                    if best is None or j > best[0]:
                        best = (j, sel)
        if best is None:
            notes.append(f"no on-request {size}-leg {'points, goals & shots ' if shots else ''}slip: no set of {size} listed legs with {what} fits the slip rules")
            continue
        j, sel = best
        if j < c.get("min_chance", 0.0):
            notes.append(f"no on-request {size}-leg {'points, goals & shots ' if shots else ''}slip: the most likely one is {j:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs")
            continue
        under = [l for l in sel if l["p"] < leg_floor(l, cfg)]
        bar = []
        if shots:   # what a standing slip may carry is not a relaxation: its one scorer, and one point leg at the points bar
            under = [l for l in under if l is not g_ok(sel)]
            bar = [l for l in under if l["market"] == "pts" and l["p"] >= c["multi"]["points_min_prob"]][:1]
            under = [l for l in under if not any(l is b for b in bar)]
        sub65 = sum(l["p"] < c["sub65_prob"] for l in sel)
        said = [f"{l['label']} ({l['p']:.0%}) is under the {leg_floor(l, cfg):.0%} leg floor" for l in under]
        if sub65 > c["max_sub65_legs"]:
            said.append(f"it carries {sub65} legs under {c['sub65_prob']:.0%} (the standing rule allows {c['max_sub65_legs']})")
        if j < c["ticket_min_joint"].get(size, 0.0):
            said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
        note = (PGS_NOTE if shots else REQUEST_NOTE) + (" Relaxed: " + "; ".join(said) + "." if said else " Every leg clears the standing rules.")
        if bar:
            note += f" {bar[0]['label']} ({bar[0]['p']:.0%}) is at the {c['multi']['points_min_prob']:.0%} points bar, not the {leg_floor(bar[0], cfg):.0%} leg floor."
        sel = [{**l, "why": explain(l) if explain else l.get("why", [])} for l in sorted(sel, key=lambda l: -l["p"])]
        kind, title = (f"pgs{size}", "points, goals & shots") if shots else (f"mix{size}", "points & goals")
        out.append(_ticket(kind, f"{size}-leg slip · {title} (on request)", sel, cfg,
                           {"relaxed": True, "filled": True, "standing_rules": not said, "note": note}))
    return out, notes


DEEP_NOTE = "Built on the owner's request (9 December 2026) for this game: a deeper same-game slip, the most likely set of the game's listed legs."


def request_deep(legs: list, cfg, explain=None, sizes=None) -> tuple[list, list]:
    """On-request deeper same-game slips for one game (owner, 9 December 2026: "we need to build a deeper SGP for Dallas
    and Toronto game"). Each size is the most likely set of the game's listed legs from the SGP markets, counted together
    from the game's simulations. The builder relaxes the least that builds the size, in this order: the size's joint floor
    (the 5% bar stays), the cap on legs from one team's shot script, legs under the leg floor, then more than one leg
    under 65%. Weak matchups stay off, every leg is a rung a book lists, and game lines stay off. The note names what was
    relaxed. The slips carry `relaxed` and `filled`, so no cross-game or cross-sport builder joins them.
    `sizes` limits the sizes built (`request_deep.sizes_by_date`: a game that has its standing 4-leg is asked for 6 and 8).
    Returns (slips, notes)."""
    c, rd = cfg["tickets"], cfg["tickets"]["request_deep"]
    markets = set(c.get("sgp_markets") or [])
    ok = lambda l: (l.get("kind") == "prop" and l["market"] in markets and l.get("price") is not None   # noqa: E731
                    and l.get("rung_verified") and l.get("matchup") != "weak")
    floor = sorted([l for l in floor_rungs(legs, cfg) if ok(l) and l["market"] != "goals"], key=lambda l: -l["p"])[:rd.get("base_pool", 10)]
    scorers = sorted([{**l, "label": f"{l['player']} anytime goal scorer"} for l in legs if ok(l) and l["market"] == "goals"
                      and l["rung"] == 1 and l["p"] >= c["atg_min_prob"]], key=lambda l: -l["p"])[:rd.get("goal_candidates", 3)]
    have, under = {(l["market"], l["player_id"]) for l in floor_rungs(legs, cfg)}, {}
    for l in legs:                                                      # a player with no floor rung: his most likely listed rung
        k = (l.get("market"), l.get("player_id"))
        if ok(l) and l["market"] in rd.get("under_floor_markets", []) and k not in have \
                and rd.get("min_leg_prob", 0.5) <= l["p"] < leg_floor(l, cfg) and (k not in under or l["p"] > under[k]["p"]):
            under[k] = l
    under = sorted(under.values(), key=lambda l: -l["p"])[:rd.get("under_floor_pool", 5)]
    cap = c.get("max_legs_per_market", {})
    steps = [(floor + scorers, c["max_legs_same_script"], c["max_sub65_legs"]),
             (floor + scorers, None, c["max_sub65_legs"]),
             (floor + scorers + under, None, c["max_sub65_legs"]),
             (floor + scorers + under, None, rd.get("max_sub65_legs", 3))]
    out, notes = [], []
    for size in sizes or rd.get("sizes", [4, 6, 8]):
        best, top = None, 0.0
        for pool, script_cap, sub65 in steps:
            rule = {**c, "max_legs_per_market": {**cap, "goals": c.get("sgp_max_scorers", 1), **c.get("max_legs_per_market_by_size", {}).get(size, {})},
                    "max_legs_per_market_by_size": {}, "max_legs_same_script": size if script_cap is None else script_cap}
            relax = {**cfg, "tickets": {**c, "max_sub65_legs": sub65}}
            for sel in combinations(pool, size):
                if not allowed(sel, rule, False, size) or not nhl_allowed(sel, relax):
                    continue
                j = float(np.array([l["hits"] for l in sel]).all(0).mean())
                top = max(top, j)
                if j >= c.get("min_chance", 0.0) and (best is None or j > best[0]):
                    best = (j, list(sel))
            if best:
                break                                                   # the least relaxed step that builds the size
        if best is None:
            notes.append(f"no on-request deeper {size}-leg slip: " + (f"the most likely one is {top:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs"
                         if top else f"no set of {size} listed legs fits, even with the rules relaxed"))
            continue
        j, sel = best
        said, scripts = [], {}
        if j < c["ticket_min_joint"].get(size, 0.0):
            said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
        for l in sel:
            if l.get("script"):
                scripts[l["script"]] = scripts.get(l["script"], 0) + 1
        for k, n in scripts.items():
            if n > c["max_legs_same_script"]:
                said.append(f"it carries {n} shots legs on {k.split(':')[-1]}'s shot script (the standing rule allows {c['max_legs_same_script']})")
        said += [f"{l['label']} ({l['p']:.0%}) is under the {leg_floor(l, cfg):.0%} leg floor" for l in sel
                 if l["market"] != "goals" and l["p"] < leg_floor(l, cfg)]
        sub = sum(l["p"] < c["sub65_prob"] for l in sel)
        if sub > c["max_sub65_legs"]:
            said.append(f"it carries {sub} legs under {c['sub65_prob']:.0%} (the standing rule allows {c['max_sub65_legs']})")
        note = DEEP_NOTE + (" Relaxed: " + "; ".join(said) + "." if said else " Every leg clears the standing rules.")
        sel = [{**l, "why": explain(l) if explain else l.get("why", [])} for l in sorted(sel, key=lambda l: -l["p"])]
        out.append(_ticket(f"deep{size}", f"{size}-leg slip · deeper SGP (on request)", sel, cfg,
                           {"relaxed": True, "filled": True, "note": note}))
    return out, notes


SOG2_NOTE = "Built on the owner's request (14 December 2026) for this game: the most likely slip of 2+ shots on goal legs and 1+ point legs."


def request_sog2(legs: list, cfg, explain=None) -> tuple[list, list]:
    """On-request slips for one game (owner, 14 December 2026: "Include players that get 2 shots on goal and include
    players to get a point"). Each size is the most likely set of the game's listed 2+ shots on goal legs and 1+ point
    legs, at least `min_each` of each kind, one leg a player, counted together from the game's simulations. The builder
    relaxes the least that builds the size: every leg at the leg floor first; then legs under it (down to `min_leg_prob`);
    last, more than one leg under 65%. The size's joint floor is not asked for; the 5% bar is. Weak matchups stay off,
    every leg is a rung a book lists, and the caps on legs a market and on one team's shot script stay. The note names what was relaxed. The
    slips carry `relaxed` and `filled`, so no cross-game or cross-sport builder joins them. Returns (slips, notes)."""
    c, rs = cfg["tickets"], cfg["tickets"]["request_sog2"]
    ok = lambda l: (l.get("kind") == "prop" and l.get("price") is not None and l.get("rung_verified")   # noqa: E731
                    and l.get("matchup") != "weak" and l["p"] >= rs.get("min_leg_prob", 0.5))
    sog = sorted([l for l in legs if ok(l) and l["market"] == "sog" and l["rung"] == 2], key=lambda l: -l["p"])[:rs.get("sog_pool", 10)]
    pts = sorted([l for l in legs if ok(l) and l["market"] == "pts" and l["rung"] == 1], key=lambda l: -l["p"])[:rs.get("pts_pool", 6)]
    need = rs.get("min_each", 1)
    if len(sog) < need or len(pts) < need:
        short = "2+ shots on goal" if len(sog) < need else "1+ point"
        return [], [f"no on-request shots & points slip: no listed {short} leg is {rs.get('min_leg_prob', 0.5):.0%} or better with no weak matchup"]
    cap = c.get("max_legs_per_market", {})
    floor = lambda pool: [l for l in pool if l["p"] >= leg_floor(l, cfg)]   # noqa: E731
    steps = [(floor(sog) + floor(pts), c["max_sub65_legs"]), (sog + pts, c["max_sub65_legs"]), (sog + pts, None)]
    out, notes = [], []
    for size in rs.get("sizes", [4, 6, 8]):
        best, top = None, 0.0
        rule = {**c, "max_legs_per_market": {**cap, **c.get("max_legs_per_market_by_size", {}).get(size, {})},
                "max_legs_per_market_by_size": {}}
        for pool, sub65 in steps:
            relax = {**cfg, "tickets": {**c, "max_sub65_legs": size if sub65 is None else sub65}}
            for sel in combinations(pool, size):
                if sum(l["market"] == "sog" for l in sel) < need or sum(l["market"] == "pts" for l in sel) < need:
                    continue
                if len({l["player_id"] for l in sel}) < size or not allowed(sel, rule, False, size) or not nhl_allowed(sel, relax):
                    continue
                j = float(np.array([l["hits"] for l in sel]).all(0).mean())
                top = max(top, j)
                if j >= c.get("min_chance", 0.0) and (best is None or j > best[0]):
                    best = (j, list(sel))
            if best:
                break                                                   # the least relaxed step that builds the size
        if best is None:
            notes.append(f"no on-request shots & points {size}-leg slip: " + (f"the most likely one is {top:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs"
                         if top else f"no set of {size} listed 2+ shots and 1+ point legs fits, even with the rules relaxed"))
            continue
        j, sel = best
        said = []
        if j < c["ticket_min_joint"].get(size, 0.0):
            said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
        said += [f"{l['label']} ({l['p']:.0%}) is under the {leg_floor(l, cfg):.0%} leg floor" for l in sorted(sel, key=lambda l: -l["p"])
                 if l["p"] < leg_floor(l, cfg)]
        sub = sum(l["p"] < c["sub65_prob"] for l in sel)
        if sub > c["max_sub65_legs"]:
            said.append(f"it carries {sub} legs under {c['sub65_prob']:.0%} (the standing rule allows {c['max_sub65_legs']})")
        note = SOG2_NOTE + (" Relaxed: " + "; ".join(said) + "." if said else " Every leg clears the standing rules.")
        sel = [{**l, "why": explain(l) if explain else l.get("why", [])} for l in sorted(sel, key=lambda l: -l["p"])]
        out.append(_ticket(f"sp{size}", f"{size}-leg slip · 2+ shots & points (on request)", sel, cfg,
                           {"relaxed": True, "filled": True, "note": note}))
    return out, notes


HM_NOTE = ("Higher milestones, a trial built on the owner's request (21 December 2026): each leg is the player's highest listed "
           "rung the model rates {bar:.0%} or better, not the {floor:.0%} floor rung, and the slip is the most likely such set.")


def request_hm_on(game: dict, cfg) -> bool:
    return str(game["date_et"]) in ((cfg["tickets"].get("request_hm") or {}).get("dates") or [])


def request_hm(legs: list, cfg, explain=None) -> tuple[list, list]:
    """On-request slip, by date (owner, 21 December 2026: "If we trim we need to push the prop milestones higher to get
    the value. Try this for nhl today and nba"). One 4-leg a game beside its core slip: every leg is a shots, points or
    assists leg at the player's highest listed rung the model rates `min_leg_prob` or better, and at least `min_above`
    legs sit above their floor rung (the highest listed rung at the leg floor). It is the most likely such set, by the
    model's chance alone; the price picks no leg. Kept: weak matchups off, listed rungs at their prices, the caps, the 5%
    bar. Not asked for: the size's joint floor and the one-leg-under-65% cap. Returns (slips, notes)."""
    c, rh = cfg["tickets"], cfg["tickets"]["request_hm"]
    bar, size, need = rh.get("min_leg_prob", 0.60), rh.get("size", 4), rh.get("min_above", 2)
    by = {}
    for l in legs:
        if (l.get("kind") == "prop" and l["market"] in rh.get("markets", ["sog", "pts", "ast"]) and l.get("price") is not None
                and l.get("rung_verified") and l.get("matchup") != "weak"):
            by.setdefault((l["market"], l["player_id"]), []).append(l)
    above, level = [], []
    for rungs in by.values():
        top = max([l for l in rungs if l["p"] >= bar], key=lambda l: l["rung"], default=None)
        if top is None:
            continue
        floor = max([l for l in rungs if l["p"] >= leg_floor(l, cfg)], key=lambda l: l["rung"], default=None)
        if floor is not None and top["rung"] > floor["rung"]:
            above.append({**top, "hm_floor": floor["rung"],
                          "rung_reason": f"higher milestone on request: above the {floor['rung']}+ floor rung"})
        else:
            level.append({**top, "hm_floor": floor["rung"] if floor else None})
    what = f"no higher-milestones {size}-leg slip"
    if len(above) < need:
        return [], [f"{what}: {len(above) or 'no'} player{'s' if len(above) != 1 else ''} "
                    f"{'have' if len(above) != 1 else 'has'} a listed rung above the floor rung that the model rates {bar:.0%} or better "
                    f"with no weak matchup, and the slip needs {need}"]
    pool = sorted(above, key=lambda l: -l["p"])[:rh.get("pool_above", 9)] + sorted(level, key=lambda l: -l["p"])[:rh.get("pool_other", 7)]
    rule = {**c, "max_legs_per_market": {**c.get("max_legs_per_market", {}), **c.get("max_legs_per_market_by_size", {}).get(size, {})},
            "max_legs_per_market_by_size": {}}
    relax = {**cfg, "tickets": {**c, "max_sub65_legs": size}}
    best, top_j, short = None, 0.0, None
    for sel in combinations(pool, size):
        if sum("rung_reason" in l for l in sel) < need or not allowed(sel, rule, False, size) or not nhl_allowed(sel, relax):
            continue
        j = float(np.array([l["hits"] for l in sel]).all(0).mean())
        top_j = max(top_j, j)
        if j < c.get("min_chance", 0.0):
            continue
        if not pays_minimum(sel, cfg):                                  # the price keeps the slip in range; it picks no leg
            short = max(short or (0.0, None), (j, 0), key=lambda x: x[0])
            continue
        if best is None or j > best[0]:
            best = (j, list(sel))
    if best is None:
        return [], [f"{what}: " + (f"the most likely one is {top_j:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs" if top_j and not short
                                   else f"the most likely one ({short[0]:.1%}) pays under the day's minimum price" if short
                                   else f"no set of {size} such legs with {need} above their floor rung fits the caps")]
    j, sel = best
    sel = sorted(sel, key=lambda l: -l["p"])
    up = [f"{l['label']} ({l['p']:.0%}; floor rung {l['hm_floor']}+)" for l in sel if "rung_reason" in l]
    said = [f"{l['label']} ({l['p']:.0%}) is under the {leg_floor(l, cfg):.0%} leg floor" for l in sel if l["p"] < leg_floor(l, cfg)]
    sub = sum(l["p"] < c["sub65_prob"] for l in sel)
    if sub > c["max_sub65_legs"]:
        said.append(f"it carries {sub} legs under {c['sub65_prob']:.0%} (the standing rule allows {c['max_sub65_legs']})")
    if j < c["ticket_min_joint"].get(size, 0.0):
        said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
    note = (HM_NOTE.format(bar=bar, floor=c["floor_prob"]) + " Above the floor rung: " + "; ".join(up) + "."
            + (" Relaxed: " + "; ".join(said) + "." if said else ""))
    sel = [{k: v for k, v in {**l, "why": explain(l) if explain else l.get("why", [])}.items() if k != "hm_floor"} for l in sel]
    return [_ticket(f"hm{size}", f"{size}-leg slip · higher milestones (on request)", sel, cfg,
                    {"relaxed": True, "filled": True, "note": note})], []


PG_NOTE = "Built on the owner's request for this game: the most likely slip of two 1+ point legs and two anytime goal scorers, four different players."


def request_pg(legs: list, cfg, explain=None) -> tuple[list, list]:
    """On-request slip for one game (owner, 14 December 2026: "Let's do 2 point getters and 2 goal scorers"): `points`
    1+ point legs and `scorers` anytime goal scorer legs, different players, counted together from the game's
    simulations, the most likely set by the model's chance alone. A scorer keeps `atg_min_prob`. The builder relaxes the
    least: every point leg at the points bar (`multi.points_min_prob`) first; then point legs under it, none under
    `min_leg_prob`. Scorer legs are under 65%, so the cap on legs under 65% is not asked for, and neither is the size's
    joint floor; the 5% bar is. Weak matchups stay off and every leg is a rung a book lists. The note names what was
    relaxed. The slip carries `relaxed` and `filled`, so no cross-game or cross-sport builder joins it. Returns (slips, notes)."""
    c, m, rp = cfg["tickets"], cfg["tickets"]["multi"], cfg["tickets"]["request_pg"]
    npts, ngoal = rp.get("points", 2), rp.get("scorers", 2)
    size, bar, low = npts + ngoal, m["points_min_prob"], rp.get("min_leg_prob", 0.5)
    ok = lambda l: (l.get("kind") == "prop" and l.get("price") is not None and l.get("rung_verified")   # noqa: E731
                    and l.get("matchup") != "weak" and l["rung"] == 1)
    goals = sorted([{**l, "label": f"{l['player']} anytime goal scorer"} for l in legs if ok(l) and l["market"] == "goals"
                    and l["p"] >= c["atg_min_prob"]], key=lambda l: -l["p"])[:rp.get("goal_pool", 8)]
    pts = sorted([l for l in legs if ok(l) and l["market"] == "pts" and l["p"] >= low], key=lambda l: -l["p"])[:rp.get("pts_pool", 8)]
    relax = {**cfg, "tickets": {**c, "max_sub65_legs": size}}
    best, top = None, 0.0
    for pool in ([l for l in pts if l["p"] >= bar], pts):
        for ps in combinations(pool, npts):
            for gs in combinations(goals, ngoal):
                sel = ps + gs
                if len({l["player_id"] for l in sel}) < size or not nhl_allowed(sel, relax):
                    continue
                j = float(np.array([l["hits"] for l in sel]).all(0).mean())
                top = max(top, j)
                if j >= c.get("min_chance", 0.0) and (best is None or j > best[0]):
                    best = (j, list(sel))
        if best:
            break                                                       # the least relaxed step that builds it
    if best is None:
        return [], ["no on-request points & scorers slip: " + (f"the most likely one is {top:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs"
                    if top else f"the game has no {npts} listed 1+ point legs at {low:.0%} or better and {ngoal} listed scorers at "
                    f"{c['atg_min_prob']:.0%} or better on different players, with no weak matchup")]
    j, sel = best
    said = [f"{l['label']} ({l['p']:.0%}) is under the {bar:.0%} a point leg needs" for l in sel if l["market"] == "pts" and l["p"] < bar]
    sub = sum(l["p"] < c["sub65_prob"] for l in sel)
    said.append(f"it carries {sub} legs under {c['sub65_prob']:.0%} (the standing rule allows {c['max_sub65_legs']}), the scorers among them")
    if j < c["ticket_min_joint"].get(size, 0.0):
        said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
    sel = [{**l, "why": explain(l) if explain else l.get("why", [])} for l in sorted(sel, key=lambda l: -l["p"])]
    return [_ticket(f"pg{size}", f"{size}-leg slip · {npts} point getters & {ngoal} goal scorers (on request)", sel, cfg,
                    {"relaxed": True, "filled": True, "note": PG_NOTE + " Relaxed: " + "; ".join(said) + "."})], []


PGX = {"each": ("pg4t", "one point getter and one goal scorer from each team", "one point getter & one goal scorer a team"),
       "weak": ("pg4w", "two 1+ point legs and two anytime goal scorers, weak-marked legs let on", "2 point getters & 2 goal scorers, weak marks let on")}


def request_pg_extra(legs: list, cfg, explain=None) -> tuple[list, list]:
    """Further on-request shapes of the points & scorers slip (owner, 14 December 2026, after asking why it carried no
    Buffalo player), each named in `request_pg.extra`: "each" is one 1+ point leg and one anytime scorer from each team;
    "weak" is the most likely two and two. Both let weak-marked legs on, and the note names each one. Everything else is
    `request_pg`'s: a scorer at `atg_min_prob`, point legs at the points bar first and then down to `min_leg_prob`, listed
    rungs, four players, the 5% bar, `relaxed` and `filled`. Returns (slips, notes)."""
    c, m, rp = cfg["tickets"], cfg["tickets"]["multi"], cfg["tickets"]["request_pg"]
    bar, low, size = m["points_min_prob"], rp.get("min_leg_prob", 0.5), 4
    ok = lambda l: l.get("kind") == "prop" and l.get("price") is not None and l.get("rung_verified") and l["rung"] == 1   # noqa: E731
    goals = sorted([{**l, "label": f"{l['player']} anytime goal scorer"} for l in legs if ok(l) and l["market"] == "goals"
                    and l["p"] >= c["atg_min_prob"]], key=lambda l: -l["p"])[:rp.get("goal_pool", 8)]
    pts = sorted([l for l in legs if ok(l) and l["market"] == "pts" and l["p"] >= low], key=lambda l: -l["p"])[:rp.get("pts_pool", 8)]
    relax = {**cfg, "tickets": {**c, "max_sub65_legs": size}}
    out, notes = [], []
    for key in rp.get("extra", []):
        kind, what, title = PGX[key]
        split = lambda xs: len({l["team"] for l in xs}) == 2             # noqa: E731
        best, top = None, 0.0
        for pool in ([l for l in pts if l["p"] >= bar], pts):
            for ps in combinations(pool, 2):
                for gs in combinations(goals, 2):
                    sel = ps + gs
                    if key == "each" and not (split(ps) and split(gs)):
                        continue
                    if len({l["player_id"] for l in sel}) < size or not nhl_allowed(sel, relax):
                        continue
                    j = float(np.array([l["hits"] for l in sel]).all(0).mean())
                    top = max(top, j)
                    if j >= c.get("min_chance", 0.0) and (best is None or j > best[0]):
                        best = (j, list(sel))
            if best:
                break
        if best is None:
            notes.append(f"no on-request slip of {what}: " + (f"the most likely one is {top:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs"
                         if top else "the game's listed legs make none"))
            continue
        j, sel = best
        sel = sorted(sel, key=lambda l: -l["p"])
        said = [f"{l['label']} is a weak matchup, which stays off a standing slip" for l in sel if l.get("matchup") == "weak"]
        said += [f"{l['label']} ({l['p']:.0%}) is under the {bar:.0%} a point leg needs" for l in sel if l["market"] == "pts" and l["p"] < bar]
        sub = sum(l["p"] < c["sub65_prob"] for l in sel)
        said.append(f"it carries {sub} legs under {c['sub65_prob']:.0%} (the standing rule allows {c['max_sub65_legs']}), the scorers among them")
        if j < c["ticket_min_joint"].get(size, 0.0):
            said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
        note = f"Built on the owner's request (14 December 2026) for this game: the most likely slip of {what}, four different players. Relaxed: " + "; ".join(said) + "."
        sel = [{**l, "why": explain(l) if explain else l.get("why", [])} for l in sel]
        out.append(_ticket(kind, f"{size}-leg slip · {title} (on request)", sel, cfg, {"relaxed": True, "filled": True, "note": note}))
    return out, notes


def unlisted_reads(PS, S, cfg, markets=("hits", "blk")) -> list:
    """The engine's own reads for markets no feed book lists (hits, blocked shots): each player's highest paper rung at the
    leg floor, with his matchup mark. A read, never a leg: a slip takes a rung only when a book lists it."""
    mf = matchup_factors(PS, S, cfg)
    cal = cfg.get("calibration_state") or {}
    out = []
    for j, r in enumerate(PS.players.itertuples()):
        for m in markets:
            counts = PS.data[m][:, j]
            for rung in sorted(cfg["tickets"]["paper_ladders"].get(m, []), reverse=True):
                leg = {"kind": "prop", "market": m, "player_id": int(r.player_id), "rung": rung, "p": float((counts >= rung).mean()),
                       "hits": counts >= rung, "label": f"{r.name} {rung}+ {LABEL[m]}"}
                calibrate.calibrate_leg(leg, cal, zlib.crc32(leg["label"].encode()))
                if leg["p"] >= cfg["tickets"]["floor_prob"]:
                    out.append({"player": r.name, "team": r.team, "market": m, "rung": rung, "prob": round(leg["p"], 4),
                                "prob_raw": round(leg.get("p_raw", leg["p"]), 4), "mean": round(float(counts.mean()), 2),
                                "matchup": matchup_grade(mf.get((m, int(r.player_id)), 1.0), cfg)})
                    break
    return sorted(out, key=lambda x: (x["market"], -x["rung"], -x["prob"]))


UNVERIFIED = "rung not verified: no book in the feed lists it, check your book"
HB_NOTE = ("Built on the owner's request (7 December 2026) for this game: the most likely slip that carries a hits leg, a blocked-shots "
           "leg, a shots-on-goal leg and a 1+ point leg, counted together from the game's simulations.")


def paper_legs(PS, S, cfg, markets=("hits", "blk")) -> list:
    """Each player's floor rung (the highest paper rung at the leg floor) in markets no feed book lists, as slip legs with
    no price and `rung_verified` false. Weak matchups stay off. Used only on the owner's request for one game."""
    mf = matchup_factors(PS, S, cfg)
    cal = cfg.get("calibration_state") or {}
    out = []
    for j, r in enumerate(PS.players.itertuples()):
        for m in markets:
            grade = matchup_grade(mf.get((m, int(r.player_id)), 1.0), cfg)
            if grade == "weak":
                continue
            counts = PS.data[m][:, j]
            for rung in sorted(cfg["tickets"]["paper_ladders"].get(m, []), reverse=True):
                leg = {"kind": "prop", "market": m, "team": r.team, "player_id": int(r.player_id), "player": r.name, "rung": rung,
                       "price": None, "book": None, "p": float((counts >= rung).mean()), "hits": counts >= rung, "active": None,
                       "rung_verified": False, "fill": True, "mean": float(counts.mean()), "matchup": grade,
                       "label": f"{r.name} {rung}+ {LABEL[m]} ({UNVERIFIED})", "line_slot": r.ev_slot, "top_line": bool(r.top_line),
                       "script": None, "matchup_factor": mf.get((m, int(r.player_id)), 1.0)}
                calibrate.calibrate_leg(leg, cal, zlib.crc32(leg["label"].encode()))
                if leg["p"] >= leg_floor(leg, cfg):
                    out.append(leg)
                    break
    return out


def stepped_sog(legs: list, cfg) -> list:
    """Shots on goal by the matchup (owner, 7 December 2026: "Up the milestones for shots on goal for players that have a
    higher chance to do so based on this game"). Neutral: the floor rung. Strong: the highest listed rung at the leg floor,
    or, when the next listed rung above it is just under the floor, that rung down to `sog_step_min` (the note names it).
    Weak: off. Each leg's `rung_reason` says how many rungs it stepped."""
    rm = cfg["tickets"]["request_hb"]
    by = {}
    for l in legs:
        if l["market"] == "sog" and l.get("price") is not None and l.get("rung_verified") and l.get("matchup") != "weak":
            by.setdefault(l["player_id"], []).append(l)
    out = []
    for pid, ls in by.items():
        ls = sorted(ls, key=lambda l: l["rung"])
        at = [l for l in ls if l["p"] >= leg_floor(l, cfg)]
        if not at:
            continue
        base = at[-1]
        pick = base
        if base.get("matchup") == "strong":
            above = [l for l in ls if l["rung"] > base["rung"] and l["p"] >= rm.get("sog_step_min", 0.65)]
            if above:
                pick = above[0]
        n = sum(1 for l in ls if base["rung"] < l["rung"] <= pick["rung"])
        out.append({**pick, "rung_reason": (f"strong matchup: {n} listed rung{'s' if n > 1 else ''} above the floor rung "
                                            f"({base['rung']}+ at {base['p']:.0%})") if n else None, "stepped": n, "floor_rung": base["rung"]})
    return out


def request_hb(legs: list, paper: list, cfg, explain=None) -> tuple[list, list, list]:
    """On-request slips for one game (owner, 7 December 2026: "For this game add blocked shots and hits combined with shots on
    goal and points. Up the milestones for shots on goal ..."). Each size is the most likely set that carries at least one
    hits leg, one blocked-shots leg, one shots-on-goal leg and one 1+ point leg, counted together from the game's
    simulations. Hits and blocked-shots legs are the engine's own paper rungs: no book in the feed lists them, so they carry
    no price, the slip has no joined price, and each such leg says its rung is not verified. Returns (slips, notes, steps)."""
    c, rm = cfg["tickets"], cfg["tickets"]["request_hb"]
    sog = stepped_sog(legs, cfg)
    steps = [{"player": l["player"], "team": l["team"], "rung": l["rung"], "floor_rung": l["floor_rung"], "prob": round(l["p"], 4)}
             for l in sog if l["stepped"]]
    sog = sorted(sog, key=lambda l: -l["p"])[:rm.get("sog_pool", 10)]
    pts = sorted([l for l in legs if l["market"] == "pts" and l["rung"] == 1 and l.get("price") is not None and l.get("rung_verified")
                  and l.get("matchup") != "weak"], key=lambda l: -l["p"])[:rm.get("pts_candidates", 3)]
    hits = sorted([l for l in paper if l["market"] == "hits"], key=lambda l: -l["p"])[:rm.get("hits_candidates", 3)]
    blk = sorted([l for l in paper if l["market"] == "blk"], key=lambda l: -l["p"])[:rm.get("blk_candidates", 3)]
    if not (sog and pts and hits and blk):
        return [], ["on-request hits & blocks slips: a needed market has no leg that clears"], steps
    relax = {**cfg, "tickets": {**c, "max_sub65_legs": rm.get("max_sub65_legs", 1)}}
    notes, out = [], []
    for size in rm.get("sizes", [4, 6, 8]):
        best = None
        rest_all = sog + hits + blk + pts
        for p in pts:
            for h in hits:
                for b in blk:
                    req = [p, h, b]
                    used = {l["player_id"] for l in req}
                    if len(used) < 3:
                        continue
                    rest = [l for l in rest_all if l["player_id"] not in used]
                    base_hit = p["hits"] & h["hits"] & b["hits"]
                    for combo in combinations(rest, size - 3):
                        if not any(l["market"] == "sog" for l in combo):
                            continue
                        sel = req + list(combo)
                        if not allowed(sel, c, False, size) or not nhl_allowed(sel, relax):
                            continue
                        hit = base_hit
                        for l in combo:
                            hit = hit & l["hits"]
                        j = float(hit.mean())
                        if best is None or j > best[0]:
                            best = (j, sel)
        if best is None:
            notes.append(f"no on-request hits & blocks {size}-leg slip: no set fits the slip rules")
            continue
        j, sel = best
        if j < c.get("min_chance", 0.0):
            notes.append(f"no on-request hits & blocks {size}-leg slip: the most likely one is {j:.1%}, under the {c.get('min_chance', 0):.0%} a slip needs")
            continue
        said = [f"{sum(not l.get('rung_verified', True) for l in sel)} hits and blocked-shots legs are the engine's own rungs, which no "
                "book in the feed lists: they carry no price, so the slip has no joined price; check each rung at your book"]
        said += [f"{l['label']} ({l['p']:.0%}) is under the {leg_floor(l, cfg):.0%} leg floor" + (", a stepped milestone on a strong matchup" if l.get("stepped") else "")
                 for l in sel if l["p"] < leg_floor(l, cfg)]
        if j < c["ticket_min_joint"].get(size, 0.0):
            said.append(f"its chance is under the {c['ticket_min_joint'][size]:.0%} a standing {size}-leg slip needs")
        stepped = [l for l in sel if l.get("stepped")]
        extra = (" Shots milestones stepped up on strong matchups: " + "; ".join(f"{l['player']} {l['rung']}+ (floor rung {l['floor_rung']}+)" for l in stepped) + ".") if stepped else ""
        note = HB_NOTE + " Relaxed: " + "; ".join(said) + "." + extra
        sel = [{**l, "why": ([UNVERIFIED[0].upper() + UNVERIFIED[1:] + "."] if not l.get("rung_verified", True) else [])
                + ([l["rung_reason"]] if l.get("rung_reason") else []) + (explain(l) if explain else l.get("why", []))}
               for l in sorted(sel, key=lambda l: -l["p"])]
        out.append(_ticket(f"hb{size}", f"{size}-leg slip · hits, blocks, shots & points (on request)", sel, cfg,
                           {"relaxed": True, "filled": True, "note": note}))
    return out, notes, steps
