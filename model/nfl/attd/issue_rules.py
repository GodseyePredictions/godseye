"""Which tickets the weekly NFL build issues (owner, 1 December 2026; CLAUDE.md "Which slips are issued" and the NFL
"Core card, long tail and self-learning" section).

`apply(data)` trims the site data before the site check:
  - each game's 4-leg props SGP is its core slip (flagged `core`; the console shows it first)
  - no SGP carries two anytime TDs (script_sgp `hybrid2` and `h82`, early per-game `h82`)
  - touchdown-only parlays are doubles only (slate ATD tickets, ATD styles, combos, early window ATD and hedges)
  - no ticket under MIN_P, except one labelled lotto a game day: of the games' own lotto slips on each date, the one
    with the highest chance stays (the same rule as scripts/nfl-combos.py keep_one_lotto)
It returns a short list of what it removed, for the build log.
"""
MIN_P = 0.05        # no slip under 5% is issued, except a labelled lotto
MAX_ATD_LEGS = 2    # touchdown-only slips: doubles only
TWO_TD_KEYS = ("hybrid2", "h82")


def _n(t):
    return t.get("n") or len(t.get("legs") or [])


def _keep(t, lotto=False):
    p = t.get("p", t.get("p_all"))
    return lotto or p is None or p >= MIN_P


def apply(data: dict) -> list[str]:
    removed = []

    def note(what, before, after):
        if before != after:
            removed.append(f"{what}: {before - after}")

    for s in data.get("script_sgp") or []:
        for k in TWO_TD_KEYS:
            if s.pop(k, None) is not None:
                removed.append(f"{s.get('game')} {k}")
        lad = s.get("ladder") or []
        before = len(lad)
        s["ladder"] = [t for t in lad if _keep(t)]
        note(f"{s.get('game')} ladder under 5%", before, len(s["ladder"]))
        for t in s["ladder"]:
            t["core"] = _n(t) == 4
        for k in [k for k, v in s.items() if isinstance(v, dict) and "legs" in v and k != "lotto"]:
            if not _keep(s[k]):
                s.pop(k); removed.append(f"{s.get('game')} {k} under 5%")

    # one labelled lotto a game day: the highest-chance lotto among each date's games stays
    day = {g.get("id"): g.get("day") for g in data.get("games") or []}
    best = {}
    for sg in data.get("script_sgp") or []:
        lt = sg.get("lotto")
        if lt:
            d = day.get(sg.get("game"), sg.get("game"))
            if d not in best or lt.get("p", 0) > best[d].get("lotto", {}).get("p", 0):
                best[d] = sg
    for sg in data.get("script_sgp") or []:
        if sg.get("lotto") and best.get(day.get(sg.get("game"), sg.get("game"))) is not sg:
            sg.pop("lotto"); removed.append(f"{sg.get('game')} lotto (one a game day)")
    for sg in best.values():
        sg["lotto"]["day_lotto"] = True

    A = data.get("algo") or {}
    for k in ("atd", "atd_combos"):
        if k in A:
            before = len(A[k]); A[k] = [t for t in A[k] if _n(t) <= MAX_ATD_LEGS and _keep(t)]
            note(f"algo.{k} 3+ legs or under 5%", before, len(A[k]))
    for name, st in (A.get("atd_styles") or {}).items():
        before = len(st.get("tickets") or [])
        st["tickets"] = [t for t in st.get("tickets") or [] if _n(t) <= MAX_ATD_LEGS and _keep(t)]
        note(f"atd style {name} 3+ legs or under 5%", before, len(st["tickets"]))
    for k in ("props", "sgp"):
        if k in A:
            before = len(A[k]); A[k] = [t for t in A[k] if _keep(t)]
            note(f"algo.{k} under 5%", before, len(A[k]))

    X = data.get("crossgame") or {}
    for k in ("props", "allpos", "stacks"):
        if isinstance(X.get(k), list):
            before = len(X[k]); X[k] = [t for t in X[k] if _keep(t)]
            note(f"crossgame.{k} under 5%", before, len(X[k]))

    E = data.get("early")
    if E:
        for k in ("atd", "atd_mixed"):
            if k in E:
                before = len(E[k]); E[k] = [t for t in E[k] if _n(t) <= MAX_ATD_LEGS and _keep(t)]
                note(f"early.{k} 3+ legs or under 5%", before, len(E[k]))
        if E.get("hedges"):
            removed.append(f"early.hedges: {len(E['hedges'])}"); E["hedges"] = []
        if "master" in E:
            before = len(E["master"]); E["master"] = [t for t in E["master"] if _keep(t)]
            note("early.master under 5%", before, len(E["master"]))
        for pg in E.get("per_game") or []:
            if pg.pop("h82", None) is not None:
                removed.append(f"early {pg.get('game')} h82")
    return removed
