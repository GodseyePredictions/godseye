"""Understat: shot-level expected goals for the five leagues (free). Every xG and xA number in the engine starts here.

FBref lost its advanced stats in January 2026, so Understat is the free xG source for the lean build.

Two ways in, both read: the JSON endpoints the site's own pages call (getLeagueData, getMatchData) and, if those
refuse, the older pages that embed the same data as `var shotsData = JSON.parse('...')`. As with the ESPN reader,
this has NOT been run against the live site from this project (no network route during the build, 1 December 2026).

Rows keep Understat's own ids, prefixed "understat:". Joining them to ESPN's matches and players is done through
the club_aliases table and kick-off dates; the `check` command lists every name it could not join.
"""
import codecs
import json
import re

from common.http import FetchError, cache_path, get

BASE = "https://understat.com"
EMBED = re.compile(r"var\s+(\w+)\s*=\s*JSON\.parse\('(.*?)'\)", re.S)
RESULTS = {"Goal": "goal", "SavedShot": "saved", "MissedShots": "missed", "BlockedShot": "blocked",
           "ShotOnPost": "post", "OwnGoal": "own_goal"}


def embedded(html: str) -> dict:
    """{variable name: decoded JSON} for every JSON.parse('...') block in an Understat page."""
    out = {}
    for name, blob in EMBED.findall(html):
        out[name] = json.loads(codecs.decode(blob, "unicode_escape"))
    return out


DOWN = "We will come back soon"


def _get(url: str, root, cfg, max_age):
    """One Understat response. The site answers 200 with a holding page when it is down; that page must not be
    kept as if it were data, so it is dropped from the cache and reported as a failed fetch."""
    body, _ = get(url, root, min_interval=cfg["sources"]["min_interval"]["understat.com"], retries=cfg["sources"]["retries"], max_age=max_age)
    if DOWN.encode() in body:
        path = cache_path(root, url)
        for f in (path, path.with_suffix(".json")):
            f.unlink(missing_ok=True)
        raise FetchError("understat.com is down (its pages say 'We will come back soon')")
    return body


def _fetch(api_path: str, page_path: str, root, cfg, max_age=None) -> dict:
    try:
        return json.loads(_get(f"{BASE}/{api_path}", root, cfg, max_age))
    except ValueError:
        return embedded(_get(f"{BASE}/{page_path}", root, cfg, max_age).decode("utf-8", "replace"))


def league_matches(league: str, season: int, root, cfg, current: bool) -> list[dict]:
    doc = _fetch(f"getLeagueData/{league}/{season}", f"league/{league}/{season}", root, cfg,
                 max_age=cfg["sources"]["understat_max_age_sec"] if current else None)
    return parse_league(doc)


def parse_league(doc: dict) -> list[dict]:
    dates = doc.get("dates") or doc.get("datesData") or []
    out = []
    for m in dates:
        out.append({"understat_match": str(m["id"]), "done": bool(m.get("isResult")), "datetime": m.get("datetime"),
                    "home": m["h"]["title"], "away": m["a"]["title"], "home_id": str(m["h"]["id"]), "away_id": str(m["a"]["id"]),
                    "home_goals": _int((m.get("goals") or {}).get("h")), "away_goals": _int((m.get("goals") or {}).get("a")),
                    "home_xg": _float((m.get("xG") or {}).get("h")), "away_xg": _float((m.get("xG") or {}).get("a"))})
    return out


def match(understat_match: str, root, cfg) -> dict:
    doc = _fetch(f"getMatchData/{understat_match}", f"match/{understat_match}", root, cfg)
    return {"shots": doc.get("shots") or doc.get("shotsData") or {}, "rosters": doc.get("rosters") or doc.get("rostersData") or {}}


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_match(doc: dict, m: dict, known_at: str) -> dict:
    """Shots, player rows and the two team rows for one finished match. `m` is its parse_league row."""
    mid = f"understat:{m['understat_match']}"
    when = (m.get("datetime") or "").replace(" ", "T") + "Z" if m.get("datetime") else None
    shots, players, teams = [], [], []
    for side in ("h", "a"):
        for s in (doc.get("shots") or {}).get(side, []):
            shots.append({"match_id": None, "understat_match": m["understat_match"], "shot_id": str(s["id"]),
                          "minute": _int(s.get("minute")), "is_home": int(side == "h"), "player": s.get("player"),
                          "understat_player": str(s.get("player_id")), "xg": _float(s.get("xG")),
                          "result": RESULTS.get(s.get("result"), s.get("result")), "situation": s.get("situation"),
                          "shot_type": s.get("shotType"), "x": _float(s.get("X")), "y": _float(s.get("Y")),
                          "assisted_by": s.get("player_assisted"), "date_utc": when, "known_at": known_at})
        roster = (doc.get("rosters") or {}).get(side, {}) or {}
        club = f"understat:{m['home_id'] if side == 'h' else m['away_id']}"
        for p in roster.values():
            mins = _int(p.get("time")) or 0
            if mins <= 0:
                continue
            players.append({"match_id": mid, "player_id": f"understat:{p['player_id']}", "club_id": club, "comp": None,
                            "date_utc": when, "known_at": known_at, "started": int(p.get("position") != "Sub"),
                            "min_on": None, "min_off": None, "minutes": mins, "goals": _int(p.get("goals")),
                            "assists": _int(p.get("assists")), "shots": _int(p.get("shots")), "sot": None, "offsides": None,
                            "fouls": None, "fouled": None, "yellow": _int(p.get("yellow_card")), "red": _int(p.get("red_card")),
                            "saves": None, "xg": _float(p.get("xG")), "xa": _float(p.get("xA")),
                            "key_passes": _int(p.get("key_passes")), "source": "understat"})
        teams.append({"match_id": mid, "club_id": club, "is_home": int(side == "h"), "comp": None, "date_utc": when,
                      "known_at": known_at, "goals": m["home_goals"] if side == "h" else m["away_goals"], "shots": None,
                      "sot": None, "corners": None, "offsides": None, "fouls": None, "yellow": None, "red": None, "saves": None,
                      "possession": None, "xg": m["home_xg"] if side == "h" else m["away_xg"], "source": "understat"})
    return {"shots": shots, "player_match_stats": players, "team_match_stats": teams}
