# Báo Cáo Milestone 2 — Scientific Calibration & Decision Reliability

## 1. Repository, Branch, Commit & Pull Request
- **Repository**: `https://github.com/Minhlike/item_build`
- **Branch**: `phat-trien/thane-intelligence-engine`
- **Milestone 1 Checkpoint (bảo toàn nguyên vẹn)**: `9bac8c6374edc6e58d645bcac004e54ce6ac84a2`
- **Pull Request**: `https://github.com/Minhlike/item_build/pull/2` (hướng tới nhánh nền `phat-trien/kho-tri-thuc`, chưa merge)
- **Kho tri thức gốc**: `knowledge/`, `packs/`, `sources/` không bị thay đổi (`uv run item-build validate`: `880` files, `changed: 0`, `removed: 0`).
- **Artifacts Milestone 1 bảo toàn**: `models/pilot_v1/`, `.local/datasets/pilot_v1.*`, `reports/ml_pilot_report.json`, `reports/engine-benchmark.json`.

---

## 2. Các lỗi P0 đã phát hiện và nguyên nhân gốc
1. **Negative `regret_gap` (`-0.0073`, `-0.00081`) trong đối chiếu Exhaustive Reference**:
   - *Nguyên nhân gốc (a)*: `rank_candidates_minimax_regret()` tính vector chuẩn `best_per_regime` cục bộ trên tập ứng viên truyền vào, nên tập con xấp xỉ có envelope thấp hơn tập vét cạn, tạo regret giả thấp hơn oracle.
   - *Nguyên nhân gốc (b)*: `optimize()` tìm trên 7 món phòng thủ và nhiều cặp `(support, boots)`, trong khi `exhaustive_reference()` chỉ duyệt 6 món `DEFENSE_CHECKPOINT_ITEMS` trên 1 cặp cố định.
   - *Khắc phục*: Bổ sung tham số `reference_envelope` cho `rank_candidates_minimax_regret()` và hàm `compare_optimizer_vs_exhaustive()` ép hai thuật toán dùng cùng `(support, boots)`, cùng `defense_pool`, cùng `constraints`, cùng `scenarios`, và cùng `exhaustive envelope`.
2. **`Pairwise Accuracy = 0.0404` của `RuleBasedBaseline`**:
   - *Nguyên nhân gốc*: `RuleBasedBaseline` chỉ đánh dấu 1 build (`1.0`) và 15 build còn lại đồng hạng (`0.0`), tạo `105/120` cặp hòa nhau. Hàm `_pairwise_acc` cũ tính 0 điểm cho cặp hòa và giữ toàn bộ `120` cặp ở mẫu số (`~4.8/120 = 0.0404`). Chiều xếp hạng (`orientation`) đã kiểm tra là đúng.
   - *Khắc phục*: Tách rõ 3 chính sách tie trong `pairwise_metrics()`: `strict` (hòa = 0), `tie_half` (hòa = 0.5, thỏa tính chất đối xứng và trả `0.5` khi hòa toàn bộ), `decided_only` (chỉ tính cặp không hòa) kèm `decided_pairs_ratio`.
3. **Rò rỉ tập con giữa `test_partial_lineups` và `train`/`val` trong `pilot_v1`**:
   - *Phát hiện*: Kiểm toán `pilot_v1.jsonl` phát hiện `9/24` đội hình `test_partial_lineups` là tập con của `train` và `3/24` là tập con của `val` (`test_unseen_lineups` và `test_heldout_heroes` có `0` rò rỉ).
   - *Khắc phục*: Giữ nguyên `pilot_v1.jsonl`, bổ sung `audit_split_leakage()` kiểm tra trùng khớp, tập con, tập cha, tướng held-out và benchmark; sinh `pilot_v2` bằng vùng tướng dành riêng cho partial test (`partial_reserved`), đạt `0` rò rỉ trên mọi tiêu chí (`clean: true`).
4. **Thiên lệch `Huân chương Troy` (`96.97%`) và `Đại địa thần khiên` (`90.91%`)**:
   - *Nguyên nhân gốc*:
     - (a) `_generate_scenario_events()` cộng sẵn sát thương phép/vật lý nền (`1200`) ngay cả khi đội địch có `s_magic == 0` (đội hình thuần vật lý).
     - (b) Mọi lá chắn mặc định đầy 100% tại `t=0` trong tất cả kịch bản giao tranh ngắn.
     - (c) `_candidate_supports()` cắt `supports[:2]` trước khi đưa `dai-dia-ma-nhan` vào danh sách ứng viên, khiến Ma nhãn bị loại bỏ khỏi tập tìm kiếm ngay cả khi địch có tàng hình.
   - *Khắc phục*: Xóa sát thương nền giả (tỷ lệ chặt theo `s_magic`/`s_phys`/`s_true`); thêm `ShieldStateConfig` (`full`, `partial`, `broken`, `unavailable`, `ready`, `cooldown`); thay bằng 5 kịch bản đa trạng thái (`clean_burst`, `poke_into_engage`, `multi_wave_skirmish`, `sustained_dps`, `peel_counter_engage`); đưa `Ma nhãn` và `Hồi huyết` đúng vào tập ứng viên theo ngữ cảnh. Không đặt bất kỳ hệ số phạt thủ công nào lên Troy.

---

## 3. Các thay đổi mã nguồn & tài liệu mới
- `src/item_build/engine/simulator.py`: `ShieldStateConfig`, `SimAssumptions`, `troy_state_set`, xóa sát thương nền giả, 5 kịch bản đa trạng thái.
- `src/item_build/engine/optimizer.py`: `reference_envelope`, `compare_optimizer_vs_exhaustive()`, sửa `_candidate_supports()` không cắt mất `Ma nhãn`/`Hồi huyết`, truyền `SimAssumptions`.
- `src/item_build/engine/ml_pipeline.py`: `pairwise_metrics()`, `audit_split_leakage()`, `generate_pilot_v2_dataset()`, `train_and_evaluate_pilot_v2()`.
- `src/item_build/engine/sensitivity.py`: kiểm định độ nhạy 10 tham số chưa xác minh.
- `src/item_build/engine/dataset_d.py`: validator `validate_dataset_d()` cho phòng tập.
- `src/item_build/engine/eval_runner.py`: sửa 64-bit Windows `GetProcessMemoryInfo`, đo RSS GUI subprocess, đo deployment footprint, kiểm chứng offline (`socket.socket` bị khóa), và đối chiếu trước/sau trên 33 ca độc lập.
- `src/item_build/cli.py`: thêm `sensitivity`, `validate-dataset-d`, `train-pilot-v2`, `m2-eval`.
- `evaluations/independent_benchmark_v1.json`, `evaluations/dataset_d/{schema.json,protocol.md,template.jsonl}`, `evaluations/blind_chatgpt_protocol.md`.
- `tests/test_milestone2.py`: 7 test hồi quy cho toàn bộ lỗi P0 và P1.

---

## 4. Regression Tests & Exhaustive Reference
- `uv run item-build validate`: `880` files, `changed: 0`, `removed: 0`.
- `uv run ruff check src tests`: `All checks passed!`.
- `uv run pytest -q`: **`62 passed`** (46 gốc + 9 Milestone 1 + 7 Milestone 2).
- **Đối chứng Exhaustive Reference căn chỉnh (cùng miền `216` tổ hợp trên 6 món phòng thủ & cùng envelope)**:
  - Case 1 (`dai-dia-ma-nhan`, `giay-ho-ve`): `approx_regret = 0.02758`, `oracle_regret = 0.00844`, `regret_gap = +0.01914`, `utility_gap = +0.00798`
  - Case 2 (`dai-dia-than-khien`, `giay-kien-cuong`): `approx_regret = 0.00720`, `oracle_regret = 0.00720`, `regret_gap = 0.0`, `utility_gap = 0.0`
  - Case 7 (`dai-dia-than-khien`, `giay-kien-cuong`): `approx_regret = 0.01028`, `oracle_regret = 0.00833`, `regret_gap = +0.00195`, `utility_gap = +0.00364`
  - Case 8 (`dai-dia-than-khien`, `giay-ho-ve`): `approx_regret = 0.02410`, `oracle_regret = 0.00537`, `regret_gap = +0.01873`, `utility_gap = +0.01078`
  - Toàn bộ 4/4 ca thỏa `regret_gap >= 0` và `utility_gap >= 0`.

---

## 5. Đánh giá thiên lệch Troy & Thần khiên (Trước vs Sau trên 33 đội hình độc lập)
- **Tổng hợp 33 ca độc lập (`evaluations/independent_benchmark_v1.json`, 11 nhóm)**:
  - `Đại địa thần khiên`: giảm từ **`30/33 (90.91%)`** xuống **`17/33 (51.52%)`**, nhường chỗ cho `Đại địa Mở trói` (`13/33 = 39.39%`) và `Đại địa ma nhãn` (`3/33 = 9.09%`).
  - `Khiên thất truyền` tăng lên **`18/33 (54.55%)`**, `Áo choàng thần Ra` đạt **`22/33 (66.67%)`**.
  - `Huân chương Troy`: giảm từ **`32/33 (96.97%)`** xuống **`29/33 (87.88%)`** (tại `hp_scaled_true_damage`: giảm từ `66.7%` -> `33.3%`; `physical_burst`: `100%` -> `66.7%`; `partial_missing_enemies`: `100%` -> `66.7%`).
- **Phân tích trung thực tại sao Troy vẫn xuất hiện ở `87.88%`**:
  - Trong nhóm `physical_burst` có 1 đội hình chứa `Butterfly` (có sát thương phép ở Chiêu 2 trong L1 pack -> `s_magic = 0.56`), và 1 đội hình (`Nakroth, Wisp, Sinestrea, Zuka, Enzo`, `s_magic = 0.0`) chọn Troy ở **slot 6** vì Troy có `10% CDR` (`+1000 HP`) giúp tối đa `peel_utility`, trong khi `Khiên thất truyền` không có CDR.
  - Ngoài ra ở 8 ca vàng, Case 1 chuyển sang `Ma nhãn + Khiên Thánh Quang + Ra + Gaia + Phù chú`, Case 8 chuyển sang `Khiên thất truyền + Ra` ở slot 3–4 (đẩy Troy xuống slot 6). Do chưa có dữ liệu phòng tập (Dataset D), độ lớn tương đối giữa `10% CDR` + `lá chắn 460–1300` của Troy và `275 giáp` + `-30% tốc đánh` của Khiên thất truyền vẫn giữ trạng thái `calibration_pending`.

---

## 6. Kết quả Sensitivity Analysis (19 đội hình đại diện, 10 tham số)
Chi tiết tại [m2-sensitivity.json](file:///d:/item_build/reports/m2-sensitivity.json):
1. `thane_base_stats` (±20%): **Top-1 flip `63.16%`**, Slot 3–4 flip `42.11%`, Support flip `26.32%`.
2. `troy_shield_bounds` (460 vs 1300): **Top-1 flip `47.37%`**, Slot 3–4 flip `42.11%`.
3. `candidate_evidence_weight` (0.75 vs 1.00): **Top-1 flip `47.37%`**, Slot 3–4 flip `31.58%`.
4. `ktq_price_and_shield` (2200g/250 vs 1900g/500): **Top-1 flip `42.11%`**, Slot 3–4 flip `31.58%`.
5. `armor_formula_constant` (k=500 vs k=700): **Top-1 flip `47.37%`**, Slot 3–4 flip `26.32%`.
6. `ra_antiheal_uptime` (0.4x vs 1.2x): **Top-1 flip `31.58%`**, Slot 3–4 flip `21.05%`.
7. `enemy_penetration_regime` (0.75x vs 1.35x): **Top-1 flip `36.84%`**, Slot 3–4 flip `15.79%`.
8. `than_khien_shield_bounds` (680 vs 1800): **Top-1 flip `26.32%`**, Slot 3–4 flip `5.26%`, Support flip `26.32%`.
9. `cdr_cap_assumption` (35% vs 40%) và `gaia_bloodline_amp` (0% vs 35%): `0.0%` flip trong miền thử nghiệm.

---

## 7. Giao thức Dataset D (`calibration_pending`) & Đối chứng ChatGPT
- **Dataset D**: Đã tạo [schema.json](file:///d:/item_build/evaluations/dataset_d/schema.json), [protocol.md](file:///d:/item_build/evaluations/dataset_d/protocol.md) (18 phép thử: `D-01..D-12` calibration + `D-13..D-18` validation), [template.jsonl](file:///d:/item_build/evaluations/dataset_d/template.jsonl) (`calibration_pending`, 0 dữ liệu giả), và lệnh `uv run item-build validate-dataset-d`.
- **Phép thử ưu tiên chủ dự án tự đo trong Đấu Tập**: `D-01` (HP/Giáp/GP gốc Thane ở cấp 1, 9, 12, 15), `D-02` (ngưỡng & hồi nội tại Thane), `D-03` & `D-13` (giá trị lá chắn Troy và tình huống vỡ khiên qua 2 đợt), `D-08` (giá shop & khiên Khiên Thánh Quang), `D-05` & `D-11` (hệ số công thức giáp `armor_k` và Giày hộ vệ vs Khiên thất truyền).
- **Benchmark độc lập & Rubric ChatGPT**: [independent_benchmark_v1.json](file:///d:/item_build/evaluations/independent_benchmark_v1.json) (33 ca / 11 nhóm) và [blind_chatgpt_protocol.md](file:///d:/item_build/evaluations/blind_chatgpt_protocol.md) (rubric 6 tiêu chí, thang 12 điểm, làm mù A/B).

---

## 8. Kết quả ML Pilot v2 (Không PyTorch MLP, Zero Leakage)
Chi tiết tại [ml_pilot_v2_report.json](file:///d:/item_build/reports/ml_pilot_v2_report.json):
- `pilot_v2` (`3.840` mẫu, `240` nhóm) vượt qua `audit_split_leakage()` với `0` rò rỉ (0 exact / 0 subset / 0 superset / 0 held-out / 0 benchmark).
- **So sánh trên `test_unseen_lineups` (36 nhóm) / `test_heldout_heroes` (30 nhóm) / `test_partial_lineups` (24 nhóm)**:
  - `RuleBasedBaseline`: Unseen `NDCG@3 = 0.5629`, `Pairwise Acc (tie_half) = 0.5179` (`strict = 0.0884`, `decided_ratio = 0.1252`), `Regret = 0.03651`.
  - `LightGBMRanker` (`40.42 KB`, 3 seeds `42/100/2026`): Unseen `NDCG@3 = 0.8307 / 0.8333 / 0.8374`, `Pairwise Acc = 0.8597 / 0.8005 / 0.8643`; Held-out `NDCG@3 = 0.7841`; Partial `NDCG@3 = 0.7340`.
  - `CatBoostRanker` (`80.13 KB`): Unseen `NDCG@3 = 0.8605`, `Pairwise Acc = 0.9169`, `Regret = 0.00164`; Held-out `NDCG@3 = 0.7859`; Partial `NDCG@3 = 0.6729`.
- Giữ **`PureOptimizer` làm mặc định**; giữ `LightGBMRanker` & `CatBoostRanker` ở vai trò surrogate đối chứng cho tới khi có Dataset D/E.

---

## 9. Hiệu năng & Bộ nhớ thực đo trên Windows 11
Chi tiết tại [m2-benchmark.json](file:///d:/item_build/reports/m2-benchmark.json) (đo trên 33 đội hình x 3 lượt = `99` lần chạy mỗi phương pháp):
- **Offline verification**: `offline_verified = true` (khóa toàn bộ `socket.socket`, `advise()` chạy thành công).
- **Cold start CLI**: `1337.81 ms` | **Warm engine init**: `12.38 ms`
- **Warm end-to-end inference (`99` runs)**:
  - `PureOptimizer`: `p50 = 276.01 ms`, **`p95 = 389.47 ms`**, `p99 = 456.24 ms`, `mean = 287.40 ms` (**đạt p95 < 1.000 ms**).
  - `RuleBasedBaseline`: `p50 = 6.22 ms`, `p95 = 8.34 ms`, `p99 = 9.52 ms`.
  - `LightGBMRanker`: `p50 = 108.98 ms`, `p95 = 126.35 ms`, `p99 = 129.93 ms`.
  - `CatBoostRanker`: `p50 = 81.91 ms`, `p95 = 95.58 ms`, `p99 = 98.19 ms`.
- **Bộ nhớ tiến trình OS (`GetProcessMemoryInfo`)**:
  - Tiến trình inference tổng hợp (sau khi nạp thêm LightGBM + CatBoost): `WorkingSet = 171.38 MB`, `PeakWorkingSet = 171.38 MB`.
  - **Tiến trình Windows Tkinter GUI (`PureOptimizer`)**: `WorkingSet = 55.20 MB`, `PeakWorkingSet = 55.20 MB`.
- **Tổng dung lượng triển khai**:
  - Mã nguồn + packs + tri thức + model `pilot_v2`: `3.664 MB`
  - Core runtime dependencies (`pydantic`, `rapidfuzz`, `httpx`...): `16.09 MB`
  - **Tổng bản triển khai `PureOptimizer`**: **`19.75 MB`** (mục tiêu < `500 MB`); nếu kèm `lightgbm` + `numpy` + `scipy` thêm `147.32 MB` (tổng `167.07 MB`).

---

## 10. Vấn đề chưa giải quyết được do thiếu dữ liệu & Bước tiếp theo
- **Chưa giải quyết được nếu thiếu dữ liệu game**:
  1. Chỉ số gốc theo cấp của Thane và giá cửa hàng `LIVE_VN` của `Khiên Thánh Quang`, `Khiên thất truyền`, `Huân chương Troy`, `Phù chú trường sinh` (4 tham số có flip rate 31.6%–42.1% ở slot 3–4).
  2. Hệ số giảm sát thương giáp thực tế trong client (`armor_k`) và ngưỡng hồi phục/tương tác khiên thực nghiệm -> toàn bộ simulator vẫn giữ nhãn `simplified_surrogate_uncalibrated`.
  3. Chưa có kết quả đối chứng mù thực tế với ChatGPT Cloud (cần người chấm thực hiện theo [blind_chatgpt_protocol.md](file:///d:/item_build/evaluations/blind_chatgpt_protocol.md)).
- **Bước tiếp theo**: Chủ dự án thực hiện 18 phép thử Dataset D trong Đấu Tập và chạy 15–20 ca đối chứng mù ChatGPT trước khi hiệu chỉnh tham số và thu thập Dataset E.
