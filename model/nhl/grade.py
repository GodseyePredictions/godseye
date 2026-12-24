"""Nightly grading and the weekly report card.

Every ticket in the ledger whose game is final is graded from the engine's own per-game tables (the NHL's
play-by-play): shots, points, assists, goals, hits and blocks per skater, saves per goalie (overtime
included, shootout attempts not), and the final score for game lines. A leg on a player who did not play
is void and the ticket is graded on its other legs. Results are logged, not posted on the site.
"""
import json
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from nhl import calibrate, store
from nhl.config import CONFIG
from nhl.slate import CASHED, LEDGER, OUT

REPORT = OUT / "nhl_report_card.json"
GOALIES = OUT / "nhl_goalie_check.json"
SKATER = {"sog": "SUM(sog)", "goals": "SUM(g)", "ast": "SUM(a1 + a2)", "pts": "SUM(g + a1 + a2)", "hits": "SUM(hits)", "blk": "SUM(blocks)"}


def actuals(con, game_id: int) -> dict | None:
    g = store.read(con, "SELECT * FROM games WHERE game_id=?", [game_id])
    if g.empty:
        return None
    g = g.iloc[0]
    sk = store.read(con, f"SELECT player_id, {', '.join(f'{v} {k}' for k, v in SKATER.items())} FROM player_game_strength "
                         f"WHERE game_id=? GROUP BY player_id", [game_id]).set_index("player_id")
    if sk.empty:
        return None      # the score is in but the league has not posted the skaters' numbers yet: wait, do not void the legs
    gk = store.read(con, "SELECT player_id, saves FROM goalie_game WHERE game_id=?", [game_id]).set_index("player_id")
    return {"home": g.home, "away": g.away, "home_goals": int(g.home_goals), "away_goals": int(g.away_goals), "decided": g.decided,
            "reg_home": int(g.h1 + g.h2 + g.h3), "reg_away": int(g.a1 + g.a2 + g.a3), "skaters": sk, "goalies": gk}


def grade_leg(leg: dict, a: dict) -> dict:
    """Adds `actual` and `result` (won, lost or void) to a leg."""
    m = leg["market"]
    out = dict(leg)
    if m in SKATER or m == "saves":
        table = a["goalies"] if m == "saves" else a["skaters"]
        if leg["player_id"] not in table.index:
            return {**out, "actual": None, "result": "void"}
        v = int(table.at[leg["player_id"], "saves" if m == "saves" else m])
        return {**out, "actual": v, "result": "won" if v >= leg["rung"] else "lost"}
    margin = a["home_goals"] - a["away_goals"]
    total = a["home_goals"] + a["away_goals"]
    side = leg["side"]
    if m == "ml":
        won, actual = (margin > 0) == (side == a["home"]), f"{a['away']} {a['away_goals']}, {a['home']} {a['home_goals']}"
    elif m == "ml3":
        reg = a["reg_home"] - a["reg_away"]
        won = reg == 0 if side == "draw" else ((reg > 0) if side == a["home"] else (reg < 0))
        actual = f"regulation {a['reg_away']}-{a['reg_home']}"
    elif m == "spread":
        won, actual = ((margin if side == a["home"] else -margin) + leg["line"]) > 0, f"margin {margin:+d} for {a['home']}"
    else:
        if total == leg["line"]:
            return {**out, "actual": total, "result": "void"}
        won, actual = (total > leg["line"]) == (side == "over"), total
    return {**out, "actual": actual, "result": "won" if won else "lost"}


def grade_ticket(t: dict, a: dict) -> dict:
    """`a`: one game's actuals, or {game_id: actuals} for a multi-game slip (each leg names its game)."""
    multi = "home" not in a
    legs = [grade_leg(l, a[l["game_id"]] if multi else a) for l in t["legs"]]
    live = [l for l in legs if l["result"] != "void"]
    result = "void" if not live else ("won" if all(l["result"] == "won" for l in live) else "lost")
    return {**t, "legs": legs, "graded": True, "result": result, "legs_won": sum(l["result"] == "won" for l in live),
            "legs_counted": len(live),
            "final": "; ".join(f"{x['away']} {x['away_goals']}, {x['home']} {x['home_goals']} ({x['decided']})" for x in (a.values() if multi else [a])),
            "graded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def run(con, cfg=None) -> dict:
    """Grade every ungraded ticket whose game is in the store. Returns what was graded and what is still waiting."""
    if not LEDGER.exists():
        return {"graded": [], "waiting": []}
    ledger = json.loads(LEDGER.read_text())
    graded, waiting, cache = [], [], {}
    for i, t in enumerate(ledger["tickets"]):
        if t.get("graded"):
            continue
        ids = t.get("game_ids") or [t["game_id"]]
        for gid in ids:
            if gid not in cache:
                cache[gid] = actuals(con, gid)
        if any(cache[gid] is None for gid in ids):
            waiting.append(t["id"])
            continue
        ledger["tickets"][i] = grade_ticket(t, {gid: cache[gid] for gid in ids} if t.get("game_ids") else cache[ids[0]])
        graded.append(ledger["tickets"][i])
    checks = goalie_check(con, ledger, graded)
    LEDGER.write_text(json.dumps(ledger, indent=1, default=str))
    report_card(ledger)
    cashed(ledger)
    cal = calibrate.update(ledger, cfg or CONFIG) if graded else None     # owner, 28 November: learn from every grade
    return {"graded": graded, "waiting": waiting, "goalies": checks, "calibration": cal and cal["current"]}


def goalie_check(con, ledger: dict, graded: list) -> list:
    """After a slate is graded: did the goalies the slips were built on actually start? Per team, the goalie Daily
    Faceoff named when the game's slips were made, the last confirmed name before puck drop, and the real starter.
    Logged with a timestamp in nhl_goalie_check.json; each graded ticket carries its game's check."""
    by_game = {}
    for t in graded:
        for gid in t.get("game_ids") or [t["game_id"]]:
            by_game[gid] = max(by_game.get(gid, ""), t["made_at"])     # the game's last issue is what the slips stood on
    rows = []
    for gid, made_at in by_game.items():
        g = store.read(con, "SELECT g.game_id, g.date_et, g.start_utc, tg.team, tg.starter_id FROM games g "
                            "JOIN team_game tg USING (game_id) WHERE g.game_id=?", [gid])
        for r in g.itertuples():
            q = "SELECT goalie, player_id, status FROM goalie_starts WHERE team=? AND date_et=? AND known_at<=? {} ORDER BY known_at DESC LIMIT 1"
            at_slip = store.read(con, q.format(""), [r.team, r.date_et, made_at])
            conf = store.read(con, q.format("AND confirmed=1"), [r.team, r.date_et, r.start_utc.replace("Z", "+00:00")])
            name = store.read(con, "SELECT name FROM players WHERE player_id=?", [int(r.starter_id)]) if r.starter_id == r.starter_id else None
            pick = lambda d: None if d.empty else {"goalie": d.goalie.iloc[0], "player_id": None if d.player_id.iloc[0] != d.player_id.iloc[0]
                                                   else int(d.player_id.iloc[0]), "status": d.status.iloc[0]}
            a, c = pick(at_slip), pick(conf)
            actual = None if name is None else {"player_id": int(r.starter_id), "goalie": name.name.iloc[0] if len(name) else None}
            rows.append({"game_id": int(gid), "date": r.date_et, "team": r.team, "at_slip": a, "confirmed": c, "actual": actual,
                         # no record of the goalie the slips stood on (a store rebuilt after the slate) is unknown, not a miss
                         "slip_goalie_started": None if not a or not actual else a["player_id"] == actual["player_id"],
                         "confirmed_goalie_started": None if not c or not actual else c["player_id"] == actual["player_id"]})
    for t in graded:
        ids = set(t.get("game_ids") or [t["game_id"]])
        t["goalie_check"] = [{"team": r["team"], "slip_goalie_started": r["slip_goalie_started"],
                              "confirmed_goalie_started": r["confirmed_goalie_started"]} for r in rows if r["game_id"] in ids]
    if rows:
        doc = json.loads(GOALIES.read_text()) if GOALIES.exists() else {"checks": []}
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        done = {(c["game_id"], c["team"]) for c in doc["checks"]}
        doc["checks"] += [{**r, "checked_at": now} for r in rows if (r["game_id"], r["team"]) not in done]
        doc["note"] = "private: whether the goalie each slip was built on started"
        GOALIES.write_text(json.dumps(doc, indent=1, default=str))
    return rows


def report_card(ledger: dict, today: date | None = None) -> dict:
    """Per market: legs, hit rate against the average chance the model gave them, over the last 7 days and overall."""
    today = today or datetime.now(timezone.utc).date()
    rows = []
    for t in ledger["tickets"]:
        if not t.get("graded"):
            continue
        d = date.fromisoformat(t["id"][:10])
        for l in t["legs"]:
            if l["result"] != "void":
                rows.append({"date": d, "market": l["market"], "prob": l["prob"], "prob_raw": l.get("prob_raw", l["prob"]),
                             "won": int(l["result"] == "won"), "ticket": t["kind"]})
    legs = pd.DataFrame(rows)

    def card(d):
        if d.empty:
            return []
        g = d.groupby("market").agg(legs=("won", "size"), won=("won", "sum"), hit_rate=("won", "mean"), model_avg=("prob", "mean"),
                                    raw_avg=("prob_raw", "mean"))
        return [{"market": m, "legs": int(r.legs), "won": int(r.won), "hit_rate": round(float(r.hit_rate), 4),
                 "model_avg": round(float(r.model_avg), 4), "raw_avg": round(float(r.raw_avg), 4)} for m, r in g.iterrows()]

    tickets = [t for t in ledger["tickets"] if t.get("graded")]
    by_kind = {}
    for t in tickets:
        k = by_kind.setdefault(t["kind"], {"tickets": 0, "won": 0, "void": 0, "model_avg": 0.0})
        k["tickets"] += 1; k["won"] += t["result"] == "won"; k["void"] += t["result"] == "void"; k["model_avg"] += t["chance"]
    for k in by_kind.values():
        k["model_avg"] = round(k["model_avg"] / k["tickets"], 4)
    out = {"as_of": today.isoformat(), "week": card(legs[legs.date > today - timedelta(days=7)]) if len(legs) else [],
           "all_time": card(legs), "tickets": by_kind,
           "note": "private: results are reported to the owner, not posted on the site"}
    REPORT.write_text(json.dumps(out, indent=1))
    return out


def cashed(ledger: dict) -> dict:
    """The winning slips, for the site's "Cashed slips" tab (owner, 24 November 2026). Winning slips only: the page
    says so, shows no count of slips issued or lost, and the full record stays in the private report card.
    A won slip with a void leg is left off: it was settled on the legs that stood, at their price, not at the chance
    and price the slip was issued at (master session, 4 December 2026, until the owner chooses how to show them)."""
    slips = []
    for t in ledger["tickets"]:
        if t.get("graded") and t.get("result") == "won" and not t.get("made_after_start") \
                and not any(l.get("result") == "void" for l in t["legs"]):
            slips.append({"id": t["id"], "date": t["id"][:10], "title": t["title"], "game": t.get("game") or " + ".join(t.get("games", [])),
                          "final": t["final"], "made_at": t["made_at"], "chance": t["chance"], "fair_price": t["fair_price"],
                          "rungs_verified": t.get("rungs_verified", False), "priced": t.get("priced", False),
                          "legs": [{"label": l["label"], "prob": l["prob"], "actual": l["actual"], "price": l.get("price")} for l in t["legs"]
                                   if l["result"] == "won"]})
    out = {"slips": sorted(slips, key=lambda s: s["id"], reverse=True),
           "note": "winning slips only; losing slips are not shown here"}
    CASHED.write_text(json.dumps(out, indent=1, default=str))
    site_cashed(out)
    return out


def site_cashed(out: dict, site: Path | None = None) -> bool:
    """The site file carries its own copy of the winners, written when a slate is exported. A grade with no slate run
    after it (the league's days off) left the Cashed slips tab a night behind (23 December 2026: the 22 December
    winners were missing), so every grade puts the new list in the site file too. Nothing else in the file is touched."""
    site = site or CASHED.parent / "nhl_site.json"
    if not site.exists():
        return False
    doc = json.loads(site.read_text())
    doc["cashed"] = out["slips"]
    site.write_text(json.dumps(doc, indent=1, default=str))
    return True
