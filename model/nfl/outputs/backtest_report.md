# ATTD backtest (out-of-sample: 2025,2026)

## Model comparison
| model                            |     n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:---------------------------------|------:|-----------:|--------:|-------:|------------:|--------------:|
| baseline: position avg           | 12820 |     0.4424 |  0.1363 | 0.5822 |      0.1632 |        0.1654 |
| baseline: player rolling TD rate | 12820 |     0.4383 |  0.1251 | 0.7286 |      0.1656 |        0.1654 |
| structural (team x share)        | 12820 |     0.399  |  0.1216 | 0.7507 |      0.1666 |        0.1654 |
| FINAL (structural + GBM)         | 12820 |     0.3863 |  0.1201 | 0.762  |      0.1683 |        0.1654 |

## Calibration (final model)
| bin         |    n |   pred |   actual |
|:------------|-----:|-------:|---------:|
| (0.0, 0.05] | 2569 |  0.034 |    0.032 |
| (0.05, 0.1] | 3191 |  0.072 |    0.073 |
| (0.1, 0.15] | 1761 |  0.123 |    0.131 |
| (0.15, 0.2] | 1266 |  0.174 |    0.175 |
| (0.2, 0.25] |  967 |  0.224 |    0.245 |
| (0.25, 0.3] |  802 |  0.274 |    0.267 |
| (0.3, 0.35] |  605 |  0.325 |    0.309 |
| (0.35, 0.4] |  501 |  0.375 |    0.363 |
| (0.4, 0.5]  |  653 |  0.445 |    0.389 |
| (0.5, 0.6]  |  337 |  0.543 |    0.504 |
| (0.6, 1.0]  |  168 |  0.647 |    0.655 |

## By position
| model   |    n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:--------|-----:|-----------:|--------:|-------:|------------:|--------------:|
| QB      | 1295 |     0.33   |  0.0961 | 0.7146 |      0.1129 |        0.1158 |
| RB      | 3141 |     0.4458 |  0.1453 | 0.7853 |      0.2373 |        0.2308 |
| TE      | 3297 |     0.3235 |  0.096  | 0.7556 |      0.1179 |        0.1204 |
| WR      | 5087 |     0.4047 |  0.1264 | 0.7308 |      0.1724 |        0.1669 |

## Top features (gain)
|                     |   gain |
|:--------------------|-------:|
| lam_struct          |  51535 |
| yds_e3              |  37811 |
| p_struct            |  20731 |
| offense_pct_lag1    |   6032 |
| xtd_e10             |   2849 |
| pos_group_share_sum |   2806 |
| mx_tgt_x_ypt        |   2703 |
| mx_cr_allowed       |   2555 |
| draft_number        |   2488 |
| split_is_indoor     |   2452 |
| snap_trend          |   2336 |
| sh_xtd_lag1         |   2314 |
| short_tgt_e3        |   2280 |
| exp_time_on_field   |   2038 |
| split_wx_bad        |   1972 |
| team_td_sd          |   1934 |
| mx_rush_x_lane      |   1883 |
| age                 |   1882 |
| targets_e3          |   1841 |
| split_is_turf       |   1796 |
| mx_ypt_allowed      |   1786 |
| td_e3               |   1772 |
| lam_team_pass       |   1520 |
| sh_ez_tgt_e3        |   1502 |
| sh_carries_lag1     |   1491 |

Team TD residual same-game correlation: 0.150

## Factor report card (out-of-sample log-loss change; positive = factor helps)
Base model log loss 0.3862 -> full model 0.3863

| factor_group         |   n_features |   gain_when_added_to_base |   loss_when_removed_from_full |
|:---------------------|-------------:|--------------------------:|------------------------------:|
| stadium_weather      |            8 |                   0.00034 |                      -2e-05   |
| game_time            |            4 |                  -2e-05   |                      -0.00023 |
| travel_rest          |            7 |                  -0.00021 |                      -0.0003  |
| player_splits        |           10 |                   0.00025 |                      -0.00044 |
| def_injuries         |            5 |                   0.00026 |                       0.00014 |
| own_ol_injuries      |            1 |                   0.0001  |                      -0.00024 |
| def_scheme_dc        |           17 |                  -0.0005  |                      -6e-05   |
| off_playcalling_oc   |           25 |                  -0.00025 |                      -0.00025 |
| unit_matchups        |           23 |                  -7e-05   |                      -0.00025 |
| defender_personnel   |           15 |                  -0.00016 |                      -0.00033 |
| tempo_penalty        |           25 |                  -0.00019 |                      -0.00033 |
| team_scenario        |            6 |                  -0.00096 |                      -0.00069 |
| rz_recency           |            9 |                   7e-05   |                      -0.0004  |
| role_freshness       |            4 |                  -0.00045 |                      -0.00019 |
| player_route_profile |            7 |                  -0.0003  |                      -0.0002  |

## Leg correlations (Gaussian copula rho)
|            |    rho |
|:-----------|-------:|
| OPP        |  0.03  |
| TM:default | -0.04  |
| TM:QB-QB   |  0.001 |
| TM:QB-RB   | -0.006 |
| TM:QB-TE   | -0.092 |
| TM:QB-WR   | -0.017 |
| TM:RB-RB   | -0.066 |
| TM:RB-TE   | -0.024 |
| TM:RB-WR   | -0.049 |
| TM:TE-TE   |  0.011 |
| TM:TE-WR   | -0.049 |
| TM:WR-WR   | -0.023 |