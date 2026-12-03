# Báo Cáo Milestone 3 — Empirical Validation & Calibration (Pre-Observation Ready)

- **Branch**: `phat-trien/thane-intelligence-engine` (PR `#2`: `https://github.com/Minhlike/item_build/pull/2`, chưa merge)
- **Checkpoints bảo toàn**: Milestone 1 (`9bac8c6374edc6e58d645bcac004e54ce6ac84a2`), Milestone 2 (`129ff00c6e0537581bffbcd816acf3ccbbafc254`), `models/pilot_v1/`, `models/pilot_v2/`, và toàn bộ `knowledge/` (`880` files, `changed: 0`, `removed: 0`).
- **Trạng thái hiệu chỉnh thực tế**: `calibration_pending` — **chưa tuyên bố Simulator đã hiệu chỉnh thực tế** vì đang chờ dữ liệu Đấu Tập từ chủ dự án và tập holdout mù từ giáo sư.

## 1. Khắc phục Dataset D Validator & Đơn giản hóa thu thập
- Nâng cấp [dataset_d.py](file:///d:/item_build/src/item_build/engine/dataset_d.py) và [schema.json](file:///d:/item_build/evaluations/dataset_d/schema.json):
  - Khóa cứng `D-01..D-12` thuộc `calibration` và `D-13..D-18` thuộc `validation`.
  - Bắt buộc đúng `patch_id` (`vn-2026-11-26`), hỗ trợ nhiều điều kiện (`condition_id`) và nhiều lần đo lặp (`repeat_index`).
  - Lưu chỉ số định lượng dạng số có kiểu (`measurements: dict[str, float]`), kiểm tra trường bắt buộc theo từng mã phép thử, chặn placeholder (`PENDING_SCREENSHOT`, `PENDING_USER_OBSERVATION`) và chặn giá trị phi vật lý (`hp_after > max_hp`, `heal_with_ra > heal_without_ra`, `ooc_tick_hp <= in_combat_tick_hp`, `observed_damage > raw_damage`, `displayed_cdr_ratio > 0.50`).
  - Phân biệt rõ `ready_for_calibration` (đủ cả 12 mã `D-01..D-12`) và `ready_for_empirical_acceptance` (đủ cả 12 calibration + 6 validation).
- Thêm **CSV -> JSONL importer** (`uv run item-build import-dataset-d evaluations/dataset_d/observations_form.csv --out .local/dataset_d.jsonl`) kèm biểu mẫu [observations_form.csv](file:///d:/item_build/evaluations/dataset_d/observations_form.csv) và hướng dẫn thực hành sắp xếp theo ROI tại [protocol.md](file:///d:/item_build/evaluations/dataset_d/protocol.md) (kiểm toán tính khả thi 1 người chơi trong Đấu Tập; cho phép gửi ảnh chụp/video thay cho nhập tay).

## 2. Chủ động đối chiếu nguồn ngoài & Thứ tự xuyên giáp AoV
- Kết quả tra cứu 6 nhóm tham số ưu tiên được lưu tại [m3-external-knowledge-audit.md](file:///d:/item_build/reports/m3-external-knowledge-audit.md) (giữ nguyên nhãn `UNVERIFIED` / `community_candidate_prior` cho dữ kiện chưa có chứng cứ từ client VN):
  1. Cập nhật prior chỉ số gốc Thane theo tài liệu AoV cộng đồng (`3535 + 380*(lvl-1)` HP, `123 + 26.5*(lvl-1)` Giáp, `50 + 8.5*(lvl-1)` Giáp phép; prior M2 trước đó ước tính GP cấp 15 cao hơn `+50`).
  2. Cập nhật `_effective_defense()` trong [simulator.py](file:///d:/item_build/src/item_build/engine/simulator.py) sang đúng **thứ tự xuyên giáp AoV** (`% Giảm giáp -> Giảm giáp cố định -> Xuyên giáp cố định -> % Xuyên giáp`, tham số `pen_order="aov_flat_then_pct"`).

## 3. Pipeline hiệu chỉnh & cơ chế Rollback ([calibration.py](file:///d:/item_build/src/item_build/engine/calibration.py))
- Lệnh `uv run item-build calibrate <dataset_d.jsonl>` chỉ fit các tham số vật lý ít bậc tự do (`base_hp/armor/mr`, `hp/armor/mr_per_lvl`, `armor_k in [450, 750]`, `troy_shield_scale in [0.70, 1.30]`, `ktq_price_override`, `ktq_shield_scale in [0.70, 1.30]`) trên riêng tập `D-01..D-12`.
- Tự động phát hiện tham số `underdetermined` (ví dụ < 2 mốc cấp hoặc < 2 mốc giáp), đo MAE/MAPE trước–sau trên từng cơ chế, đánh giá độc lập trên `D-13..D-18`, và **tự động rollback** (`rollback_to_baseline`) nếu MAE trên tập validation tăng hoặc phát sinh vi phạm ràng buộc.
- Đã kiểm thử pipeline bằng fixture tổng hợp gắn nhãn rõ ràng (`fixture_only_not_real_calibration: true`).

## 4. Công cụ đối chứng mù độc lập với ChatGPT ([blind_eval.py](file:///d:/item_build/src/item_build/engine/blind_eval.py))
- Phân loại lại `evaluations/independent_benchmark_v1.json` thành **development benchmark** (`development_benchmark_v1_do_not_use_for_final_blind_eval`).
- Sửa rubric tại [blind_chatgpt_protocol.md](file:///d:/item_build/evaluations/blind_chatgpt_protocol.md): Cổng bắt buộc `PASS`/`FAIL` (`FAIL` khóa điểm về `0/10`) + 5 tiêu chí × 0–2 điểm = tối đa `10` điểm/ca.
- Cung cấp mẫu [holdout_template.json](file:///d:/item_build/evaluations/holdout_template.json) và 3 lệnh CLI (`blind-export`, `blind-prepare`, `blind-score`) tính `Win/Tie/Loss`, chênh lệch điểm, **95% bootstrap CI**, và tỷ lệ vi phạm ràng buộc.

## 5. Kiểm định & Hiệu năng
- `uv run item-build validate`: `880` files, `changed: 0`, `removed: 0`.
- `uv run ruff check src tests`: `All checks passed!`.
- `uv run pytest -q`: **`67 passed`** (46 gốc + 9 M1 + 7 M2 + 5 M3).
- Warm inference `PureOptimizer` (`99` lượt trên 33 đội hình): `p50 = 514.71 ms`, **`p95 = 742.48 ms`**, `p99 = 821.81 ms` (đo song song lúc chạy test nền, vẫn `< 1.000 ms`).

## 6. Thao tác tối thiểu cần chủ dự án thực hiện tiếp
1. **Trong Đấu Tập (~5 phút cho Nhóm 1 ưu tiên cao nhất)**: Thực hiện `D-01` (chụp bảng chỉ số cấp 1 & 15), `D-08` (giá shop & khiên Khiên Thánh Quang), `D-03` (lá chắn & OOC Troy), `D-11` (sát thương trụ ở 2 mức giáp), `D-02`, `D-04`, `D-07`, `D-12` — gửi ảnh/clip hoặc điền [observations_form.csv](file:///d:/item_build/evaluations/dataset_d/observations_form.csv).
2. **Kiểm định mù ChatGPT**: Giáo sư cung cấp tập holdout mới theo [holdout_template.json](file:///d:/item_build/evaluations/holdout_template.json) và file câu trả lời ChatGPT cùng bản vá `vn-2026-11-26` để chạy `blind-export` -> `blind-prepare` -> `blind-score`.
