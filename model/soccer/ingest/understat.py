"""Understat: shot-level expected goals for the five leagues, and the second feed in the bake-off.

Host: understat.com. A league page carries the season's matches (`datesData`), a match page every shot with its xG
and outcome (`shotsData`) and each player's line (`rostersData`), all as JSON inside the page's scripts.

Written to that published page format. It could not be run against the live site when it was written (1 December
2026: every page answered "We will come back soon"), so the parsers are tested on a saved page in that format only.
`available()` says whether the site is answering.

What Understat gives: shots, shot outcome (so shots on target), goals, assists, key passes, xG, xA, minutes, cards.
What it does not give: fouls, offsides, corners, the referee, or anything outside the five leagues.
"""
import codecs
import json
import re

from common.http import FetchError, get

BASE = "https://understat.com"
SOURCE = "understat"
ON_TARGET = {"Goal", "SavedShot"}
OUTCOME = {"Goal": "goal", "SavedShot": "shot_on_target", "MissedShots": "shot_off_target", "ShotOnPost": "shot_off_target",
           "BlockedShot": "shot_blocked", "OwnGoal": "own_goal"}
VAR = r"var\s+%s\s*=\s*JSON\.parse\('([^']*)'\)"


class Unavailable(Exception):
    pass


def page_var(html: str, name: str):
    """One embedded JSON variable from a page, or Unavailable if the page does not carry it."""
    m = re.search(VAR % name, html)
    if not m:
        raise Unavailable(f"understat page has no {name}" + (": site says 'We will come back soon'" if "come back soon" in html else ""))
    return json.loads(codecs.decode(m.group(1), "unicode_escape"))


def _page(path: str, root, cfg, max_age=None) -> tuple[str, str]:
    try:
        body, at = get(f"{BASE}/{path}", root, min_interval=cfg["sources"]["min_interval"].get("understat.com", 1.5),
                       retries=cfg["sources"]["retries"], max_age=max_age)
    except FetchError as e:
        raise Unavailable(str(e)) from e
    return body.decode("utf-8", "replace"), at


def available(cfg, root) -> tuple[bool, str]:
    try:
        html, _ = _page(f"league/{next(iter(cfg['leagues'].values()))['understat']}/{cfg['sources']['understat_season']}", root, cfg, max_age=0)
        page_var(html, "datesData")
        return True, "ok"
    except Unavailable as e:
        return False, str(e)


def parse_league(html: str) -> list[dict]:
    """Finished matches of a league season: [{source_id, kickoff_utc, home, away, home_goals, away_goals}]."""
    return [{"source_id": str(m["id"]), "kickoff_utc": m["datetime"].replace(" ", "T") + "Z", "home": m["h"]["title"],
             "away": m["a"]["title"], "home_goals": int(m["goals"]["h"]), "away_goals": int(m["goals"]["a"])}
            for m in page_var(html, "datesData") if m.get("isResult")]


def parse_match(html: str) -> dict:
    """{players: [{side, name, minutes, shots, sot, goals, assists, yellow, red, xg, xa, key_passes}], shots: [...]}.
    Shots and shots on target are counted from the shot list, the only place the outcome is."""
    shots = page_var(html, "shotsData")
    rosters = page_var(html, "rostersData")
    count: dict[tuple, dict] = {}
    events = []
    for side in ("h", "a"):
        for s in shots.get(side, []):
            if s["result"] == "OwnGoal":
                continue
            c = count.setdefault((side, s["player_id"]), {"shots": 0, "sot": 0})
            c["shots"] += 1
            c["sot"] += int(s["result"] in ON_TARGET)
            events.append({"event_id": str(s["id"]), "side": side, "minute": float(s["minute"]), "type": OUTCOME.get(s["result"], "other"),
                           "detail": s["result"], "player": s["player"], "x": float(s["X"]), "y": float(s["Y"]), "xg": float(s["xG"])})
    players = []
    for side in ("h", "a"):
        for r in rosters.get(side, {}).values():
            c = count.get((side, r["player_id"]), {"shots": 0, "sot": 0})
            players.append({"side": side, "name": r["player"], "source_id": str(r["player_id"]), "minutes": float(r["time"]),
                            "shots": c["shots"], "sot": c["sot"], "goals": int(r["goals"]), "assists": int(r["assists"]),
                            "yellow": int(r["yellow_card"]), "red": int(r["red_card"]), "xg": float(r["xG"]), "xa": float(r["xA"]),
                            "key_passes": int(r["key_passes"]), "position": r.get("position")})
    return {"players": players, "shots": events}


def league(key: str, season: int, root, cfg, max_age=6 * 3600) -> list[dict]:
    html, _ = _page(f"league/{key}/{season}", root, cfg, max_age=max_age)
    return parse_league(html)


def match(source_id: str, root, cfg) -> tuple[dict, str]:
    html, at = _page(f"match/{source_id}", root, cfg)
    return parse_match(html), at
