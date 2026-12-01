"""ESPN's public soccer API: fixtures, lineups, the event stream, and player and team match stats.

Hosts: site.api.espn.com (scoreboard: a league's matches on a date; summary: one match in full).

What ESPN gives for a finished match: both squads with starters, formation and each player's position; every
substitution with its time; a play for every shot, goal, foul, card, corner and offside; and a stat line per player
(shots, shots on target, goals, assists, fouls, offsides, cards, saves) and per team (adds corners and possession).

What it does not give: the referee, expected goals, minutes played (worked out here from the substitutions; added
time is not counted, so a full match is 90), and corners per player.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone

from common.http import get

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
SOURCE = "espn"
HALF = 45 * 60
OFFSIDE = re.compile(r"(?:\. |, but )([^.,]+?) is caught offside")

PLAYER_STATS = {"totalShots": "shots", "shotsOnTarget": "sot", "totalGoals": "goals", "goalAssists": "assists",
                "foulsCommitted": "fouls", "foulsSuffered": "fouled", "offsides": "offsides", "yellowCards": "yellow",
                "redCards": "red", "saves": "saves"}
TEAM_STATS = {"totalShots": "shots", "shotsOnTarget": "sot", "blockedShots": "blocks", "wonCorners": "corners",
              "offsides": "offsides", "foulsCommitted": "fouls", "yellowCards": "yellow", "redCards": "red",
              "saves": "saves", "possessionPct": "possession"}
IGNORED = {"kickoff", "halftime", "start-2nd-half", "end-regular-time", "start-delay", "end-delay", "full-time",
           "start-extra-time", "end-extra-time", "deleted-after-review", "save", "ball-touch", "clear", "aerial", "take-on", "pass", "dispossessed", "retired",
           "out", "claim", "punch", "blocked-pass", "attempted-tackle", "tackle", "interception", "shield-ball-opp"}
STATES = {"STATUS_SCHEDULED": "scheduled", "STATUS_FULL_TIME": "final", "STATUS_FINAL_AET": "final",
          "STATUS_FINAL_PEN": "final", "STATUS_POSTPONED": "postponed", "STATUS_CANCELED": "cancelled",
          "STATUS_ABANDONED": "abandoned"}


def event_type(slug: str) -> str:
    """ESPN's play type, reduced to the engine's vocabulary. The ESPN slug is kept beside it as `detail`."""
    s = (slug or "").lower()
    if "own-goal" in s:
        return "own_goal"
    if s.startswith("goal") or s == "penalty---scored":
        return "goal"
    if s in ("shot-on-target", "penalty---saved"):
        return "shot_on_target"
    if s in ("shot-off-target", "shot-hit-woodwork", "penalty---missed", "penalty---hit-woodwork"):
        return "shot_off_target"
    if s == "shot-blocked":
        return "shot_blocked"
    if s == "foul" or s == "handball":
        return "foul"
    if s == "yellow-card":
        return "yellow"
    if s in ("red-card", "second-yellow-card"):
        return "red"
    if s == "corner-awarded":
        return "corner"
    if s == "offside":
        return "offside"
    if s == "substitution":
        return "sub"
    return "other"


def _json(url, root, cfg, max_age=None, tag=""):
    host = url.split("/")[2]
    body, at = get(url, root, min_interval=cfg["sources"]["min_interval"].get(host, 0.5),
                   retries=cfg["sources"]["retries"], max_age=max_age, tag=tag)
    return json.loads(body), at


def norm(name: str) -> str:
    """A name reduced for matching across feeds: lower case, accents and punctuation dropped."""
    import unicodedata
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]", "", s.lower().replace("-", " ")).strip()


# ------------------------------------------------------------------ fixtures
def parse_scoreboard(doc: dict, comp_id: str, known_at: str) -> dict:
    """{fixtures, clubs, stadiums} from one scoreboard document."""
    fixtures, teams, venues = [], {}, {}
    season = ((doc.get("leagues") or [{}])[0].get("season") or {}).get("year")
    for e in doc.get("events", []):
        c = e["competitions"][0]
        side = {x["homeAway"]: x for x in c["competitors"]}
        for x in side.values():
            t = x["team"]
            teams[int(t["id"])] = {"club_id": int(t["id"]), "name": t.get("displayName"), "short": t.get("shortDisplayName"),
                                   "abbrev": t.get("abbreviation")}
        v = c.get("venue") or {}
        if v.get("id"):
            venues[int(v["id"])] = {"stadium_id": int(v["id"]), "name": v.get("fullName"),
                                    "city": (v.get("address") or {}).get("city"), "country": (v.get("address") or {}).get("country")}
        st = c["status"]["type"]
        done = bool(st.get("completed"))
        fixtures.append({
            "match_id": int(e["id"]), "comp_id": comp_id, "season": (e.get("season") or {}).get("year") or season,
            "kickoff_utc": e["date"], "home_id": int(side["home"]["team"]["id"]), "away_id": int(side["away"]["team"]["id"]),
            "stadium_id": int(v["id"]) if v.get("id") else None, "neutral": int(bool(c.get("neutralSite"))),
            "state": STATES.get(st.get("name"), "live" if st.get("state") == "in" else (st.get("name") or "").lower()),
            "home_goals": int(side["home"]["score"]) if done else None,
            "away_goals": int(side["away"]["score"]) if done else None, "referee_id": None, "known_at": known_at})
    return {"fixtures": fixtures, "clubs": list(teams.values()), "stadiums": list(venues.values())}


def calendar_dates(doc: dict) -> list[str]:
    """The dates (YYYY-MM-DD, UTC) on which the league has matches this season, from a scoreboard document."""
    cal = (doc.get("leagues") or [{}])[0].get("calendar") or []
    return sorted({str(d)[:10] for d in cal if isinstance(d, str)})


def scoreboard(comp_id: str, day: str, root, cfg, max_age=900) -> tuple[dict, str]:
    return _json(f"{SITE}/{comp_id}/scoreboard?dates={day.replace('-', '')}", root, cfg, max_age=max_age)


def fixtures_between(comp_id: str, first: str, last: str, root, cfg) -> dict:
    """Every fixture of one competition from `first` to `last` (YYYY-MM-DD, inclusive), one scoreboard per match
    day. ESPN's calendar says which days have matches; a day is in US Eastern time, so the day either side of
    the window is read too and the kick-off time decides."""
    doc, at = scoreboard(comp_id, first, root, cfg)
    lo, hi = date.fromisoformat(first) - timedelta(days=1), date.fromisoformat(last) + timedelta(days=1)
    days = [d for d in calendar_dates(doc) if lo <= date.fromisoformat(d) <= hi]
    if not days:   # no calendar on the document: walk the window day by day
        days = [(lo + timedelta(days=i)).isoformat() for i in range((hi - lo).days + 1)]
    out = {"fixtures": {}, "clubs": {}, "stadiums": {}}
    for d in days:
        doc, at = scoreboard(comp_id, d, root, cfg)
        got = parse_scoreboard(doc, comp_id, at)
        for f in got["fixtures"]:
            if first <= f["kickoff_utc"][:10] <= last:
                out["fixtures"][f["match_id"]] = f
        out["clubs"].update({t["club_id"]: t for t in got["clubs"]})
        out["stadiums"].update({v["stadium_id"]: v for v in got["stadiums"]})
    return {k: list(v.values()) for k, v in out.items()}


def season_fixtures(comp_id: str, cfg, root, max_age=6 * 3600) -> dict:
    """Every fixture of one competition this season: one scoreboard per calendar year the season touches. Matches
    outside `season_window` belong to another season and are dropped. Also returns the season's own dates."""
    lo, hi = cfg["season_window"]
    out = {"fixtures": {}, "clubs": {}, "stadiums": {}, "season": None}
    for year in sorted({lo[:4], hi[:4]}):
        doc, at = _json(f"{SITE}/{comp_id}/scoreboard?dates={year}&limit=1000", root, cfg, max_age=max_age)
        got = parse_scoreboard(doc, comp_id, at)
        keep = [f for f in got["fixtures"] if lo <= f["kickoff_utc"][:10] <= hi]
        ids = {f["home_id"] for f in keep} | {f["away_id"] for f in keep}
        venues = {f["stadium_id"] for f in keep}
        out["fixtures"].update({f["match_id"]: f | {"season": cfg["season"]} for f in keep})
        out["clubs"].update({t["club_id"]: t for t in got["clubs"] if t["club_id"] in ids})
        out["stadiums"].update({v["stadium_id"]: v for v in got["stadiums"] if v["stadium_id"] in venues})
        s = ((doc.get("leagues") or [{}])[0].get("season") or {})
        if keep and s.get("startDate"):
            out["season"] = {"comp_id": comp_id, "season": cfg["season"], "start_date": s["startDate"][:10], "end_date": (s.get("endDate") or "")[:10]}
    return {k: (list(v.values()) if isinstance(v, dict) and k != "season" else v) for k, v in out.items()}


def club_schedule_ids(club_id: int, season: int, root, cfg, max_age=6 * 3600) -> dict:
    """{match id: competition id} for every match ESPN lists for a club this season, in any competition: played
    and still to play. Used to check the fixture graph is complete."""
    out = {}
    for extra in ("", "&fixture=true"):
        doc, _ = _json(f"{SITE}/all/teams/{club_id}/schedule?season={season}{extra}", root, cfg, max_age=max_age)
        for e in doc.get("events", []):
            out[int(e["id"])] = (e.get("league") or {}).get("slug")
    return out


# ------------------------------------------------------------------ one match
def _capped(period: int, seconds: float) -> float:
    """Match seconds with added time folded into the end of its half, so 45+3 is 45:00 and not 48:00."""
    if period == 1:
        return min(seconds, HALF)
    if period == 2:
        return min(max(seconds, HALF), 2 * HALF)
    return seconds


def parse_summary(doc: dict, known_at: str) -> dict:
    """One match summary into rows for fixtures, lineups, substitutions, match_events, player_match_stats
    and team_match_stats.
    `notes` lists anything that could not be read (a play with a name on neither roster, an unknown play type)."""
    comp = doc["header"]["competitions"][0]
    match_id = int(comp["id"])
    side = {x["homeAway"]: x for x in comp["competitors"]}
    team_by_name = {x["team"]["displayName"]: int(x["team"]["id"]) for x in comp["competitors"]}
    st = comp["status"]["type"]
    final = bool(st.get("completed"))
    notes, lineups, pm = [], [], {}
    by_name: dict[int, dict[str, int]] = {}
    for r in doc.get("rosters", []):
        tid = int(r["team"]["id"])
        by_name[tid] = {}
        for p in r.get("roster", []):
            pid = int(p["athlete"]["id"])
            name = p["athlete"].get("displayName") or p["athlete"].get("fullName")
            by_name[tid][norm(name)] = pid
            starter = int(bool(p.get("starter")))
            lineups.append({"match_id": match_id, "club_id": tid, "player_id": pid, "source": SOURCE, "status": "confirmed",
                            "starter": starter, "formation": r.get("formation"),
                            "position": (p.get("position") or {}).get("abbreviation"),
                            "formation_place": int(p.get("formationPlace") or 0), "jersey": p.get("jersey"),
                            "known_at": known_at})
            stats = {s["name"]: s.get("value") for s in p.get("stats", [])}
            row = {"match_id": match_id, "player_id": pid, "source": SOURCE, "club_id": tid, "starter": starter,
                   "minute_on": 0.0 if starter else None, "minute_off": None, "minutes": 0.0}
            row.update({ours: int(stats[theirs]) if stats.get(theirs) is not None else None
                        for theirs, ours in PLAYER_STATS.items()})
            row.update({"xg": None, "xa": None, "key_passes": None, "known_at": known_at, "_name": name,
                        "_pos": (p.get("position") or {}).get("abbreviation")})
            pm[pid] = row

    def who(team_id, part):
        a = (part or {}).get("athlete") or {}
        if a.get("id"):
            return int(a["id"])
        key = norm(a.get("displayName", ""))
        hit = by_name.get(team_id, {}).get(key)
        if hit is None:   # an own goal is credited to the side that benefits; the scorer is on the other roster
            hit = next((names[key] for t, names in by_name.items() if t != team_id and key in names), None)
        return hit

    events, seen = [], set()
    for c in doc.get("commentary", []):
        play = c.get("play")
        if not play or play.get("id") in seen:
            continue
        seen.add(play["id"])
        slug = (play.get("type") or {}).get("type") or ""
        kind = event_type(slug)
        tid = team_by_name.get((play.get("team") or {}).get("displayName"))
        period = int((play.get("period") or {}).get("number") or 0)
        sec = float((play.get("clock") or {}).get("value") or 0)
        parts = play.get("participants") or []
        p1 = who(tid, parts[0]) if parts else None
        p2 = who(tid, parts[1]) if len(parts) > 1 else None
        if kind == "offside":   # the participants name the passer; the player caught offside is only in the text
            m = OFFSIDE.search(play.get("text") or c.get("text") or "")
            caught = who(tid, {"athlete": {"displayName": m.group(1)}}) if m else None
            p1, p2 = caught, (p1 if p1 != caught else None)
            if caught is None:
                notes.append("offside: the player caught could not be read from the text")
        if kind == "other":
            if slug not in IGNORED and not slug.startswith("var---"):
                notes.append(f"play type '{slug}' is not mapped")
            continue
        if parts and p1 is None and tid is not None and kind != "offside":
            notes.append(f"{kind} at {sec:.0f}s: '{parts[0].get('athlete', {}).get('displayName')}' is on neither roster")
        events.append({"match_id": match_id, "source": SOURCE, "event_id": str(play["id"]), "period": period,
                       "second": int(sec), "minute": round(_capped(period, sec) / 60, 2), "club_id": tid, "type": kind,
                       "detail": slug, "player_id": p1, "player2_id": p2, "x": play.get("fieldPositionX"),
                       "y": play.get("fieldPositionY"), "xg": None, "known_at": known_at})

    # minutes: a starter is on from 0, a substitute from his substitution; a player leaves when replaced or sent off
    end = 90.0
    for e in sorted(events, key=lambda e: (e["period"], e["second"])):
        if e["type"] == "sub":
            on, off = pm.get(e["player_id"]), pm.get(e["player2_id"])
            if on is not None and on["minute_on"] is None:
                on["minute_on"] = e["minute"]
            if off is not None and off["minute_off"] is None:
                off["minute_off"] = e["minute"]
        elif e["type"] == "red" and e["player_id"] in pm and pm[e["player_id"]]["minute_off"] is None:
            pm[e["player_id"]]["minute_off"] = e["minute"]
    for row in pm.values():
        if row["minute_on"] is not None and final:
            row["minute_off"] = end if row["minute_off"] is None else row["minute_off"]
            row["minutes"] = round(max(0.0, row["minute_off"] - row["minute_on"]), 2)

    team_rows = []
    for t in (doc.get("boxscore") or {}).get("teams", []):
        tid = int(t["team"]["id"])
        stats = {s["name"]: s.get("displayValue") for s in t.get("statistics", [])}
        is_home = int(tid == int(side["home"]["team"]["id"]))
        row = {"match_id": match_id, "club_id": tid, "source": SOURCE, "is_home": is_home,
               "goals": int(side["home" if is_home else "away"].get("score") or 0)}
        for theirs, ours in TEAM_STATS.items():
            v = stats.get(theirs)
            row[ours] = None if v in (None, "") else (float(v) if ours == "possession" else int(float(v)))
        row.update({"xg": None, "known_at": known_at})
        team_rows.append(row)

    v = (doc.get("gameInfo") or {}).get("venue") or {}
    fixture = {"match_id": match_id, "comp_id": (doc["header"].get("league") or {}).get("slug"),
               "season": (doc["header"].get("season") or {}).get("year"), "kickoff_utc": comp["date"],
               "home_id": int(side["home"]["team"]["id"]), "away_id": int(side["away"]["team"]["id"]),
               "stadium_id": int(v["id"]) if v.get("id") else None, "neutral": int(bool(comp.get("neutralSite"))),
               "state": STATES.get(st.get("name"), (st.get("name") or "").lower()),
               "home_goals": int(side["home"]["score"]) if final else None,
               "away_goals": int(side["away"]["score"]) if final else None, "referee_id": None, "known_at": known_at}
    players = [{"player_id": pid, "name": r["_name"], "club_id": r["club_id"], "position": r["_pos"], "last_seen": comp["date"][:10]}
               for pid, r in pm.items()]
    teams = [{"club_id": int(x["team"]["id"]), "name": x["team"].get("displayName"),
              "short": x["team"].get("shortDisplayName"), "abbrev": x["team"].get("abbreviation")} for x in comp["competitors"]]
    officials = [o.get("fullName") or o.get("displayName") for o in (doc.get("gameInfo") or {}).get("officials", [])]
    subs = [{"match_id": match_id, "source": SOURCE, "event_id": e["event_id"], "club_id": e["club_id"], "period": e["period"],
             "minute": e["minute"], "player_on_id": e["player_id"], "player_off_id": e["player2_id"], "known_at": known_at}
            for e in events if e["type"] == "sub"]
    return {"fixture": fixture, "clubs": teams, "players": players, "lineups": lineups, "match_events": events,
            "substitutions": subs, "player_match_stats": [{k: v for k, v in r.items() if not k.startswith("_")} for r in pm.values()],
            "team_match_stats": team_rows, "officials": [o for o in officials if o], "notes": sorted(set(notes)),
            "names": {pid: r["_name"] for pid, r in pm.items()}}


def match(comp_id: str, match_id: int, root, cfg, max_age=None) -> dict:
    doc, at = _json(f"{SITE}/{comp_id}/summary?event={match_id}", root, cfg, max_age=max_age)
    return parse_summary(doc, at)


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def find_fixture(fixtures: list[dict], names: dict, kickoff_utc: str, home: str, away: str, floor: float = 0.6) -> int | None:
    """The fixture another source means by a kick-off time and two club names spelled its own way: within 36 hours,
    both names close enough to ours (`names` is {club id: name}). None when nothing is close."""
    from difflib import SequenceMatcher
    when = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    best, score = None, 0.0
    for f in fixtures:
        if abs((datetime.fromisoformat(f["kickoff_utc"].replace("Z", "+00:00")) - when).total_seconds()) > 36 * 3600:
            continue
        r = min(SequenceMatcher(None, norm(names.get(f["home_id"], "")), norm(home)).ratio(),
                SequenceMatcher(None, norm(names.get(f["away_id"], "")), norm(away)).ratio())
        if r > score:
            best, score = f["match_id"], r
    return best if score >= floor else None
