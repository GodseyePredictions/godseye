"""The private ledger of issued NFL slips, and their grading (owner, 1 December 2026).

Every slate run records the slips it issued (scripts/nfl-slate.sh ends with `scripts/nfl-learn.py record`). A later run
replaces a game's slips until that game kicks off; from then on they are locked, so what is graded is what was live at
kick-off. A slip across several games locks at its first kick-off.

Grading uses the official player stats (nflverse, model/nfl/data/stats_week_<season>.parquet). A slip waits until every
one of its games is final and its stats are posted. A player with no stat line is checked against the snap counts: if he
played, his leg is a miss at zero; if he did not, the leg is void and is left out of the fit. Nothing is guessed: when
the snap counts are not posted yet, the slip waits.

The ledger is the engine's own record. It is never shown on the site.
"""
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

MARKETS = {"receptions": "rec", "rec yds": "rec_yds", "rush yds": "rush_yds", "pass yds": "pass_yds", "pass attempts": "pass_att",
           "carries": "carries", "pass TD": "pass_td"}
STAT = {"rec": "receptions", "rec_yds": "receiving_yards", "rush_yds": "rushing_yards", "pass_yds": "passing_yards",
        "pass_att": "attempts", "carries": "carries", "pass_td": "passing_tds"}
TD_COLUMNS = ("rushing_tds", "receiving_tds", "special_teams_tds", "fumble_recovery_tds")   # an anytime TD is any touchdown he scores, not one he throws


def norm(name) -> str:
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'’-]", "", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_leg(text: str) -> tuple[str, str, int | None]:
    """'Bijan Robinson 60+ rush yds' -> (player, market, rung); an anytime TD has no rung."""
    m = re.match(r"^(.*) anytime TD$", text)
    if m:
        return m.group(1), "atd", None
    m = re.match(r"^(.*) (\d+)\+ (.*)$", text)
    if not m or m.group(3) not in MARKETS:
        raise ValueError(f"not a slip leg: {text!r}")
    return m.group(1), MARKETS[m.group(3)], int(m.group(2))


def _leg(l: dict, game_id: str) -> dict:
    player, market, k = parse_leg(l["text"])
    out = {"text": l["text"], "player": player, "market": market, "k": k, "game_id": game_id,
           "p": round(float(l["p"]), 5), "p_raw": round(float(l.get("raw", l["p"])), 5)}
    if l.get("fill"):               # placed on request against the matchup rule: graded, but not a sample for the fit
        out["fill"] = True
    return out


def _slip(kind: str, s: dict, legs: list[dict]) -> dict:
    games = sorted({l["game_id"] for l in legs})
    season, week = (int(x) for x in games[0].split("_")[:2])
    key = "|".join([kind, s["title"], *sorted(l["text"] for l in legs)])
    out = {"id": hashlib.sha1(key.encode()).hexdigest()[:12], "season": season, "week": week, "games": games, "kind": kind,
           "title": s["title"], "pick": bool(s.get("pick")), "p": round(float(s["p"]), 5), "legs": legs, "graded": False, "result": None}
    if s.get("relaxed"):            # built on request outside the standing rules (scripts/nfl-today.ts)
        out["relaxed"] = True
    return out


def issued(today: dict, atd_files: list[dict]) -> list[dict]:
    """Every slip in a slate's output files, each once. `today` is model/output/nfl_today.json; `atd_files` the anytime-TD
    slip files (full slate, early window, the rest of the week and the carry-over slips)."""
    by_label = {g["game"]: g["game_id"] for g in today.get("games", [])}
    out, seen = [], set()

    def add(kind, s, legs):
        slip = _slip(kind, s, legs)
        if slip["id"] not in seen:
            seen.add(slip["id"]); out.append(slip)

    for g in today.get("games", []):
        gid = g["game_id"]
        for group, kind in (("sgps", "sgp"), ("hybrids", "sgp_atd"), ("rush", "rush")):
            for s in g.get(group) or []:
                add(s.get("kind") or kind, s, [_leg(l, gid) for l in s["legs"]])
        if g.get("lotto"):
            add("lotto", g["lotto"], [_leg(l, gid) for l in g["lotto"]["legs"]])
        for s in [(g.get("atd") or {}).get("double"), *((g.get("atd") or {}).get("more") or [])]:
            if s:
                add("atd", s, [_leg(l, gid) for l in s["legs"]])
    # the weather games' slip and larger parlay (owner, 6 December 2026) are recorded and graded like a combo
    for c in [*(today.get("combos") or []), *(today.get("weather") or []), *(today.get("cross") or []), *(today.get("cross_early") or []), *(today.get("algo") or [])]:
        add("combo", c, [_leg(l, by_label[l["game"]]) for l in c["legs"]])
    for A in atd_files:
        for group in ("slips", "lotto", "perGame"):
            for s in A.get(group) or []:
                # a leg names its game (game_id); files written before 3 December carry only the label of a game in `today`
                legs = [_leg(l, l.get("game_id") or by_label[l["game"].split(" · ")[0].strip()]) for l in s["legs"]]
                add("atd_lotto" if group == "lotto" else "atd_carry" if s.get("carry") else "atd", s, legs)
    return out


def kickoffs(schedule) -> dict:
    """{game_id: kick-off, UTC ISO} from nflverse's schedule (gameday and gametime are Eastern)."""
    import pandas as pd
    out = {}
    for r in schedule.itertuples():
        if r.gameday != r.gameday or r.gametime != r.gametime:        # an old season's row with no kick-off time
            continue
        t = pd.Timestamp(f"{r.gameday} {r.gametime}", tz="America/New_York").tz_convert("UTC")
        out[r.game_id] = t.isoformat(timespec="seconds")
    return out


def record(ledger: dict, slips: list[dict], kick: dict, now: str | None = None) -> dict:
    """Add a slate run's slips. A slip not yet kicked off replaces the earlier ungraded slips of its games; a slip whose
    first game has kicked off is not added, and the slips already recorded for that game stay as they are."""
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    first = lambda s: min(kick.get(g, "9999") for g in s["games"])            # noqa: E731
    live = [s for s in slips if first(s) > now]
    games = {g for s in live for g in s["games"]}
    before = ledger.get("slips", [])
    kept = [s for s in before if s.get("graded") or first(s) <= now or not (set(s["games"]) & games)]
    ledger["slips"] = kept + [{**s, "made_at": now} for s in live]
    ledger["note"] = "private: every NFL slip issued and how it graded; never shown on the site"
    return {"recorded": len(live), "locked": len(slips) - len(live), "replaced": len(before) - len(kept)}


class Results:
    """Official results for grading: nflverse weekly player stats, snap counts and the schedule's final scores."""

    def __init__(self, stats, snaps, schedule):
        self.final = {r.game_id for r in schedule.itertuples() if r.home_score == r.home_score and r.away_score == r.away_score}
        self.stats, self.snaps = {}, {}
        td = [c for c in TD_COLUMNS if c in stats.columns]
        for r in stats.to_dict("records"):
            row = {m: _num(r.get(c)) for m, c in STAT.items()}
            row["atd"] = sum(_num(r.get(c)) for c in td)
            self.stats.setdefault(r["game_id"], {})[norm(r["player_display_name"])] = row
        for r in snaps.to_dict("records"):
            n = _num(r.get("offense_snaps")) + _num(r.get("defense_snaps")) + _num(r.get("st_snaps"))
            self.snaps.setdefault(r["game_id"], {})[norm(r["player"])] = n

    def ready(self, game_id: str) -> bool:
        return game_id in self.final and game_id in self.stats

    def leg(self, l: dict) -> tuple[str | None, int | None]:
        """(result, actual): 'won', 'lost' or 'void', or (None, None) when it cannot be graded yet."""
        row = self.stats.get(l["game_id"], {}).get(norm(l["player"]))
        if row is None:
            snaps = self.snaps.get(l["game_id"])
            if snaps is None:
                return None, None                                    # snap counts not posted: wait rather than guess
            return ("lost", 0) if snaps.get(norm(l["player"]), 0) > 0 else ("void", None)
        v = row[l["market"]]
        return ("won" if v >= (1 if l["market"] == "atd" else l["k"]) else "lost"), int(v)


def _num(v) -> float:
    return 0.0 if v is None or v != v else float(v)


def grade(ledger: dict, results: Results, now: str | None = None) -> dict:
    """Grade every slip whose games are final and posted. A slip wins when every leg that counted hit."""
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    graded = waiting = 0
    for s in ledger.get("slips", []):
        if s.get("graded"):
            continue
        if not all(results.ready(g) for g in s["games"]):
            waiting += 1
            continue
        res = [results.leg(l) for l in s["legs"]]
        if any(r is None for r, _ in res):
            waiting += 1
            continue
        for l, (r, actual) in zip(s["legs"], res):
            l["result"], l["actual"] = r, actual
        live = [r for r, _ in res if r != "void"]
        s["result"] = "void" if not live else "won" if all(r == "won" for r in live) else "lost"
        s["graded"], s["graded_at"] = True, now
        graded += 1
    return {"graded": graded, "waiting": waiting}


def load(path) -> dict:
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else {"slips": []}


def save(ledger: dict, path) -> None:
    Path(path).parent.mkdir(exist_ok=True)
    Path(path).write_text(json.dumps(ledger, indent=1))
