"""Minutes: when a starter comes off and when a substitute comes on.

A starter does not get one number, he gets a curve: for each stretch of the match (the first half as one stretch,
then every five minutes) the chance he is taken off in it, given he is still on. That chance depends on his position
(keepers and centre-backs usually finish; wide players and strikers come off most), the score at that moment (a side
in front takes attackers off, a side behind keeps them on), whether he has been booked, the minutes in his legs, a
long layoff, and how early his club has been making changes lately. A bench player gets the same kind of curve for
coming on.

Both are fitted on past league matches. A sending-off is not a substitution: the player's line stops there. Added
time is not counted, so a full match is 90. Age is not in the model: the feed does not carry it.
"""
import numpy as np
import pandas as pd

from soccer.sim.xg import fit_logistic

STATE = ["level", "lead1", "lead2", "trail1", "trail2"]
GRP = ["G", "D", "M", "F"]


def state_of(diff: int) -> str:
    return "level" if diff == 0 else ("lead1" if diff == 1 else "lead2") if diff > 0 else ("trail1" if diff == -1 else "trail2")


def slice_of(minute: float, ends: list) -> int:
    """Which stretch a minute falls in; anything at or after the last boundary is the last stretch."""
    for j, e in enumerate(ends):
        if minute < e:
            return j
    return len(ends) - 1


def columns(ends: list, kind: str) -> list[str]:
    cols = [f"s{j}" for j in range(len(ends))] + [f"grp_{g}" for g in GRP[1:]] + [f"st_{s}" for s in STATE[1:]] + \
           ["F_x_lead", "F_x_trail", "D_x_lead", "club_habit"]
    return cols + (["booked", "load_7", "long_layoff", "late_x_F"] if kind == "off" else ["regular", "late_x_trail"])


def design(rows: pd.DataFrame, ends: list, kind: str) -> np.ndarray:
    n = len(rows)
    s = rows.slice.to_numpy(int)
    X = {f"s{j}": (s == j).astype(float) for j in range(len(ends))}
    for g in GRP[1:]:
        X[f"grp_{g}"] = (rows.group == g).to_numpy(float)
    for st in STATE[1:]:
        X[f"st_{st}"] = (rows.state == st).to_numpy(float)
    lead, trail = rows.state.isin(["lead1", "lead2"]).to_numpy(float), rows.state.isin(["trail1", "trail2"]).to_numpy(float)
    f, d, late = (rows.group == "F").to_numpy(float), (rows.group == "D").to_numpy(float), (s >= len(ends) - 4).astype(float)
    X |= {"F_x_lead": f * lead, "F_x_trail": f * trail, "D_x_lead": d * lead, "club_habit": rows.club_habit.to_numpy(float)}
    if kind == "off":
        X |= {"booked": rows.booked.to_numpy(float), "load_7": rows.load_7.to_numpy(float), "long_layoff": rows.long_layoff.to_numpy(float), "late_x_F": late * f}
    else:
        X |= {"regular": rows.regular.to_numpy(float), "late_x_trail": late * trail}
    return np.column_stack([X[c] for c in columns(ends, kind)]) if n else np.zeros((0, len(columns(ends, kind))))


def person_slices(players: pd.DataFrame, goals: dict, yellows: dict, ends: list, kind: str) -> pd.DataFrame:
    """One row per player per stretch he was at risk in. `players`: match_id, club_id, player_id, group, min_on, min_off,
    sent_off, club_habit, load_7, long_layoff, regular. `goals`: {match_id: [(minute, club_id)]}; `yellows`:
    {(match_id, player_id): minute}. For starters (`kind` "off") the event is leaving; for the bench ("on"), coming on."""
    starts = [0] + list(ends[:-1])
    out = {k: [] for k in ("match_id", "club_id", "player_id", "group", "slice", "state", "booked", "club_habit", "load_7", "long_layoff", "regular", "event")}
    for r in players.itertuples():
        g = goals.get(r.match_id, [])
        when = r.min_off if kind == "off" else r.min_on
        happened = when is not None and when == when and not (kind == "off" and r.sent_off)
        last = slice_of(when, ends) if when is not None and when == when else len(ends) - 1
        booked_at = yellows.get((r.match_id, r.player_id))
        for j in range(last + 1):
            t = starts[j]
            diff = sum(1 if c == r.club_id else -1 for m, c in g if m < t)
            out["match_id"].append(r.match_id); out["club_id"].append(r.club_id); out["player_id"].append(r.player_id); out["group"].append(r.group)
            out["slice"].append(j); out["state"].append(state_of(diff)); out["booked"].append(int(booked_at is not None and booked_at < t))
            out["club_habit"].append(r.club_habit); out["load_7"].append(r.load_7); out["long_layoff"].append(r.long_layoff)
            out["regular"].append(r.regular); out["event"].append(int(happened and j == last))
    return pd.DataFrame(out)


def fit(rows: pd.DataFrame, ends: list, kind: str, ridge: float) -> dict:
    cols = columns(ends, kind)
    X = design(rows, ends, kind)
    keep = X.std(axis=0) > 0                       # a column that never varies (a stretch nobody is at risk in) is left out
    w = np.zeros(len(cols))
    w[keep] = fit_logistic(X[:, keep], rows.event.to_numpy(float), ridge, rounds=60)
    return {"kind": kind, "weights": dict(zip(cols, [round(float(x), 5) for x in w])), "rows": int(len(rows)), "events": int(rows.event.sum())}


def hazard(rows: pd.DataFrame, model: dict, ends: list) -> np.ndarray:
    cols = columns(ends, model["kind"])
    z = design(rows, ends, model["kind"]) @ np.array([model["weights"][c] for c in cols])
    return 1.0 / (1.0 + np.exp(-z))


def curve(player: dict, model: dict, ends: list, state_mix: list[dict] | None = None) -> np.ndarray:
    """The chance of the event in each stretch, given it has not happened yet, for one player. `state_mix`: per
    stretch, {state: weight} for the score at that point; without it the match is taken as level throughout."""
    h = np.zeros(len(ends))
    for j in range(len(ends)):
        mix = (state_mix[j] if state_mix else {"level": 1.0})
        rows = pd.DataFrame([{"booked": 0} | player | {"slice": j, "state": s} for s in mix])
        h[j] = float((hazard(rows, model, ends) * np.array(list(mix.values()))).sum())
    return h


def expected_minutes(h: np.ndarray, ends: list, kind: str, mids: list, full: float = 90.0) -> tuple[float, float]:
    """From a curve: (expected minutes, chance the event never happens). For a starter that is minutes on the pitch
    and the chance he finishes; for a bench player, minutes once on and the chance he stays on the bench."""
    alive, mins = 1.0, 0.0
    for j, hj in enumerate(h):
        if kind == "off":
            mins += alive * hj * mids[j]
        else:
            mins += alive * hj * (full - mids[j])
        alive *= 1 - hj
    return (mins + alive * full, alive) if kind == "off" else (mins, alive)


def state_mix(rows: pd.DataFrame, ends: list) -> dict:
    """How often a side is level, ahead or behind at the start of each stretch, home and away pooled, from past rows."""
    out = []
    for j in range(len(ends)):
        s = rows[rows.slice == j].state.value_counts(normalize=True)
        out.append({k: float(v) for k, v in s.items()} or {"level": 1.0})
    return out
