"""Every play in ESPN's match commentary: shots with their pitch position, fouls, corners, offsides.

`espn.parse_summary` reads the key events (goals, cards, substitutions). The commentary under the same summary lists
every shot as well: who took it, from where on the pitch (x and y, 0 to 100, attacking toward x = 100, y = 50 the
middle), with which foot or the head, in what kind of move, who set it up, and how it ended. That is what the
engine's own expected-goals model is fitted on (`sim/xg.py`), and it is there for cups and Europe as well as the
five leagues.

Players are named, not numbered, in the commentary: a name is matched to the match-day squad of the club the play
belongs to (an own goal to the other side's). A name on neither squad stays empty and is counted, never guessed.
"""
import re
import unicodedata

SHOTS = {"goal": "goal", "goal---header": "goal", "goal---volley": "goal", "goal---free-kick": "goal", "penalty---scored": "goal",
         "shot-on-target": "saved", "penalty---saved": "saved", "shot-off-target": "missed", "penalty---missed": "missed",
         "shot-hit-woodwork": "post", "penalty---hit-woodwork": "post", "shot-blocked": "blocked"}
PENALTY = {"penalty---scored", "penalty---saved", "penalty---missed", "penalty---hit-woodwork"}
OTHER = {"foul": "foul", "handball": "foul", "corner-awarded": "corner", "offside": "offside", "own-goal": "own_goal"}
HALF = 45 * 60
CAUGHT = re.compile(r"(?:\. |, but )([^.,]+?) is caught offside")
ASSIST = re.compile(r"Assisted by .*? with a (cross|through ball|headed pass)")


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]", "", s.lower().replace("-", " ")).strip()


def body(text: str, slug: str) -> str:
    t = text.lower()
    if "header" in t or slug == "goal---header":
        return "head"
    return "right" if "right footed" in t else "left" if "left footed" in t else "other"


def situation(text: str, slug: str) -> str:
    t = text.lower()
    if slug in PENALTY or "converts the penalty" in t or "penalty saved" in t or "penalty missed" in t:
        return "penalty"
    if "from a direct free kick" in t or slug == "goal---free-kick":
        return "direct_free_kick"
    if "following a corner" in t:
        return "corner"
    if "following a set piece" in t:
        return "set_piece"
    if "following a fast break" in t:
        return "fast_break"
    return "open"


def minute(period: int, seconds: float) -> float:
    """Match minute with added time folded into the end of its half, so 45+3 is 45 and not 48."""
    if period == 1:
        seconds = min(seconds, HALF)
    elif period == 2:
        seconds = min(max(seconds, HALF), 2 * HALF)
    return round(seconds / 60, 2)


def parse(doc: dict, fx: dict, squads: dict) -> tuple[list[dict], dict]:
    """Rows for the `plays` table from one summary. `squads`: {club_id: {normalised name: player_id}}.
    Returns (rows, counts of what could not be read)."""
    comp = doc["header"]["competitions"][0]
    club_of = {x["team"]["displayName"]: f"espn:{x['team']['id']}" for x in comp["competitors"]}
    rows, seen, notes = [], set(), {"player_not_in_squad": 0, "offside_player_not_read": 0}

    def who(club, name):
        key = norm(name)
        hit = squads.get(club, {}).get(key)
        if hit is None:
            hit = next((names[key] for c, names in squads.items() if c != club and key in names), None)
        return hit

    for c in doc.get("commentary") or []:
        play = c.get("play") or {}
        slug = (play.get("type") or {}).get("type") or ""
        kind = "shot" if slug in SHOTS else OTHER.get(slug)
        if not kind or play.get("id") in seen:
            continue
        seen.add(play["id"])
        text = play.get("text") or c.get("text") or ""
        club = club_of.get((play.get("team") or {}).get("displayName"))
        parts = [(p.get("athlete") or {}).get("displayName") for p in play.get("participants") or []]
        period = int((play.get("period") or {}).get("number") or 0)
        sec = float((play.get("clock") or {}).get("value") or 0)
        p1 = who(club, parts[0]) if parts else None
        p2 = who(club, parts[1]) if len(parts) > 1 else None
        if kind == "offside":
            m = CAUGHT.search(text)
            caught = who(club, m.group(1)) if m else None
            p1, p2 = caught, (p1 if p1 != caught else None)
            notes["offside_player_not_read"] += int(caught is None)
        elif parts and p1 is None and club is not None:
            notes["player_not_in_squad"] += 1
        row = {"match_id": fx["match_id"], "play_id": str(play["id"]), "comp": fx["comp"], "period": period, "second": int(sec),
               "minute": minute(period, sec), "kind": kind, "club_id": club, "player_id": p1, "player2_id": p2,
               "x": play.get("fieldPositionX"), "y": play.get("fieldPositionY"), "result": None, "body": None, "situation": None,
               "assist": None, "date_utc": fx["date_utc"], "known_at": fx["known_at"]}
        if kind == "shot":
            a = ASSIST.search(text)
            row.update({"result": SHOTS[slug], "body": body(text, slug), "situation": situation(text, slug),
                        "assist": (a.group(1).replace(" ", "_") if a else ("pass" if "Assisted by" in text else None))})
            if "very close range" in text:
                row["situation"] = row["situation"] if row["situation"] != "open" else "open"
        rows.append(row)
    return rows, notes
