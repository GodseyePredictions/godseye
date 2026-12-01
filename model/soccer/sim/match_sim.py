"""The match simulator: one match played many thousands of times in five-minute slices.

One run:
1. The lineup. A side whose XI is confirmed starts those eleven. Otherwise the XI is drawn from the start chances:
   one goalkeeper and ten others, likelier starters drawn more often.
2. Eighteen slices of five minutes. In each, every player on the pitch may shoot, be caught offside or be booked,
   and each side may win corners, at rates that depend on the score at that moment and the stage of the match
   (measured from the store, `sim/state_fit.py`). A shot becomes a goal at the player's own rate and, if not, is on
   target at his rate; a goal is credited an assist from a team-mate on the pitch by their share of chances created.
3. From half-time on, a starter may be taken off (his substitution curve from Phase 4, reacting to the score and to a
   booking) and a bench player comes on, up to five changes a side. A second booking or a straight red sends a
   player off and nobody replaces him.
4. Every count for every player and both sides is kept per run.

Because rates react to the score inside each run, correlation needs no table: when the underdog scores first, the
favourite's shots rise for the rest of that run, and a striker in a comfortable win is often gone by the hour.

A leg's chance is the share of runs it hits in. A slip's chance is the share of runs in which every leg hits
(`correlation.py`). Probabilities are never multiplied.
"""
import numpy as np

from soccer import minutes as mn

STATE_INDEX = {s: i for i, s in enumerate(mn.STATE)}       # level, lead1, lead2, trail1, trail2


def state_codes(diff: np.ndarray) -> np.ndarray:
    """Score state per run for a side that is `diff` goals up: 0 level, 1 one up, 2 two or more up, 3 one down, 4 two or more down."""
    return np.where(diff == 0, 0, np.where(diff == 1, 1, np.where(diff >= 2, 2, np.where(diff == -1, 3, 4))))


def lookup(effects: dict, stat: str) -> tuple[np.ndarray, np.ndarray]:
    """(multiplier by score state [5], multiplier by slice [slices]) for a stat."""
    return np.array([effects["state"][stat][s] for s in mn.STATE]), np.array(effects["time"][stat])


def draw_xi(p_start: np.ndarray, keeper: np.ndarray, confirmed: bool, runs: int, rng) -> np.ndarray:
    """[runs, players] True where the player starts. Confirmed: the players with chance 1. Otherwise one keeper and
    ten others per run, drawn without replacement with likelier starters drawn more often (Gumbel top-k on log-odds)."""
    n = len(p_start)
    if confirmed:
        return np.tile(p_start >= 0.5, (runs, 1))
    p = np.clip(p_start, 1e-4, 1 - 1e-4)
    score = np.log(p / (1 - p))[None, :] + rng.gumbel(size=(runs, n))
    on = np.zeros((runs, n), bool)
    rows = np.arange(runs)
    if keeper.any():
        k = np.where(keeper[None, :], score, -np.inf)
        on[rows, k.argmax(axis=1)] = True
        rest = np.where(keeper[None, :], -np.inf, score)
        want = min(10, int((~keeper).sum()))
    else:
        rest, want = score, min(11, n)
    if want:
        top = np.argpartition(-rest, want - 1, axis=1)[:, :want]
        on[rows[:, None], top] = True
    return on


def _linear(weights: dict, cols: list[str]) -> np.ndarray:
    return np.array([weights.get(c, 0.0) for c in cols])


def _play(match: dict, models: dict, effects: dict, cfg, rng, R: int, scale: dict | None = None) -> dict:
    """Play one match `R` times. `scale`: per side, a factor on each rate (see `simulate`).

    `match`: {"home": side, "away": side}; a side is {"goals": expected goals, "corners": expected corners,
    "confirmed": bool, "players": [ {player_id, group, p_start, shots, sot_rate, goals, xa_weight, offsides, cards,
    club_habit, load_7, long_layoff, regular} ]} where shots, goals, offsides and cards are expected counts over a full
    match on the pitch. `models`: Phase 4's substitution models. `effects`: score and clock multipliers.
    Returns per side: arrays [runs, players] for started, minutes, shots, sot, goals, assists, offsides, cards; and
    [runs] for team goals and corners.
    """
    c = cfg["sim"]
    S = len(effects["time"]["shots"])
    scale = scale or {}
    ends = models["slices"]
    off_cols, on_cols = mn.columns(ends, "off"), mn.columns(ends, "on")
    w_off, w_on = models["off"]["weights"], models["on"]["weights"]
    sides, out = {}, {}
    tempo = rng.gamma(c["tempo_shape"], 1.0 / c["tempo_shape"], R)            # the pace of the match, shared by both sides
    for name in ("home", "away"):
        s = match[name]
        P = s["players"]
        n = len(P)
        arr = lambda k, d=0.0: np.array([float(p.get(k) if p.get(k) is not None else d) for p in P])
        grp = np.array([p.get("group") or "M" for p in P])
        keeper = grp == "G"
        started = draw_xi(arr("p_start"), keeper, bool(s.get("confirmed")), R, rng)
        shots90, goals90 = arr("shots"), arr("goals")
        # a side's goals come from its players' chances: scale them so the side's total is its expected goals
        exp_share = arr("p_start") * arr("exp_minutes_start", 80.0) / 90.0 + (1 - arr("p_start")) * arr("exp_minutes_bench", 8.0) / 90.0
        total = float((goals90 * exp_share).sum())
        goals90 = goals90 * (s["goals"] / total) if total > 0 else goals90
        conv = np.clip(np.divide(goals90, shots90, out=np.zeros(n), where=shots90 > 0), 0.0, c["max_conversion"])
        sot_rate = np.clip(arr("sot_rate", 0.33), 0.0, 1.0)
        rest_on_target = np.clip(np.divide(sot_rate - conv, 1 - conv, out=np.zeros(n), where=conv < 1), 0.0, 1.0)
        f, d = (grp == "F").astype(float), (grp == "D").astype(float)
        const_off = sum(w_off.get(f"grp_{g}", 0.0) * (grp == g) for g in mn.GRP[1:]) + w_off.get("club_habit", 0.0) * arr("club_habit", models["club_habit_average"]) \
            + w_off.get("load_7", 0.0) * arr("load_7") + w_off.get("long_layoff", 0.0) * arr("long_layoff")
        const_on = sum(w_on.get(f"grp_{g}", 0.0) * (grp == g) for g in mn.GRP[1:]) + w_on.get("club_habit", 0.0) * arr("club_habit", models["club_habit_average"]) \
            + w_on.get("regular", 0.0) * arr("regular")
        k = scale.get(name, {})
        one = np.ones(n)
        shots90 = shots90 * k.get("shots", one)
        conv = np.clip(conv * k.get("conversion", 1.0), 0.0, c["max_conversion"])
        sides[name] = {"n": n, "grp": grp, "f": f, "d": d, "shots90": shots90, "conv": conv, "rest_on_target": rest_on_target,
                       "xa": arr("xa_weight"), "off90": arr("offsides") * k.get("offsides", one), "cards90": arr("cards") * k.get("cards", one),
                       "const_off": const_off, "const_on": const_on, "corners": float(s["corners"]) * k.get("corners", 1.0), "started": started, "on": started.copy(), "used": np.zeros((R, n), bool) | started,
                       "booked": np.zeros((R, n), bool), "subs": np.zeros(R, int), "men_off": np.zeros(R, int),
                       "g_shots": rng.gamma(c["player_shape"]["shots"], 1.0 / c["player_shape"]["shots"], (R, n)),
                       "g_off": rng.gamma(c["player_shape"]["offsides"], 1.0 / c["player_shape"]["offsides"], (R, n)),
                       "g_corners": rng.gamma(c["team_shape"]["corners"], 1.0 / c["team_shape"]["corners"], R)}
        out[name] = {k: np.zeros((R, n), np.int16) for k in ("shots", "sot", "goals", "assists", "offsides", "cards")}
        out[name] |= {"minutes": np.zeros((R, n), np.float32), "started": started, "team_goals": np.zeros(R, np.int16), "corners": np.zeros(R, np.int16)}
        # what each player's rate was multiplied by, summed over the slices he was on (for `scale_from`)
        out[name] |= {f"expo_{k2}": np.zeros(n) for k2 in ("shots", "offsides", "cards")} | {"slices_on": np.zeros(n)}
    eff = {k: lookup(effects, k) for k in ("shots", "goals", "corners", "offsides", "cards")}
    slice_min = effects["slice_minutes"]
    first_half = ends[0] // slice_min
    score = {"home": np.zeros(R, int), "away": np.zeros(R, int)}
    for j in range(S):
        diff_home = score["home"] - score["away"]
        new_goals = {}
        for name, other in (("home", "away"), ("away", "home")):
            sd, o = sides[name], out[name]
            st = state_codes(diff_home if name == "home" else -diff_home)
            lead, trail = ((st == 1) | (st == 2)).astype(float), ((st == 3) | (st == 4)).astype(float)
            # ---- substitutions, at the start of the slice (the first half is one stretch, spread over its slices)
            mj = 0 if j < first_half else min(j - first_half + 1, len(ends) - 1)
            st_term = np.array([0.0] + [w_off.get(f"st_{x}", 0.0) for x in mn.STATE[1:]])[st]
            late = float(mj >= len(ends) - 4)
            z = w_off.get(f"s{mj}", 0.0) + sd["const_off"][None, :] + st_term[:, None] + w_off.get("F_x_lead", 0.0) * lead[:, None] * sd["f"][None, :] \
                + w_off.get("F_x_trail", 0.0) * trail[:, None] * sd["f"][None, :] + w_off.get("D_x_lead", 0.0) * lead[:, None] * sd["d"][None, :] \
                + w_off.get("booked", 0.0) * sd["booked"] + w_off.get("late_x_F", 0.0) * late * sd["f"][None, :]
            h = 1.0 / (1.0 + np.exp(-z))
            if j == 0:
                h = np.zeros_like(h)                                           # nobody is replaced at kick-off
            elif j < first_half:
                h = 1.0 - (1.0 - h) ** (1.0 / (first_half - 1))                # the first half is one stretch, spread over its later slices
            want = sd["on"] & sd["started"] & (rng.random(h.shape) < h)
            room = np.maximum(c["max_subs"] - sd["subs"], 0)
            order = np.where(want, rng.random(want.shape), 2.0).argsort(axis=1).argsort(axis=1)     # random order among those wanted off
            leave = want & (order < room[:, None])
            k = leave.sum(axis=1)
            if k.any():
                free = ~sd["used"]
                on_term = np.array([0.0] + [w_on.get(f"st_{x}", 0.0) for x in mn.STATE[1:]])[st]
                zb = sd["const_on"][None, :] + on_term[:, None] + w_on.get("F_x_trail", 0.0) * trail[:, None] * sd["f"][None, :] \
                    + w_on.get("F_x_lead", 0.0) * lead[:, None] * sd["f"][None, :] + rng.gumbel(size=free.shape)
                zb = np.where(free, zb, -np.inf)
                rank = (-zb).argsort(axis=1).argsort(axis=1)
                enter = free & (rank < np.minimum(k, free.sum(axis=1))[:, None])
                sd["on"] = (sd["on"] & ~leave) | enter
                sd["used"] |= enter
                sd["subs"] += k
            on = sd["on"]
            ten = c["ten_men_factor"] ** sd["men_off"]                         # a side a man down does less
            up = (1.0 / c["ten_men_factor"]) ** sides[other]["men_off"]         # and its opponent more
            base = (tempo * ten * up)[:, None] * on
            # ---- shots, goals, shots on target
            sm, tm = eff["shots"]
            mult = tm[j] * sm[st][:, None] * base
            shots = rng.poisson(sd["shots90"][None, :] / S * mult * sd["g_shots"])
            o["expo_shots"] += mult.sum(axis=0)
            o["slices_on"] += on.sum(axis=0)
            gm, _ = eff["goals"]
            q = np.clip(sd["conv"][None, :] * (gm[st] / sm[st])[:, None], 0.0, c["max_conversion"])
            goals = rng.binomial(shots, q)
            sot = goals + rng.binomial(shots - goals, np.broadcast_to(sd["rest_on_target"][None, :], shots.shape))
            team_goals = goals.sum(axis=1)
            # ---- assists: some goals have one; it goes to a player on the pitch by his share of chances created.
            # At most one assist a goal. (The scorer is not ruled out as his own provider: a small simplification.)
            w = sd["xa"][None, :] * on
            wsum = w.sum(axis=1, keepdims=True)
            assisted = np.where(wsum[:, 0] > 0, rng.binomial(team_goals, c["assisted_share"]), 0)
            pv = np.where(wsum > 0, w / np.maximum(wsum, 1e-12), 1.0 / w.shape[1])
            assists = rng.multinomial(assisted, pv)
            # ---- offsides, cards, corners
            om, otm = eff["offsides"]
            omult = otm[j] * om[st][:, None] * on
            offs = rng.poisson(sd["off90"][None, :] / S * omult * sd["g_off"])
            o["expo_offsides"] += omult.sum(axis=0)
            cm, ctm = eff["cards"]
            cmult = ctm[j] * cm[st][:, None] * on
            card = rng.poisson(sd["cards90"][None, :] / S * cmult) > 0
            o["expo_cards"] += cmult.sum(axis=0)
            red = card & (sd["booked"] | (rng.random(card.shape) < c["straight_red_share"]))
            sd["booked"] |= card
            km, ktm = eff["corners"]
            corners = rng.poisson(sd["corners"] / S * ktm[j] * km[st] * sd["g_corners"] * tempo * ten * up)
            o["shots"] += shots.astype(np.int16); o["sot"] += sot.astype(np.int16); o["goals"] += goals.astype(np.int16)
            o["assists"] += assists.astype(np.int16); o["offsides"] += offs.astype(np.int16); o["cards"] += card.astype(np.int16)
            o["corners"] += corners.astype(np.int16); o["team_goals"] += team_goals.astype(np.int16)
            o["minutes"] += on * float(slice_min)
            sd["on"] = on & ~red
            sd["men_off"] += red.sum(axis=1)
            new_goals[name] = team_goals
        score["home"] += new_goals["home"]
        score["away"] += new_goals["away"]
    return out


def _ratio(target: float, got: float) -> float:
    return float(target / got) if got > 0 and target > 0 else 1.0


def scale_from(pilot: dict, match: dict) -> dict:
    """The factors that make simulated totals equal what was expected before kick-off, measured on a short pilot run.

    A player's count over a full match (Phase 5) is a rate over the minutes he actually plays. Inside a run that rate
    is moved by the clock (everything picks up late on, and added time is folded into the last slice of each half) and
    by the score. Left alone, that marks players down twice over: a starter is often off before the busy late slices,
    so his simulated rate would sit under his own; and a favourite, ahead for most of the match, would have its
    volume cut again for leading, though that volume was earned in matches it mostly led. So each player's shot,
    offside and card rate is divided by the average multiplier it met while he was on the pitch, and each side's
    goals and corners are set to their expected totals. The score and the clock still move rates within a run; they
    no longer move the average over runs."""
    out = {}
    for name in ("home", "away"):
        o = pilot[name]
        per = {k: np.divide(o["slices_on"], o[f"expo_{k}"], out=np.ones_like(o["slices_on"]), where=o[f"expo_{k}"] > 0) for k in ("shots", "offsides", "cards")}
        goals_by = o["goals"].sum(axis=0).astype(float)
        shot_lift = float((per["shots"] * goals_by).sum() / goals_by.sum()) if goals_by.sum() > 0 else 1.0     # how much the shot scaling alone lifts goals
        out[name] = {"shots": per["shots"], "offsides": per["offsides"], "cards": per["cards"],
                     "conversion": _ratio(float(match[name]["goals"]), float(o["team_goals"].mean())) / shot_lift,
                     "corners": _ratio(float(match[name]["corners"]), float(o["corners"].mean()))}
    return out


def simulate(match: dict, models: dict, effects: dict, cfg, seed: int | None = None) -> dict:
    """Play one match `sim.runs` times, after a pilot of `sim.pilot_runs` that sets each side's totals to its
    pre-match expectation (`scale_from`). The factors used are returned under "scale"."""
    c = cfg["sim"]
    rng = np.random.default_rng(c["seed"] if seed is None else seed)
    scale = scale_from(_play(match, models, effects, cfg, rng, c["pilot_runs"]), match) if c.get("pilot_runs") else None
    out = _play(match, models, effects, cfg, rng, c["runs"], scale)
    out["scale"] = scale
    return out
