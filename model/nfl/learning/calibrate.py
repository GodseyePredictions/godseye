"""Self-learning from graded NFL slips (owner, 1 December 2026).

After each grade, every market's chances are corrected by what the graded slip legs show. For each market (anytime TD,
receptions, receiving yards, rushing yards and so on) one shift is fitted on the log-odds scale so that the algorithm's
calls match what happened. The shift is shrunk toward zero in proportion to sample size and capped, so one week cannot
swing the slips, and a market needs a minimum number of graded samples before it moves at all.

Only legs that made an issued slip are used (the ledger holds nothing else): those are the legs the slip builder liked
best, which is where over-calling shows. One player in one game is one sample per market, however many rungs or slips
carried him.

The fit uses the raw chance (`p_raw`), so a correction is never fitted on top of itself. At slip time the corrected
chance replaces the raw one for the rung floors and on the slip (scripts/nfl-today.ts, scripts/nfl-atd-slips.ts, through
src/lib/nfl-calibration.ts); the ledger keeps both. Every update is appended, with its timestamp, to
model/nfl/outputs/slip_calibration.json. Results stay private.
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "outputs"
CALIBRATION = OUT / "slip_calibration.json"
LEDGER = OUT / "slip_ledger.json"

SETTINGS = {
    "enabled": True,
    "min_samples": 30,     # a market moves only once it has this many graded samples (one player in one game)
    "shrink_n": 150,       # the measured shift is scaled by n / (n + shrink_n)
    "max_shift": 0.35,     # cap on the log-odds shift (about 75% -> 68% or 81%)
    "min_prob": 0.02,      # legs outside this range are left out of the fit
    "max_prob": 0.98,
}


def apply(p: float, shift: float) -> float:
    """Move a chance by `shift` on the log-odds scale."""
    if not shift or p <= 0.0 or p >= 1.0:
        return p
    return 1.0 / (1.0 + math.exp(-(math.log(p / (1.0 - p)) + shift)))


def fit_shift(p, hit, iters: int = 25) -> float:
    """Maximum-likelihood s for hit ~ sigmoid(logit(p) + s), by Newton steps."""
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    hit = np.asarray(hit, float)
    z, s = np.log(p / (1 - p)), 0.0
    for _ in range(iters):
        q = 1 / (1 + np.exp(-(z + s)))
        grad, hess = float((hit - q).sum()), float((q * (1 - q)).sum())
        if hess <= 0:
            break
        step = grad / hess
        s += step
        if abs(step) < 1e-7:
            break
    return float(s)


def graded_legs(ledger: dict, before: str | None = None) -> list[dict]:
    """Each graded slip leg once: one per week, player, market and rung, from the latest graded slip that carried it."""
    seen = {}
    for s in sorted(ledger.get("slips", []), key=lambda s: s.get("made_at") or ""):
        if not s.get("graded") or (before and (s.get("graded_at") or "") >= before):
            continue
        for l in s["legs"]:
            if l.get("result") not in ("won", "lost") or l.get("fill"):
                continue                   # a fill leg went on against the matchup rule, on request: not a leg the builder chose
            p = l.get("p_raw", l.get("p"))
            if p is None:
                continue
            key = (s["season"], s["week"], l["player"], l["market"], l.get("k"))
            seen[key] = {"season": s["season"], "week": s["week"], "player": l["player"], "market": l["market"], "k": l.get("k"),
                         "p": float(p), "won": int(l["result"] == "won")}
    return list(seen.values())


def fit(ledger: dict, settings: dict = SETTINGS, before: str | None = None) -> dict:
    """{market: {shift, measured, samples, legs, forecast, hit_rate, calibrated_forecast}}."""
    c = settings
    if not c.get("enabled"):
        return {}
    legs = [l for l in graded_legs(ledger, before) if c["min_prob"] <= l["p"] <= c["max_prob"]]
    out = {}
    for key in sorted({l["market"] for l in legs}):
        d = [l for l in legs if l["market"] == key]
        n = len({(l["season"], l["week"], l["player"]) for l in d})
        if n < c["min_samples"]:
            continue
        p = np.array([l["p"] for l in d]); hit = np.array([l["won"] for l in d])
        measured = fit_shift(p, hit)
        shift = float(np.clip(measured * n / (n + c["shrink_n"]), -c["max_shift"], c["max_shift"]))
        out[key] = {"shift": round(shift, 4), "measured": round(measured, 4), "samples": n, "legs": len(d),
                    "forecast": round(float(p.mean()), 4), "hit_rate": round(float(hit.mean()), 4),
                    "calibrated_forecast": round(float(np.mean([apply(x, shift) for x in p])), 4)}
    return out


def load(path: Path = CALIBRATION) -> dict:
    """The current shifts, {market: {...}}; empty when nothing has been fitted yet."""
    if not Path(path).exists():
        return {}
    return json.loads(Path(path).read_text()).get("current", {})


def update(ledger: dict, settings: dict = SETTINGS, path: Path = CALIBRATION, now: str | None = None) -> dict:
    """Refit from every graded slip leg and append the update, with its timestamp, to the calibration file."""
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    path = Path(path)
    doc = json.loads(path.read_text()) if path.exists() else {"history": []}
    cur = fit(ledger, settings)
    prev = doc.get("current", {})
    doc["current"] = cur
    doc["updated_at"] = now
    doc["settings"] = dict(settings)
    doc["history"].append({"at": now, "markets": cur,
                           "changed": sorted(k for k in set(cur) | set(prev)
                                             if (cur.get(k) or {}).get("shift") != (prev.get(k) or {}).get("shift"))})
    doc["note"] = "private: correction fitted from graded slip legs; results are reported to the owner, not posted on the site"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(doc, indent=1))
    return doc
