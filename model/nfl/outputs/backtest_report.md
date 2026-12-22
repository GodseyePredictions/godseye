# ATTD backtest (out-of-sample: 2025,2026)

## Model comparison
| model                            |     n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:---------------------------------|------:|-----------:|--------:|-------:|------------:|--------------:|
| baseline: position avg           | 12431 |     0.4437 |  0.1369 | 0.5811 |      0.1633 |        0.1662 |
| baseline: player rolling TD rate | 12431 |     0.4409 |  0.1257 | 0.7271 |      0.1656 |        0.1662 |
| structural (team x share)        | 12431 |     0.4008 |  0.1221 | 0.7494 |      0.1666 |        0.1662 |
| FINAL (structural + GBM)         | 12431 |     0.388  |  0.1207 | 0.7605 |      0.1684 |        0.1662 |

## Calibration (final model)
| bin         |    n |   pred |   actual |
|:------------|-----:|-------:|---------:|
| (0.0, 0.05] | 2476 |  0.034 |    0.032 |
| (0.05, 0.1] | 3131 |  0.073 |    0.074 |
| (0.1, 0.15] | 1694 |  0.123 |    0.132 |
| (0.15, 0.2] | 1215 |  0.174 |    0.181 |
| (0.2, 0.25] |  920 |  0.223 |    0.245 |
| (0.25, 0.3] |  790 |  0.274 |    0.27  |
| (0.3, 0.35] |  609 |  0.324 |    0.317 |
| (0.35, 0.4] |  476 |  0.374 |    0.345 |
| (0.4, 0.5]  |  639 |  0.446 |    0.379 |
| (0.5, 0.6]  |  307 |  0.543 |    0.518 |
| (0.6, 1.0]  |  174 |  0.644 |    0.661 |

## By position
| model   |    n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:--------|-----:|-----------:|--------:|-------:|------------:|--------------:|
| QB      | 1256 |     0.3324 |  0.0969 | 0.7113 |      0.1144 |        0.117  |
| RB      | 3046 |     0.446  |  0.1454 | 0.7858 |      0.2378 |        0.2311 |
| TE      | 3196 |     0.3259 |  0.0968 | 0.7543 |      0.1176 |        0.1217 |
| WR      | 4933 |     0.4067 |  0.127  | 0.7279 |      0.1721 |        0.1674 |

## Top features (gain)
|                     |   gain |
|:--------------------|-------:|
| lam_struct          |  51461 |
| yds_e3              |  38035 |
| p_struct            |  20639 |
| offense_pct_lag1    |   5974 |
| xtd_e10             |   2829 |
| pos_group_share_sum |   2783 |
| draft_number        |   2467 |
| mx_tgt_x_ypt        |   2441 |
| split_is_indoor     |   2418 |
| mx_cr_allowed       |   2376 |
| exp_time_on_field   |   2268 |
| snap_trend          |   2223 |
| short_tgt_e3        |   2221 |
| sh_xtd_lag1         |   2221 |
| split_wx_bad        |   1948 |
| split_is_turf       |   1940 |
| team_td_sd          |   1887 |
| td_e3               |   1862 |
| age                 |   1840 |
| targets_e3          |   1791 |
| mx_rush_x_lane      |   1747 |
| mx_ypt_allowed      |   1735 |
| sh_carries_lag1     |   1567 |
| carries_e3          |   1541 |
| lam_team_rush       |   1494 |

Team TD residual same-game correlation: 0.150

## Factor report card (out-of-sample log-loss change; positive = factor helps)
Base model log loss 0.3881 -> full model 0.3880

| factor_group         |   n_features |   gain_when_added_to_base |   loss_when_removed_from_full |
|:---------------------|-------------:|--------------------------:|------------------------------:|
| stadium_weather      |            8 |                   0.00039 |                      -4e-05   |
| game_time            |            4 |                   0.00025 |                      -0.00031 |
| travel_rest          |            7 |                  -0.00011 |                      -0.00032 |
| player_splits        |           10 |                   0       |                      -0.00043 |
| def_injuries         |            5 |                   0.00036 |                      -0.0001  |
| own_ol_injuries      |            1 |                   0.00025 |                      -0.00036 |
| def_scheme_dc        |           17 |                  -0.00017 |                      -0.00012 |
| off_playcalling_oc   |           25 |                   3e-05   |                      -0.00028 |
| unit_matchups        |           23 |                  -6e-05   |                      -0.00037 |
| defender_personnel   |           15 |                  -0.00017 |                      -0.00033 |
| tempo_penalty        |           25 |                   1e-05   |                      -0.00052 |
| team_scenario        |            6 |                  -0.00077 |                      -0.0006  |
| rz_recency           |            9 |                   0.00037 |                      -0.0003  |
| role_freshness       |            4 |                  -0.00025 |                      -0.00029 |
| player_route_profile |            7 |                  -0.00035 |                      -0.00011 |

## Leg correlations (Gaussian copula rho)
|            |    rho |
|:-----------|-------:|
| OPP        |  0.02  |
| TM:default | -0.04  |
| TM:QB-QB   |  0.004 |
| TM:QB-RB   | -0.006 |
| TM:QB-TE   | -0.098 |
| TM:QB-WR   | -0.017 |
| TM:RB-RB   | -0.072 |
| TM:RB-TE   | -0.024 |
| TM:RB-WR   | -0.049 |
| TM:TE-TE   |  0.011 |
| TM:TE-WR   | -0.049 |
| TM:WR-WR   | -0.023 |