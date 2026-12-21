"""The NFL "Cashed slips" showcase, kept up from the graded slip ledger (model/nfl/outputs/cashed_slips.json).

Winning slips only. A slip goes on when it is graded won and every one of its legs won. A slip with a void leg is left
off: it was settled on the legs that stood, at their price, so the chance and price it was issued at do not describe it
(CLAUDE.md, "A winner with a void leg is left off every Cashed slips tab"). The same legs in the same week are listed
once, whatever the slip was called. The anytime-TD board's singles that scored are added the same way.

A slip is shown at its listed price when it carries one. The day's slips carry none while the rungs come from ESPN, so
they are shown at the algorithm's fair price for its own chance; the page says so.

The showcase is public. Counts of slips issued or lost are never part of an entry.
"""
from datetime import datetime, timezone

KIND = {"sgp": "SGP", "rush": "SGP", "lotto": "SGP", "combo": "SGP", "sgp_atd": "SGP+TD", "sgp_atd2": "SGP+TD", "sgp_atd3": "SGP+TD",
        "atd": "ATD", "atd_carry": "ATD", "atd_lotto": "ATD"}
UNIT = {"rec": "receptions", "rec_yds": "rec yds", "rush_yds": "rush yds", "pass_yds": "pass yds", "pass_att": "pass attempts",
        "carries": "carries", "pass_td": "pass TD", "atd": "TD"}
WAGER_RANGE = (30, 250)         # the wager on every cashed slip (owner, 21 December 2026; was 53 to 112), as src/lib/cashed.ts


def american(p: float) -> int:
    """The fair American price of a chance (as model/nfl/attd/cashed.py)."""
    p = min(max(float(p), 1e-4), 0.9999)
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def decimal(a: float) -> float:
    return 1 + (a / 100 if a > 0 else 100 / -a)


def wager(seed: str) -> int:
    """A random example amount in the range, always the same for the same slip (the hash of src/lib/cashed.ts)."""
    h, units = 2166136261, seed.encode("utf-16-le")
    for i in range(0, len(units), 2):               # one UTF-16 code unit at a time, as charCodeAt reads them
        h = ((h ^ (units[i] | units[i + 1] << 8)) * 16777619) & 0xFFFFFFFF
    lo, hi = WAGER_RANGE
    return lo + h % (hi - lo + 1)


def label(game_id: str) -> str:
    """'2026_13_KC_LA' -> 'KC @ LA'."""
    away, home = game_id.split("_")[2:4]
    return f"{away} @ {home}"


def stood(slip: dict) -> bool:
    """Graded won with every leg standing: no void leg, so it was settled as it was issued."""
    return bool(slip.get("graded")) and slip.get("result") == "won" and all(l.get("result") == "won" for l in slip["legs"])


def _key(week: int, texts) -> tuple:
    return week, tuple(sorted(texts))


def _listed(showcase: dict) -> set:
    return {_key(s["week"], [l["t"] for l in s["legs"]]) for s in showcase.get("slips", [])}


def _entry(week, kind, title, legs, p, day, seed, price=None) -> dict:
    out = {"week": week, "kind": kind, "title": title, "n": len(legs), "p": round(float(p), 5)}
    if price is None:
        out["fair"] = american(p)
    else:
        out["price"] = int(price)
    if day:
        out["day"] = day
    out.update(legs=[{"t": t, "r": r} for t, r in legs], src="graded", wager=wager(seed))
    out["ret"] = round(out["wager"] * decimal(out.get("price", out.get("fair"))), 2)
    out["profit"] = round(out["ret"] - out["wager"], 2)
    return out


def _result_text(leg: dict) -> str:
    return leg.get("actual_text") or f"{leg['actual']} {UNIT[leg['market']]}"


def from_ledger(showcase: dict, ledger: dict, days: dict) -> list[dict]:
    """Add the ledger's winners that are not listed yet. `days`: {game_id: 'YYYY-MM-DD'}. Returns the entries added."""
    have, added = _listed(showcase), []
    for s in ledger.get("slips", []):
        key = _key(s["week"], [l["text"] for l in s["legs"]])
        if not stood(s) or key in have:
            continue
        have.add(key)
        day = min((days[g] for g in s["games"] if days.get(g)), default=None)
        added.append(_entry(s["week"], KIND.get(s["kind"], "SGP"), f"{' + '.join(label(g) for g in s['games'])} · {s['title']}",
                            [(l["text"], _result_text(l)) for l in s["legs"]], s["p"], day, "nfl|" + s["id"]))
    showcase.setdefault("slips", []).extend(added)
    return added


def _before_kickoff(game: dict, kick: dict) -> bool:
    made, start = game.get("made_at"), kick.get(game["game_id"])
    if not made or not start:
        return False
    return datetime.fromisoformat(made.replace("Z", "+00:00")) < datetime.fromisoformat(start)


def from_board(showcase: dict, today: dict, results, days: dict, kick: dict) -> list[dict]:
    """Add the anytime-TD board's singles that scored, for each game in the day's file (model/output/nfl_today.json) that
    is final and posted and whose board was built before its kick-off. `results` is learning.ledger.Results; `kick` is
    {game_id: kick-off, UTC ISO}. A player who did not play is void, so he is not added."""
    have, added = _listed(showcase), []
    for g in today.get("games", []):
        gid = g["game_id"]
        if not results.ready(gid) or not _before_kickoff(g, kick):
            continue
        week = int(gid.split("_")[1])
        for x in (g.get("atd") or {}).get("singles") or []:
            text = f"{x['name']} anytime TD"
            result, actual = results.leg({"game_id": gid, "player": x["name"], "market": "atd", "k": None})
            key = _key(week, [text])
            if result != "won" or key in have:
                continue
            have.add(key)
            added.append(_entry(week, "ATD", f"{label(gid)} · TD single", [(text, f"{actual} TD")], x["p"], days.get(gid),
                                f"nfl|{gid}|{text}", x.get("price")))
    showcase.setdefault("slips", []).extend(added)
    return added


def stamp(showcase: dict, now: datetime | None = None) -> None:
    showcase["built"] = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
