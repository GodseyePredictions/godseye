"""The breakdown behind every pick, written from the engine's own numbers. Never by hand."""

MARKET = {"shots": "shots", "sot": "shots on target", "goals": "goals", "assists": "assists", "offsides": "offsides", "cards": "cards",
          "score_or_assist": "goals or assists"}
MATCH = {("ml", "home"): "{home} to win", ("ml", "draw"): "Draw", ("ml", "away"): "{away} to win",
         ("double_chance", "1X"): "{home} or draw", ("double_chance", "X2"): "Draw or {away}", ("double_chance", "12"): "{home} or {away}",
         ("btts", "yes"): "Both teams to score", ("btts", "no"): "Both teams to score: no"}


def player_label(name: str, market: str, rung: int) -> str:
    if market == "goals" and rung == 1:
        return f"{name} to score"
    if market == "cards" and rung == 1:
        return f"{name} to be carded"
    return f"{name} {rung}+ {MARKET[market]}"


def match_label(market: str, side: str, line: float, home: str, away: str) -> str:
    if market in ("total_goals", "corners"):
        return f"{side.capitalize()} {line} {'goals' if market == 'total_goals' else 'corners'}"
    return MATCH[(market, side)].format(home=home, away=away)


def player_breakdown(leg: dict) -> list[str]:
    """`leg` carries: mark, mark_ratio, opponent, venue, team_volume, team_usual, share, mean90, exp_minutes, p, rung, why,
    p_start, confirmed, book, price."""
    m = MARKET[leg["market"]]
    move = (leg["mark_ratio"] - 1) * 100 if leg.get("mark_ratio") else 0.0
    lines = [f"Matchup {leg['mark']}: {leg['team_name']} are expected {leg['team_volume']:.1f} {leg['volume_of']} {leg['venue']} against {leg['opponent']}, "
             f"{abs(move):.0f}% {'above' if move >= 0 else 'below'} their usual {leg['team_usual']:.1f}."]
    lines.append(f"His share while on the pitch: {leg['share']:.0%} of the team's {leg['volume_of']}, so {leg['mean90']:.2f} {m} over a full match.")
    lines.append(f"Expected on the pitch for {leg['exp_minutes']:.0f} minutes" + (" (confirmed starter)." if leg.get("confirmed") else f" (chance to start {leg['p_start']:.0%}; void if he does not)."))
    lines.append(f"Simulated chance of {leg['rung']}+: {leg['p']:.1%}. Rung: {leg['why']}.")
    lines.append(f"Listed by {leg['book_name']} at {leg['price']:+.0f}.")
    return lines


def match_breakdown(leg: dict) -> list[str]:
    if leg.get("price") is None:
        listed = f"Listed by {leg['book_name']}; price in app: the feed gives the two prices of this market without saying which side each is."
    else:
        listed = f"Listed by {leg['book_name']} at {leg['price']:+.0f}."
    return [f"Expected goals: {leg['home']} {leg['lam_home']:.2f}, {leg['away']} {leg['lam_away']:.2f}, from the engine's own ratings.",
            f"Simulated chance: {leg['p']:.1%}.", listed]
