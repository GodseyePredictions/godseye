"""DraftKings NHL player-prop ladders from ESPN's odds API (owner, 28 November 2026: priced from DraftKings via ESPN
while The Odds API key has no credits).

Hosts: site.api.espn.com (scoreboard: event ids; team rosters: ESPN athlete id to name) and sports.core.api.espn.com
(an event's prop bets, provider 100 = DraftKings, paged).

Only milestone ladders and the anytime-scorer market are read: each row is one rung with its own price ("3+ shots on
goal, +140"). ESPN's over/under rows do not say which price is the over, so they are not used. Nothing is invented:
a rung DraftKings did not list has no row. Rows come out in the same shape as the other price readers, for
`odds.resolve` to attach the game and the player.
"""
import json
from datetime import datetime, timezone

from common.http import get

SITE = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl"
CORE = "https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl"
BOOK = "draftkings"
SOURCE = "espn"
MILESTONES = {"Shots on Goal Milestones": "sog", "Points Milestones": "pts", "Assists Milestones": "ast",
              "Goals Milestones": "goals", "Goalkeeper Saves Milestones": "saves"}
ANYTIME = "Anytime Goalscorer"


def _json(url, root, cfg, max_age=None, tag=""):
    host = url.split("/")[2]
    body, _ = get(url, root, min_interval=cfg["sources"]["min_interval"].get(host, 0.5), retries=cfg["sources"]["retries"],
                  max_age=max_age, tag=tag)
    return json.loads(body)


def events(date_et: str, root, cfg) -> list[dict]:
    """[{event_id, start_utc, home, away, home_espn_id, away_espn_id}] for one date (ESPN abbreviations)."""
    doc = _json(f"{SITE}/scoreboard?dates={date_et.replace('-', '')}", root, cfg, max_age=600)
    out = []
    for e in doc.get("events", []):
        c = e["competitions"][0]
        side = {x["homeAway"]: x["team"] for x in c["competitors"]}
        out.append({"event_id": str(e["id"]), "start_utc": e["date"], "home": side["home"]["abbreviation"], "away": side["away"]["abbreviation"],
                    "home_espn_id": str(side["home"]["id"]), "away_espn_id": str(side["away"]["id"])})
    return out


def roster_names(doc: dict) -> dict:
    """{ESPN athlete id: full name} from a team roster document."""
    out = {}
    for grp in doc.get("athletes", []):
        for a in grp.get("items", []) if isinstance(grp, dict) and "items" in grp else [grp]:
            if isinstance(a, dict) and a.get("id") and a.get("fullName"):
                out[str(a["id"])] = a["fullName"]
    return out


def team_roster(tid: str, root, cfg, fetch=None) -> tuple[dict, str]:
    """({ESPN athlete id: full name}, note) for one team. ESPN's roster page fails whole when one athlete on it is
    missing on ESPN's side (Vegas, 16 December 2026), which used to drop every game's props: the team page's own
    roster is read instead, and a team neither gives is named so only its own players go unmatched."""
    fetch = fetch or _json
    try:
        return roster_names(fetch(f"{SITE}/teams/{tid}/roster", root, cfg, max_age=6 * 3600)), ""
    except Exception as e:
        first = e
    try:
        names = roster_names(fetch(f"{SITE}/teams/{tid}?enable=roster", root, cfg, max_age=6 * 3600).get("team") or {})
    except Exception:
        names = {}
    if names:
        return names, f"ESPN roster page for team {tid} not read ({first}): names read from its team page"
    return {}, f"ESPN roster for team {tid} not read ({first}): its players' props are not matched"


def athlete_id(item: dict) -> str | None:
    ref = (item.get("athlete") or {}).get("$ref", "")
    return ref.split("/athletes/")[1].split("?")[0] if "/athletes/" in ref else None


def _american(v) -> float | None:
    try:
        return float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None


def parse_props(doc: dict, names: dict, home: str, away: str, start_utc: str, known_at: str) -> tuple[list[dict], list[str]]:
    """Milestone and anytime-scorer rows from one page of prop bets. Returns (rows, skipped reasons)."""
    rows, skipped = [], []
    for it in doc.get("items", []):
        kind = (it.get("type") or {}).get("name")
        if kind not in MILESTONES and kind != ANYTIME:
            continue
        aid = athlete_id(it)
        name = names.get(aid) if aid else None
        price = _american(((it.get("odds") or {}).get("american") or {}).get("value"))
        if not name or price is None:
            skipped.append(f"{kind}: athlete {aid} {'has no name on either roster' if not name else 'has no price'}")
            continue
        if kind == ANYTIME:
            market, side, line = "atg", "yes", 0.5
        else:
            rung = ((it.get("current") or {}).get("target") or {}).get("value")
            if rung is None or float(rung) != int(rung) or rung < 1:
                skipped.append(f"{kind}: {name} rung {rung!r} is not a milestone")
                continue
            market, side, line = MILESTONES[kind], "over", int(rung) - 0.5
        rows.append({"known_at": known_at, "source": SOURCE, "book": BOOK, "game_id": None, "market": market, "player_id": None,
                     "player_name": name, "side": side, "line": float(line), "price": price,
                     "_home": home, "_away": away, "_commence": start_utc})
    return rows, skipped


def prop_rows(date_et: str, wanted: set, team_code, root, cfg) -> tuple[list[dict], list[str]]:
    """Every DraftKings milestone row for the date's games in `wanted` ({(away, home)} in the engine's team codes).
    `team_code` maps an ESPN abbreviation to the engine's code."""
    known_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    rows, notes, rosters = [], [], {}
    for ev in events(date_et, root, cfg):
        home, away = team_code(ev["home"]), team_code(ev["away"])
        if (away, home) not in wanted:
            continue
        names = {}
        for tid in (ev["home_espn_id"], ev["away_espn_id"]):
            if tid not in rosters:
                rosters[tid], why = team_roster(tid, root, cfg)
                if why:
                    notes.append(f"{away}@{home}: {why}")
            names.update(rosters[tid])
        page, pages = 1, 1
        while page <= pages:
            url = (f"{CORE}/events/{ev['event_id']}/competitions/{ev['event_id']}/odds/100/propBets"
                   f"?lang=en&region=us&limit=1000&page={page}")
            doc = _json(url, root, cfg, max_age=cfg["sources"].get("espn_props_max_age_sec", 600), tag=tag)
            pages = int(doc.get("pageCount") or 1)
            r, s = parse_props(doc, names, home, away, ev["start_utc"], known_at)
            rows += r
            notes += [f"{away}@{home}: {x}" for x in s]
            page += 1
    return rows, notes


def parse_game_lines(doc: dict, home: str, away: str, start_utc: str, known_at: str) -> list[dict]:
    """DraftKings' moneyline, main puck line and main total for one game, as odds rows (owner's master session, 2 December 2026:
    The Odds API key is refused, so game lines had no listed price). The side ESPN flags as the favourite takes the
    minus line; when neither side is flagged the puck line is not read, because the feed does not say whose it is."""
    rows = []
    for it in doc.get("items", []):
        if ((it.get("provider") or {}).get("name") or "").lower() != "draftkings":
            continue
        sides = ((home, it.get("homeTeamOdds") or {}), (away, it.get("awayTeamOdds") or {}))
        base = {"known_at": known_at, "source": SOURCE, "book": BOOK, "game_id": None, "player_id": None, "side": "team",
                "_home": home, "_away": away, "_commence": start_utc}
        for team, o in sides:
            price = _american(o.get("moneyLine"))
            if price is not None:
                rows.append({**base, "market": "ml", "player_name": team, "line": 0.0, "price": price})
        size = abs(float(it["spread"])) if it.get("spread") is not None else 0.0
        if size and bool(sides[0][1].get("favorite")) != bool(sides[1][1].get("favorite")):
            for team, o in sides:
                price = _american(o.get("spreadOdds"))
                if price is not None:
                    rows.append({**base, "market": "spread", "player_name": team, "line": -size if o.get("favorite") else size, "price": price})
        # the main total (owner, 5 December 2026: "Total Goals for NHL" on the game-lines Algo Pick); the feed names which
        # price is the over and which the under, so it is read as two rows
        if it.get("overUnder") is not None:
            for side, key in (("over", "overOdds"), ("under", "underOdds")):
                price = _american(it.get(key))
                if price is not None:
                    rows.append({**base, "market": "total", "player_name": "", "side": side, "line": float(it["overUnder"]), "price": price})
    return rows


def game_line_rows(date_et: str, wanted: set, team_code, root, cfg) -> list[dict]:
    """DraftKings moneyline and main puck line for the date's games in `wanted` ({(away, home)} in the engine's codes).
    ESPN carries the main puck line only: no alternates."""
    known_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    rows = []
    for ev in events(date_et, root, cfg):
        home, away = team_code(ev["home"]), team_code(ev["away"])
        if (away, home) not in wanted:
            continue
        doc = _json(f"{CORE}/events/{ev['event_id']}/competitions/{ev['event_id']}/odds?limit=20", root, cfg,
                    max_age=cfg["sources"].get("espn_props_max_age_sec", 600), tag=tag)
        rows += parse_game_lines(doc, home, away, ev["start_utc"], known_at)
    return rows
