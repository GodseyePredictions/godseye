"""NFL self-learning (owner, 1 December 2026): record the slips a slate issued, grade what is final, refit the correction.

    python3 scripts/nfl-learn.py grade      grade every slip whose games are final and posted, then refit the correction
    python3 scripts/nfl-learn.py record     record the slips of the slate just built (model/output/nfl_today.json and the
                                            anytime-TD slip files)
    python3 scripts/nfl-learn.py status     private summary of the ledger and the current correction
    python3 scripts/nfl-learn.py showcase   add the graded winners to the Cashed slips showcase (run `grade` first, then
                                            scripts/import-console.py to put them in the console data)

scripts/nfl-slate.sh runs `grade` before it builds and `record` after, so every slate is built on what the graded
slips have shown so far. The ledger and the correction are in model/nfl/outputs/ (slip_ledger.json,
slip_calibration.json). Both are private: results are reported to the owner, never posted on the site.

The showcase (model/nfl/outputs/cashed_slips.json) is the one public result: winning slips only. `showcase` adds a ledger
winner only when every leg stood (a winner with a void leg is left off), and the anytime-TD board's singles that scored.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model" / "nfl"))
from learning import calibrate, ledger, showcase as cashed  # noqa: E402

OUT = ROOT / "model" / "output"
DATA = ROOT / "model" / "nfl" / "data"


def _json(path):
    return json.loads(path.read_text()) if path.exists() else {}


def _schedule():
    import pandas as pd
    return pd.read_csv(DATA / "schedules.csv")


def record():
    today = _json(OUT / "nfl_today.json")
    slips = ledger.issued(today, [_json(OUT / f) for f in ("nfl_atd_slips.json", "nfl_atd_slips_early.json", "nfl_atd_week.json", "nfl_atd_carry.json")])
    L = ledger.load(calibrate.LEDGER)
    out = ledger.record(L, slips, ledger.kickoffs(_schedule()))
    ledger.save(L, calibrate.LEDGER)
    print(f"slip ledger: {out['recorded']} slips recorded, {out['locked']} left as they were (their game has kicked off), "
          f"{out['replaced']} earlier slips replaced")


def grade():
    import pandas as pd
    L = ledger.load(calibrate.LEDGER)
    seasons = sorted({s["season"] for s in L["slips"] if not s.get("graded")})
    out = {"graded": 0, "waiting": 0}
    for season in seasons:
        stats, snaps = DATA / f"stats_week_{season}.parquet", DATA / f"snaps_{season}.parquet"
        if not stats.exists() or not snaps.exists():
            continue
        sched = _schedule()
        r = ledger.grade(L, ledger.Results(pd.read_parquet(stats), pd.read_parquet(snaps), sched[sched.season == season]))
        out = {k: out[k] + r[k] for k in out}
    ledger.save(L, calibrate.LEDGER)
    waiting = sum(not s.get("graded") for s in L["slips"])
    print(f"slip ledger: {out['graded']} slips graded, {waiting} waiting for a final score or posted stats")
    if out["graded"] or not calibrate.CALIBRATION.exists():
        doc = calibrate.update(L)
        print("correction refitted:", ", ".join(f"{k} {v['shift']:+.3f} ({v['samples']} samples)" for k, v in doc["current"].items()) or "no market has enough samples yet")


def status():
    L = ledger.load(calibrate.LEDGER)
    done = [s for s in L["slips"] if s.get("graded") and s["result"] in ("won", "lost")]
    print(f"{len(L['slips'])} slips in the ledger, {len(done)} graded, {sum(s['result'] == 'won' for s in done)} cashed "
          f"(expected {sum(s['p'] for s in done):.1f})")
    for kind in sorted({s["kind"] for s in done}):
        d = [s for s in done if s["kind"] == kind]
        print(f"  {kind:10s} {sum(s['result'] == 'won' for s in d):3d} of {len(d):3d}  expected {sum(s['p'] for s in d):5.1f}")
    for k, v in calibrate.load().items():
        print(f"  {k:9s} called {v['forecast']:.1%}, hit {v['hit_rate']:.1%} over {v['samples']} samples: shift {v['shift']:+.3f} "
              f"(75% reads {calibrate.apply(0.75, v['shift']):.1%})")


def showcase():
    import pandas as pd
    path = calibrate.OUT / "cashed_slips.json"
    S = _json(path) or {"slips": []}
    sched = _schedule()
    days = {r.game_id: r.gameday for r in sched.itertuples() if r.gameday == r.gameday}
    slips = cashed.from_ledger(S, ledger.load(calibrate.LEDGER), days)
    today, singles = _json(OUT / "nfl_today.json"), []
    for season in sorted({int(g["game_id"].split("_")[0]) for g in today.get("games", [])}):
        stats, snaps = DATA / f"stats_week_{season}.parquet", DATA / f"snaps_{season}.parquet"
        if not stats.exists() or not snaps.exists():
            continue
        year = sched[sched.season == season]
        games = {"games": [g for g in today["games"] if g["game_id"].startswith(f"{season}_")]}
        singles += cashed.from_board(S, games, ledger.Results(pd.read_parquet(stats), pd.read_parquet(snaps), year), days, ledger.kickoffs(year))
    if slips or singles:
        cashed.stamp(S)
        path.write_text(json.dumps(S, indent=1))
    print(f"cashed showcase: {len(slips)} slips and {len(singles)} TD board singles added, {len(S['slips'])} listed"
          + (". Now run scripts/import-console.py." if slips or singles else ""))


if __name__ == "__main__":
    {"record": record, "grade": grade, "status": status, "showcase": showcase}[sys.argv[1] if len(sys.argv) > 1 else "status"]()
