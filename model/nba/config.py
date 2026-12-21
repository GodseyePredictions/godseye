"""Every threshold, weight and cap for the NBA module. Nothing else in the module hard-codes one.

Change a value here and every stage picks it up. Tests may pass their own copy of CONFIG.
"""
import os

CONFIG = {
    # ---- sources and politeness -------------------------------------------------------------
    "min_interval": {"site.api.espn.com": 0.15, "sports.core.api.espn.com": 0.3, "api.pbpstats.com": 1.5, "www.basketball-reference.com": 3.5,
                     "official.nba.com": 1.0, "ak-static.cms.nba.com": 0.5, "api.the-odds-api.com": 1.0},
    "retries": 4,
    "odds_api_key_env": "ODDS_API_KEY",
    "odds_regions": "us,uk,eu,au",
    "odds_book": "bet365",
    "odds_books": ["bet365", "draftkings"],   # books in order of preference; the first with prices for a game is used
    "espn_dk_markets": {"Points Milestones": "pts", "Rebounds Milestones": "reb", "Assists Milestones": "ast",
                        "3-Point Field Goals Milestones": "fg3m"},
    "injury_report_lead_min": 30,        # use the last official report at least this long before tip
    "officials_posted_utc_hour": 14,     # referee assignments are posted about 9am ET on game day

    # ---- parsing ----------------------------------------------------------------------------
    "rim_max_ft": 4.5,                   # shots this close to the basket count as rim attempts
    "corner3_max_y": 9.0,                # threes no further than this from the baseline are corner threes
    "close_margin": 5,                   # "close game": within this many points in the last 5 minutes

    # ---- availability gate ------------------------------------------------------------------
    "status_map": {"out": "out", "doubtful": "doubtful", "questionable": "questionable",
                   "probable": "questionable", "available": "confirmed_in"},
    "unlisted_status": "confirmed_in",   # on the roster, team has filed its report, player not listed
    "unsubmitted_status": "unknown",     # team has not filed yet
    "ticket_statuses": ["confirmed_in"],
    "projected_statuses": ["confirmed_in", "questionable"],
    "return_ramp_games": 5,              # games after an absence during which the ramp applies
    "absence_min_games": 3,              # missed games that count as an injury absence
    "restriction_pattern": r"(\d{2})\s*(?:-|to)?\s*(?:\d{2})?\s*minute",

    # ---- schedule ---------------------------------------------------------------------------
    "b2b_days": 1, "three_in_four_days": 4,

    # ---- minutes model ----------------------------------------------------------------------
    "min_weights": {"season": 0.35, "last10": 0.30, "last5": 0.35},
    "min_weights_role_change": {"season": 0.10, "last10": 0.30, "last5": 0.60},
    "role_change_minutes": 6.0,          # last-5 minutes this far from season minutes = role change
    "role_starter_share": 0.5,           # started at least this share of recent games = starter
    "role_sixth_min": 22.0, "role_rotation_min": 12.0,
    # Boosted minutes model: minutes given the player plays, from his minutes at several horizons, his latest role,
    # and his standing among the teammates available tonight. Out of sample it cut the average miss from 4.93 to
    # about 4.5 minutes. Set minutes_boosted False to fall back to the linear model.
    "minutes_boosted": True,
    "minutes_boost_min_rows": 5000,
    "minutes_explain_gap": 1.5,          # minutes away from baseline at which the projection carries a reason
    "boost_reconcile_band": 0.0,         # how far team minutes may be scaled toward 240 before simulation
    "minutes_boost_params": {"loss": "squared_error", "max_iter": 400, "learning_rate": 0.05, "max_leaf_nodes": 31,
                             "min_samples_leaf": 80, "l2_regularization": 1.0},
    "reconcile_floor": 0.10,
    "reconcile_starter_shield": 0.3,     # share of the 240-minute squeeze an established starter is spared             # share of the 240-minute reconciliation every player takes regardless of sample
    "min_prior_games": 8,                # shrinkage strength (in games) for a player's minutes
    "team_effect_prior_games": 25,       # shrinkage for a team's (coach's) blowout habits
    "ramp_minutes_factor": [0.80, 0.86, 0.91, 0.95, 0.98],   # starting point; refitted from history
    "load_mgmt_age_games": 600,          # career-games proxy is unavailable; see minutes.py
    "margin_buckets": [-99, -20, -12, -5, 5, 12, 20, 99],     # final margin, from the player's side
    "q4_entry_buckets": [-99, -20, -15, -8, 8, 15, 20, 99],   # margin entering the fourth
    "minutes_sd_floor": 2.5,
    "wowy_prior_games": 12,              # shrinkage (in games) for with/without splits
    "wowy_min_games": 4,                 # fewer games than this without the teammate = positional rule
    "rotation_min": 15.0,                # a "rotation player" for in/out purposes averages this many minutes

    # ---- game script ------------------------------------------------------------------------
    "rating_half_life_games": 25,
    "rating_ridge": 6.0,
    "season_carry": 0.6,
    # Odds never make a pick (owner, 25 November 2026): the book's spread and total are not blended into the game script.
    # Before that rule the weights were 0.85 early in the season and 0.65 later.
    "market_weight_early": 0.0, "market_weight_late": 0.0, "market_weight_switch_games": 20,
    "n_sims": 10000, "n_sims_backtest": 2000,
    "blowout_q4_lead": 15, "blowout_2h_lead": 20,
    "blowout_flag_prob": 0.55,           # warning threshold. 47% of real games meet the blowout definition, so 0.30 flagged every game;
                                         # 0.55 flags about one game in five
    "blowout_2h_checkpoint_lead": 18,    # simulated leads are only seen every six minutes; 18 there stands for "20 at any point"
    "home_court_prior": 2.3,
    "sim_poss_sd": 1.5,                  # game-to-game spread of possessions around the projection
    "sim_eff_sd": 0.0,                   # extra game-to-game spread of a team's shooting (log scale); shot-by-shot noise already covers it
    "sim_segment_poss_sd": 0.5,
    "rubber_band": 0.08,                 # share of the current margin pulled back in each six-minute segment
    "ot_total_allowance": 1.1,           # points the average game gains from overtime; taken off the regulation target
    "ot_pull_prob": 0.22,                # chance a one- or two-point game is tied up and goes to overtime
    "credited_rebound_share": 0.87,      # share of missed shots that end as a rebound credited to a player
    "ft_miss_rebound_share": 0.45,       # share of missed free throws that can be rebounded
    "close_mid_q4_margin": 10,            # stand-in for "within 5 in the last 5 minutes": margin with 6:00 left
    "style_prior_games": 12,             # shrinkage (in games) of a team's style toward last season / the league
    "ref_prior_games": 40,
    "missing_window_games": 15,

    # ---- player stat models -----------------------------------------------------------------
    "last_season_weight": 0.45,
    "team_change_prev_factor": 0.4,      # last season counts this much less for a player who has changed team          # weight of a last-season minute relative to a this-season minute
    "rate_prior_minutes": {"pts": 250, "reb": 250, "ast": 300, "fg3m": 500, "stl": 700, "blk": 700,
                           "fga": 250, "fg3a": 350, "fta": 350},
    "form_games": 5,
    "form_cap_volume": 0.30,             # the most last-5 volume may move a rate (log scale)
    "form_cap_shooting": 0.05,           # the most last-5 shooting percentages may move a make rate
    "form_pseudo": {"fg2a": 12, "fg3a": 8, "fta": 6, "reb": 10, "ast": 8, "stl": 3, "blk": 3},
    "eff_prior_attempts": {"p2": 150, "p3": 250, "ft": 100, "rim": 100, "mid": 150},
    "opp_pos_prior_games": 15,
    "q4_usage_prior_fga": 60,
    "q4_usage_weight": 0.25,             # how much of a player's close-fourth-quarter usage shift is applied
    "share_noise_sd": {"usage": 0.0, "fg2a": 0.0, "fg3a": 0.08, "fta": 0.15, "oreb": 0.35, "dreb": 0.20,
                       "ast": 0.12, "stl": 0.30, "blk": 0.40, "make": 0.0},
    "role_shift_usage": 0.20,            # last-5 usage this far from season usage = flagged
    "max_total_adjustment": 0.25,        # stacked factors cannot move a rate more than this
    "home_away_cap": 0.03,
    "factor_groups_on": {"form": True, "opp_shot_profile": True, "opp_position": True, "rim_protection": True,
                         "situational": False,   # switched off: did not improve out-of-sample accuracy (docs/nba_backtest.md)
                         "teammate_inout": True, "referee": True},
    "shooting_gate_fg_margin": 0.0,      # expected FG% must be at least baseline + this
    "shooting_gate_3p_margin": 0.0,
    "shooting_gate_3pa_margin": 0.0,

    # ---- simulation and markets -------------------------------------------------------------
    "dd_publish_min_prob": 0.25, "td_publish_min_prob": 0.05,
    "calibration_grid": {"pts": [10, 15, 20, 25, 30, 35], "reb": [4, 6, 8, 10, 12], "ast": [2, 4, 6, 8, 10],
                         "fg3m": [1, 2, 3, 4, 5], "stl": [1, 2, 3], "blk": [1, 2, 3],
                         "pra": [15, 20, 25, 30, 35, 40, 45], "pr": [10, 15, 20, 25, 30, 35],
                         "pa": [10, 15, 20, 25, 30, 35]},

    # ---- tickets ----------------------------------------------------------------------------
    # Raised from 0.70 on 20 November 2026: over six graded nights, slip legs the model called 70 to 74%
    # hit 71% (110 legs) against 84% for legs at 74 to 82% (220 legs).
    "sgp_leg_floor": 0.80,               # owner, 1 December: 75-80% slip legs hit 74.6% over 11-30 November
    "sgp_sizes": [4, 6, 8],              # the 8-leg returns for every game (owner, 2 December)
    # every game carries each size (owner, 2 December): when the standing rules build none, the first step that builds one
    # is used and the slip says what was relaxed. Confirmed players, listed rungs, rebound rules and big-slip guards stay.
    "sgp_fill_every_size": True,
    "sgp_fill_ladder": [                 # floors first, weak-matchup legs last (master session's reading of the owner's words, 4 December)
        {"floor": 0.75, "weak_min_prob": None, "team_cap": True},
        {"floor": 0.70, "weak_min_prob": None, "team_cap": False},
        {"floor": 0.65, "weak_min_prob": None, "team_cap": False},
        {"floor": 0.70, "weak_min_prob": 0.85, "team_cap": False},
        {"floor": 0.65, "weak_min_prob": 0.75, "team_cap": False},
    ],
    "sgp_fill_min_joint": 0.05,
    # A second 4-leg slip on four players who are not on the first one, in place of the 8-leg: the 4-, 6- and
    # 8-leg slips shared their core legs, so one miss lost all three.
    "second_four_leg": True,
    # Rebound legs hit 71% on slips against 80 to 86% for the other markets: one per slip at most, none on a 4-leg.
    # A leg the model rates far above the book's own price is far more likely a model error (a role change the
    # model has not seen) than an edge: of 6 graded legs with a gap over 15 points, 1 hit. Such legs stay off slips.
    "max_model_edge_vs_book": None,      # off (owner, 25 November): a leg is never dropped because of its price
    "max_legs_per_market": {"reb": 1},
    "max_legs_per_market_by_size": {4: {"reb": 0}},
    "sgp_markets": ["pts", "reb", "ast", "fg3m"],      # markets allowed on props tickets
    "ticket_min_joint": {4: 0.30, 5: 0.25, 6: 0.18, 8: 0.10},
    # Results are never shown on the site: the public tracker file is written empty and the graded record goes
    # to data/nba_track_private.json (not committed). Set True to publish results again.
    "site_show_results": False,
    # Cashed slips showcase (owner, 24 November 2026): winning algorithm slips are listed on the site with an example
    # stake, next to the count of every slip issued. Example stakes are illustrations, not bets that were placed.
    "site_show_cashed": True,
    "cashed_long_price": 300,            # a winning slip at this listed price or longer gets the smaller example stake
    "cashed_stake_long": 50,
    "cashed_stake_short": 85,
    "multi_games": 3,                    # multi-game slips: this many games ...
    "multi_legs_per_game": [],           # 12- and 15-prop slips stopped (owner, 1 December); were [4, 5]
    # The all-games slip (this many legs from every game on the slate). Off by default: it is made on request
    # as a PDF and is not shown on the site or the tracker. Set to 4 to issue it with every slate.
    "multi_all_games_legs": None,
    # Price-band slips (owner, 24 November 2026): per game, the highest-chance 6-leg slip whose listed price (leg prices
    # multiplied) falls in each band. Every leg still clears the slip rules. An empty list turns them off.
    # Safe (+100 to +200) and Realistic (+201 to +300) bands stopped (owner, 1 December); the Upside band stays as a lower tier
    "price_band_slips": [
                         {"key": "band_up6", "min_price": 301, "max_price": 400}],
    "price_band_size": 6,
    "price_band_pool": 26,               # strongest qualifying legs searched for the band slips
    "value_lock_price_range": (-300, 100),   # "value locks": slip-eligible legs priced inside this range
    "value_parlay_legs": 6,              # the value-locks parlay takes this many of them across the slate ...
    "value_parlay_min_legs": 4,          # ... and is not issued with fewer than this
    "lotto_games": 3,                    # the lotto slip draws from this many games: those whose longest band slip rates highest
    "lotto_slip": False,                 # stopped (owner, 1 December)                  # the longest band slips of the best-rated games joined into one (shown on the site, owner 24 November)
    "max_legs_per_player": 2,
    "max_legs_per_player_by_size": {4: 1},   # a 4-leg slip rides on four different players
    "sgp_leg_floor_by_market": {"reb": 0.80},   # rebounds missed most often on graded slates, so they need a higher floor
    # Calibration from graded slates: per market, a shift on the log-odds scale fitted on legs the model called
    # between cal_min_prob and cal_max_prob, shrunk toward zero by sample size and capped.
    "calibration_on": True,
    "calibration_markets": ["pts", "reb", "ast", "fg3m", "ml"],   # "ml": the moneyline pick's own market, once it has graded samples
    # Moneyline pick (owner, 1 December): the side the engine's own simulation favours; issued as a single only at this chance
    "moneyline_min_prob": 0.75,
    # Per-game override on the owner's request (1 December, UTAH @ GS): if no 4-leg clears the standing floor, that game's
    # slips are built from legs at this floor, every other rule kept, and each slip carries the note. Other games unchanged.
    "owner_floor_override": {"401910075": {"floor": 0.75, "note": "Issued on the owner's request below the 80% floor (75%)"}},
    "cal_fit_on": "slip_legs",           # owner, 1 December: fit on legs that made issued slips (they are the over-called ones); "all_legs" was the old fit
    "cal_min_prob": 0.60, "cal_max_prob": 0.97,
    "cal_shrink_n": 150,                 # player-game-market samples at which half the measured shift is applied
    "cal_min_n": 50,                     # under this many samples a market is left alone
    "cal_max_shift": 0.40,               # cap on the log-odds shift
    "max_legs_same_script": 4,
    "upper_rung_rank": 2,                # in blowout-flagged games starters may use only their lowest rungs
    "single_min_ev": 0.02,
    "singles_enabled": False,            # edge singles are picked by price against the book, so they are off (odds never make a pick)
    "game_script_ticket": False,         # it added a game leg only when the price made it worth it: off for the same reason
    "ticket_rank": "joint",              # slips are chosen by the model's chance that every leg hits, never by value against a price
    # The four steps (owner, 25 November): each leg's matchup is marked from how far tonight's opponent moves the player's
    # own projection for that stat (the opponent-vs-position, opponent shot profile and rim-protection adjustments).
    "matchup_groups": ["opp_position", "opp_shot_profile", "rim_protection"],
    "matchup_strong": 1.03,              # the opponent and the game pace move his projection up at least 3%: strong (owner, 28 November)
    "matchup_weak": 0.97,                # ... down at least 3%: weak, kept off every slip
    "site_keep_started": True,           # a re-run keeps a started game of the same slate date in nba_site.json as issued, marked locked
    # shown after the calibration line on every game's notes; None for none. Set on 11 December, when the private ledger was
    # rebuilt from the committed slate files after a container change (see CLAUDE.md, NBA amendments of 11 December)
    "calibration_note": "The calibration was refitted on the ledger rebuilt from the committed slates on 11 December; "
                        "it matches the logged fit to within 0.008 in log-odds.",
    "matchup_pace": True,                # the game's projected pace against his own team's season pace counts in the mark
    # Big-slip guards (owner, 28 November, after 0 of 11 six-legs cashed on 27 November):
    "big_slip_size": 6,                  # these apply to slips of this many legs or more (the 6-leg and the price-band slips)
    "max_legs_per_team_by_size": {6: 3, 8: 4},  # at most 3 legs from one team on a 6-leg slip, 4 on an 8-leg
    # Star slips (owner, 28 November): per game a 6-leg and an 8-leg that carry each team's star where a star leg clears.
    # Star = the team's top player by the engine's own projected points (projected minutes x scoring usage).
    # Higher milestones (owner, 21 December 2026: "If we trim we need to push the prop milestones higher to get the value.
    # Try this for nhl today and nba"; master session's reading, until the owner says otherwise): on these dates each game
    # also gets one 4-leg beside its Lock, every leg at the player's highest listed rung rated min_prob or better, at least
    # min_above legs above their floor rung. It is filled, so no cross builder, ladder or tier joins it (nba/bands.py).
    "higher_milestones": {"dates": ["2026-12-21"], "size": 4, "min_prob": 0.70, "min_above": 2, "min_joint": 0.05, "pool": 22},
    "star_slip_sizes": [6, 8],
    "star_rank_by": "pts",
    "star_pool": 14,                      # legs searched: every qualifying star leg, then the strongest others
    "big_slip_blowout_prob": 0.40,       # in a game this likely to be a blowout, a leg must still clear its floor inside the blowout sims
    "big_slip_min_points_minutes": 26.0, # no points leg on a player projected under this many minutes
    # Learning from graded games (owner, 28 November). The per-market leg shift is the calibration above; this is the
    # game-script check: how far the model's own totals and home margins have missed, shrunk by sample and capped.
    "script_bias_on": True,
    "script_bias_games": 80,             # the most recent graded games used
    "script_bias_shrink_n": 40,          # shift = mean miss x n / (n + this)
    "script_bias_cap_total": 6.0,        # points
    "script_bias_cap_margin": 2.0,       # points of home margin
    "strong_rung_prob": 0.75,            # owner, 4 December: a strong matchup may take higher listed milestones ("maybe 5 7 or 10")
                                         # while the model still gives the rung this much; any number of rungs up (was 0.80 = never)
    "single_min_prob": 0.30,             # no long-shot singles: the model's far tails are its least reliable part
    "kelly_fraction": 0.25, "kelly_cap": 0.03,
    "sgp_candidate_pool": 14,
    # range limit (owner via the master session, 4 December: "minimum +100 odds"). Every slip issued pays at least this at its
    # listed price (leg prices multiplied, one book): +100 for every slip, same-game slips included. The price only limits the range: each slip is still the highest-chance combination its rules allow among those
    # that reach it. None turns the limit off.
    "slip_min_price": None,              # was 100 for 4 December only (owner); off from the 5 December slate unless the owner says to keep it
    "slip_min_price_same_game": 100,     # owner, 4 December: "+100 for SGPs please" (was 150)
    # with the limit on, the standing-rule search sees every qualifying leg (up to this many, by chance), because the legs that
    # reach the minimum are the longer-priced ones a short list would cut (master session, 4 December)
    "sgp_candidate_pool_min_price": 26,      # 26 keeps an 8-leg search near a minute a game
    "sgp_fill_candidate_pool": 22,           # legs searched on a fill step (its lower floor lets many more legs in)
    # With no book prices loaded, publish model-only tickets on standard milestone thresholds, clearly labelled
    # "rung and price not checked at the book". They cannot be marked as placed. Set False to print "no bet" instead.
    "preview_tickets_without_prices": False,   # off: step 4 of "How every slip is made" (owner, 25 November) allows no leg without a listed price
    "preview_min_minutes": 18.0,
    # audit export (nba/audit_export.py): what the website needs to rate a user's own slip
    "audit_export": True,
    "audit_corr_min": 0.02,              # pairs weaker than this are left out of the file
    "audit_min_active_sims": 200,        # simulations where both players play, needed to measure a pair
    "script_dependence_gap": 0.10,       # a leg "depends on a script" when its chance differs this much between scripts
    "combo_component_ev_gain": 0.02,     # a combo may sit with its own component only if EV improves by this much
    "dd_ticket_max_legs": 3,

    # ---- grading ----------------------------------------------------------------------------
    "calibration_tolerance": 0.06,       # alert when a market's hit rate strays this far from its forecast
    "calibration_min_legs": 100,
    "small_sample": 200,                 # results on fewer legs than this are marked "too small to trust"
    "minutes_miss": 6.0,                 # minutes this far under projection tags a miss as a minutes miss
}


def odds_api_key() -> str | None:
    return os.environ.get(CONFIG["odds_api_key_env"]) or None
