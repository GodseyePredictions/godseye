"""Tiered cross-game Algo Picks and the moneyline & spread parlay sets (owner, 2 December 2026)."""
import pytest

from cross import parlays as P, tiers as T

DATE = "2026-12-02"


def part(game, start, chance, price, sport="NBA", kind="line", title=None):
    return {"sport": sport, "game": game, "game_id": game, "start_utc": start, "kind": kind, "title": title or f"{game} line",
            "chance": chance, "price": float(price), "books": ["DraftKings"], "legs": [{"label": title or f"{game} line", "p": chance, "price": float(price), "book": "DraftKings"}]}


def night():
    """Eleven games: two at 7:00, one at 7:30, five at 8:00, one at 9:00, two at 10:30 (ET), each with a short line and a longer slip."""
    starts = ["2026-12-03T00:00:00+00:00"] * 2 + ["2026-12-03T00:30:00+00:00"] + ["2026-12-03T01:00:00+00:00"] * 5 + ["2026-12-03T02:00:00+00:00"] + ["2026-12-03T03:30:00+00:00"] * 2
    games = [{"id": f"G{i}", "label": f"G{i}", "start_utc": s} for i, s in enumerate(starts)]
    parts = []
    for i, s in enumerate(starts):
        parts.append(part(f"G{i}", s, 0.80 + i * 0.005, -400 - 10 * i))
        parts.append(part(f"G{i}", s, 0.50 + i * 0.005, 100 + 5 * i, kind="slip", title=f"G{i} 4-leg"))
    return games, parts


def test_tier_labels():
    assert [T.tier_label(i) for i in range(6)] == ["+150 to +249", "+250 to +349", "+350 to +449", "+450 to +599", "+600 to +999", "+1000 and longer"]


def test_windows_are_set_from_every_game_of_the_night():
    games, _ = night()
    w = T.windows(games)
    assert w["first"] == "2026-12-03T00:00:00+00:00" and w["early_until"] == "2026-12-03T01:00:00+00:00"
    assert [len(x["game_ids"]) for x in w["windows"]] == [3, 6, 2]             # 7:00-7:30, 8:00-9:00, 10:30
    assert T.windows([]) == {"first": None, "early_until": None, "windows": []}


def test_each_tier_pick_lands_in_its_range_with_one_part_a_game():
    games, parts = night()
    slips, meta = T.algo_picks("NBA", parts, games, DATE)
    assert [s["key"] for s in meta["scopes"]] == ["all", "early", "late"]
    assert {s["scope"] for s in slips} == {"all", "early", "late"}
    for s in slips:
        i = T.TIERS.index(s["tier"])
        hi = T.TIERS[i + 1] - 1 if i + 1 < len(T.TIERS) else 10 ** 9
        assert s["tier"] <= s["book_price"] <= hi                               # pays at least its label, less than the next
        ids = [p["game_id"] for p in s["parts"]]
        assert len(ids) == len(set(ids)) >= 2 and len(ids) <= P.MAX_PARTS       # cross-game: one part a game
        chance = 1.0
        for p in s["parts"]:
            chance *= p["chance"]
        assert s["chance"] == pytest.approx(chance, abs=1e-5) and s["chance"] >= P.MIN_CHANCE
        assert s["id"] == f"{DATE}-nba-tier-{s['scope']}-{s['tier']}"


def test_early_picks_carry_a_first_hour_game_and_later_picks_start_after_it():
    games, parts = night()
    slips, _ = T.algo_picks("NBA", parts, games, DATE)
    cut = "2026-12-03T01:00:00+00:00"
    early = [s for s in slips if s["scope"] == "early"]
    late = [s for s in slips if s["scope"] == "late"]
    assert early and late
    for s in early:
        assert any(p["start_utc"] < cut for p in s["parts"]) and all(p["start_utc"] <= cut for p in s["parts"])
    for s in late:
        assert all(p["start_utc"] >= cut for p in s["parts"])


def test_the_highest_chance_set_wins_and_the_price_only_names_the_tier():
    games = [{"id": g, "label": g, "start_utc": "2026-12-03T00:00:00+00:00"} for g in ("A", "B", "C")]
    parts = [part("A", games[0]["start_utc"], 0.70, 100), part("B", games[0]["start_utc"], 0.60, 100),      # A+B: 42% at +300
             part("C", games[0]["start_utc"], 0.30, 100)]                                                     # A+C: 21% at +300
    slips, _ = T.algo_picks("NBA", parts, games, DATE)
    pick = next(s for s in slips if s["scope"] == "all" and s["tier"] == 250)
    assert [p["game"] for p in pick["parts"]] == ["A", "B"] and pick["chance"] == pytest.approx(0.42)


def test_nothing_under_five_percent_and_every_empty_tier_says_why():
    games = [{"id": g, "label": g, "start_utc": "2026-12-03T00:00:00+00:00"} for g in ("A", "B")]
    parts = [part("A", games[0]["start_utc"], 0.20, 300), part("B", games[0]["start_utc"], 0.20, 300)]        # 4% at +1500
    slips, meta = T.algo_picks("NBA", parts, games, DATE)
    assert slips == []
    notes = next(s for s in meta["scopes"] if s["key"] == "all")["notes"]
    assert len(notes) == len(T.TIERS) and any("under the 5% a slip needs" in n for n in notes)
    # one game left: a cross-game pick needs two
    slips, meta = T.algo_picks("NBA", parts[:1], games, DATE)
    assert slips == [] and all("No new" in s["notes"][0] for s in meta["scopes"])


def test_a_scope_with_no_pick_says_whether_its_games_started_or_have_no_part():
    """4 December 2026: both NBA games were still to start, but one had only slips built under relaxed rules and no
    line that clears the bar. The note must not say that game is under way."""
    games = [{"id": "A", "label": "PHI @ ATL", "start_utc": "2026-12-05T00:00:00+00:00"},
             {"id": "B", "label": "SA @ DAL", "start_utc": "2026-12-05T02:30:00+00:00"}]
    parts = [part("SA @ DAL", games[1]["start_utc"], 0.77, -327)]                  # the only part of the night
    why = lambda now: {s["key"]: s["notes"][0] for s in T.algo_picks("NBA", parts, games, DATE, now)[1]["scopes"]}  # noqa: E731
    before = why("2026-12-04T21:50:00+00:00")
    assert before["all"] == ("No new all games picks: a cross-game pick needs a standing-rule slip or a line that clears the bar "
                             "in two games, and PHI @ ATL has neither.")
    assert before["early"] == "No new early games picks: a cross-game pick needs two games that have not started, and early games has 1."
    assert before["late"] == "No new later games picks: a cross-game pick needs two games that have not started, and later games has 1."
    assert "under way" not in " ".join(before.values())
    # once the first game has started, the early note says so and the count is of games still to start
    after = why("2026-12-05T00:10:00+00:00")
    assert after["early"] == "No new early games picks: the early games are under way."
    assert after["all"] == "No new all games picks: a cross-game pick needs two games that have not started, and all games has 1."
    # two early games still to start and neither has a part: the early note names them
    games.append({"id": "C", "label": "X @ Y", "start_utc": "2026-12-05T00:30:00+00:00"})
    assert why("2026-12-04T21:50:00+00:00")["early"] == ("No new early games picks: an early pick carries a game from the first hour, "
                                                         "and PHI @ ATL and X @ Y have no standing-rule slip or line that clears the bar.")


def test_moneyline_and_spread_sets_are_the_three_longest_of_the_likeliest_lines(no_min_price):
    lines = [part(f"G{i}", "2026-12-03T00:00:00+00:00", c, pr) for i, (c, pr) in enumerate([(0.86, -840), (0.84, -598), (0.82, -326), (0.80, -570), (0.77, -185)])]
    lines.append(part("G0", "2026-12-03T00:00:00+00:00", 0.76, -110))             # a second line in a game: the likelier one is used
    sets, notes = T.line_sets("NBA", lines, DATE)
    assert [s["legs_n"] for s in sets] == [3, 4, 5] and notes == []
    assert [p["game"] for p in sorted(sets[0]["parts"], key=lambda p: -p["chance"])] == ["G0", "G1", "G2"]
    assert sets[2]["chance"] == pytest.approx(0.86 * 0.84 * 0.82 * 0.80 * 0.77, abs=1e-4)
    two, notes = T.line_sets("NBA", lines[:3], DATE)
    assert [s["legs_n"] for s in two] == [2, 3] and "not 3" in notes[-1]
    none, notes = T.line_sets("NHL", lines, DATE)
    assert none == [] and "none does" in notes[0] and "both goalies confirmed" in notes[0]


def test_cross_line_sets_need_a_line_that_clears_in_each_sport(no_min_price):
    nba = [part("N1", "2026-12-03T00:00:00+00:00", 0.86, -840), part("N2", "2026-12-03T00:00:00+00:00", 0.84, -598)]
    nhl = [part("H1", "2026-12-03T00:30:00+00:00", 0.72, -260, sport="NHL")]
    sets, notes = T.cross_line_sets(nba, DATE)
    assert sets == [] and "no NHL line does" in notes[0]
    sets, notes = T.cross_line_sets(nba + nhl, DATE)
    assert [s["legs_n"] for s in sets] == [2] and sets[0]["sports"] == ["NBA", "NHL"] and "needs 2 lines" in notes[0]
    assert sets[0]["chance"] == pytest.approx(0.86 * 0.72, abs=1e-5)


def test_a_line_parlay_under_the_minimum_price_is_not_issued_and_says_why(monkeypatch):
    """Owner, 4 December 2026: no slip pays less than +100. The k most likely lines stay the set: the price picks no leg.
    The setting is off by default."""
    assert P.MIN_PRICE is None and not P.under_min_price(1.5)
    monkeypatch.setattr(P, "MIN_PRICE", 100)
    lines = [part(f"G{i}", "2026-12-03T00:00:00+00:00", c, pr) for i, (c, pr) in enumerate([(0.86, -840), (0.84, -598), (0.82, -326), (0.80, -570), (0.77, -185)])]
    sets, notes = T.line_sets("NBA", lines, DATE)
    assert [s["legs_n"] for s in sets] == [4, 5] and all(P.dec(s["book_price"]) >= P.dec(P.MIN_PRICE) for s in sets)
    assert [p["game"] for p in sorted(sets[0]["parts"], key=lambda p: -p["chance"])] == ["G0", "G1", "G2", "G3"]   # still the four most likely
    assert len(notes) == 1 and "No 3-leg NBA moneyline & spread parlay" in notes[0] and "-141" in notes[0] and "shorter than the +100" in notes[0]
    none, notes = T.line_sets("NBA", lines[:3], DATE)                                           # the pair and the three both pay under +100
    assert none == [] and sum("shorter than the +100" in n for n in notes) == 2 and "enough for 2" in notes[-1]
    nhl = [part("H1", "2026-12-03T00:30:00+00:00", 0.72, -260, sport="NHL")]
    sets, notes = T.cross_line_sets(lines[:2] + nhl, DATE)                                      # -840 and -260 multiply to -182
    assert sets == [] and "No 2-leg NBA + NHL" in notes[0] and "-182" in notes[0]
    assert not P.under_min_price(2.0) and P.under_min_price(1.99)


def test_a_search_can_be_made_to_carry_one_part():
    a, b, c = part("A", "t", 0.9, -300), part("B", "t", 0.8, -200), part("C", "t", 0.4, 150)
    free = P.search([a, b, c], 100, 400)
    held = P.search([a, b, c], 100, 400, start=c)
    assert c in held["parts"] and held["chance"] <= free["chance"]
    assert len({p["game_id"] for p in held["parts"]}) == len(held["parts"])
