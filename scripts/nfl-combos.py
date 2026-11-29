"""Cross-game SGP combos for the day's NFL slate (owner, 29 November 2026): lotto slips that join each game's own SGP pick.

    python3 scripts/nfl-combos.py <game ids...>       adds "combos" to model/output/nfl_today.json

Each combo joins the algorithm's pick in one SGP tier from several games. Games are independent, so a combo's chance is the
product of each game's slip chance from the correlation engine (scripts/nfl-today.ts); nothing here rates a leg. Two windows:
the full slate, and the early window (every game at the day's first kick-off time). For each window: every game's 4-leg pick
joined, the three highest-chance 4-leg picks joined, and every game's 4-leg SGP + anytime TD pick joined.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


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
    out = []
    for group, gs, name in (("full", games, "full slate"), ("early", early, f"early window ({first})")):
        if len(gs) < 2:
            continue
        top3 = sorted(gs, key=lambda g: -((pick(g, "4-leg SGP") or {}).get("p", 0)))[:3]
        for c in (combo(f"Lotto · {name}: every game's 4-leg SGP", group, gs, "4-leg SGP"),
                  combo(f"{name[0].upper() + name[1:]}: the three best 4-leg SGPs", group, top3, "4-leg SGP"),
                  combo(f"Lotto · {name}: every game's 4-leg SGP + anytime TD", group, gs, "4-leg SGP + anytime TD")):
            # skip a combo whose legs repeat one already made (a window can match the full slate)
            if c and all(sorted(l["text"] for l in c["legs"]) != sorted(l["text"] for l in o["legs"]) for o in out):
                out.append(c)
    T["combos"] = out
    (ROOT / "model/output/nfl_today.json").write_text(json.dumps(T))
    for c in out:
        print(f"{c['title']}: {len(c['legs'])} legs over {len(c['games'])} games, {c['p'] * 100:.4f}%")


if __name__ == "__main__":
    main(sys.argv[1:])
