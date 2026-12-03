# THANE INTELLIGENCE ENGINE V4 — ABLATION & READINESS REPORT

- **Diagnostic suite**: 24 cases (verified **0 overlap** with 33 M8 holdout cases).
- **Cold first call**: `249.58 ms`

## 1. Ablation Results

| Variant | Contract Pass | Verifier | Rune Groups (10% / 4% / 0%) | Spells | Mean Mobility | Warm p50 (ms) | Warm p95 (ms) |
|---|---:|---:|---|---|---:|---:|---:|
| `1_v3_1_baseline` | 70/70 (100.0%) | 24/24 | 0 / 24 / 0 | toc-bien:24 | 0.5000 | 188.67 | 212.99 |
| `2_plus_synergy` | 70/70 (100.0%) | 24/24 | 0 / 24 / 0 | suy-nhuoc:9, toc-bien:15 | 0.5000 | 186.85 | 216.25 |
| `3_plus_v4_sim` | 70/70 (100.0%) | 24/24 | 0 / 24 / 0 | suy-nhuoc:9, toc-bien:15 | 0.5000 | 204.17 | 234.07 |
| `4_plus_mobility` | 70/70 (100.0%) | 24/24 | 14 / 10 / 0 | suy-nhuoc:9, toc-bien:15 | 0.8636 | 200.12 | 235.08 |
| `5_v4_no_joint_opt` | 68/70 (97.1%) | 24/24 | 0 / 24 / 0 | toc-bien:24 | 0.7989 | 172.4 | 191.94 |
| `6_v4_full_explain` | 70/70 (100.0%) | 24/24 | 14 / 10 / 0 | suy-nhuoc:9, toc-bien:15 | 0.8636 | 219.53 | 238.42 |
| `7_v4_fast_draft` | 70/70 (100.0%) | 24/24 | 14 / 10 / 0 | suy-nhuoc:9, toc-bien:15 | 0.0000 | 199.0 | 230.03 |

## 2. Search-Budget Sensitivity

| Config | Item Agreement vs Default | Rune Group Agreement | Warm p95 (ms) |
|---|---|---|---|
| `budget_low_32_4` | 19/24 | 23/24 | 200.16 |
| `budget_default_52_6` | 24/24 | 24/24 | 221.79 |
| `budget_high_80_8` | 15/24 | 20/24 | 251.5 |

## 3. Controlled ML Audit (Section 10)

- `enabled_in_v4_default`: **False**
- Các mô hình PilotMLRanker trong ml_pipeline.py hiện được huấn luyện bằng nhãn tổng hợp từ simulator cũ (evaluate_build/regret), chưa có tập nhãn thắng/thua độc lập hoặc nhãn chuẩn từ giám khảo cho ngọc/phù hiệu/chiến thuật. Do đó giữ ML ở trạng thái tắt trong cấu hình V4 mặc định để tránh đánh giá vòng tròn và rò rỉ dữ liệu.

## 4. V4 Pre-Freeze & EXE Release Gate

- KHÔNG ghi đè Thane Intelligence Engine.exe cho tới khi giáo sư phê duyệt kết quả holdout mới và đóng băng V4.
