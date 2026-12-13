"""Cross-game SGP combos for the day's NFL slate (owner, 29 November 2026), and the day's one lotto (owner, 1 December 2026).

    python3 scripts/nfl-combos.py <game ids...>       adds "combos" to model/output/nfl_today.json

A combo joins the three highest-chance 4-leg SGP picks, the core slips, of a window. Games are independent, so a combo's
chance is the product of each game's slip chance from the correlation engine (scripts/nfl-today.ts); nothing here rates a
leg. Two windows: the full slate, and the early window (every game at the day's first kick-off time).

Owner, 1 December (after grading Week 12): no slip under 5% is issued except one labelled lotto a day. So the combos that
joined every game's pick are no longer built, a combo under 5% is dropped, and of the games' own lotto slips only the one
with the highest chance is kept.
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_CHANCE = 0.05          # no slip under this is issued, except the day's one lotto (owner, 1 December 2026)


def pick(g, title):
    return next((s for s in g["sgps"] + g["hybrids"] if s["title"] == title and s["pick"]), None)


def combo(title, group, games, title_in):
    picks = [(g, pick(g, title_in)) for g in games]
    picks = [(g, s) for g, s in picks if s]
    if len(picks) < 2:
        return None
    p = 1.0
    for _, s in picks:
        p *= s["p"]
    legs = [{"text": l["text"], "p": l["p"], "listed": l.get("listed", ""), "game": g["game"]} for g, s in picks for l in s["legs"]]
    return {"title": title, "group": group, "p": p, "games": [g["game"] for g, _ in picks], "slips": [{"game": g["game"], "title": s["title"], "p": s["p"]} for g, s in picks], "legs": legs}


CROSS_TYPES = [f"{n}-leg SGP{t}" for t in ("", " + anytime TD", " + 2 anytime TDs") for n in (4, 6, 8, 10)]


def cross_parlays(games, floor=MIN_CHANCE):
    """Cross-game parlays by slip type (owner, 6 December 2026: "Create a tab for Cross Game Parlays", in the sequence
    4-, 6-, 8- and 10-leg SGPs, then each with one anytime TD, then each with two).

    For each type the two games whose pick of that type the algorithm rates highest are joined, and then the three.
    Only standing-rule picks are joined: a slip built under relaxed rules or shown as a longshot is never a part.
    Chance is the games' slip chances multiplied; nothing under 5%, and a join not issued says its chance.
    """
    def part(g, title):
        s = pick(g, title)
        return s if s and not s.get("relaxed") and not s.get("longshot") else None

    out, notes = [], []
    for title in CROSS_TYPES:
        have = sorted((g for g in games if part(g, title)), key=lambda g: -part(g, title)["p"])
        if len(have) < 2:
            if any(pick(g, title) for g in games) or title in ("4-leg SGP", "6-leg SGP", "8-leg SGP"):
                notes.append(f"{title}: no cross-game parlay. {len(have)} game{'' if len(have) == 1 else 's'} built one under the standing rules.")
            continue
        for n, word in ((2, "two"), (3, "three")):
            if len(have) < n:
                continue
            gs = have[:n]
            p = 1.0
            for g in gs:
                p *= part(g, title)["p"]
            if p < floor:
                notes.append(f"{title}, {word} games: not issued. The {word} likeliest join at {p * 100:.1f}%, under the 5% bar.")
                continue
            out.append({"title": f"{title} x {n} games", "type": title, "group": "cross", "p": p, "games": [g["game"] for g in gs],
                        "slips": [{"game": g["game"], "title": title, "p": part(g, title)["p"]} for g in gs],
                        "legs": [{"text": l["text"], "p": l["p"], "listed": l.get("listed", ""), "game": g["game"]} for g in gs for l in part(g, title)["legs"]]})
    return out, notes


def algo_parlays(games, label, floor=MIN_CHANCE, sizes=(6, 8, 10)):
    """Algo Picks parlays for one window (owner, 6 December 2026: "under algo picks do 6 leg 8 leg 10 leg parlay slips for
    11am PST games only / for those legs add 1 ATD to all slips").

    An n-leg parlay is n props legs over n / 2 games, two a game, plus one anytime TD. Each game's part is the
    algorithm's own pick: its 2-leg SGP, or for the one game that carries the touchdown its 2-leg SGP + anytime TD,
    whose chance the correlation engine counted with the scorer in it. Of every choice of touchdown game, the parlay with
    the highest chance is kept. Standing-rule picks only. Chance is the parts' chances multiplied; nothing here rates a leg.
    """
    def part(g, title):
        s = pick(g, title)
        return s if s and not s.get("relaxed") and not s.get("longshot") else None

    out, notes = [], []
    for n in sizes:
        k, best = n // 2, None
        for h in games:
            td = part(h, "2-leg SGP + anytime TD")
            if not td:
                continue
            rest = sorted((g for g in games if g is not h and part(g, "2-leg SGP")), key=lambda g: -part(g, "2-leg SGP")["p"])[:k - 1]
            if len(rest) < k - 1:
                continue
            parts = [(h, td)] + [(g, part(g, "2-leg SGP")) for g in rest]
            p = 1.0
            for _, s in parts:
                p *= s["p"]
            if not best or p > best[0]:
                best = (p, parts)
        title = f"{n}-leg parlay + anytime TD"
        if not best:
            notes.append(f"{title}: not built. Too few {label} games have a 2-leg SGP and a touchdown scorer who clears.")
        elif best[0] < floor:
            notes.append(f"{title}: not issued. The algorithm gives its most likely one {best[0] * 100:.1f}%, under the 5% bar.")
        else:
            p, parts = best
            out.append({"title": title, "group": "algo", "window": label, "p": p, "games": [g["game"] for g, _ in parts],
                        "slips": [{"game": g["game"], "title": s["title"], "p": s["p"]} for g, s in parts],
                        "legs": [{"text": l["text"], "p": l["p"], "listed": l.get("listed", ""), "game": g["game"]} for g, s in parts for l in s["legs"]]})
    return out, notes


def weather_combos(games, bad, floor=MIN_CHANCE):
    """Weather games (owner, 6 December 2026: "Make a slip and larger parlay for Weather games").

    `bad` maps a game id to its weather note for the games scripts/nfl-matchups.py marks as bad weather. Each such game's
    part is its 2-leg rushing SGP pick (scripts/nfl-today.ts, NFL_WX_SLIPS=1): backs' listed rushing rungs, which is where
    the weather step lifts a leg. The slip joins the two games whose parts the algorithm rates highest; the larger parlay
    joins every weather game, dropping the least likely until it clears the 5% bar, and says which were left off.
    Nothing here rates a leg: a chance is the games' own slip chances multiplied.
    """
    parts = []
    for g in games:
        s = next((x for x in g.get("rush") or [] if x["title"] == "2-leg rushing SGP" and x["pick"]), None)
        if g["game_id"] in bad and s:
            parts.append((g, s))
    parts.sort(key=lambda gs: -gs[1]["p"])
    notes = [f"{g['game']}: {bad[g['game_id']]}, but no rushing slip could be built from its listed rungs." for g in games
             if g["game_id"] in bad and all(g is not h for h, _ in parts)]

    def join(title, ps, extra=""):
        p = 1.0
        for _, s in ps:
            p *= s["p"]
        return {"title": title, "group": "weather", "p": p, "games": [g["game"] for g, _ in ps],
                "slips": [{"game": g["game"], "title": s["title"], "p": s["p"]} for g, s in ps],
                "legs": [{"text": l["text"], "p": l["p"], "listed": l.get("listed", ""), "game": g["game"]} for g, s in ps for l in s["legs"]],
                "weather": [f"{g['game']}: {bad[g['game_id']]}" for g, _ in ps], "note": extra}

    out = []
    if len(parts) >= 2:
        c = join("Weather games: rushing slip", parts[:2])
        if c["p"] >= floor:
            out.append(c)
        else:
            notes.append(f"Weather games: rushing slip not issued. The two likeliest weather games join at {c['p'] * 100:.1f}%, under the 5% bar.")
    else:
        notes.append("Weather games: rushing slip not issued. Fewer than two weather games have a rushing slip.")
    if len(parts) >= 3:
        keep = list(parts)
        while len(keep) > 3 and join("", keep)["p"] < floor:
            keep.pop()
        left = [g["game"] for g, _ in parts[len(keep):]]
        c = join("Weather games: larger rushing parlay", keep,
                 f"Left off to stay at 5% or better: {', '.join(left)}." if left else "")
        if c["p"] >= floor:
            out.append(c)
        else:
            notes.append(f"Weather games: larger rushing parlay not issued. The three likeliest weather games join at {c['p'] * 100:.1f}%, under the 5% bar.")
    elif len(parts) == 2:
        notes.append("Weather games: larger rushing parlay not issued. Only two weather games have a rushing slip.")
    return out, notes


def keep_one_lotto(games):
    """One labelled lotto a day: of the games' own lotto slips, the one the algorithm gives the highest chance stays."""
    lottos = [g for g in games if g.get("lotto")]
    if len(lottos) < 2:
        return
    # a lotto in a game that has kicked off (kept as issued on a later run) is the day's one: it is never issued twice
    locked = [g for g in lottos if g.get("started")]
    best = locked[0] if locked else max(lottos, key=lambda g: g["lotto"]["p"])
    for g in lottos:
        if g is not best:
            g["lotto"] = None
    lead = "The day's one lotto: the highest-chance lotto slip across today's games. "
    if not (best["lotto"].get("note") or "").startswith(lead):
        best["lotto"]["note"] = lead + (best["lotto"].get("note") or "")


def main(gids):
    T = json.loads((ROOT / "model/output/nfl_today.json").read_text())
    games = [g for g in T["games"] if g["game_id"] in gids]
    def minutes(k):  # "Sunday 4:25 pm ET" -> minutes after midnight
        m = re.search(r"(\d+):(\d+) (am|pm)", k)
        h, mi = int(m.group(1)) % 12, int(m.group(2))
        return (h + (12 if m.group(3) == "pm" else 0)) * 60 + mi
    first = min((minutes(g["kickoff"]) for g in games), default=0)
    # the early window: every game kicking off within 30 minutes of the day's first kick-off
    early = [g for g in games if minutes(g["kickoff"]) - first <= 30]
    times = sorted({g["kickoff"].split(" ", 1)[1].replace(" ET", "") for g in early}, key=lambda t: minutes(t))
    first = (f"{early[0]['kickoff'].split(' ')[0]} {times[0]} ET" if len(times) == 1 else
             f"{early[0]['kickoff'].split(' ')[0]} {times[0].replace(' pm', '').replace(' am', '')}–{times[-1]} ET") if early else ""
    # cross-game SGP parlays (owner, 6 December 2026: "Do cross game parlays for SGPs as well"): the two, three and four
    # highest-chance 4-leg SGP picks of the full slate, the early window and the later games, and the two best 6-leg picks
    late = [g for g in games if all(g is not e for e in early)]
    lt = sorted({g["kickoff"].split(" ", 1)[1].replace(" ET", "") for g in late}, key=lambda t: minutes(t))
    later = (f"{late[0]['kickoff'].split(' ')[0]} {lt[0]} ET" if len(lt) == 1 else f"{late[0]['kickoff'].split(' ')[0]} {lt[0]} to {lt[-1]} ET") if late else ""
    WORD = {2: "two", 3: "three", 4: "four"}
    out = []
    for group, gs, name in (("full", games, "full slate"), ("early", early, f"early window ({first})"), ("late", late, f"later games ({later})")):
        if len(gs) < 2 or (group == "late" and len(early) == len(games)):
            continue
        cands = []
        for size, n in (("4-leg SGP", 2), ("4-leg SGP", 3), ("4-leg SGP", 4), ("6-leg SGP", 2)):
            have = sorted((g for g in gs if pick(g, size)), key=lambda g: -pick(g, size)["p"])[:n]
            if len(have) == n and (size == "4-leg SGP" or group == "full"):
                cands.append(combo(f"{name[0].upper() + name[1:]}: the {WORD[n]} best {size}s", group, have, size))
        for c in cands:
            # skip a combo under the chance bar, or one whose legs repeat one already made (a window can match the full slate)
            if c and c["p"] >= MIN_CHANCE and all(sorted(l["text"] for l in c["legs"]) != sorted(l["text"] for l in o["legs"]) for o in out):
                out.append(c)
    T["combos"] = out
    T["cross"], T["cross_notes"] = cross_parlays(games)
    # the early window's own cross-game parlays, on request (NFL_CROSS_EARLY=1; owner, 13 December 2026: "lets run 11am PST
    # games for Multi game parlays for SGPS"): the same joins by slip type, from the early-window games only
    T["cross_early"], T["cross_early_notes"], T["cross_early_window"] = [], [], ""
    if os.environ.get("NFL_CROSS_EARLY") and 2 <= len(early) < len(games):
        T["cross_early_window"] = first
        T["cross_early"], T["cross_early_notes"] = cross_parlays(early)
    # Algo Picks parlays for the early window, on request (NFL_ALGO_PARLAYS=1; the games need NFL_SGP_SIZES to include 2)
    T["algo"], T["algo_notes"], T["algo_window"] = [], [], ""
    if os.environ.get("NFL_ALGO_PARLAYS"):
        T["algo_window"] = first
        T["algo"], T["algo_notes"] = algo_parlays(early, first)
    # weather games: asked for by flag, like the sizes asked for by name; without it nothing from an earlier day stays
    T["weather"], T["weather_notes"] = [], []
    # every game carries its weather (scripts/nfl-matchups.py), so the site can flag the bad-weather games
    for g in T["games"]:
        mf = ROOT / f"model/output/nfl_matchups_{g['game_id']}.json"
        g["weather"] = (json.loads(mf.read_text()).get("weather") if mf.exists() else None) or None
    if os.environ.get("NFL_WX_SLIPS"):
        bad = {}
        for g in games:
            w = json.loads((ROOT / f"model/output/nfl_matchups_{g['game_id']}.json").read_text()).get("weather") or {}
            if w.get("bad"):
                bad[g["game_id"]] = w.get("note") or "bad weather"
        T["weather"], T["weather_notes"] = weather_combos(games, bad)
        if not bad:
            T["weather_notes"] = ["No game today is marked as bad weather (rain, snow or wind of 15 mph or more outdoors)."]
        out = out + T["weather"]
    keep_one_lotto(T["games"])
    (ROOT / "model/output/nfl_today.json").write_text(json.dumps(T))
    for c in out:
        print(f"{c['title']}: {len(c['legs'])} legs over {len(c['games'])} games, {c['p'] * 100:.4f}%")


if __name__ == "__main__":
    main(sys.argv[1:])
