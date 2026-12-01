"""Suspensions worked out from cards and the league's rules.

A red card bans a player from at least his club's next match in that competition. Yellow cards add up to a ban at
the thresholds in the league's file (soccer/leagues/). Cards do not carry between competitions.

Every row says what it rests on (`basis`) and whether that rule has been checked against the season's rulebook
(`verified`). The thresholds in the league files were written from memory, so every row is unverified until they are
checked. Not handled, and said so: the length of a ban beyond the minimum, appeals, and which match a ban is served in.
"""


def derive(lines: list[dict], rules: dict, comp_id: str, season: int, verified: bool, known_at: str) -> list[dict]:
    """`lines`: one row per player per league match in kick-off order, with match_id, club_id, player_id, yellow,
    red and `club_match` (which of the club's league matches it was, from 1). Returns suspension rows."""
    out, yellows = [], {}

    def row(l, reason, matches, basis):
        return {"player_id": l["player_id"], "club_id": l["club_id"], "comp_id": comp_id, "season": season, "reason": reason,
                "trigger_match_id": l["match_id"], "matches": matches, "basis": basis, "verified": int(verified), "known_at": known_at}

    for l in lines:
        if l.get("red"):
            n = rules.get("red_min_matches", 1)
            out.append(row(l, "red", n, f"sent off: at least {n} match; the length is set by the disciplinary body"))
            continue                      # cautions in a match that ends in a sending-off are not added to the tally
        if not l.get("yellow"):
            continue
        before = yellows.get(l["player_id"], 0)
        after = yellows[l["player_id"]] = before + int(l["yellow"])
        for t in rules.get("yellow_thresholds", []):
            if "every" in t:
                hit = after // t["every"] > before // t["every"]
                label = f"every {t['every']} yellows"
            else:
                hit = before < t["at"] <= after and l["club_match"] <= t.get("through_club_match", 10 ** 6)
                label = f"yellow {t['at']}" + (f" by the club's match {t['through_club_match']}" if "through_club_match" in t else "")
            if hit:
                out.append(row(l, f"yellows_{after}", t["matches"], f"{label}: {t['matches']} match"))
    return out
