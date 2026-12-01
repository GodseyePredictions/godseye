"""Roles: what each player does for his team while he is on the pitch.

Per player, from the last year of matches before a given time: his usual position group; his share of his team's
shots, shots on target, xG, key passes, fouls and offsides while he is on (his count over the team's count in the
matches he played, scaled by the minutes he was on); and set-piece duties: his rank among the club's penalty takers
and direct free-kick takers, and his share of the shots the club created from corners (the nearest thing the feed
has to "who takes the corners").

Touches in the box are in the spec; no free feed carries them, so they are not here.
"""
import pandas as pd

from soccer import lineups as lu


def build(pms: pd.DataFrame, team: pd.DataFrame, shots: pd.DataFrame, starts: pd.DataFrame, as_of: str, cfg) -> pd.DataFrame:
    """`pms`: player rows (match_id, player_id, club_id, date_utc, minutes, shots, sot, xg, key_passes, fouls, offsides);
    `team`: the club's totals per match (match_id, club_id, shots, sot, xg, fouls, offsides); `shots`: plays that are
    shots, with xg; `starts`: lineups rows of starters (player_id, pos, date_utc). Everything strictly before `as_of`."""
    c = cfg["roles"]
    lo = (pd.Timestamp(as_of) - pd.Timedelta(days=c["window_days"])).isoformat()
    def win(df):
        return df[(df.date_utc < as_of) & (df.date_utc >= lo)]
    p, t, s, st = win(pms), win(team), win(shots), win(starts)
    p = p[p.minutes > 0].merge(t.drop(columns="date_utc"), on=["match_id", "club_id"], suffixes=("", "_team"))
    full = cfg["minutes"]["match_minutes"]
    rows = []
    kp_team = s.dropna(subset=["player2_id"]).groupby(["match_id", "club_id"]).size().rename("kp_team").reset_index()
    p = p.merge(kp_team, on=["match_id", "club_id"], how="left").fillna({"kp_team": 0})
    grp = st.assign(g=st.pos.map(lu.group)).dropna(subset=["g"]).groupby("player_id").g.agg(lambda v: v.value_counts().index[0])
    last_club = p.sort_values("date_utc").groupby("player_id").club_id.last()
    for pid, g in p.groupby("player_id"):
        mins = float(g.minutes.sum())
        on = (g.minutes / full).clip(upper=1.0)                 # the share of each match he was on for
        def share(col, team_col):
            den = float((g[team_col] * on).sum())
            return round(float(g[col].fillna(0).sum()) / den, 4) if den > 0 else None
        rows.append({"player_id": pid, "club_id": last_club[pid], "group": grp.get(pid), "minutes": mins, "matches": int(len(g)),
                     "thin": int(mins < c["min_minutes"]),
                     "shot_share": share("shots", "shots_team"), "sot_share": share("sot", "sot_team"), "xg_share": share("xg", "xg_team"),
                     "key_pass_share": share("key_passes", "kp_team"), "foul_share": share("fouls", "fouls_team"),
                     "offside_share": share("offsides", "offsides_team"),
                     "shots_p90": round(float(g.shots.fillna(0).sum()) / mins * full, 3), "sot_p90": round(float(g.sot.fillna(0).sum()) / mins * full, 3),
                     "xg_p90": round(float(g.xg.fillna(0).sum()) / mins * full, 3), "xa_p90": round(float(g.xa.fillna(0).sum()) / mins * full, 3),
                     "fouls_p90": round(float(g.fouls.fillna(0).sum()) / mins * full, 3), "offsides_p90": round(float(g.offsides.fillna(0).sum()) / mins * full, 3)})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    def ranks(mask, name):
        taken = s[mask].groupby(["club_id", "player_id"]).size().rename("n").reset_index()
        taken[name] = taken.groupby("club_id").n.rank(ascending=False, method="first").astype(int)
        return taken[["club_id", "player_id", name, "n"]].rename(columns={"n": name.replace("_rank", "s_taken")})
    out = out.merge(ranks(s.situation == "penalty", "penalty_rank"), on=["club_id", "player_id"], how="left")
    out = out.merge(ranks(s.situation == "direct_free_kick", "free_kick_rank"), on=["club_id", "player_id"], how="left")
    corner = s[(s.situation == "corner") & s.player2_id.notna()]
    made = corner.groupby(["club_id", "player2_id"]).size().rename("n").reset_index()
    made["corner_delivery_share"] = (made.n / made.groupby("club_id").n.transform("sum")).round(3)
    out = out.merge(made.rename(columns={"player2_id": "player_id"})[["club_id", "player_id", "corner_delivery_share"]], on=["club_id", "player_id"], how="left")
    return out.assign(as_of=as_of)
