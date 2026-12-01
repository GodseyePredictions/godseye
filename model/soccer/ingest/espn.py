"""ESPN's free soccer API: fixtures for every competition, and for each finished match the lineups, substitutions,
events, officials and the player and team box score (shots, shots on target, offsides, fouls, cards, saves).

This is the lean build's main stats source (owner, 1 December 2026: start lean). Hosts: site.api.espn.com only.

    scoreboard  /apis/site/v2/sports/soccer/{slug}/scoreboard?dates=YYYYMM&limit=500   (a month; a day range is refused)
    summary     /apis/site/v2/sports/soccer/{slug}/summary?event={id}

First run against the live service on 1 December 2026. What that run showed: a scoreboard takes a month (YYYYMM)
or a year, not a day range; the referee is named only on matches some weeks old; `keyEvents` carries goals, cards
and substitutions (shots are in `commentary`, which is not read here: shot detail comes from Understat). A field
ESPN does not send stays empty and the `check` report lists the empty columns. Nothing is filled in by guesswork.

Ids: our ids are the source's own, prefixed: match "espn:740123", club "espn:359", player "espn:149945".
"""
import json
import re
from datetime import date, datetime, timedelta, timezone

from common.http import get

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
FINAL = {"STATUS_FINAL", "STATUS_FULL_TIME", "STATUS_FINAL_AET", "STATUS_FINAL_PEN", "STATUS_FINAL_ET"}
EXTRA_TIME = {"STATUS_FINAL_AET", "STATUS_FINAL_PEN", "STATUS_FINAL_ET"}

# ESPN stat name -> our column. Player rows and team rows use the same names where both exist.
PLAYER_STATS = {"totalGoals": "goals", "goalAssists": "assists", "totalShots": "shots", "shotsOnTarget": "sot",
                "offsides": "offsides", "foulsCommitted": "fouls", "foulsSuffered": "fouled", "yellowCards": "yellow",
                "redCards": "red", "saves": "saves"}
TEAM_STATS = {"totalShots": "shots", "shotsOnTarget": "sot", "wonCorners": "corners", "offsides": "offsides",
              "foulsCommitted": "fouls", "yellowCards": "yellow", "redCards": "red", "saves": "saves",
              "possessionPct": "possession"}


def _json(url, root, cfg, max_age=None):
    body, _ = get(url, root, min_interval=cfg["sources"]["min_interval"]["site.api.espn.com"],
                  retries=cfg["sources"]["retries"], max_age=max_age)
    return json.loads(body)


def known_at(date_utc: str, cfg) -> str:
    t = datetime.fromisoformat(date_utc.replace("Z", "+00:00"))
    return (t + timedelta(hours=cfg["result_known_after_hours"])).isoformat(timespec="seconds")


def season_windows(season: int, cfg) -> list[str]:
    """The months (YYYYMM) from the season's first month to the month before it a year later (July to June)."""
    first = cfg["sources"]["season_start_month"]
    return [f"{season + (first + i - 1) // 12}{(first + i - 1) % 12 + 1:02d}" for i in range(12)]


# ------------------------------------------------------------------ fixtures
def parse_scoreboard(doc: dict, slug: str, league: str | None, season: int, cfg) -> list[dict]:
    rows = []
    for e in doc.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        sides = {c.get("homeAway"): c for c in comp.get("competitors", [])}
        if "home" not in sides or "away" not in sides:
            continue
        st = ((comp.get("status") or e.get("status") or {}).get("type") or {})
        name = st.get("name", "")
        h, a = sides["home"], sides["away"]
        final = name in FINAL or bool(st.get("completed"))
        rows.append({
            "match_id": f"espn:{e['id']}", "comp": slug, "league": league, "season": season, "date_utc": e.get("date"),
            "home_id": f"espn:{h['team']['id']}", "away_id": f"espn:{a['team']['id']}",
            "home": h["team"].get("displayName"), "away": a["team"].get("displayName"),
            "venue": ((comp.get("venue") or {}).get("fullName")), "state": "final" if final else st.get("state", name),
            "_venue_city": ((comp.get("venue") or {}).get("address") or {}).get("city"),
            "_venue_country": ((comp.get("venue") or {}).get("address") or {}).get("country"),
            "_neutral": int(bool(comp.get("neutralSite"))),
            "home_goals": int(h["score"]) if final and str(h.get("score", "")).isdigit() else None,
            "away_goals": int(a["score"]) if final and str(a.get("score", "")).isdigit() else None,
            "decided": ("ET" if name in EXTRA_TIME else "REG") if final else None,
            "known_at": known_at(e["date"], cfg) if e.get("date") else None})
    return rows


def fixtures(slug: str, league: str | None, season: int, root, cfg, current: bool) -> list[dict]:
    """Every fixture of one competition in one season. Past seasons are read once; the current one is refreshed."""
    rows = {}
    for month in season_windows(season, cfg):
        url = f"{SITE}/{slug}/scoreboard?dates={month}&limit=500"
        doc = _json(url, root, cfg, max_age=cfg["sources"]["schedule_max_age_sec"] if current else None)
        for r in parse_scoreboard(doc, slug, league, season, cfg):
            rows[r["match_id"]] = r
    return list(rows.values())


def venues(rows: list[dict]) -> list[dict]:
    """Stadium rows (venue, city, country) from fixture rows."""
    return list({r["venue"]: {"venue": r["venue"], "city": r.get("_venue_city"), "country": r.get("_venue_country")}
                 for r in rows if r.get("venue")}.values())


def table_rows(rows: list[dict]) -> list[dict]:
    """Fixture rows without the working fields (those that start with an underscore), ready for the fixtures table."""
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]


# ------------------------------------------------------------------ one finished match
MINUTE = re.compile(r"(\d+)'?\s*(?:\+\s*(\d+))?")


def minute(clock: dict | None) -> int | None:
    """ESPN clock -> match minute. "63'" -> 63, "90'+4'" -> 94. Falls back to the clock value in seconds."""
    if not clock:
        return None
    m = MINUTE.match(str(clock.get("displayValue", "")).strip())
    if m:
        return int(m.group(1)) + int(m.group(2) or 0)
    v = clock.get("value")
    return int(round(float(v) / 60)) if v is not None else None


def _stat_map(stats: list, names: dict) -> dict:
    out = {}
    for s in stats or []:
        col = names.get(s.get("name"))
        if not col:
            continue
        v = s.get("value", s.get("displayValue"))
        try:
            out[col] = float(v) if col == "possession" else int(float(v))
        except (TypeError, ValueError):
            pass
    return out


def summary(slug: str, event_id: str, root, cfg, recent: bool = False) -> dict:
    return _json(f"{SITE}/{slug}/summary?event={event_id}", root, cfg,
                 max_age=cfg["sources"]["recent_match_max_age_sec"] if recent else None)


def parse_summary(doc: dict, fx: dict) -> dict:
    """Rows for every per-match table from one ESPN summary. `fx` is the fixture row from the scoreboard."""
    mid, comp, when, known = fx["match_id"], fx["comp"], fx["date_utc"], fx["known_at"]
    match_len = 120 if fx.get("decided") == "ET" else 90
    out = {k: [] for k in ("lineups", "substitutions", "match_events", "player_match_stats", "team_match_stats",
                           "officials", "players")}

    # team box score
    for t in (doc.get("boxscore") or {}).get("teams", []):
        club = f"espn:{t['team']['id']}"
        s = _stat_map(t.get("statistics"), TEAM_STATS)
        is_home = int(club == fx["home_id"])
        goals = fx.get("home_goals") if is_home else fx.get("away_goals")
        out["team_match_stats"].append({"match_id": mid, "club_id": club, "is_home": is_home, "comp": comp, "date_utc": when,
                                        "known_at": known, "goals": goals, **{c: s.get(c) for c in
                                        ("shots", "sot", "corners", "offsides", "fouls", "yellow", "red", "saves", "possession")},
                                        "xg": None, "source": "espn"})

    # lineups, minutes and the player box score
    subs_on, subs_off = {}, {}
    for side in doc.get("rosters", []):
        club = f"espn:{side['team']['id']}"
        formation = side.get("formation")
        for p in side.get("roster", []):
            ath = p.get("athlete") or {}
            if not ath.get("id"):
                continue
            pid = f"espn:{ath['id']}"
            pos = (p.get("position") or {}).get("abbreviation")
            starter = int(bool(p.get("starter")))
            out["lineups"].append({"match_id": mid, "club_id": club, "player_id": pid, "name": ath.get("displayName"),
                                   "pos": pos, "formation_place": int(p["formationPlace"]) if str(p.get("formationPlace", "")).isdigit() else None,
                                   "starter": starter, "formation": formation, "captain": int(bool(p.get("captain"))),
                                   "date_utc": when, "known_at": known})
            out["players"].append({"player_id": pid, "name": ath.get("displayName"), "pos": pos, "club_id": club,
                                   "last_date": (when or "")[:10]})
            on = 0 if starter else None
            off = None
            red_min = None
            for play in p.get("plays") or []:
                m = minute(play.get("clock"))
                if play.get("substitution"):
                    if not starter and p.get("subbedIn") and on is None:
                        on = m
                    elif p.get("subbedOut"):
                        off = m
                if play.get("redCard"):
                    red_min = m
            if on is None:
                continue          # an unused substitute: in the squad, no minutes, no stats row
            if off is None and red_min is not None:
                off = red_min
            if not starter:
                subs_on.setdefault((club, on), []).append(pid)
            if p.get("subbedOut") and off is not None:
                subs_off.setdefault((club, off), []).append(pid)
            end = match_len if off is None else off
            s = _stat_map(p.get("stats"), PLAYER_STATS)
            out["player_match_stats"].append({
                "match_id": mid, "player_id": pid, "club_id": club, "comp": comp, "date_utc": when, "known_at": known,
                "started": starter, "min_on": on, "min_off": off, "minutes": max(0, end - on),
                **{c: s.get(c) for c in ("goals", "assists", "shots", "sot", "offsides", "fouls", "fouled", "yellow", "red", "saves")},
                "xg": None, "xa": None, "key_passes": None, "source": "espn"})

    # substitutions: pair each player on with a player off for the same club at the same minute
    for (club, m), ons in subs_on.items():
        offs = list(subs_off.get((club, m), []))
        for pid in ons:
            out["substitutions"].append({"match_id": mid, "club_id": club, "minute": m, "player_on": pid,
                                         "player_off": offs.pop(0) if offs else None, "date_utc": when, "known_at": known})

    # key events (goals, cards, substitutions, VAR) in order
    for i, ev in enumerate(doc.get("keyEvents") or []):
        parts = [f"espn:{x['athlete']['id']}" for x in ev.get("participants", []) if (x.get("athlete") or {}).get("id")]
        team = (ev.get("team") or {}).get("id")
        out["match_events"].append({"match_id": mid, "seq": i, "minute": minute(ev.get("clock")),
                                    "kind": ((ev.get("type") or {}).get("type") or (ev.get("type") or {}).get("text")),
                                    "club_id": f"espn:{team}" if team else None, "player_id": parts[0] if parts else None,
                                    "player2_id": parts[1] if len(parts) > 1 else None, "detail": ev.get("text"),
                                    "date_utc": when, "known_at": known})

    # officials
    for o in (doc.get("gameInfo") or {}).get("officials", []) or []:
        pos = o.get("position") or {}
        role = (pos.get("displayName") or pos.get("name") or "official").lower()
        if o.get("displayName"):
            out["officials"].append({"match_id": mid, "name": o["displayName"], "role": role, "date_utc": when,
                                     "known_at": known, "source": "espn"})
    return out
