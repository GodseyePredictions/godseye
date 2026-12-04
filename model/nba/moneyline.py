"""Moneyline pick (owner, 1 December 2026).

The side is the team the engine's own game simulation gives the higher win chance; odds never choose it. A pick is
issued as a single only when that chance clears `moneyline_min_prob` and the book lists the moneyline. The listed
price only confirms the line is listed and says what it pays.
"""
from common.odds_math import fair_american, to_decimal

from nba import calibrate
from nba.config import CONFIG


def pick(card: dict, legs: list, home_id, away_id, names: dict, cal: dict | None = None, cfg=CONFIG) -> tuple[dict, dict | None]:
    """(the game's moneyline line for the site, the ticket when it is a pick or None)."""
    wh = float(card["win_prob_home"])
    fav, p_raw = (home_id, wh) if wh >= 0.5 else (away_id, 1.0 - wh)
    abbr = names.get(fav, str(fav))
    shift = (cal or {}).get("ml", {}).get("shift", 0.0)
    p = calibrate.apply(p_raw, shift) if shift else p_raw
    leg = next((l for l in legs if l["kind"] == "game" and l["market"] == "ml" and str(l.get("team_id")) == str(fav)), None)
    price = None if leg is None or leg.get("price") is None else float(leg["price"])
    margin = card["margin_home"]["blend"] if fav == home_id else -card["margin_home"]["blend"]
    why = (f"{abbr} win {p_raw:.0%} of the engine's simulated games, by {margin:.1f} points on its own projection"
           + (f"; calibrated to {p:.0%} from graded moneyline picks" if shift else ""))
    is_pick = price is not None and p >= cfg["moneyline_min_prob"]
    lo = cfg.get("slip_min_price")
    if is_pick and lo is not None and to_decimal(price) < to_decimal(lo) - 1e-9:
        is_pick = False                      # the range limit: a single that pays under the minimum is not issued
        why += f"; not issued: it pays {int(price):+d}, under the {lo:+d} minimum today"
    line = {"side": abbr, "p": round(p, 4), "p_raw": round(p_raw, 4), "price": None if price is None else int(price),
            "book": None if leg is None else leg.get("book"), "pick": bool(is_pick), "why": why}
    if not is_pick:
        return line, None
    dec = to_decimal(price)
    tleg = {**leg, "label": f"{abbr} moneyline", "p": p, "p_raw": p_raw, "reason": why}
    if shift:
        tleg["cal_ratio"] = p / p_raw
    ticket = {"type": "moneyline", "legs": [tleg], "joint": p, "decimal": dec, "ev": p * dec - 1, "price_is_estimate": False,
              "fair_price": fair_american(p), "book_price": int(price)}
    return line, ticket
