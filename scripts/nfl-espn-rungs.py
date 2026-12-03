"""DraftKings NFL milestone rungs from ESPN's odds API, for days the Odds API has no credits (owner, 29 November 2026).

    python3 scripts/nfl-espn-rungs.py 20261129 [20261130]     writes model/output/nfl_listed_rungs_<game>.json per game

ESPN lists each DraftKings milestone rung a player has (receptions, receiving, rushing and passing yards, anytime touchdown) but, for the
NFL, carries no price. So a rung read here confirms only that DraftKings lists it: every leg built from these files says
"price: check your app", and nothing shows a price. Over/under markets ("Total Receptions", "Total Passing Attempts") are not
read, because ESPN does not say which side a line belongs to; receptions come from DraftKings' milestone ladder when it posts one.

Quarterback props (owner, 3 December 2026: "include QB props"): DraftKings also posts milestone ladders for passing touchdowns
and pass attempts, and for rushing attempts. The algorithm rates all three (pass_td, pass_att, carries), so they are read too. A
rung is used only when the algorithm rates that exact rung (pass attempts are listed in twos, rated in fives: 30+ and 40+ match).

The file keeps the shape scripts/nfl-listings.ts writes (player, market, k, prices), with empty prices and priced: false.
"""
import json
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl"
MARKETS = {"Receiving Yards Milestones": "rec_yds", "Rushing Yards Milestones": "rush_yds", "Passing Yards Milestones": "pass_yds",
           "Receptions Milestones": "rec", "Anytime Touchdown Scorer": "atd",
           "Passing Touchdown Milestones": "pass_td", "Passing Attempts Milestones": "pass_att", "Rushing Attempts Milestones": "carries"}
ESPN_TO_NFLVERSE = {"WSH": "WAS", "LAR": "LA"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "godseye-client"}), timeout=30) as r:
        return json.loads(r.read())


def norm(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'’-]", "", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def main(dates):
    src = (ROOT / "public/console/data.js").read_text()
    D = json.loads(src[src.index("{"):src.rindex("}") + 1])
    games = {(g["away"], g["home"]): g["id"] for g in D["games"]}
    known = {norm(p["name"]): p["name"] for p in D["players"]}
    for day in dates:
        for e in get(f"{SITE}/scoreboard?dates={day}")["events"]:
            comp = e["competitions"][0]
            side = {c["homeAway"]: c["team"] for c in comp["competitors"]}
            away, home = (ESPN_TO_NFLVERSE.get(side[k]["abbreviation"], side[k]["abbreviation"]) for k in ("away", "home"))
            gid = games.get((away, home))
            if not gid:
                print(f"skip {e['shortName']}: not in the NFL data")
                continue
            names = {}
            for t in side.values():
                for grp in get(f"{SITE}/teams/{t['id']}/roster").get("athletes", []):
                    for a in grp.get("items", []):
                        names[str(a["id"])] = a.get("fullName") or a.get("displayName")
            rows, page, pages, unmatched = {}, 1, 1, set()
            while page <= pages:
                d = get(f"{CORE}/events/{e['id']}/competitions/{e['id']}/odds/100/propBets?lang=en&region=us&limit=1000&page={page}")
                pages = d.get("pageCount", 1)
                for it in d.get("items", []):
                    market = MARKETS.get((it.get("type") or {}).get("name"))
                    m = re.search(r"/athletes/(\d+)", (it.get("athlete") or {}).get("$ref", ""))
                    if not market or not m:
                        continue
                    espn_name = names.get(m.group(1))
                    if not espn_name:
                        continue
                    player = known.get(norm(espn_name))
                    if not player:
                        unmatched.add(espn_name)
                        continue
                    k = None
                    if market != "atd":
                        t = re.match(r"^(\d+)\+$", str(((it.get("current") or {}).get("target") or {}).get("displayValue", "")))
                        if not t:
                            continue
                        k = int(t.group(1))
                    rows[(player, market, k)] = {"player": player, "market": market, "k": k, "prices": {}}
                page += 1
            out = {"game": f"{away} @ {home}", "game_id": gid, "pulled_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(timespec="seconds"),
                   "source": "DraftKings via ESPN (rungs only; ESPN carries no NFL prices)", "priced": False,
                   "note": "Rungs DraftKings lists, read from ESPN. No price is carried: check the price in the app.",
                   "rungs": sorted(rows.values(), key=lambda r: (r["player"], r["market"], r["k"] or 0))}
            (ROOT / "model/output" / f"nfl_listed_rungs_{gid}.json").write_text(json.dumps(out))
            n = {mk: sum(1 for r in rows.values() if r["market"] == mk) for mk in MARKETS.values()}
            print(f"{out['game']}: {len(rows)} rungs {n}" + (f"; unmatched {sorted(unmatched)[:6]}" if unmatched else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
