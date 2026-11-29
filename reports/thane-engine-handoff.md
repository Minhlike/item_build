# Handoff — Thane Intelligence Engine

- **Phase hiện tại**: Hoàn thành **Milestone 2 (Scientific Calibration & Decision Reliability)** trong phạm vi có thể thực hiện độc lập; sẵn sàng bàn giao cho chủ dự án thực hiện Dataset D (Đấu Tập) và đối chứng mù ChatGPT.
- **Branch**: `phat-trien/thane-intelligence-engine`
- **PR**: `https://github.com/Minhlike/item_build/pull/2` (base: `phat-trien/kho-tri-thuc`, chưa merge)
- **Milestone 1 Checkpoint**: `9bac8c6374edc6e58d645bcac004e54ce6ac84a2` (bảo toàn nguyên vẹn cùng `models/pilot_v1/`, `reports/ml_pilot_report.json`, `reports/engine-benchmark.json`).

## Đã hoàn thành trong Milestone 2
1. **P0 Optimizer & Metric Audits**: Sửa lỗi `regret_gap` âm bằng `reference_envelope` + `compare_optimizer_vs_exhaustive()`, chuẩn hóa `pairwise_metrics()` (`strict`, `tie_half`, `decided_only`), bổ sung `audit_split_leakage()` phát hiện và loại bỏ rò rỉ tập con ở `pilot_v2`.
2. **P0 Multi-State Shield Calibration**: Xóa sát thương nền giả (`s_magic == 0` -> `0` magic damage), bổ sung `ShieldStateConfig` và 5 kịch bản đa trạng thái (`clean_burst`, `poke_into_engage`, `multi_wave_skirmish`, `sustained_dps`, `peel_counter_engage`), mở khóa `Ma nhãn` và `Hồi huyết` trong `_candidate_supports()`.
3. **P1 Sensitivity, Dataset D & Independent Benchmark**: Tạo `evaluations/independent_benchmark_v1.json` (33 ca / 11 nhóm), `evaluations/dataset_d/` (18 phép thử `calibration_pending`), `evaluations/blind_chatgpt_protocol.md`, `reports/m2-sensitivity.json`, `reports/m2-benchmark.json`, `reports/ml_pilot_v2_report.json`, và `models/pilot_v2/` (chỉ LightGBM + CatBoost; PyTorch MLP đã tạm dừng).

## Công việc tiếp theo (cần chủ dự án thực hiện)
1. Thực hiện 18 phép thử trong `evaluations/dataset_d/protocol.md` ở Đấu Tập, điền JSONL và kiểm tra bằng `uv run item-build validate-dataset-d <file.jsonl>`.
2. Chạy đối chứng mù 15–20 ca từ `evaluations/independent_benchmark_v1.json` với ChatGPT Cloud theo `evaluations/blind_chatgpt_protocol.md`.
3. Hiệu chỉnh `SimAssumptions` bằng 12 ca `calibration` và kiểm định trên 6 ca `validation` của Dataset D.
