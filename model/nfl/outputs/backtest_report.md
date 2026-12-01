# ATTD backtest (out-of-sample: 2025,2026)

## Model comparison
| model                            |     n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:---------------------------------|------:|-----------:|--------:|-------:|------------:|--------------:|
| baseline: position avg           | 11295 |     0.4426 |  0.1364 | 0.5812 |      0.1633 |        0.1655 |
| baseline: player rolling TD rate | 11295 |     0.4411 |  0.1255 | 0.7264 |      0.1663 |        0.1655 |
| structural (team x share)        | 11295 |     0.3985 |  0.121  | 0.7519 |      0.1658 |        0.1655 |
| FINAL (structural + GBM)         | 11295 |     0.3862 |  0.1198 | 0.7614 |      0.1669 |        0.1655 |

## Calibration (final model)
| bin         |    n |   pred |   actual |
|:------------|-----:|-------:|---------:|
| (0.0, 0.05] | 2204 |  0.034 |    0.032 |
| (0.05, 0.1] | 2870 |  0.073 |    0.075 |
| (0.1, 0.15] | 1609 |  0.123 |    0.126 |
| (0.15, 0.2] | 1116 |  0.174 |    0.178 |
| (0.2, 0.25] |  865 |  0.224 |    0.243 |
| (0.25, 0.3] |  704 |  0.275 |    0.281 |
| (0.3, 0.35] |  528 |  0.323 |    0.316 |
| (0.35, 0.4] |  433 |  0.374 |    0.351 |
| (0.4, 0.5]  |  528 |  0.446 |    0.386 |
| (0.5, 0.6]  |  292 |  0.543 |    0.524 |
| (0.6, 1.0]  |  146 |  0.653 |    0.685 |

## By position
| model   |    n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:--------|-----:|-----------:|--------:|-------:|------------:|--------------:|
| QB      | 1144 |     0.3221 |  0.0933 | 0.7194 |      0.1153 |        0.1136 |
| RB      | 2769 |     0.4471 |  0.1452 | 0.785  |      0.2342 |        0.2319 |
| TE      | 2898 |     0.327  |  0.097  | 0.7555 |      0.1178 |        0.1228 |
| WR      | 4484 |     0.4031 |  0.1256 | 0.7289 |      0.1704 |        0.1653 |

## Top features (gain)
|                     |   gain |
|:--------------------|-------:|
| lam_struct          |  55380 |
| yds_e3              |  33808 |
| p_struct            |  22423 |
| offense_pct_lag1    |   6623 |
| sh_xtd_lag1         |   2749 |
| xtd_e10             |   2739 |
| pos_group_share_sum |   2721 |
| short_tgt_e3        |   2521 |
| draft_number        |   2485 |
| split_is_indoor     |   2427 |
| mx_tgt_x_ypt        |   2367 |
| mx_cr_allowed       |   2357 |
| lam_team_pass       |   2178 |
| targets_e3          |   2013 |
| snap_trend          |   1965 |
| split_wx_bad        |   1914 |
| split_is_turf       |   1892 |
| mx_ypt_allowed      |   1827 |
| td_e3               |   1812 |
| age                 |   1812 |
| exp_time_on_field   |   1781 |
| team_td_sd          |   1758 |
| lam_team_rush       |   1650 |
| carries_e3          |   1595 |
| sh_carries_lag1     |   1556 |

Team TD residual same-game correlation: 0.175

## Factor report card (out-of-sample log-loss change; positive = factor helps)
Base model log loss 0.3858 -> full model 0.3862

| factor_group         |   n_features |   gain_when_added_to_base |   loss_when_removed_from_full |
|:---------------------|-------------:|--------------------------:|------------------------------:|
| stadium_weather      |            8 |                   4e-05   |                       8e-05   |
| game_time            |            4 |                  -0.00016 |                      -0.00017 |
| travel_rest          |            7 |                  -3e-05   |                      -5e-05   |
| player_splits        |           10 |                  -0.00029 |                       0.00074 |
| def_injuries         |            5 |                  -2e-05   |                       0.00037 |
| own_ol_injuries      |            1 |                   6e-05   |                       0.00032 |
| def_scheme_dc        |           17 |                  -0.0005  |                       0.00044 |
| off_playcalling_oc   |           25 |                  -0.00041 |                       0.00019 |
| unit_matchups        |           23 |                  -0.00095 |                      -0.00014 |
| defender_personnel   |           15 |                  -0.00063 |                       0.00045 |
| tempo_penalty        |           25 |                  -0.00114 |                       2e-05   |
| team_scenario        |            6 |                  -0.00052 |                      -0.00054 |
| rz_recency           |            9 |                  -0.00017 |                       0.00021 |
| role_freshness       |            4 |                  -0.00041 |                      -0.00032 |
| player_route_profile |            7 |                  -0.00011 |                       0.00033 |

## Leg correlations (Gaussian copula rho)
|            |    rho |
|:-----------|-------:|
| OPP        |  0.03  |
| TM:default | -0.04  |
| TM:QB-QB   | -0.02  |
| TM:QB-RB   | -0.007 |
| TM:QB-TE   | -0.071 |
| TM:QB-WR   | -0.018 |
| TM:RB-RB   | -0.09  |
| TM:RB-TE   | -0.032 |
| TM:RB-WR   | -0.058 |
| TM:TE-TE   | -0.007 |
| TM:TE-WR   | -0.049 |
| TM:WR-WR   | -0.04  |