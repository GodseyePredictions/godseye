# ATTD backtest (out-of-sample: 2025,2026)

## Model comparison
| model                            |     n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:---------------------------------|------:|-----------:|--------:|-------:|------------:|--------------:|
| baseline: position avg           | 11649 |     0.4424 |  0.1363 | 0.5798 |      0.1633 |        0.1653 |
| baseline: player rolling TD rate | 11649 |     0.4406 |  0.1254 | 0.7266 |      0.1661 |        0.1653 |
| structural (team x share)        | 11649 |     0.3981 |  0.1208 | 0.7521 |      0.1655 |        0.1653 |
| FINAL (structural + GBM)         | 11649 |     0.3858 |  0.1197 | 0.7615 |      0.1669 |        0.1653 |

## Calibration (final model)
| bin         |    n |   pred |   actual |
|:------------|-----:|-------:|---------:|
| (0.0, 0.05] | 2305 |  0.034 |    0.032 |
| (0.05, 0.1] | 2939 |  0.072 |    0.075 |
| (0.1, 0.15] | 1647 |  0.123 |    0.124 |
| (0.15, 0.2] | 1150 |  0.174 |    0.187 |
| (0.2, 0.25] |  904 |  0.224 |    0.237 |
| (0.25, 0.3] |  704 |  0.275 |    0.273 |
| (0.3, 0.35] |  554 |  0.323 |    0.31  |
| (0.35, 0.4] |  436 |  0.375 |    0.376 |
| (0.4, 0.5]  |  547 |  0.444 |    0.375 |
| (0.5, 0.6]  |  305 |  0.543 |    0.528 |
| (0.6, 1.0]  |  158 |  0.652 |    0.665 |

## By position
| model   |    n |   log_loss |   brier |    auc |   mean_pred |   actual_rate |
|:--------|-----:|-----------:|--------:|-------:|------------:|--------------:|
| QB      | 1181 |     0.3236 |  0.0938 | 0.7158 |      0.1144 |        0.1135 |
| RB      | 2856 |     0.4435 |  0.144  | 0.7878 |      0.235  |        0.2304 |
| TE      | 2992 |     0.3279 |  0.0974 | 0.7566 |      0.1174 |        0.1237 |
| WR      | 4620 |     0.4035 |  0.1257 | 0.7277 |      0.1704 |        0.1652 |

## Top features (gain)
|                     |   gain |
|:--------------------|-------:|
| lam_struct          |  55972 |
| yds_e3              |  33866 |
| p_struct            |  22208 |
| offense_pct_lag1    |   6617 |
| xtd_e10             |   2796 |
| pos_group_share_sum |   2664 |
| sh_xtd_lag1         |   2619 |
| draft_number        |   2463 |
| short_tgt_e3        |   2459 |
| mx_cr_allowed       |   2444 |
| mx_tgt_x_ypt        |   2428 |
| split_is_indoor     |   2306 |
| snap_trend          |   2204 |
| lam_team_pass       |   2093 |
| split_wx_bad        |   1930 |
| targets_e3          |   1911 |
| split_is_turf       |   1884 |
| mx_ypt_allowed      |   1862 |
| age                 |   1770 |
| team_td_sd          |   1732 |
| td_e3               |   1697 |
| exp_time_on_field   |   1694 |
| sh_carries_lag1     |   1603 |
| exp_snaps           |   1580 |
| lam_team_rush       |   1508 |

Team TD residual same-game correlation: 0.175

## Factor report card (out-of-sample log-loss change; positive = factor helps)
Base model log loss 0.3852 -> full model 0.3858

| factor_group         |   n_features |   gain_when_added_to_base |   loss_when_removed_from_full |
|:---------------------|-------------:|--------------------------:|------------------------------:|
| stadium_weather      |            8 |                   0.00026 |                       0.00017 |
| game_time            |            4 |                  -0.0001  |                       8e-05   |
| travel_rest          |            7 |                  -0.00022 |                      -8e-05   |
| player_splits        |           10 |                  -0.00061 |                       0.00038 |
| def_injuries         |            5 |                  -0.0001  |                       0.00015 |
| own_ol_injuries      |            1 |                  -0.00056 |                      -2e-05   |
| def_scheme_dc        |           17 |                  -0.00032 |                       0.00029 |
| off_playcalling_oc   |           25 |                  -0.00023 |                       0.00027 |
| unit_matchups        |           23 |                  -0.00059 |                      -0.00021 |
| defender_personnel   |           15 |                  -0.00053 |                      -0.0003  |
| tempo_penalty        |           25 |                  -0.00103 |                      -0.0003  |
| team_scenario        |            6 |                  -0.00059 |                      -0.00013 |
| rz_recency           |            9 |                  -0.00028 |                      -0.00024 |
| role_freshness       |            4 |                  -0.00038 |                      -0.00026 |
| player_route_profile |            7 |                  -0.00034 |                       0.00017 |

## Leg correlations (Gaussian copula rho)
|            |    rho |
|:-----------|-------:|
| OPP        |  0.03  |
| TM:default | -0.04  |
| TM:QB-QB   | -0.011 |
| TM:QB-RB   | -0.013 |
| TM:QB-TE   | -0.085 |
| TM:QB-WR   | -0.017 |
| TM:RB-RB   | -0.09  |
| TM:RB-TE   | -0.032 |
| TM:RB-WR   | -0.049 |
| TM:TE-TE   | -0.012 |
| TM:TE-WR   | -0.049 |
| TM:WR-WR   | -0.04  |