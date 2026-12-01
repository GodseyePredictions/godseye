"""Lineups: the chance each squad player starts, from what was known before the match (Stage A), and the switch to
certainty when the official XI is published (Stage B).

Stage A. A club's pool is every player in one of its last few match-day squads. For each, the chance he starts comes
from a model fitted on past matches: did he start last time, his share of starts and minutes lately, whether he was
even in the last squad, the minutes in his legs, the rest gap, whether this match matters less than the next one, a
sending-off last time out. Each side's chances are then scaled so they add up to one goalkeeper and ten outfield
players. Nothing from the match itself is used.

Stage B. When ESPN posts the confirmed XI, a starter's chance is 1 and everyone else's 0.

Not in the model, because no source supplies it: injury news, and yellow-card bans (the thresholds are not verified).
A player who is injured shows up only as "not in the last squad".
"""
from collections import Counter, deque

import numpy as np
import pandas as pd

from soccer.features import load
from soccer.sim.xg import fit_logistic

GROUPS = {"G": "G", "CD-L": "D", "CD-R": "D", "CD": "D", "LB": "D", "RB": "D", "D": "D", "SW": "D",
          "RM": "M", "LM": "M", "CM-R": "M", "CM-L": "M", "CM": "M", "DM": "M", "M": "M", "AM": "M", "AM-R": "M", "AM-L": "M", "RCM": "M",
          "F": "F", "CF-R": "F", "CF-L": "F", "RF": "F", "LF": "F", "RCF": "F"}
FEATURES = ["one", "started_last", "start_share", "league_start_share", "minutes_share", "in_last_squad", "absent_run", "keeper",
            "keeper_x_started", "load_7", "short_rest", "short_rest_x_started", "prev_not_league", "sandwich", "sandwich_x_started",
            "sent_off_last", "long_layoff", "first_match"]


def group(pos: str | None) -> str | None:
    return GROUPS.get(pos or "")


def frame(lineups: pd.DataFrame, spots: pd.DataFrame, played: pd.DataFrame, reds: set, leagues: set, cfg) -> pd.DataFrame:
    """One row per (league match, club, pool player) with the features above and, when the match is played, `started`.
    `lineups`: match_id, club_id, player_id, starter, pos, minutes. `spots`: schedule_spots rows for every club match
    in date order. `reds`: {(match_id, player_id)} sendings-off."""
    c = cfg["lineups"]
    by_match = {k: g for k, g in lineups.groupby(["match_id", "club_id"])}
    usual: dict[str, Counter] = {}
    rows = []
    for club, g in spots.sort_values(["date_utc", "match_id"]).groupby("club_id", sort=False):
        hist: deque = deque(maxlen=c["pool_matches"])          # each: {player: (started, minutes)}, comp, match_id
        for r in g.itertuples():
            today = by_match.get((r.match_id, club))
            if r.comp in leagues and hist:
                pool = set().union(*[h["squad"] for h in hist])
                last = hist[-1]
                league_hist = [h for h in hist if h["comp"] in leagues]
                names = {} if today is None else dict(zip(today.player_id, today.starter))
                for p in pool:
                    played_in = [h["squad"].get(p) for h in hist]
                    starts = sum(1 for x in played_in if x and x[0])
                    mins = sum(x[1] for x in played_in if x)
                    absent = 0
                    for h in reversed(hist):
                        if p in h["squad"]:
                            break
                        absent += 1
                    pos = usual.get(p)
                    grp = pos.most_common(1)[0][0] if pos else None
                    rows.append({"match_id": r.match_id, "club_id": club, "player_id": p, "comp": r.comp, "season": r.season, "date_utc": r.date_utc,
                                 "group": grp, "started_last": int(bool(last["squad"].get(p, (0, 0))[0])),
                                 "start_share": starts / len(hist),
                                 "league_start_share": (sum(1 for h in league_hist if h["squad"].get(p, (0, 0))[0]) / len(league_hist)) if league_hist else starts / len(hist),
                                 "minutes_share": mins / (90.0 * len(hist)), "in_last_squad": int(p in last["squad"]), "absent_run": absent / len(hist),
                                 "short_rest": int(r.rest_days is not None and not pd.isna(r.rest_days) and r.rest_days < cfg["context"]["short_rest_days"]),
                                 "prev_not_league": int(last["comp"] not in leagues),
                                 "sandwich": 0.0 if pd.isna(r.importance) or pd.isna(r.next_importance) else float(r.next_importance - r.importance),
                                 "sent_off_last": int((last["match_id"], p) in reds), "first_match": int(len(hist) < c["pool_matches"]),
                                 "in_squad": None if today is None else int(p in names),
                                 "started": None if today is None else int(names.get(p, 0))})
            if today is not None:
                hist.append({"squad": {p: (int(s), float(m) if m == m else 0.0) for p, s, m in zip(today.player_id, today.starter, today.minutes)},
                             "comp": r.comp, "match_id": r.match_id})
                for p, s, pos in zip(today.player_id, today.starter, today.pos):
                    if s and group(pos):
                        usual.setdefault(p, Counter())[group(pos)] += 1
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    ld = load.build(out[["match_id", "club_id", "player_id", "date_utc"]], played, cfg)
    out["load_7"] = ld[f"min_last_{cfg['context']['windows_days'][0]}"].to_numpy() / 90.0
    out["long_layoff"] = (ld.days_since_played.fillna(999) > c["long_layoff_days"]).astype(int).to_numpy()
    return out


def design(f: pd.DataFrame) -> np.ndarray:
    keeper = (f.group == "G").to_numpy(float)
    st = f.started_last.to_numpy(float)
    cols = {"one": np.ones(len(f)), "started_last": st, "start_share": f.start_share, "league_start_share": f.league_start_share,
            "minutes_share": f.minutes_share, "in_last_squad": f.in_last_squad, "absent_run": f.absent_run, "keeper": keeper,
            "keeper_x_started": keeper * st, "load_7": f.load_7, "short_rest": f.short_rest, "short_rest_x_started": f.short_rest * st,
            "prev_not_league": f.prev_not_league, "sandwich": f.sandwich, "sandwich_x_started": f.sandwich * st,
            "sent_off_last": f.sent_off_last, "long_layoff": f.long_layoff, "first_match": f.first_match}
    return np.column_stack([np.asarray(cols[k], float) for k in FEATURES])


def fit(f: pd.DataFrame, cfg) -> dict:
    f = f[f.started.notna()]
    w = fit_logistic(design(f), f.started.to_numpy(float), cfg["lineups"]["ridge"])
    return {"weights": dict(zip(FEATURES, [round(float(x), 5) for x in w])), "rows": int(len(f))}


def raw_prob(f: pd.DataFrame, model: dict) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-(design(f) @ np.array([model["weights"][k] for k in FEATURES]))))


def scale_to(p: np.ndarray, total: float) -> np.ndarray:
    """Scale chances on the odds scale so they add up to `total` (bisection). Fewer players than `total`: all 1."""
    if len(p) <= total:
        return np.ones(len(p))
    p = np.clip(p, 1e-6, 1 - 1e-6)
    odds = p / (1 - p)
    lo, hi = 1e-6, 1e6
    for _ in range(60):
        mid = (lo * hi) ** 0.5
        if (mid * odds / (1 + mid * odds)).sum() > total:
            hi = mid
        else:
            lo = mid
    return mid * odds / (1 + mid * odds)


def start_probs(f: pd.DataFrame, model: dict) -> pd.DataFrame:
    """`f` with `p_start`: each side's chances add up to one goalkeeper and ten outfield players."""
    f = f.assign(p_raw=raw_prob(f, model), p_start=0.0)
    out = np.zeros(len(f))
    for _, idx in f.groupby(["match_id", "club_id"]).indices.items():
        g = f.iloc[idx]
        k = (g.group == "G").to_numpy()
        if k.any():
            out[idx[k]] = scale_to(g.p_raw.to_numpy()[k], 1.0)
            out[idx[~k]] = scale_to(g.p_raw.to_numpy()[~k], 10.0)
        else:
            out[idx] = scale_to(g.p_raw.to_numpy(), 11.0)
    return f.assign(p_start=out)


def predicted_xi(g: pd.DataFrame) -> set:
    """The eleven most likely starters of one side: the likeliest goalkeeper and the ten likeliest others."""
    k = g[g.group == "G"].sort_values("p_start", ascending=False)
    rest = g[g.group != "G"].sort_values("p_start", ascending=False)
    n_k = min(1, len(k))
    return set(k.player_id.head(n_k)) | set(rest.player_id.head(11 - n_k))


def confirmed_xi(doc: dict) -> dict:
    """{club_id: [player ids]} for each side whose official XI is in an ESPN summary; a side not yet posted is absent."""
    out = {}
    for side in doc.get("rosters") or []:
        xi = [f"espn:{p['athlete']['id']}" for p in side.get("roster") or [] if p.get("starter") and (p.get("athlete") or {}).get("id")]
        if len(xi) == 11:
            out[f"espn:{side['team']['id']}"] = xi
    return out


def apply_confirmed(probs: pd.DataFrame, xi: dict) -> pd.DataFrame:
    """Stage B: for a side whose XI is confirmed, a starter is certain and everyone else is out. A confirmed starter
    who was not in the pool is added."""
    probs = probs.copy()
    probs["confirmed"] = 0
    add = []
    for club, players in xi.items():
        m = probs.club_id == club
        probs.loc[m, "p_start"] = probs.loc[m, "player_id"].isin(players).astype(float)
        probs.loc[m, "confirmed"] = 1
        for p in set(players) - set(probs.loc[m, "player_id"]):
            row = {c: None for c in probs.columns} | {"club_id": club, "player_id": p, "p_start": 1.0, "confirmed": 1}
            if m.any():
                row |= {k: probs.loc[m, k].iloc[0] for k in ("match_id", "comp", "season", "date_utc") if k in probs.columns}
            add.append(row)
    return pd.concat([probs, pd.DataFrame(add)], ignore_index=True) if add else probs
