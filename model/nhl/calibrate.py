"""Self-learning from graded slates (owner, 28 November 2026): after every grade, each market's probabilities
are re-calibrated from all graded legs.

For each market (puck lines split into the plus and the minus side) one shift is fitted on the log-odds scale
so that the model's calls match what happened. The shift is shrunk toward zero in proportion to sample size
and capped, so one night cannot swing the engine. A market needs a minimum number of graded samples before
it moves at all. Several rungs on one player in one game count as one sample.

The fit uses the raw probability (`prob_raw` in the ledger; older legs only have `prob`, which was raw then).
Only legs already graded are used, so nothing from tonight's games leaks in. Every update is appended to the
calibration file with its timestamp; the ledger keeps each leg's raw probability beside the calibrated one.

At slip time the calibrated probability replaces the raw one for the floor and on the slip. A slip's chance is
still counted from the simulated games: each leg's column of simulated hits is thinned (or topped up) at random
until it hits at the calibrated rate, which keeps the legs moving together as the sim moved them.

Settings: `calibration` in config.yaml. This is NHL's own code; nothing is imported from another sport.
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

OUT = Path(__file__).parent / "output"
CALIBRATION = OUT / "nhl_calibration.json"


def market_key(leg: dict) -> str:
    """The calibration group of a leg: its market, with puck lines split by side of the line."""
    m = leg["market"]
    if m == "spread":
        return "spread_plus" if float(leg.get("line") or 0) > 0 else "spread_minus"
    return m


def apply(p: float, shift: float) -> float:
    """Move a probability by `shift` on the log-odds scale."""
    if not shift or p <= 0.0 or p >= 1.0:
        return p
    return 1.0 / (1.0 + math.exp(-(math.log(p / (1.0 - p)) + shift)))


def fit_shift(p: np.ndarray, hit: np.ndarray, iters: int = 25) -> float:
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
    """Each graded leg once: one leg per game and label, from the latest graded ticket that carried it."""
    seen = {}
    for t in ledger.get("tickets", []):
        if not t.get("graded") or (before and (t.get("graded_at") or "") >= before):
            continue
        for l in t["legs"]:
            if l.get("result") not in ("won", "lost") or l.get("fill"):
                continue                                      # a leg on an unlisted rung, built on request, is no sample
            gid = l.get("game_id") or t.get("game_id")
            p = l.get("prob_raw", l.get("prob"))
            if p is None:
                continue
            seen[(gid, l["label"])] = {"game_id": gid, "key": market_key(l), "player_id": l.get("player_id"), "label": l["label"],
                                       "p": float(p), "won": int(l["result"] == "won")}
    return list(seen.values())


def fit(ledger: dict, cfg, before: str | None = None) -> dict:
    """{market: {shift, measured, samples, legs, forecast, hit_rate}}."""
    c = cfg["calibration"]
    if not c.get("enabled"):
        return {}
    legs = [l for l in graded_legs(ledger, before) if c["min_prob"] <= l["p"] <= c["max_prob"]]
    out = {}
    for key in sorted({l["key"] for l in legs}):
        d = [l for l in legs if l["key"] == key]
        n = len({(l["game_id"], l["player_id"] if l["player_id"] is not None else l["label"]) for l in d})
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
    """The current shifts, {market: {...}}; empty when no calibration has been fitted yet."""
    if not path.exists():
        return {}
    return json.loads(path.read_text()).get("current", {})


def update(ledger: dict, cfg, path: Path = CALIBRATION, now: str | None = None) -> dict:
    """Refit from every graded leg and append the update, with its timestamp, to the calibration file."""
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    doc = json.loads(path.read_text()) if path.exists() else {"history": []}
    cur = fit(ledger, cfg)
    prev = doc.get("current", {})
    doc["current"] = cur
    doc["updated_at"] = now
    doc["settings"] = dict(cfg["calibration"])
    doc["history"].append({"at": now, "markets": cur,
                           "changed": sorted(k for k in set(cur) | set(prev)
                                             if (cur.get(k) or {}).get("shift") != (prev.get(k) or {}).get("shift"))})
    doc["note"] = "private: calibration from graded legs; results are reported to the owner, not posted on the site"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(doc, indent=1))
    return doc


def calibrate_leg(leg: dict, cal: dict, seed: int = 0) -> dict:
    """Sets `p_raw`, the calibrated `p`, and a `hits` column that hits at the calibrated rate. In place; returns the leg."""
    leg.setdefault("p_raw", leg["p"])
    s = (cal.get(market_key(leg)) or {}).get("shift", 0.0)
    if not s or leg.get("hits") is None:
        return leg
    hits = np.asarray(leg["hits"], bool)
    target = apply(leg["p_raw"], s)
    rng = np.random.default_rng(seed)
    n, now = len(hits), int(hits.sum())
    want = int(round(target * n))
    out = hits.copy()
    if want < now:                                               # thin: turn some hits into misses
        idx = np.flatnonzero(out)
        out[rng.choice(idx, now - want, replace=False)] = False
    elif want > now:                                             # top up: turn some misses into hits
        idx = np.flatnonzero(~out)
        out[rng.choice(idx, min(want - now, len(idx)), replace=False)] = True
    leg["hits"], leg["p"], leg["cal_shift"] = out, float(out.mean()), s
    return leg


def describe(cal: dict) -> str:
    """One line for the slate: what the step does to a 75% call in each market."""
    if not cal:
        return ""
    parts = [f"{k} 75% reads {apply(0.75, v['shift']):.0%} ({v['samples']} graded)" for k, v in sorted(cal.items())]
    return "Calibration from graded slates: " + "; ".join(parts)
