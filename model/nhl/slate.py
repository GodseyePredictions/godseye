"""One date's slate: gates, game sim, props, correlation, tickets, for every game that has not started.

Output: nhl/output/nhl_slate.json (what the site shows) and nhl/output/nhl_ledger.json (every ticket with
the time it was made, locked once its game starts, graded by grade.py). Picks come only from this engine.
"""
import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from nhl import audit_export, calibrate, context, explain, gates as gates_mod, props, store, tickets
from nhl.ingest import refs
from nhl.sim import game_sim

OUT = Path(__file__).parent / "output"
SLATE, LEDGER, SITE = OUT / "nhl_slate.json", OUT / "nhl_ledger.json", OUT / "nhl_site.json"
CASHED = OUT / "nhl_cashed.json"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def latest(con, table: str, key: str, as_of: str, where: str = "1=1", params=()) -> pd.DataFrame:
    return store.read(con, f"SELECT t.* FROM {table} t JOIN (SELECT {key} k, MAX(known_at) m FROM {table} WHERE known_at <= ? AND {where} "
                           f"GROUP BY {key}) x ON t.{key} = x.k AND t.known_at = x.m WHERE {where}", [as_of, *params, *params])


def latest_prices(con, game_id: int, as_of: str) -> list[dict]:
    """The most recent price of every listed line for a game, whichever pull it came from: a later pull of one source
    (the NHL partner feed) must not hide the props an earlier pull of another (The Odds API) found."""
    keys = "source, book, market, player_name, side, line"
    return store.read(con, f"""SELECT o.* FROM odds o JOIN (SELECT {keys}, MAX(known_at) k FROM odds WHERE game_id = ? AND known_at <= ?
                                GROUP BY {keys}) m USING ({keys}) WHERE o.game_id = ? AND o.known_at = m.k""",
                      [game_id, as_of, game_id]).to_dict("records")


def board_for_game(odds_rows: list, cfg) -> tuple[list, str | None]:
    """Owner, 30 November 2026: a game with a hand-entered bet365 board (data/manual/bet365/) is built on that board alone,
    so every leg on its slips is a rung bet365 lists, at bet365's price, and one slip is one book. Other games keep the
    feed's books (sources.odds_books). Off with sources.hand_board_only false."""
    if not cfg["sources"].get("hand_board_only", True):
        return odds_rows, None
    sheet = [r for r in odds_rows if r.get("source") == "csv"]
    if not sheet:
        return odds_rows, None
    books = ", ".join(sorted({str(r.get("book")) for r in sheet}))
    return sheet, f"built on the hand-entered {books} board only: every leg is a rung {books} lists, at its price"


def run_game(game: dict, ctx: dict, tables, con, cfg, as_of: str, n: int | None = None, recent: dict | None = None) -> dict:
    home, away = game["home"], game["away"]
    goalie_rows = latest(con, "goalie_starts", "team", as_of, "date_et = ?", [game["date_et"]]).to_dict("records")
    lines = ctx["lines"] if ctx.get("lines") is not None else pd.DataFrame()
    line_rows = lines[lines.team.isin([home, away])].to_dict("records") if len(lines) else []
    clean = lambda v: None if v is None or (isinstance(v, float) and pd.isna(v)) else v
    line_rows = [{k: clean(v) for k, v in r.items()} for r in line_rows]
    line_rows = [{**r, "player_id": None if r["player_id"] is None else int(r["player_id"])} for r in line_rows]
    G = gates_mod.game_gates(game, goalie_rows, line_rows, cfg)
    if cfg["gates"].get("preview"):                               # said, not enforced: the final run enforces them
        G["notes"] = [n.split(":")[0] + ": legs that depend on it are re-run once it is confirmed" for n in G["notes"]]
    flags = gates_mod.lineup_flags(line_rows)
    rosters, absent = {}, {}
    for t in (home, away):
        rosters[t] = context.roster(ctx, t, cfg)
        absent[t] = context.absent_share(ctx, t, set(rosters[t].player_id), cfg) if G["lines"][t]["ok"] else {}
    gk = {}
    for t in (home, away):
        g = G["goalies"][t]
        pid = None if g["player_id"] is None or pd.isna(g["player_id"]) else int(g["player_id"])
        gk[t] = context.goalie_input(ctx, pid, g["goalie"]) if g["goalie"] else None
        if gk[t]:
            gk[t]["player_id"] = pid
    ra = store.read(con, "SELECT name FROM ref_assignments WHERE date_et=? AND home=? AND role='referee'", [game["date_et"], home])
    crew = refs.crew_factor(list(ra.name), ctx["ref_rates"], cfg) if len(ra) else {"factor": 1.0, "referees": []}
    gctx = {**ctx, "goalies": gk, "crew_factor": crew["factor"], "spots": context.spots_for(tables, game["game_id"]), "absent": absent}
    lam = game_sim.team_lambdas(home, away, gctx, cfg)
    S = game_sim.simulate(lam, home, away, ctx["K"], cfg, n=n, seed=cfg["sim"]["seed"] + int(game["game_id"]) % 100000)
    summ = game_sim.summary(S, cfg)
    odds_rows, board_note = board_for_game(latest_prices(con, game["game_id"], as_of), cfg)
    lines_priced = game_sim.price_markets(S, odds_rows, cfg)
    prop_prices = any(r["market"] in tickets.PROP_MARKETS + ("goals", "saves") for r in odds_rows)
    if cfg["gates"].get("require_book_rung") and not odds_rows:
        G["notes"].insert(0, "no listed prices for this game: the odds feed did not return it, so no slip is issued")
    elif cfg["gates"].get("require_book_rung") and not prop_prices:
        G["notes"].insert(0, "no listed prop prices for this game: the odds feed returned only game lines, so no prop leg can be used")
    if board_note:
        G["notes"].insert(0, board_note)
    PS = props.simulate(S, rosters, gctx, cfg, game_id=game["game_id"], goalies={t: gk[t] or {} for t in (home, away)})
    ex = explain.Explainer(PS, S, lam, gctx, recent or {}, lines_priced, summ, S.n)
    T = tickets.build(PS, S, G, flags, odds_rows, summ, lines_priced, cfg, explain=ex)
    reads = []
    if tickets.request_mix_on({"away": away, "home": home, "date_et": game["date_et"]}, cfg):   # owner, 7 December 2026
        mix, mnotes = tickets.request_mix(T["legs"], cfg, explain=ex)
        T["tickets"] += mix
        T.setdefault("notes", []).extend(mnotes)
        reads = tickets.unlisted_reads(PS, S, cfg)
    if tickets.request_mix_on({"away": away, "home": home, "date_et": game["date_et"]}, cfg, key="request_pgs"):  # owner, 16 December 2026
        pgs, gnotes = tickets.request_mix(T["legs"], cfg, explain=ex, key="request_pgs")
        T["tickets"] += pgs
        T.setdefault("notes", []).extend(gnotes)
    if tickets.request_mix_on({"away": away, "home": home, "date_et": game["date_et"]}, cfg, key="request_hb"):  # owner, 7 December 2026
        hb, hnotes, steps = tickets.request_hb(T["legs"], tickets.paper_legs(PS, S, cfg), cfg, explain=ex)
        T["tickets"] += hb
        T.setdefault("notes", []).extend(hnotes)
        T["sog_steps"] = steps
        T["sog_board"] = sorted([{"player": l["player"], "team": l["team"], "rung": l["rung"], "prob": round(l["p"], 4), "price": l["price"],
                                  "matchup": l.get("matchup")} for l in T["legs"] if l["market"] == "sog" and l.get("price") is not None],
                                key=lambda x: (x["player"], x["rung"]))
    if tickets.request_mix_on({"away": away, "home": home, "date_et": game["date_et"]}, cfg, key="request_deep"):  # owner, 9 December 2026
        only = (cfg["tickets"]["request_deep"].get("sizes_by_date") or {}).get(str(game["date_et"]))
        have = {t["kind"] for t in T["tickets"]}                        # on such a date a size the game has a standing slip for is not built again
        deep, dnotes = tickets.request_deep(T["legs"], cfg, explain=ex, sizes=only and [x for x in only if f"sgp{x}" not in have])
        T["tickets"] += deep
        T.setdefault("notes", []).extend(dnotes)
    if tickets.request_mix_on({"away": away, "home": home, "date_et": game["date_et"]}, cfg, key="request_sog2"):  # owner, 14 December 2026
        sp, snotes = tickets.request_sog2(T["legs"], cfg, explain=ex)
        T["tickets"] += sp
        T.setdefault("notes", []).extend(snotes)
    if tickets.request_mix_on({"away": away, "home": home, "date_et": game["date_et"]}, cfg, key="request_pg"):  # owner, 14 December 2026
        pg, pnotes = tickets.request_pg(T["legs"], cfg, explain=ex)
        px, xnotes = tickets.request_pg_extra(T["legs"], cfg, explain=ex)
        pg, pnotes = pg + px, pnotes + xnotes
        T["tickets"] += pg
        T.setdefault("notes", []).extend(pnotes)
    if tickets.request_hm_on(game, cfg):                               # owner, 21 December 2026: higher milestones, a trial
        hm, hmnotes = tickets.request_hm(T["legs"], cfg, explain=ex)
        T["tickets"] += hm
        T.setdefault("notes", []).extend(hmnotes)
    gates_ok = G["goalies_ok"] and all(v["ok"] for v in G["lines"].values())
    probs = game_sim.market_probs(S)
    fair = lambda k: {"prob": round(probs[k], 4), "fair_price": tickets.fair_american(probs[k])}
    proj = []
    for j, r in enumerate(PS.players.itertuples()):
        proj.append({"player_id": int(r.player_id), "player": r.name, "team": r.team, "pos": r.group, "toi_min": round(r.total / 60, 1),
                     "line": r.ev_slot, "pp": r.pp_unit, "notes": r.notes,
                     **{m: round(float(PS.data[m][:, j].mean()), 2) for m in ("sog", "pts", "goals", "ast", "hits", "blk")},
                     "atg": round(float((PS.data["goals"][:, j] >= 1).mean()), 4)})
    standing = [t for t in T["tickets"] if not t.get("filled")]       # an on-request slip with unlisted rungs says so on itself
    paper = not all(t["rungs_verified"] for t in standing) if standing else True
    label = f"{away} @ {home}"
    for t in T["tickets"]:
        t["id"] = f"{game['date_et']}-{away}-{home}-{t['kind']}"
        t["game"], t["game_id"], t["made_at"], t["start_utc"] = label, game["game_id"], as_of, game["start_utc"]
        for l in t["legs"]:
            l["game"], l["game_id"] = label, game["game_id"]
    for l in T["legs"]:
        l["game"], l["game_id"] = label, game["game_id"]
        if l["market"] in cfg["tickets"]["multi"]["lotto_markets"] and cfg["tickets"]["multi"]["lotto_leg_prob"][0] <= l["p"] <= cfg["tickets"]["multi"]["lotto_leg_prob"][1]:
            l["why"] = ex(l)
        elif l.get("rung") == 1 and ((l["market"] == "goals" and l["p"] >= cfg["tickets"]["atg_min_prob"])
                                     or (l["market"] in ("pts", "ast") and l["p"] >= cfg["tickets"]["multi"]["points_min_prob"])):
            l["why"] = ex(l)                                      # legs the scorer and points parlays may carry
    if T.get("multi_part"):
        for l in T["multi_part"]["legs"]:
            l["game"], l["game_id"] = label, game["game_id"]
    return {"game_id": game["game_id"], "label": label, "home": home, "away": away, "date_et": game["date_et"],
            "start_utc": game["start_utc"], "venue": game.get("venue"), "gates": G, "referees": crew,
            "expected": {t: {"goals": round(lam[t]["lam"], 3), "sog": round(lam[t]["sog_mean"], 1), "pp_min": round(lam[t]["pp_sec"] / 60, 2),
                             "steps": lam[t]["steps"]} for t in (home, away)},
            "sim": summ,
            "fair": {"moneyline": {home: fair(("ml", home, 0.0)), away: fair(("ml", away, 0.0))},
                     "puck_line": {f"{home} -1.5": fair(("spread", home, -1.5)), f"{away} +1.5": fair(("spread", away, 1.5)),
                                   f"{away} -1.5": fair(("spread", away, -1.5)), f"{home} +1.5": fair(("spread", home, 1.5))},
                     "totals": {f"over {l}": fair(("total", "over", l)) for l in (5.5, 6.5)},
                     "regulation": {home: fair(("ml3", home, 0.0)), "draw": fair(("ml3", "draw", 0.0)), away: fair(("ml3", away, 0.0))}},
            "game_lines": lines_priced,
            "goalies": {t: {k: v for k, v in PS.goalies[t].items() if k not in ("saves", "pulled")} for t in (home, away)},
            "moneyline": T.get("moneyline"),
            "line_pick": _line_out(T.get("line_pick")),
            "tickets": T["tickets"], "pool": T["pool"], "removed": T["removed"][:60], "removed_count": len(T["removed"]),
            "notes": G["notes"] + T.get("notes", []), "projections": sorted(proj, key=lambda x: -x["toi_min"]),
            "paper": paper, "sims": S.n, "gates_ok": bool(gates_ok), "preview": bool(cfg["gates"].get("preview")),
            "prop_prices": bool(prop_prices or not cfg["gates"].get("require_book_rung")),
            "_legs": T["legs"], "_explain": ex, "_multi_part": T.get("multi_part"), "_line_pick": T.get("line_pick"),
            "goalies_ok": bool(G["goalies_ok"]), "unlisted_reads": reads,
            "sog_steps": T.get("sog_steps", []), "sog_board": T.get("sog_board", [])}


def _line_out(l: dict | None) -> dict | None:
    """The game-lines Algo Pick of one game (owner, 5 December 2026), without its simulated hits."""
    if not l:
        return None
    return {"label": l["label"], "market": l["market"], "side": l["side"], "line": l["line"], "prob": round(l["p"], 4),
            "prob_raw": round(l.get("p_raw", l["p"]), 4), "price": l.get("price"), "book": l.get("book"), "bar": l["bar"], "clears": l["clears"],
            "fair_price": tickets.fair_american(l["p"])}


def _site_leg(l: dict) -> dict:
    return {k: l.get(k) for k in ("label", "market", "team", "prob", "price", "book", "matchup", "rung_verified", "why", "game")}


_SIZES = {"single": 1, "double": 2, "triple": 3, "quadruple": 4}
_NOTE_SETS = ((re.compile(r"anytime scorer (single|double|triple|quadruple)"), lambda m: ("sc", _SIZES[m.group(1)])),
              (re.compile(r"anytime props (\d)-leg"), lambda m: ("anyx", int(m.group(1)))),
              (re.compile(r"points & assists (\d)-leg"), lambda m: ("pax", int(m.group(1)))))


TRIM_NOTE = "Stopped on the trimmed card (owner, 21 December 2026): no new one is issued unless the owner asks for it by name."
_TRIM_SETS = ((re.compile(r"very-game"), lambda m: "scall"), (re.compile(r"goals & assists (\d)-leg"), lambda m: f"pgax{m.group(1)}"),
              (re.compile(r"[Ll]otto"), lambda m: "lotto"), (re.compile(r"(\d)-game slip"), lambda m: f"multi{m.group(1)}"))


def trimmed(notes: list, cfg) -> list:
    """The notes about slips still on the card: one about a stopped type is dropped (owner, 21 December 2026)."""
    out = []
    for n in notes:
        k = _note_set(n)
        kinds = [f"{k[0]}{k[1]}"] if k else [key(m) for rx, key in _TRIM_SETS for m in [rx.search(n)] if m]
        if not any(tickets.stopped(x, cfg) for x in kinds):
            out.append(n)
    return out


def _note_set(note: str):
    """The slip set a multi-game note is about: ("sc", 3) for the anytime scorer triples, ("anyx", 5), ("pax", 3)."""
    for rx, key in _NOTE_SETS:
        m = rx.search(note)
        if m:
            return key(m)
    return None


REFILL_TITLE = " · games still to start"


def join_locked(new: list, locked: list, date_et) -> list:
    """The slips across games on the board: this run's, then every one already locked, as issued. A slip that locked at
    its first puck drop no longer holds its kind's place for the day (owner, 12 December 2026: "update the 1:30 NHL
    Parlay sections"): the games still open get their own slip of that kind, built by the same rules from their legs
    alone. It keeps the kind and takes its own id, named by the start window it is the day's slip for (-w2, -w3). It
    carries `refill_of`, the locked slip it stands beside, and its title says it is for the games still to start."""
    held, last = {}, {}
    for t in locked:
        held[t["kind"]] = held.get(t["kind"], 0) + 1
        last[t["kind"]] = t["id"]
    # the day's one lotto is not issued twice (owner, 1 December: nothing under 5% but one labelled lotto a day): once
    # it has locked, a later window gets none, as on the cross-sport refills
    new = [t for t in new if not (t["kind"] == "lotto" and held.get("lotto"))]
    for t in new:
        if held.get(t["kind"]):
            t["window"] = held[t["kind"]] + 1
            t["id"] = f"{date_et}-{t['kind']}-w{t['window']}"
            t["refill_of"] = last[t["kind"]]                            # named as the cross-sport refills are (master session, 12 December)
            if t.get("title") and not t["title"].endswith(REFILL_TITLE):
                t["title"] += REFILL_TITLE
    return new + locked


def merge_notes(new: list, old: list, locked) -> list:
    """What the slate says about its multi-game slips once some are locked. A slip that locked at its first puck drop
    stays on the board, while the latest run sees only the games still open. So a note from the latest run that says
    none of a set is issued is dropped when a locked slip of that set is on the board, and what the earlier run said
    about that set (that it is a labelled longshot, say) is kept. With nothing locked the latest notes stand as they are."""
    held = set()
    for kind in locked:
        m = re.match(r"(sc|anyx|pax)(\d)", kind)
        if m:
            held.add((m.group(1), int(m.group(2))))
    out = [n for n in new if not (n.startswith("No ") and _note_set(n) in held)]
    said = {_note_set(n) for n in out}
    return out + [n for n in old if _note_set(n) in held and not n.startswith("No ") and _note_set(n) not in said]


def site_export(slate: dict, cfg) -> dict:
    """What the website shows: tonight's games, their slips and projections. No results, no ledger."""
    games = []
    for g in slate["games"]:
        games.append({
            "id": str(g["game_id"]), "label": g["label"], "home": g["home"], "away": g["away"], "start_utc": g["start_utc"],
            "venue": g["venue"], "paper": g["paper"], "early": bool(g.get("early")), "made_after_start": g.get("made_after_start", False), "notes": g["notes"],
            "prop_prices": g.get("prop_prices", True),
            "goalies": {t: {"name": v["goalie"], "status": v["status"], "ok": v["ok"]} for t, v in g["gates"]["goalies"].items()},
            "lines_ok": {t: v["ok"] for t, v in g["gates"]["lines"].items()},
            "referees": [r["name"] for r in g["referees"]["referees"]],
            "sim": g["sim"], "expected": g["expected"], "fair": g["fair"],
            "game_lines": [{k: l[k] for k in ("book", "market", "side", "line", "price", "model_prob", "implied_prob", "edge", "tier")}
                           for l in g["game_lines"]],
            "saves": {t: {"name": v.get("name"), "expected": v.get("expected_saves"), "pull_prob": v.get("pull_prob")}
                      for t, v in g["goalies"].items()},
            "moneyline": g.get("moneyline"), "line_pick": g.get("line_pick"),
            "tickets": [{"id": t["id"], "kind": t["kind"], "title": t["title"], "chance": t["chance"], "miss": t["miss"],
                         "book_price": t.get("book_price"), "lift": t["lift"], "priced": t["priced"], "rungs_verified": t["rungs_verified"],
                         "edge": t.get("edge"), "book": t.get("book"), "kelly_stake": t.get("kelly_stake"),
                         **({"relaxed": True, "filled": True, "note": t.get("note") or ""} if t.get("relaxed")
                            else {"note": t["note"]} if t.get("note") else {}),         # a standing slip's line is information
                         "legs": [_site_leg(l) for l in t["legs"]]}
                        for t in g["tickets"]],
            "removed_count": g["removed_count"],
            "projections": [{k: p[k] for k in ("player", "team", "pos", "toi_min", "line", "pp", "sog", "pts", "goals", "ast", "hits", "blk", "atg")}
                            for p in g["projections"][:40]]})
    out = lambda t: {"id": t["id"], "kind": t["kind"], "title": t["title"], "chance": t["chance"], "miss": t["miss"], "book_price": t.get("book_price"),  # noqa: E731
                     "games": t["games"], "how_chosen": t.get("how_chosen"), "rungs_verified": t["rungs_verified"], "priced": t["priced"],
                     "start_utc": t["start_utc"], "includes_early": t.get("includes_early", []), "longshot": bool(t.get("longshot")),
                     "relaxed": bool(t.get("relaxed")), "note": t.get("note") or "",
                     "legs": [_site_leg(l) for l in t["legs"]]}
    # the moneyline parlays and the game-lines Algo Pick (owner, 5 December 2026) have their own lists: several are built
    # on the owner's request under the bar, so the cross-game builders, which read `multi`, never join them
    multi = [out(t) for t in slate.get("multi", []) if not t.get("section")]
    sections = {k: [out(t) for t in slate.get("multi", []) if t.get("section") == k] for k in ("moneyline", "lines", "points")}
    cashed = json.loads(CASHED.read_text()) if CASHED.exists() else {"slips": []}
    return {"date": slate["date"], "made_at": slate["made_at"], "status": slate["status"], "preview": slate.get("preview", False),
            "early": slate.get("early", False), "mixed": slate.get("mixed", False),
            "prop_prices_unavailable": bool(games) and not any(g["prop_prices"] for g in games),
            "sims": cfg["sim"]["n_sims"], "floor": cfg["tickets"]["floor_prob"], "games": games, "multi": multi,
            "multi_notes": slate.get("multi_notes", []),
            "moneyline_parlays": sections["moneyline"], "game_line_slips": sections["lines"],
            "moneyline_parlay_notes": slate.get("moneyline_parlay_notes", []), "game_line_notes": slate.get("game_line_notes", []),
            "points_parlays": sections["points"],
            # a size kept as issued after its first game started is still on the page: a later run's "No points-only N-leg" does not go beside it
            "points_parlay_notes": [n for n in slate.get("points_parlay_notes", [])
                                    if not any(n.startswith(f"No points-only {t['legs'].__len__()}-leg") for t in sections["points"])],
            "scorer_board": slate.get("scorer_board", []),
            "cashed": cashed["slips"], "skipped": slate["skipped"]}


def run(con, cfg, date_et: str, as_of: str | None = None, include_started: bool = False) -> dict:
    """Every game of the date that has not started (or all of them with include_started, for a late paper run)."""
    as_of = as_of or now_iso()
    cal = calibrate.load() if cfg.get("calibration", {}).get("enabled") else {}
    cfg = {**cfg, "calibration_state": cal}                       # owner, 28 November: probabilities learn from graded legs
    tables = context.Tables.load(con, cfg)
    sched = tables.schedule[tables.schedule.date_et == date_et].sort_values("start_utc").to_dict("records")
    lines = store.read(con, "SELECT l.* FROM lines l JOIN (SELECT team, MAX(known_at) k FROM lines WHERE known_at <= ? GROUP BY team) m "
                            "ON l.team = m.team AND l.known_at = m.k", [as_of])
    season = int(sched[0]["season"]) if sched else cfg["seasons"]["current"]
    asked = (cfg["gates"].get("only_games") or {}).get(str(date_et))  # the owner asked for part of the day: the other games wait for their own run
    not_asked = [f"{g['away']} @ {g['home']}" for g in sched if asked and f"{g['away']}@{g['home']}" not in asked]
    sched = [g for g in sched if not asked or f"{g['away']}@{g['home']}" in asked]
    preview = bool(cfg["gates"].get("preview"))
    early = preview and bool(cfg["gates"].get("issue_early"))
    fallback = bool(cfg["gates"].get("early_fallback")) and not preview
    hold = bool(cfg["toi"].get("hold_promotions_until_confirmed"))
    ctx = context.build(tables, as_of, season, cfg, lines, hold_promotions=hold and preview)
    early_ctx = {}                                                # owner, 28 November: early cards keep a promoted player's usual minutes

    def ctx_early():
        if not hold:
            return ctx
        if "c" not in early_ctx:
            early_ctx["c"] = context.build(tables, as_of, season, cfg, lines, K=ctx["K"], hold_promotions=True)
        return early_ctx["c"]

    recent = explain.recent_form(tables, as_of)
    games, skipped = [], [f"{x}: not run yet" for x in not_asked]
    audits = {}
    prev = json.loads(SLATE.read_text()) if SLATE.exists() else {}
    kept = {g["game_id"]: g for g in prev.get("games", [])} if prev.get("date") == date_et else {}
    for g in sched:
        started = g["start_utc"].replace("Z", "+00:00") <= as_of
        if started and not include_started:
            if g["game_id"] in kept:                              # under way: its slips were locked at puck drop and stay on the board
                games.append(kept[g["game_id"]])
            else:
                skipped.append(f"{g['away']} @ {g['home']}: already started")
            continue
        try:
            out = run_game(g, ctx, tables, con, cfg, as_of, recent=recent)
            out["early"] = early
            if fallback and not out["gates_ok"]:                  # not confirmed yet: re-issued as early, on today's personnel
                ecfg = copy.deepcopy(cfg)
                ecfg["gates"]["preview"] = True
                out = run_game(g, ctx_early(), tables, con, ecfg, as_of, recent=recent)
                out["early"] = True
            out["made_after_start"] = bool(started)
            if not started:                                       # what "Build Your SGP" scores a member's slip from (owner, 18 December 2026)
                audits[out["game_id"]] = audit_export.game_audit(out, out["_legs"], cfg, out["_explain"])
            games.append(out)
        except Exception as e:                                    # one game's failure must not lose the slate
            skipped.append(f"{g['away']} @ {g['home']}: not run ({type(e).__name__}: {e})")
    live = [g for g in games if "_legs" in g and not g.get("made_after_start")]
    ready = [{"game_id": g["game_id"], "label": g["label"], "legs": g["_legs"], "multi_part": g["_multi_part"],
              "gates_ok": g["gates_ok"] or preview, "goalies_ok": g.get("goalies_ok", True), "line_pick": g.get("_line_pick"),
              "early": bool(g.get("early"))} for g in live]
    multis = tickets.multi_game(ready, cfg)
    lot = tickets.lotto(ready, cfg)
    if lot is None and fallback:                                  # too few confirmed games for a longshot: early games may join, labelled
        lot = tickets.lotto([{**r, "gates_ok": True} for r in ready], cfg)
        if lot:
            lot["includes_early"] = sorted({l["game"] for l in lot["legs"]} & {g["label"] for g in live if g.get("early")})
    multis += [lot] if lot else []
    kept_multi = prev.get("multi", []) if prev.get("date") == date_et else []
    locked_all = [t for t in kept_multi if t["start_utc"].replace("Z", "+00:00") <= as_of]          # its first game is under way
    locked = {t["kind"]: t for t in locked_all}
    early_games = {g["label"] for g in live if g.get("early")}
    # the day's one labelled longshot (owner, 1 December): the lotto ticket, else the first anytime props size under the
    # bar. One that is already locked keeps the place. The scorer triples and quadruples are their own exception (owner,
    # 2 December) and do not use it.
    free = lot is None and not any(t["kind"] == "lotto" or (t.get("longshot") and not t["kind"].startswith("sc")) for t in locked.values())
    # the anytime goal scorer singles, doubles, triples and quadruples (owner, 2 December): confirmed games first; early
    # games fill what is left of a size, labelled
    usable = [{**r, "gates_ok": True, "early": not r["gates_ok"]} for r in ready] if fallback else ready
    sp, sp_notes = tickets.scorer_props(usable, cfg)
    multis += sp
    # one scorer from every game on one slip (owner, 2 December). Once its first game is under way it is locked, and
    # what was said about it when it was made stays with it
    every, every_notes = tickets.scorer_every_game(usable, cfg)
    if every is None and "scall" in locked:
        every_notes = list(locked["scall"].get("notes") or [])
    multis += [every] if every else []
    sp_notes += every_notes
    # the points & assists single, double, triple and quadruple (owner, 1 December); confirmed games first, early games
    # may join when there are too few, labelled
    pp = tickets.player_parlays(ready, cfg)
    if fallback:
        have = {t["kind"] for t in pp}
        for t in tickets.player_parlays([{**r, "gates_ok": True} for r in ready], cfg):
            if t["kind"] not in have:
                t["includes_early"] = sorted({l["game"] for l in t["legs"]} & early_games)
                pp.append(t)
    multis += pp
    # the 2- to 6-leg anytime props (owner, 2 December): confirmed games first; early games may join, labelled
    one_longshot = free                                                        # the day's one labelled longshot is still free
    ap, ap_notes = tickets.anytime_props(ready, cfg, longshot=one_longshot)
    if fallback:
        have = {t["kind"] for t in ap}
        more, ap_notes = tickets.anytime_props([{**r, "gates_ok": True} for r in ready], cfg,
                                               longshot=one_longshot and not any(t.get("longshot") for t in ap))
        for t in more:
            if t["kind"] not in have:
                t["includes_early"] = sorted({l["game"] for l in t["legs"]} & early_games)
                ap.append(t)
    multis += ap
    # owner, 5 December 2026: points, goals & assists combos; moneyline parlays; the game-lines Algo Pick; the scorer board
    every_ready = [{**r, "gates_ok": True} for r in ready] if fallback else ready
    cp, cp_notes = tickets.combo_props(ready, cfg)
    if fallback:
        have = {t["kind"] for t in cp}
        more, cp_notes = tickets.combo_props(every_ready, cfg)
        for t in more:
            if t["kind"] not in have:
                t["includes_early"] = sorted({l["game"] for l in t["legs"]} & early_games)
                cp.append(t)
    multis += cp
    ap_notes += cp_notes
    mlp, mlp_notes = tickets.moneyline_parlays(ready, cfg)
    gls, gl_notes = tickets.game_line_slips(ready, cfg)
    multis += mlp + gls
    # owner, 11 December 2026: a points-only 6-leg and 8-leg across games; confirmed games first, early games may join, labelled
    ptp, ptp_notes = tickets.points_parlays(ready, cfg)
    if fallback:
        have = {t["kind"] for t in ptp}
        more, ptp_notes = tickets.points_parlays(every_ready, cfg)
        for t in more:
            if t["kind"] not in have:
                t["includes_early"] = sorted({l["game"] for l in t["legs"]} & early_games)
                ptp.append(t)
    multis += ptp
    # the trimmed card (owner, 21 December 2026): a stopped type is not issued, and its section says so
    multis = [t for t in multis if not tickets.stopped(t["kind"], cfg)]
    sp_notes, ap_notes = trimmed(sp_notes, cfg), trimmed(ap_notes, cfg)
    if all(tickets.stopped(f"mlp{n}", cfg) for n in (3, 4, 5, 6)):
        mlp_notes = [TRIM_NOTE]
    if all(tickets.stopped(f"gl{n}", cfg) for n in (3, 4, 5)):
        gl_notes = [TRIM_NOTE]
    if all(tickets.stopped(f"ptsm{n}", cfg) for n in (6, 8)):
        ptp_notes = [TRIM_NOTE]
    board = tickets.scorer_board(usable, cfg)
    # the day's minimum price (owner, 4 December): a slip under it is not issued, and the notes give its chance and price
    price_notes = []
    for t in [t for t in multis if not tickets.pays_minimum(t["legs"], cfg)]:
        multis.remove(t)
        n = tickets.short_note(t, cfg)
        price_notes.append(n[0].upper() + n[1:] + ".")
    starts = {g["game_id"]: g["start_utc"] for g in games}
    for t in multis:
        t["id"] = f"{date_et}-{t['kind']}"
        t["made_at"], t["start_utc"] = as_of, min(starts[i] for i in t["game_ids"])
    multis = join_locked(multis, locked_all, date_et)
    for g in games:
        g.pop("_legs", None); g.pop("_multi_part", None); g.pop("_line_pick", None); g.pop("_explain", None)
    mixed = any(g.get("early") for g in games) and not early
    multi_notes = merge_notes(sp_notes + ap_notes + price_notes, prev.get("multi_notes", []) if prev.get("date") == date_et else [], locked)
    slate = {"date": date_et, "made_at": as_of, "games": games, "multi": multis, "multi_notes": multi_notes,
             "moneyline_parlay_notes": mlp_notes, "game_line_notes": gl_notes, "points_parlay_notes": ptp_notes, "scorer_board": board, "skipped": skipped, "preview": preview and not early,
             "early": early, "mixed": mixed, "calibration": calibrate.describe(cal),
             "status": ("gated where goalies and lines are confirmed; the rest are early slips on the latest personnel, re-run before puck drop"
                        if mixed else"early card: issued before goalies and lines were confirmed; each game is re-issued once they are" if early else
                        "preview: goalies and lines are not all confirmed yet, so these slips are not final and are not being graded"
                        if preview else "test slate: no NHL market has been validated against closing lines yet")}
    OUT.mkdir(exist_ok=True)
    SLATE.write_text(json.dumps(slate, indent=1, default=str))
    SITE.write_text(json.dumps(site_export(slate, cfg), indent=1, default=str))
    audit_export.write(slate, audits, SITE.with_name(audit_export.AUDIT.name))
    if preview and not early:
        return slate                                              # a preview is shown, never logged or graded
    ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {"tickets": []}
    by_id = {t["id"]: t for t in ledger["tickets"]}
    entries = [({k: v for k, v in t.items() if k != "pairs"}, g["paper"], g["made_after_start"], bool(g.get("early"))) for g in games for t in g["tickets"]]
    entries += [(t, not t["rungs_verified"], False, early) for t in multis]
    reissued = {g["game_id"] for g in games if g["start_utc"].replace("Z", "+00:00") > as_of}
    fresh = {t["id"] for t, *_ in entries}
    for tid in [i for i, t in by_id.items() if t.get("game_id") in reissued and i not in fresh and not t.get("graded")]:
        del by_id[tid]                                            # a slip this run no longer issues for an open game is withdrawn
    # the same for the slips across games (2-game, 3-game, lotto): one this run no longer issues, whose first game has not
    # started, is withdrawn too, so the ledger never grades a slip the site stopped showing
    for tid in [i for i, t in by_id.items() if t.get("game_ids") and str(i).startswith(date_et) and i not in fresh and not t.get("graded")
                and t["start_utc"].replace("Z", "+00:00") > as_of]:
        del by_id[tid]
    for t, paper, late, is_early in entries:
        old = by_id.get(t["id"])
        if old and (old.get("graded") or old["start_utc"].replace("Z", "+00:00") <= as_of):
            continue                                              # locked at puck drop
        if t["start_utc"].replace("Z", "+00:00") <= as_of and not late:
            continue
        by_id[t["id"]] = {**t, "paper": paper, "made_after_start": late, "graded": False, "early": is_early}
    ledger["tickets"] = sorted(by_id.values(), key=lambda t: (t["start_utc"], t["id"]))
    LEDGER.write_text(json.dumps(ledger, indent=1, default=str))
    return slate
