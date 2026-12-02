"""Hand-entered bet365 boards (owner, 1 December 2026: lean budget, prop prices by manual CSV, as in the CFB algo).

One CSV per day in soccer/data/manual/bet365/ (YYYY-MM-DD*.csv). Columns:

    game          "Home v Away" or "Away@Home"
    player        blank for match and team markets
    market        shots, sot, goals (anytime scorer), assists, score_or_assist, offsides, cards,
                  ml, double_chance, total_goals, btts, corners
    rung or line  a milestone rung such as "2+" or a line such as "o2.5" / "u2.5" / "2.5"
    price         American (+150), decimal (2.50) or fractional (6/4)
    side          optional: over / under for lines; home / draw / away for ml; 1X / X2 / 12 for double_chance;
                  yes / no for btts; team name for a team market

A milestone rung "2+" is stored as over 1.5 with rung 2, so ladders and over/under lines share one shape.
Offsides are taken in both formats (owner: "over or under, and milestones 1 - 2 - 3").

Every imported price is kept: the price tables are insert-only, keyed by the time the sheet was read. Rows that do
not validate are rejected and listed, never repaired. Nothing here invents a rung.
"""
import csv
import io
import re
from datetime import datetime, timezone

from common.odds_math import parse_price

PLAYER_MARKETS = {"shots", "sot", "goals", "assists", "score_or_assist", "offsides", "cards"}
MATCH_MARKETS = {"ml", "double_chance", "total_goals", "btts", "corners", "offsides", "cards"}
ALIASES = {
    "shots": "shots", "total shots": "shots", "player shots": "shots",
    "sot": "sot", "shots on target": "sot", "player shots on target": "sot", "shots on goal": "sot",
    "goals": "goals", "anytime goalscorer": "goals", "anytime scorer": "goals", "to score": "goals",
    "assists": "assists", "to assist": "assists", "assist": "assists",
    "score or assist": "score_or_assist", "score_or_assist": "score_or_assist", "goal or assist": "score_or_assist",
    "offsides": "offsides", "offside": "offsides", "cards": "cards", "to be booked": "cards", "booked": "cards",
    "ml": "ml", "1x2": "ml", "full time result": "ml", "match result": "ml", "moneyline": "ml",
    "double chance": "double_chance", "double_chance": "double_chance",
    "total goals": "total_goals", "goals over/under": "total_goals", "match goals": "total_goals", "total_goals": "total_goals",
    "btts": "btts", "both teams to score": "btts", "corners": "corners", "total corners": "corners",
}
RUNG = re.compile(r"^(\d+)\s*\+$")
LINE = re.compile(r"^(o|over|u|under)?\s*(\d+(?:\.\d+)?)$", re.I)
DC_SIDES = {"1x": "1X", "home or draw": "1X", "x2": "X2", "draw or away": "X2", "12": "12", "home or away": "12"}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def split_game(text: str) -> tuple[str, str] | None:
    """('Home', 'Away') from 'Home v Away' or 'Away@Home'."""
    t = (text or "").strip()
    if "@" in t:
        away, home = [x.strip() for x in t.split("@", 1)]
        return (home, away) if home and away else None
    m = re.match(r"^\s*(.+?)\s+(?:v|vs\.?)\s+(.+?)\s*$", t, re.I)
    return (m.group(1), m.group(2)) if m else None


def read_csv(text: str, known_at: str | None = None, book: str = "bet365") -> tuple[dict, list[str]]:
    """Validate a sheet. Returns ({'odds_props': [...], 'odds_main': [...]}, rejection messages)."""
    known_at = known_at or now_utc()
    props, main, bad = [], [], []
    rd = csv.DictReader(io.StringIO(text.strip()))
    cols = {c.strip().lower(): c for c in (rd.fieldnames or [])}
    line_col = next((cols[c] for c in ("rung or line", "rung", "line", "rung_or_line") if c in cols), None)
    missing = [c for c in ("game", "market", "price") if c not in cols] + ([] if line_col else ["rung or line"])
    if missing:
        return {"odds_props": [], "odds_main": []}, [f"sheet rejected: missing column(s) {', '.join(missing)}"]
    for n, r in enumerate(rd, start=2):
        get = lambda k: (r.get(cols[k]) or "").strip() if k in cols else ""
        teams = split_game(get("game"))
        if not teams:
            bad.append(f"row {n}: game '{get('game')}' is not 'Home v Away' or 'Away@Home'"); continue
        home, away = teams
        mk_raw = get("market")
        market = ALIASES.get(re.sub(r"\s+", " ", mk_raw.lower()))
        if not market:
            bad.append(f"row {n}: market '{mk_raw}' is not one this engine handles"); continue
        player, side, raw = get("player"), get("side").lower(), (r.get(line_col) or "").strip()
        try:
            price = parse_price(get("price"))
        except (ValueError, ZeroDivisionError, TypeError):
            bad.append(f"row {n}: price '{get('price')}' is not a valid price"); continue

        if player:
            if market not in PLAYER_MARKETS:
                bad.append(f"row {n}: '{market}' is a match market but a player is given"); continue
            rung = None
            if market in ("goals", "assists", "score_or_assist") and not raw:
                line, side, rung = 0.5, "over", 1
            else:
                m, l = RUNG.match(raw), LINE.match(raw)
                if m:
                    rung = int(m.group(1))
                    if rung < 1:
                        bad.append(f"row {n}: rung '{raw}' must be 1+ or higher"); continue
                    line, side = rung - 0.5, "over"
                elif l:
                    line = float(l.group(2))
                    s = (l.group(1) or side or "").lower()
                    side = {"o": "over", "over": "over", "u": "under", "under": "under"}.get(s)
                    if not side:
                        bad.append(f"row {n}: line '{raw}' needs over or under"); continue
                    if line != int(line) + 0.5:
                        bad.append(f"row {n}: line '{raw}' must end in .5"); continue
                else:
                    bad.append(f"row {n}: '{raw}' is neither a rung (2+) nor a line (o1.5)"); continue
            props.append({"known_at": known_at, "source": "sheet", "book": book, "match_id": None, "home": home, "away": away,
                          "market": market, "player": player, "player_id": None, "side": side, "line": line, "rung": rung,
                          "price": price, "is_close": 0})
            continue

        if market not in MATCH_MARKETS:
            bad.append(f"row {n}: '{market}' needs a player"); continue
        if market == "ml":
            side = {"1": "home", "x": "draw", "2": "away"}.get(side, side)
            if side not in ("home", "draw", "away"):
                bad.append(f"row {n}: moneyline side '{side}' must be home, draw or away"); continue
            line = 0.0
        elif market == "double_chance":
            given = side or raw
            side = DC_SIDES.get(side) or DC_SIDES.get(raw.lower())
            if not side:
                bad.append(f"row {n}: double chance side '{given}' must be 1X, X2 or 12"); continue
            line = 0.0
        elif market == "btts":
            if side not in ("yes", "no"):
                bad.append(f"row {n}: both teams to score side '{side}' must be yes or no"); continue
            line = 0.0
        else:   # total_goals, corners, offsides, cards: match totals as lines or rungs
            m, l = RUNG.match(raw), LINE.match(raw)
            if m:
                line, side = int(m.group(1)) - 0.5, "over"
            elif l:
                line = float(l.group(2))
                s = (l.group(1) or side or "").lower()
                side = {"o": "over", "over": "over", "u": "under", "under": "under"}.get(s)
                if not side:
                    bad.append(f"row {n}: line '{raw}' needs over or under"); continue
            else:
                bad.append(f"row {n}: '{raw}' is neither a rung nor a line"); continue
        main.append({"known_at": known_at, "source": "sheet", "book": book, "match_id": None, "home": home, "away": away,
                     "market": market, "side": side, "line": line, "price": price, "is_close": 0})
    return {"odds_props": props, "odds_main": main}, bad
