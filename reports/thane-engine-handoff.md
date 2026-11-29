# Handoff — Thane Intelligence Engine

- **Phase hiện tại**: Hoàn thành **Milestone 3 (Empirical Validation & Calibration Tooling)**; đang chờ dữ liệu quan sát Đấu Tập (Dataset D) và bộ holdout mù mới từ giáo sư.
- **Branch**: `phat-trien/thane-intelligence-engine`
- **PR**: `https://github.com/Minhlike/item_build/pull/2` (base: `phat-trien/kho-tri-thuc`, chưa merge)
- **Checkpoints bảo toàn**: Milestone 1 (`9bac8c6374edc6e58d645bcac004e54ce6ac84a2`), Milestone 2 (`129ff00c6e0537581bffbcd816acf3ccbbafc254`), `models/pilot_v1/`, `models/pilot_v2/`.

## Đã hoàn thành trong Milestone 3
1. Siết chặt `dataset_d.py` (đúng D-01..D-18 & split, đúng `patch_id`, trường định lượng `measurements`, kiểm tra vật lý & bằng chứng, hỗ trợ đa điều kiện/lặp) + CSV importer (`import-dataset-d`) + hướng dẫn ROI trong `evaluations/dataset_d/protocol.md`.
2. Kiểm toán 6 nhóm tham số ngoài (`reports/m3-external-knowledge-audit.md`) và sửa đúng thứ tự xuyên giáp AoV (`aov_flat_then_pct`) + prior cộng đồng cho chỉ số gốc Thane.
3. Triển khai `calibration.py` (`calibrate`: fit trên D-01..D-12, phát hiện underdetermined, đánh giá riêng D-13..D-18, tự động rollback nếu MAE validation tăng).
4. Reclassify 33 đội hình thành development benchmark; hoàn thiện `blind_eval.py` (`blind-export`, `blind-prepare`, `blind-score` với rubric 10 điểm + Pass/Fail gate + bootstrap 95% CI).
5. `validate` (`880` files, 0 drift), `ruff` (0 lỗi), `pytest` (`67 passed`), warm p95 `742.48 ms < 1s`.

## Bước tiếp theo (chờ chủ dự án & giáo sư)
1. Chủ dự án đo tối thiểu 8 phép thử Nhóm 1 trong Đấu Tập (~5 phút) bằng ảnh chụp/video hoặc `observations_form.csv`.
2. Giáo sư cấp bộ holdout mới theo `evaluations/holdout_template.json` và đầu ra ChatGPT để chấm mù.
