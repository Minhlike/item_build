# THANE INTELLIGENCE ENGINE V4 — FINAL SCIENTIFIC CALIBRATION

- **Diagnostic suite**: 24 cases (**0 overlap** with 33 M8 holdout cases).
- **Real Git Baselines**: V2 Frozen (`5ccf526`), V3.1 (`30a92ea`).
- **Fast Draft vs Full Explain Parity**: **24/24** exact primary decision matches.

## 1. Search Budget Calibration (Unified Simulator & Objective vs Expanded Ref)

| Config | Mean Regret vs Ref | Max Regret vs Ref | Pareto Dom Rate | Opp Cost | Exact Match | Adaptive Triggers | Fast p95 (ms) | Explain p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `32_4_fixed` | 0.01035 | 0.04739 | 0.2083 | 0.00328 | 15/24 | 0/24 | 342.83 | 411.46 |
| `52_6_fixed` | 0.00540 | 0.04225 | 0.0417 | 0.00086 | 19/24 | 0/24 | 374.98 | 417.81 |
| `80_8_fixed` | 0.00301 | 0.02294 | 0.0417 | 0.00044 | 21/24 | 0/24 | 392.25 | 401.8 |
| `adaptive_44_6` | 0.00301 | 0.02294 | 0.0417 | 0.00044 | 21/24 | 21/24 | 395.1 | 424.58 |
| `adaptive_52_6` | 0.00301 | 0.02294 | 0.0417 | 0.00044 | 21/24 | 14/24 | 427.38 | 442.19 |
| `expanded_reference_pool` | 0.00000 | 0.00000 | 0.0000 | 0.00000 | 24/24 | — | — | 534.05 |

## 2. Real Git Baselines & Behavioral Ablation

| System | Legal Items | Rune MS (10%/4%/0%) | Mean V4 Utility | Slot4 Surv | Mobility | Dual Sustain Ra | Shield Guard | Suppression Guard | p95 (ms) |
|---|---|---|---:|---:|---:|---|---|---|---|
| `git_v2_frozen_5ccf526` | 24/24 | 0/2/22 | 0.77745 | 0.7220 | 0.7277 | 5/5 | 2/2 | 1/1 | 392.61 |
| `git_v3_1_30a92ea` | 24/24 | 0/0/24 | 0.78698 | 0.7243 | 0.7341 | 5/5 | 2/2 | 1/1 | 430.94 |
| `v4_minus_synergy` | 24/24 | 18/6/0 | 0.79024 | 0.7071 | 0.9057 | 5/5 | 2/2 | 1/1 | 372.91 |
| `v4_minus_v4_sim` | 24/24 | 5/19/0 | 0.79415 | 0.7174 | 0.8408 | 5/5 | 2/2 | 1/1 | 354.18 |
| `v4_minus_mobility` | 24/24 | 0/24/0 | 0.79495 | 0.7221 | 0.8034 | 5/5 | 2/2 | 1/1 | 471.07 |
| `v4_minus_adaptive_search` | 24/24 | 10/14/0 | 0.79279 | 0.7163 | 0.8632 | 5/5 | 2/2 | 1/1 | 394.67 |
| `v4_final_fast_draft` | 24/24 | 7/17/0 | 0.79374 | 0.7165 | 0.8504 | 5/5 | 2/2 | 1/1 | 448.2 |
| `v4_final_full_explain` | 24/24 | 7/17/0 | 0.79374 | 0.7165 | 0.8504 | 5/5 | 2/2 | 1/1 | 507.97 |
