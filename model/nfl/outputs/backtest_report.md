# ATTD backtest (out-of-sample: 2025,2026)

## Model comparison
| model                            |     n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:---------------------------------|------:|-----------:|--------:|-------:|------------:|--------------:|
| baseline: position avg           | 12033 |     0.4428 |  0.1364 | 0.5804 |      0.1633 |        0.1655 |
| baseline: player rolling TD rate | 12033 |     0.4408 |  0.1255 | 0.7267 |      0.1657 |        0.1655 |
| structural (team x share)        | 12033 |     0.4002 |  0.1217 | 0.7496 |      0.1666 |        0.1655 |
| FINAL (structural + GBM)         | 12033 |     0.3876 |  0.1204 | 0.7597 |      0.1681 |        0.1655 |

## Calibration (final model)
| bin         |    n |   pred |   actual |
|:------------|-----:|-------:|---------:|
| (0.0, 0.05] | 2391 |  0.034 |    0.034 |
| (0.05, 0.1] | 3011 |  0.072 |    0.073 |
| (0.1, 0.15] | 1683 |  0.123 |    0.129 |
| (0.15, 0.2] | 1175 |  0.174 |    0.18  |
| (0.2, 0.25] |  903 |  0.224 |    0.25  |
| (0.25, 0.3] |  761 |  0.275 |    0.264 |
| (0.3, 0.35] |  566 |  0.324 |    0.329 |
| (0.35, 0.4] |  477 |  0.375 |    0.34  |
| (0.4, 0.5]  |  597 |  0.446 |    0.38  |
| (0.5, 0.6]  |  308 |  0.544 |    0.503 |
| (0.6, 1.0]  |  161 |  0.644 |    0.658 |

## By position
| model   |    n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:--------|-----:|-----------:|--------:|-------:|------------:|--------------:|
| QB      | 1215 |     0.3271 |  0.095  | 0.7178 |      0.1138 |        0.1152 |
| RB      | 2948 |     0.4475 |  0.1458 | 0.7836 |      0.2372 |        0.2307 |
| TE      | 3092 |     0.3272 |  0.0972 | 0.7541 |      0.1181 |        0.1226 |
| WR      | 4778 |     0.4051 |  0.1263 | 0.7268 |      0.1716 |        0.166  |

## Top features (gain)
|                     |   gain |
|:--------------------|-------:|
| lam_struct          |  50490 |
| yds_e3              |  38680 |
| p_struct            |  20593 |
| offense_pct_lag1    |   5999 |
| xtd_e10             |   2784 |
| pos_group_share_sum |   2755 |
| mx_tgt_x_ypt        |   2675 |
| split_is_indoor     |   2407 |
| draft_number        |   2391 |
| exp_time_on_field   |   2345 |
| short_tgt_e3        |   2334 |
| mx_cr_allowed       |   2310 |
| snap_trend          |   2263 |
| sh_xtd_lag1         |   2173 |
| split_wx_bad        |   2069 |
| targets_e3          |   2027 |
| td_e3               |   1930 |
| team_td_sd          |   1905 |
| mx_ypt_allowed      |   1837 |
| mx_rush_x_lane      |   1835 |
| age                 |   1831 |
| split_is_turf       |   1802 |
| sh_carries_lag1     |   1681 |
| carries_e3          |   1475 |
| career_xtd_pg       |   1431 |

Team TD residual same-game correlation: 0.150

## Factor report card (out-of-sample log-loss change; positive = factor helps)
Base model log loss 0.3875 -> full model 0.3876

| factor_group         |   n_features |   gain_when_added_to_base |   loss_when_removed_from_full |
|:---------------------|-------------:|--------------------------:|------------------------------:|
| stadium_weather      |            8 |                   0.00036 |                      -0.0001  |
| game_time            |            4 |                  -0.00021 |                      -0.00016 |
| travel_rest          |            7 |                  -6e-05   |                      -0.00015 |
| player_splits        |           10 |                  -0.00033 |                      -0.00039 |
| def_injuries         |            5 |                  -5e-05   |                       8e-05   |
| own_ol_injuries      |            1 |                  -2e-05   |                      -0.00027 |
| def_scheme_dc        |           17 |                  -0.00042 |                      -0.0003  |
| off_playcalling_oc   |           25 |                  -0.00013 |                      -0.00018 |
| unit_matchups        |           23 |                  -4e-05   |                      -0.0001  |
| defender_personnel   |           15 |                   7e-05   |                      -0.00037 |
| tempo_penalty        |           25 |                  -0.00026 |                      -0.00048 |
| team_scenario        |            6 |                  -0.00102 |                      -0.0005  |
| rz_recency           |            9 |                   7e-05   |                      -0.00015 |
| role_freshness       |            4 |                  -0.00042 |                      -0.00027 |
| player_route_profile |            7 |                  -0.00034 |                      -7e-05   |

## Leg correlations (Gaussian copula rho)
|            |    rho |
|:-----------|-------:|
| OPP        |  0.03  |
| TM:default | -0.04  |
| TM:QB-QB   | -0.005 |
| TM:QB-RB   | -0.006 |
| TM:QB-TE   | -0.085 |
| TM:QB-WR   | -0.002 |
| TM:RB-RB   | -0.084 |
| TM:RB-TE   | -0.024 |
| TM:RB-WR   | -0.04  |
| TM:TE-TE   | -0.001 |
| TM:TE-WR   | -0.049 |
| TM:WR-WR   | -0.032 |