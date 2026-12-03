# Báo Cáo Milestone 1 — Thane Intelligence Engine

## A. Repository

- **Repository**: `https://github.com/Minhlike/item_build`
- **Branch phát triển**: `phat-trien/thane-intelligence-engine` (tách từ `phat-trien/kho-tri-thuc` @ commit `a4544ae`)
- **Commit tham chiếu đầu vào**: `4bfdea967e3f53d4bd660b248ed9255165f028b0` (HEAD trước nhánh mới là `a4544ae`)
- **Trạng thái kho tri thức**: Toàn bộ `knowledge/`, `packs/`, `sources/` giữ nguyên (`uv run item-build validate`: `880` files, `changed: 0`, `removed: 0`).
- **Các file mới / thay đổi chính**:
  - `pyproject.toml`, `uv.lock`: thêm dependency group tùy chọn `ml` (`numpy`, `scikit-learn`, `lightgbm`, `catboost`, `torch` CPU-only từ index `pytorch-cpu`), giữ nguyên dependency runtime lõi.
  - `src/item_build/engine/`: `__init__.py`, `knowledge.py`, `constraints.py`, `threat.py`, `simulator.py`, `optimizer.py`, `tactics.py`, `ml_pipeline.py`, `service.py`, `gui.py`, `eval_runner.py`.
  - `src/item_build/cli.py`: thêm 4 lệnh `advise`, `ui`, `train-pilot`, `eval-engine`.
  - `tests/test_thane_engine.py`: bộ kiểm thử đơn vị, tích hợp, bất biến hoán vị, bất biến mô phỏng và 8 ca hồi quy vàng.
  - `models/pilot_v1/`: `lgbm_ranker.txt`, `catboost_ranker.cbm`, `mlp_weights.json`, `feature_schema.json`, `manifest.json`, `model_card.md`.
  - `reports/`: `ml_pilot_report.json`, `engine-benchmark.json`, `thane-engine-handoff.md`, `thane-engine-milestone1.md`.

## B. Kết quả triển khai

### Chức năng chạy thực tế
1. **CLI tư vấn nhanh & giải thích**:
   - `uv run item-build advise "Helen, Ngộ Không, Tulen, Valhein, Florentino" --fast-draft --explain`
   - `uv run item-build advise --preset ra-slot-3 --fast-draft`
   - `uv run item-build advise "TV, BB"` (hỗ trợ 1–5 tướng, tên không dấu/alias, báo lỗi rõ nếu trùng hoặc mơ hồ như `Flowborn`).
2. **Giao diện Windows cục bộ (Offline Desktop GUI)**:
   - `uv run item-build ui` (Tkinter + ttk, ô nhập 1 dòng phân tách dấu phẩy, autocomplete theo tiền tố không dấu/có dấu, `Enter` để gửi, `Tab`/`Down` chọn gợi ý, chống trùng, chuyển chế độ Fast Draft / Chi tiết, 3 nút cấu hình lưu sẵn).
3. **Huấn luyện & Benchmark tái lập**:
   - `uv run item-build train-pilot --seed 42 --regenerate`
   - `uv run item-build eval-engine --runs 100`

### Dữ liệu & Giả định quan trọng
- **Nguồn tri thức**: `knowledge/VERSION.json` (`patch_id: vn-2026-11-26`, `as_of: 2026-11-27`, `readiness: PARTIAL_READY`), `packs/l1/thane-support.json`, `packs/catalogs/*.json`, và 130 file `packs/l1/heroes/*.json`.
- **Giả định surrogate bắt buộc ghi nhãn**: Do thiếu chỉ số gốc theo cấp xác minh của Thane và công thức chống chịu client đầy đủ, simulator dùng công thức phòng thủ surrogate `eff_def / (eff_def + 600)` và bộ chỉ số gốc ước lượng theo cấp; tất cả đầu ra giải thích đều gắn nhãn `simplified_surrogate_uncalibrated`.

## C. Kết quả huấn luyện (`pilot_v1`, seed=42)

- **Nguồn mẫu**: `Dataset_A_C_knowledge_and_surrogate_simulator` (`.local/datasets/pilot_v1.jsonl`, tổng `3.840` mẫu, `240` đội hình địch, `110` đặc trưng). **Cảnh báo**: đây là dữ liệu tổng hợp từ tri thức + simulator surrogate, không phải dữ liệu thắng/thua thực chiến.
- **Phương pháp split**: Grouped split theo `group_id` của từng đội hình địch; giữ ngoài **12 tướng held-out** (`dolia`, `ignis`, `kaine`, `murad`, `natalya`, `raz`, `skud`, `taara`, `veres`, `volkath`, `yorn`, `zill`) và **8 ca hồi quy vàng** khỏi `train`/`val`.
  - `train`: `120` nhóm (`1.920` mẫu)
  - `val`: `30` nhóm (`480` mẫu)
  - `test_unseen_lineups`: `36` nhóm (`576` mẫu)
  - `test_heldout_heroes`: `30` nhóm (`480` mẫu, mỗi đội hình có 1–2 tướng chưa từng xuất hiện trong train/val)
  - `test_partial_lineups`: `24` nhóm (`384` mẫu, 1–4 tướng địch)
- **Hyperparameters chính**:
  - `LightGBMRanker`: `objective="lambdarank"`, `num_leaves=15`, `lr=0.05`, `min_child_samples=15`, early stopping `30` (dừng tại `best_iteration=3`, `train_s=0.088s`).
  - `CatBoostRanker`: `loss_function="YetiRank"`, `depth=5`, `lr=0.06`, early stopping `30` (dừng tại `best_iteration=94`, `train_s=1.159s`).
  - `PyTorchPairwiseMLP`: `110 -> 64 -> 32 -> 1` (LayerNorm, ReLU, Dropout `0.15`, `9.409` tham số, `AdamW(lr=2e-3, wd=1e-3)`, `MarginRankingLoss(margin=0.05)`, CPU).

| Mô hình | Unseen NDCG@3 | Unseen Pairwise Acc | Unseen Top-1 Regret | Held-out Hero NDCG@3 | Partial Lineup NDCG@3 | Kích thước artifact |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `RuleBasedBaseline` | `0.5087` | `0.0404`* | `0.09225` | `0.5508` | `0.5615` | — |
| `LightGBMRanker` | `0.9020` | `0.8431` | `0.00071` | `0.9287` | `0.8887` | `11.17 KB` |
| `CatBoostRanker` | `0.8894` | `0.9335` | `0.00097` | `0.8607` | `0.8561` | `65.48 KB` |
| `PyTorchPairwiseMLP` | `0.7097` | `0.8962` | `0.00238` | `0.7262` | `0.6455` | `202.37 KB` (JSON) |
| `PureOptimizer` (Oracle trên Dataset C) | `1.0000` | `1.0000` | `0.00000` | `1.0000` | `1.0000` | — |

*\*Ghi chú về `RuleBasedBaseline` Pairwise Acc (`0.0404`): baseline chỉ gán nhãn 1 build duy nhất (1.0) và 15 build còn lại đồng hạng 0.0, nên hầu hết các cặp không phân biệt được thứ hạng trong phép đo pairwise nghiêm ngặt.*

- **Kết luận lựa chọn mô hình**: Trên tác vụ bảng này, **tree-based rankers (`LightGBMRanker`, `CatBoostRanker`) vượt trội rõ rệt so với `PyTorchPairwiseMLP`**. Tuy nhiên, vì toàn bộ nhãn Pilot đến từ Dataset A+C nơi `PureOptimizer` là cận trên tham chiếu, **quyết định giữ `PureOptimizer` làm ranker mặc định khi inference** (vẫn đạt p95 < 1 giây) và chỉ dùng ML làm surrogate hoặc cho Dataset D/E trong tương lai.

## D. Chất lượng & Giới hạn

- **Kiểm thử tự động**:
  - `uv run item-build validate`: `880` files, `0` changed, `0` removed.
  - `uv run ruff check src tests`: `All checks passed!`.
  - `uv run pytest -q`: `55 passed in 19.46s` (46 test gốc + 9 nhóm test mới: ràng buộc cứng, bất biến hoán vị 15 lần xáo trộn, bất biến simulator, 8 ca hồi quy vàng, 3 preset, controller GUI headless, kiểm tra zero-leakage).
- **Đối chứng Optimizer vs Exhaustive Reference (216 tổ hợp hợp lệ trên core 6 món)**:
  - Case 1: `regret_gap = -0.00730`, `utility_gap = 0.01120`
  - Case 2: `regret_gap = -0.00081`, `utility_gap = 0.00493`
  - Case 7: `regret_gap = 0.02524`, `utility_gap = 0.01215`
  - Case 8: `regret_gap = 0.00066`, `utility_gap = 0.02344`
- **8 Ca hồi quy vàng**: Tất cả 8/8 ca đạt `0` vi phạm ràng buộc, chiến thuật Fast Draft `15–33` từ (đều mở đầu bằng `Mid đầu trận`), chiến thuật đầy đủ `80–120` từ, và `midgame_survival` cao hơn `RuleBasedBaseline` trên cả 8/8 ca.
- **Lỗi / Thiên lệch phát hiện và giới hạn chưa khắc phục**:
  1. `PureOptimizer` chọn `Đại địa thần khiên` + `Huân chương Troy` ở slot 3 trong cả 8 ca vàng do kịch bản `burst_combo` giả định khiên đầu giao tranh có hiệu lực ngay từ `t=0`, có thể đánh giá cao thái quá lá chắn so với giáp thuần (`Khiên thất truyền`) hoặc `Áo choàng thần Ra` sớm.
  2. Giá một số trang bị chủ lực (`Huân chương Troy`, `Khiên thất truyền`, `Phù chú trường sinh`, `Khiên Thánh Quang`) và chỉ số gốc của Thane vẫn là `UNVERIFIED`.
  3. Chưa có kiểm định thực chiến (Dataset D/E) và chưa có đối chứng mù với ChatGPT baseline.

## E. Hiệu năng đo thực tế

- **Môi trường**: Windows 11, CPU (inference không dùng GPU), Python 3.12.8, NVIDIA RTX 3050 Ti Laptop (không sử dụng khi inference), RAM 16 GB.
- **Số lần đo**: `100` lần warm inference tuần tự trên 8 ca hồi quy vàng (`uv run item-build eval-engine --runs 100`).
- **Kết quả thực đo**:
  - **Cold start CLI**: `1154.43 ms`
  - **Engine init (warm in-process)**: `11.92 ms`
  - **Warm inference (`PureOptimizer`)**: `p50 = 562.38 ms`, `p95 = 641.80 ms`, `p99 = 686.98 ms`, `mean = 551.12 ms` (**đạt mục tiêu p95 < 1.000 ms**).
  - **Warm inference (`LightGBMRanker` / `MLP` / `RuleBaseline`)**: `~184 ms` / `~143 ms` / `~27 ms` trên ca kiểm tra đơn lẻ (lần đầu import `lightgbm` mất `~3.25s`).
  - **Bộ nhớ**: `tracemalloc_peak_mb = 0.365 MB` cho Python heap trong lượt suy luận (ghi chú: `os_process_memory_mb` trả `null` trên bản đo này do `psapi` chưa được liên kết hoặc cần `kernel32.K32GetProcessMemoryInfo`).
  - **Dung lượng ứng dụng + dữ liệu + mô hình**: Tổng `3.728 MB` (`src`: `0.709 MB`, `packs`: `1.606 MB`, `knowledge`: `1.136 MB`, `models/pilot_v1`: `0.277 MB`) — **thấp hơn nhiều so với ngưỡng mục tiêu < 500 MB** (không tính `.venv` huấn luyện).

## F. Quyết định tiếp theo

- **Giữ**: Knowledge Adapter bảo toàn bằng chứng, Hard Constraints validator, Permutation-Invariant Threat Encoder, Event-driven Simulator, `PureOptimizer` làm ranker mặc định, Windows Tkinter GUI, và `LightGBMRanker` (làm baseline ML tree-based nhẹ `11.17 KB`).
- **Chưa tích hợp vào quyết định chính**: `PyTorchPairwiseMLP` (thua LightGBM/CatBoost trên dữ liệu bảng và lớn hơn ~18 lần so với LightGBM).
- **Ưu tiên tiếp theo (chờ giáo sư phê duyệt)**:
  1. Thu thập 15–20 mẫu thử nghiệm phòng tập (Dataset D) để hiệu chỉnh lại tương quan giá trị giữa lá chắn (`Thần khiên`, `Troy`) và chống chịu kéo dài (`Khiên thất truyền`, `Gaia`, `Ra`) ở slot 3–4.
  2. Bổ sung 10–20 ca dữ liệu trận rank thật qua `log_match_feedback()` (Dataset E) trước khi thực hiện huấn luyện cá nhân hóa.
  3. Tổ chức đánh giá mù đối chứng với đầu ra ChatGPT theo bộ tiêu chí độc lập.
