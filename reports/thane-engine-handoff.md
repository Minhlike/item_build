# Handoff — Thane Intelligence Engine

- **Phase hiện tại**: Hoàn thành **Milestone 3.1 (Final Scientific Verification & Experiment Freeze)**; hệ thống đã đóng băng để thu thập dữ liệu thực nghiệm Dataset D và chấm mù trên holdout mới.
- **Branch**: `phat-trien/thane-intelligence-engine`
- **PR**: `https://github.com/Minhlike/item_build/pull/2` (base: `phat-trien/kho-tri-thuc`, giữ nguyên chưa merge)
- **Checkpoints bảo toàn**: Milestone 1 (`9bac8c6374edc6e58d645bcac004e54ce6ac84a2`), Milestone 2 (`129ff00c6e0537581bffbcd816acf3ccbbafc254`), Milestone 3 (`6ce10bec5c841c0d480cd8b102f5470f71670175`), `models/pilot_v1/`, `models/pilot_v2/`.

## Đã hoàn thành trong Milestone 3.1
1. **Loại bỏ confirmation bias (`dataset_d.py`)**: Giữ lại và gắn cờ `hypothesis_refutations` cho các quan sát hợp lệ bác bỏ giả thuyết (`D-05`, `D-06`, `D-07`, `D-11`, `D-12`, `D-15`); tách riêng `suspected_confounders`; chặn `NaN`/`Infinity`; bắt buộc đủ điều kiện/cấp độ/trang bị trên phép thử đa điều kiện.
2. **Sửa calibration pipeline (`simulator.py`, `calibration.py`)**: Sửa công thức Khiên Thánh Quang (`+ 4% max_hp` và `+50%` khi đứng một mình); bỏ proxy cho `D-13`/`D-18` và dùng `simulate_timeline` (hoặc ghi rõ `not_evaluable`); tách sai số theo đơn vị & chỉ tổng hợp bằng `mean_normalized_error`; gắn `pen_order` là giả thuyết chưa xác minh; áp dụng state machine (`calibration_pending` / `partial_calibration_fitted` / `validation_pending` / `empirically_validated` / `rollback`) và hỗ trợ khớp từng cơ chế không thăng cấp.
3. **Siết chặt blind evaluation (`blind_eval.py`)**: Kiểm tra `knowledge_sha`, `holdout_id`, ngữ cảnh đầu vào đầy đủ, trùng/thiếu/thừa `case_id`, hợp lệ ngọc/phù hiệu/phép & trần CDR (`validate_build`), bảo toàn `explanation` & `uncertainty_notes` trong gói mù, từ chối tổng hợp khi thiếu điểm và ghi `audit_overrides` khi đổi cổng ràng buộc.
4. **Đóng băng thí nghiệm**: Hướng dẫn duy nhất `START_HERE_DATASET_D.md` (ảnh/video-first, phân tách Đấu Tập 1 người và Đấu Tùy Chọn 2 người, không ước lượng thời gian vô căn cứ) + `reports/experiment-freeze-manifest.json` (`71 passed`, `ruff` 0 lỗi, `validate` 880 tệp 0 drift, warm p95 `361.97 ms`).

## Bước tiếp theo (dừng phát triển, chờ dữ liệu & chấm mù)
1. Chủ dự án chụp ảnh/quay video theo `START_HERE_DATASET_D.md`.
2. Giáo sư giám sát cấp bộ holdout mới (theo `evaluations/holdout_template.json`) và đầu ra đối chứng để chạy quy trình mù.
