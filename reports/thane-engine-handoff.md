# Handoff — Thane Intelligence Engine

- **Phase hiện tại**: Hoàn thành Phase 0 (Audit), Phase 1 (Vertical Slice CLI), Phase 2 (Event-driven Surrogate Simulator & Pareto/Minimax Regret Optimizer), Phase 3 (ML Pilot trên Dataset A+C), Phase 4 (Structured Tactical Engine), và Phase 5 sơ khởi (Windows Tkinter Desktop GUI + Benchmark).
- **Branch**: `phat-trien/thane-intelligence-engine` (tách từ `phat-trien/kho-tri-thuc` @ `a4544ae`).
- **Kho tri thức gốc**: Không sửa đổi `knowledge/`, `packs/`, `sources/` (`uv run item-build validate`: `880` files, `changed: 0`, `removed: 0`).

## Đã hoàn thành

1. **Core Hybrid Engine (`src/item_build/engine/`)**:
   - `knowledge.py`: Adapter đơn nguồn sự thật qua `Repository`, giữ nhãn `LIVE_VN` / `official_undated_or_unresolved` / `community_or_unverified` / `conflict` / `unknown` (không quy `unknown` về 0).
   - `constraints.py`: Kiểm tra 100% hard constraints (6 món, trợ thủ cấp 3, giày cấp 2, cấm Giáp thống khổ, cấm kích hoạt thủ công ngoài trợ thủ, cấm Gaia + Troy đồng thời, trần CDR 40%, không trùng `unique_group`, ngọc 10+10+10 cấp III, phù hiệu 1 chính + 2 phụ).
   - `threat.py`: Bộ mã hóa 26 trục mối đe dọa bất biến với hoán vị thứ tự tướng + 7 chỉ số tương tác đội hình (`heal_amp_synergy`, `cc_burst_synergy`, `split_dive_pressure`, `magic_adc_shift`, `stealth_ambush_pressure`, `shield_without_heal_ratio`, `matched_team_threats_count`).
   - `simulator.py`: Bộ mô phỏng sự kiện rời rạc (`simplified_surrogate_uncalibrated`), đánh giá 3 mốc vàng (`slot_3`, `slot_4`, `slot_6`) qua 3 kịch bản (`burst_combo`, `sustained_dps`, `poke_disengage`) và 3 chế độ nhạy (`nominal`, `high_pen`, `low_uptime`).
   - `optimizer.py`: `RuleBasedBaseline`, `ThaneBuildOptimizer` (Pareto dominance + Minimax Regret + Beam Search), `exhaustive_reference()`, kiểm toán tác động ràng buộc/sở thích, và 3 cấu hình lưu sẵn (có `ra-slot-3`).
   - `tactics.py`: Bộ chiến thuật có điều kiện, giải quyết xung đột, xuất Fast Draft (<= 50 từ, mở đầu bằng `Mid`) và Full (80–120 từ).
   - `service.py` & `gui.py`: `ThaneEngine` caching trong RAM, `log_match_feedback()` (Phase 6 hook vào `.local/match_history.jsonl`), CLI (`advise`, `ui`, `train-pilot`, `eval-engine`) và Windows Tkinter GUI hỗ trợ bộ gõ tiếng Việt + autocomplete + phím tắt Enter/Tab.

## Experiment gần nhất & Artifacts

- **ML Pilot (`pilot_v1`, seed=42)**:
  - Dataset sinh tại `.local/datasets/pilot_v1.jsonl` (`3.840` dòng, `240` nhóm, `110` đặc trưng, `Dataset_A_C_knowledge_and_surrogate_simulator`, tách nhóm không rò rỉ, giữ ngoài 12 tướng held-out và 8 ca hồi quy vàng).
  - Artifacts nhẹ trong `models/pilot_v1/` (`0.277 MB` tổng cộng): `lgbm_ranker.txt` (`11.17 KB`), `catboost_ranker.cbm` (`65.48 KB`), `mlp_weights.json` (`202.37 KB` NumPy JSON không cần PyTorch khi inference), `feature_schema.json`, `manifest.json`, `model_card.md`.
  - Báo cáo số liệu: `reports/ml_pilot_report.json` và `reports/engine-benchmark.json`.

## Giới hạn đã biết

1. Simulator hiện là `simplified_surrogate_uncalibrated`, chưa hiệu chỉnh bằng phòng tập (Dataset D) hay trận thực tế (Dataset E).
2. Simulator đang ưu ái nhóm lá chắn đầu giao tranh (`Đại địa thần khiên` + `Huân chương Troy` slot 3) trong kịch bản `burst_combo`, cần hiệu chỉnh bằng thử nghiệm phòng tập.
3. Chỉ số gốc theo cấp của tướng và nhiều giá/công thức ghép trang bị trong kho hiện vẫn ở mức `UNVERIFIED`.
4. Chưa có benchmark mù đối chứng với ChatGPT Cloud đầu ra thực tế (Phase 7).

## Công việc tiếp theo

1. Thu thập Dataset D (thử nghiệm phòng tập có kiểm soát cho các mốc HP/giáp/lá chắn của Thane, Gaia, Troy, Ra, Thánh Quang) để hiệu chỉnh công thức simulator.
2. Thu thập Dataset E qua `log_match_feedback()` từ các trận rank đơn thật của chủ dự án.
3. Thực hiện đánh giá mù chiến thuật & build với ChatGPT baseline (Phase 7).
