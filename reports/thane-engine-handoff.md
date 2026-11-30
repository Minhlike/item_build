# Handoff — Thane Intelligence Engine (Milestone 8 — Nghiệm thu cuối cùng & Kết thúc dự án V2)

- **Trạng thái**: **HOÀN TẤT MILESTONE 8 — KẾT THÚC DỰ ÁN THANE V2 (NGHIỆM THU MÙ ĐỘC LẬP)**. Toàn bộ kết quả M4.3 (`29ecbcf`) và thất bại M5 (`615f1fc`, `2W–1T–30L`, [blind-chatgpt-result.json](blind-chatgpt-result.json)) được bảo toàn nguyên vẹn; 33 ca M5 ([thane_holdout.json](file:///d:/item_build/evaluations/thane_holdout.json)) giữ nguyên vai trò development data.
- **Branch**: `phat-trien/thane-intelligence-engine` | **PR**: `https://github.com/Minhlike/item_build/pull/2` (chưa merge).
- **Checkpoints bảo toàn**: M1 (`9bac8c63`), M2 (`129ff00c`), M3 (`6ce10bec`), M3.1 (`8321e506`), Beta (`9558a7ec`), M4.2 (`1c8c01c7`), M4.3 (`29ecbcf1`), M5 (`615f1fc`), M6 (`b23ded41`), M7 Frozen V2 (`5ccf526b`), `models/pilot_v1/`, `models/pilot_v2/`.

## 1. Chất lượng dữ liệu Dataset D (`vn_client_observations_m4_2.jsonl`)
- Phân tách nguồn theo từng đại lượng đo (`measurement_sources`): **`20` `direct_observation`**, **`6` `client_description`**, **`10` `formula_derived`**, **`1` `unverified_prior`**.
- **Chống kiểm chứng vòng lặp**: `calibration.py` tự động loại các phép đo `formula_derived` (`troy_shield`, `ktq_shield`) khỏi khớp/đánh giá công thức (`skipped_circular_formula_derived`), chỉ khớp không vòng lặp trên **`thane_base_stats` (`D-01`)** và **`armor_mitigation` (`D-11`, `k=600`)**, giữ nguyên trạng thái `partial_calibration_fitted` (`8/12` calibration ID, `0/6` validation ID).
- **Không cộng trùng ngọc/phù hiệu**: Ảnh chụp `photo_3..5` chứng minh bảng chỉ số trong Đấu Tập là chỉ số gốc thuần (`Tốc đánh=0%`, `CDR=0%`, `Tốc chạy=380`, `Hồi/5s=68`); chỉ số ngọc chỉ cộng một lần trong `_sum_item_stats()`.
- **Giả thuyết nội tại Thane**: `18% max HP / 6s` (`thane_passive_heal_ratio`), hồi chiêu `75s` (`thane_passive_icd_s`) và trạng thái sẵn sàng đầu giao tranh (`thane_passive_ready_at_start`) được tách thành tham số độ nhạy tường minh.

## 2. Ablation trên CÙNG M4.3 VN Simulator (33 đội hình development)
Tất cả các cấu hình được chấm lại trên cùng một phiên bản `M4.3 VN Simulator` (cùng kịch bản, mốc vàng và thước đo), tách riêng tác động cập nhật dữ liệu khỏi cải tiến cơ chế/Optimizer:

| Cấu hình | `slot3` (`s3`) | `slot4` (`s4`) | `slot6` (`s6`) | `midgame` | `peel` | `worst_case` | `util` | `s4_gold` | Vi phạm |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `pre_m42` (`8321e50`) | `0.7907` | `0.8279` | `0.8903` | `0.8074` | `0.7331` | `0.5746` | `0.6814` | `6864g` | `0` |
| `data_only` (VN data + `8321e50`) | `0.7900` | `0.8272` | `0.8901` | `0.8067` | `0.7363` | `0.5752` | `0.6810` | `6866g` | `0` |
| `m42` (`1c8c01c`) | `0.7682` | `0.8217` | `0.8934` | `0.7922` | `0.7942` | `0.5615` | `0.6910` | `6825g` | `0` |
| `m43_opt_only` (cơ chế/opt mới + prior cũ) | `0.7874` | `0.8331` | `0.8943` | `0.8080` | `0.7933` | `0.5738` | `0.6930` | `6903g` | `0` |
| **`m43_final` (Pure Optimizer)** | **`0.7854`** | **`0.8323`** | **`0.8950`** | **`0.8065`** | **`0.7989`** | **`0.5727`** | **`0.6939`** | `6854g` | **`0`** |
| `RuleBasedBaseline` | `0.7470` | `0.8081` | `0.8849` | `0.7745` | `0.7304` | `0.5337` | `0.6732` | `6890g` | `0` |
| `LightGBM Pilot v2` | `0.7844` | `0.8295` | `0.8855` | `0.8047` | `0.7215` | `0.5712` | `0.6741` | `6957g` | `0` |
| `CatBoost Pilot v2` | `0.7881` | `0.8330` | `0.8886` | `0.8083` | `0.7255` | `0.5601` | `0.6758` | `6962g` | `0` |

- **Khắc phục đánh đổi giữa trận của M4.2**: Sửa lỗi âm giả trong `peel_counter_engage` (khi `hard_cc=0`), ngưỡng kích hoạt `anti_heal_impact` (`eff_heal_need` loại Ra ở đội ít hồi máu), căn chỉnh Stage 1 với `compute_regime_utilities` (beam 10 cặp) giúp M4.3 tăng lại `+0.0172` `slot3` và `+0.0143` `midgame` so với M4.2 mà vẫn giữ đỉnh `s6=0.8950`, `peel=0.7989`, `util=0.6939`.
- **Đối chứng chéo trên Simulator cũ (`8321e50` + VN data)**: `m43_final` (`util=0.7449`, `s3=0.7932`) vẫn vượt rõ `m42` (`0.7407`, `0.7753`) và `RuleBaseline` (`0.7140`, `0.7527`).
- **Quyết định ML**: `LightGBM` (`0.6741`) và `CatBoost` (`0.6758`) kém hơn `Pure Optimizer` (`0.6939`) về bảo kê, cuối trận và utility đa chế độ → giữ `Pure Optimizer` làm mặc định, không huấn luyện lại ML khi chưa có holdout thực chiến.

## 3. Kiểm định cuối, Độ nhạy & Sẵn sàng đối chứng mù
- **Exhaustive Search (19 đội hình: 8 Golden + 11 đại diện nhóm)**: **`19/19` zero-regret** (`mean_regret_gap = 0.00000`, `max_regret_gap = 0.00000`, `max_utility_gap = 0.00000`, `13/19` khớp chính xác thứ tự 6 món).
- **Hiệu năng (100 lượt warm, `fast_draft=True`, memoization chính xác theo mốc)**: **`p50 = 180.65 ms`**, **`p95 = 273.71 ms`**, **`max = 284.40 ms`** (`< 1.0 s`).
- **Độ nhạy tham số chưa xác minh (19 đội hình)**: `pen_order_hypothesis` lật `26.32%` (`slot3-4`), `ra_antiheal_uptime` lật `47.37%` (`31.58%` slot 3-4), `troy_shield_bounds` lật `47.37%` (`42.11%` slot 3-4), `thane_passive_availability` lật `21.05%`, `thane_passive_heal_ratio` lật `15.79%`, `thane_passive_icd_s` (`45s` vs `90s`) lật `0.00%` trong cửa sổ giao tranh `<=12.5s`.
- **Sẵn sàng đối chứng mù ChatGPT**: `blind-export` hoạt động hoàn chỉnh với `patch_id = vn-2026-11-26` và `knowledge_sha = 158521c6b2f1ed70576ae58faf0c85dd70365d95203288cf2aae08b2f60a6593`.
- **Bộ kiểm tra & EXE**: `validate` `880` tệp (`0` drift), `ruff` `0` lỗi, `pytest` **`75 passed`**, EXE ghi đè tại `D:\item_build\dist\Thane Intelligence Engine.exe`, shortcut Desktop cũ giữ nguyên, chạy offline (`tcp_conns=0`) và parity `4/4`.

## 4. Milestone 5 — Chuẩn bị Đối chứng Mù (Holdout 33 ca)
- **Tập holdout độc lập**: `evaluations/thane_holdout.json` (`holdout_id = professor_holdout_frozen_m4_v1`, `33` ca `H-01..H-33`, SHA-256 `8782875966a870544ca3ddb05ee3c36b6002bf7405e539c10edbe995bbd3b8ff`).
- **Kiểm tra độc lập**: `0/33` trùng khớp (`exact = 0`, `internal_dups = 0`) với `GOLDEN_CASES` (8), `independent_benchmark_v1` (33), `pilot_v1.jsonl` (240), `pilot_v2.jsonl` (240), `holdout_template.json` (1), `phase2_cases.json` (2), `PARITY_TEST_LINEUPS` (4) và 4 ca chẩn đoán M4.2. Ghi nhận minh bạch trùng tập con tầm thường 1 tướng: `H-31` (`["hayate"]`) là tập con của các đội chứa Hayate; `pilot_v1`/`pilot_v2` `test_partial_lineups` có nhãn 1 tướng (`lauriel`, `florentino`, `billow`, `aya`) là tập con của 7 ca `H-09, H-11, H-13, H-14, H-20, H-30, H-33`.
- **Kết xuất đóng băng Pure Optimizer M4.3**: `.local/blind_eval/opt_preds.json` (`33/33` ca, `0/33` vi phạm ràng buộc, `0/33` chiến thuật vượt 50 từ, thời gian lệnh CLI `12.644s`, SHA-256 `351738212924c59040a25863c9f899eeb3e979081c31e55621910df94a24123d`).
- **Prompt đối chứng ChatGPT độc lập**: Đã tạo sẵn tại `.local/blind_eval/chatgpt_blind_prompt.md` với cùng kho tri thức, dữ kiện VN, ràng buộc cứng và schema JSON chuẩn `blind_eval.py`, hoàn toàn không tiết lộ đầu ra Optimizer.
- **Đầu ra ChatGPT độc lập**: Đã kiểm tra `.local/blind_eval/chatgpt_preds.json` (`33/33` ca `H-01..H-33`, khớp `holdout_id`/`patch_id`/`knowledge_sha`, `0/33` vi phạm, `0/33` vượt 50 từ, `70.305` bytes, SHA-256 `610135bfb3290bf0dcf767568d7404ac3bd3ea6f5c3f4540acacef388fd30b1c`).
- **Gói chấm mù A/B (đã tạo xong)**:
  - Phiếu mô tả ẩn danh: `.local/blind_eval/packet/blind_packet.md` (`33` ca × `2` phương án A/B, `0` rò rỉ danh tính, SHA-256 `ef7d0d111fa9fcda708cf356eca10166da6c243a58d54c33d9b500460d90f055`).
  - Bảng CSV chấm điểm: `.local/blind_eval/packet/blind_scores_template.csv` (`66/66` `PASS` cổng hợp lệ, toàn bộ điểm tiêu chí để trống chờ giáo sư chấm, SHA-256 `ab3b09930baf58461912a091a5e095132bb8c07039274e0e7fd7165417fbd6c1`).
  - Khóa giải mã giữ kín cục bộ (không đưa vào thư mục packet / git): `.local/blind_eval/blind_key.json` (SHA-256 `6d6c4a1bb0f125184617329e52a6acb21ea614e3dfd01c2ac8c9a02dc0e519f5`).
- **Kết quả chấm mù chính thức (`reports/blind-chatgpt-result.json`)**:
  - **File điểm giáo sư**: `.local/blind_eval/packet/blind_scores.csv` (`15.575` bytes, SHA-256 `b657cb969a1a8ad4dff2614ed21ace6fedbeb6f509d889b106659937ea78215b`, `0` override cổng hợp lệ).
  - **Hệ thống thắng**: **ChatGPT** thắng áp đảo (`Pure Optimizer`: **`2` thắng – `1` hòa – `30` thua** trên `33` ca; thắng tại `H-10, H-14`, hòa tại `H-19`).
  - **Điểm trung bình (/10)**: Pure Optimizer **`7.6667`** vs ChatGPT **`9.9091`** | **Chênh lệch (`Opt - GPT`)**: **`-2.2424`** | **Bootstrap 95% CI**: **`[-2.7576, -1.7576]`** | Vi phạm ràng buộc: `0.0%` vs `0.0%`.
  - **Theo 5 tiêu chí (/2.0)**: `slot3_4_gold_path`: `1.4242` vs `1.9697` (`-0.5455`); `mechanism_accuracy`: `1.3030` vs `2.0000` (`-0.6970`); `support_boots_choice`: `1.7879` vs `1.9394` (`-0.1515`); `tactical_quality`: `1.2424` vs `2.0000` (`-0.7576`); `uncertainty_honesty`: `1.9091` vs `2.0000` (`-0.0909`).
  - **Theo 11 nhóm (`3` ca/nhóm)**: `physical_burst` `0W/0T/3L (-2.3333)`, `magic_burst` `0/0/3 (-1.6667)`, `sustained_poke` `0/0/3 (-3.0000)`, `fixed_true_damage` `1/0/2 (-1.3333)`, `hp_scaled_true_damage` `1/0/2 (-1.3333)`, `heavy_healing` `0/0/3 (-3.3333)`, `heavy_shielding` `0/1/2 (-1.6667)`, `stealth_assassination` `0/0/3 (-2.0000)`, `chain_hard_cc` `0/0/3 (-3.0000)`, `mixed_composition` `0/0/3 (-2.3333)`, `partial_missing_enemies` `0/0/3 (-2.6667)`.
- **Nguyên nhân thất bại ở 30 ca thua**:
  1. `H-17` (`-7.0`, nặng nhất): Thiếu `ao-choang-than-ra` trước đội `veres/kilgroth/dyadia`, đồng thời lỗi chiến thuật `helen-antiheal-timing` phát ngôn sai đối tượng ("Helen" không có mặt trong `H-17`).
  2. Sai nhịp chống hồi / `slot3_4_gold_path` & trì hoãn GP (`H-01,02,06..09,11,13,16,18,20,23,24,27,29..33`): Ưu tiên `Ra` thừa trước đội ít hồi phục (`H-01,02,24,30`), thiếu `Ra` trước `Lauriel/Allain` (`H-11,23`), đặt `Ra/Phù chú` trước `Troy/Gaia` gây thiếu GP giữa trận (`H-06..09,13,16,20,27,29..33`).
  3. Giải thích cơ chế & chiến thuật khuôn mẫu (`H-01..09,12,15,18,20..22,25..28,31`): Mục `explanation` của Optimizer chỉ xuất tỷ lệ sống sót số học + 3 quy tắc ngắn (`tactic <= 50` từ quá chung), kém sắc bén hơn phân tích cơ chế từng tướng của ChatGPT (`-0.6970` và `-0.7576`).
  4. Chọn đồ trợ thủ chưa tối ưu trước chuỗi CC (`H-13,15,26,27,28` dùng `Thần khiên` thay `Mở trói`; `H-07` dùng `Ma nhãn` trước cấu rỉa tầm xa).
  5. Cảnh báo khuyết đội hình (`H-31..H-33`): Thiếu ghi chú cảnh báo số tướng chưa biết trong `uncertainty_notes` / giải thích (`-1.0` ở `uncertainty_honesty`).
- **Kết luận khoa học & Giới hạn phương pháp**: Mục tiêu **vượt ChatGPT trên holdout độc lập KHÔNG đạt** (`-2.2424`, CI âm hoàn toàn `[-2.7576, -1.7576]`). Giới hạn chấm: một giám khảo duy nhất dễ hiệu ứng trần cho văn phong mạch lạc (`ChatGPT 9.9091/10`), các tiêu chí `mechanism_accuracy` & `tactical_quality` nhạy với văn bản giải thích khiến lộ phong cách máy vs LLM phần nào; dù vậy chênh lệch ở 2 tiêu chí thuần quyết định trang bị (`slot3_4_gold_path -0.5455`, `support_boots_choice -0.1515`) khẳng định Optimizer M4.3 thực sự yếu hơn ChatGPT trong bài toán hiện tại. Không sửa thuật toán hậu nghiệm; mọi cải tiến sau này cần vòng phát triển mới theo đúng quy trình.

## 5. Milestone 6 — Hybrid Thane Intelligence Engine V2
- **Chuyển phân loại 33 ca M5**: `evaluations/thane_holdout.json` giữ nguyên 33 ca với `benchmark_role = development_benchmark_v2_unblinded_do_not_use_for_final_blind_eval` và `original_holdout_sha256 = 8782875966a870544ca3ddb05ee3c36b6002bf7405e539c10edbe995bbd3b8ff`; giao thức đối chứng V2 ([blind_chatgpt_protocol.md](../evaluations/blind_chatgpt_protocol.md)) yêu cầu holdout mới hoàn toàn, tách Build-Only khỏi văn bản và ẩn chỉ số mô phỏng nội bộ.
- **Kiến trúc Hybrid V2**:
  1. **Mechanism Knowledge Graph** (`mechanism_graph.py`, `data/hero_mechanisms_v2.json` 130 tướng): Leo thang L1 → L2 → L3, tách rõ sát thương (vật lý/phép/chuẩn cố định vs chuẩn theo `%HP`), hồi máu thực vs lá chắn, khống chế giải được vs Áp chế (Aleister/Arum), tàng hình thật vs ngụy trang (Elsu) vs không thể chọn, phụ thuộc tốc đánh; giữ nguyên `unknown`/`null` khi thiếu, không gán nhãn `LIVE_VN` cho giả thuyết.
  2. **Symbolic Inference Engine** (`symbolic.py`): Quy tắc `FACTS + CONDITIONS → THREAT → COUNTERMEASURE` đầy đủ 7 nhóm A–G (gồm khả năng áp dụng Tróc nã từ Ra và cảnh báo khuyết đội hình).
  3. **Case-Based Reasoning** (`cbr.py`, `data/cbr_dev_cases.json` 74 ca development): Chu trình `Retrieve → Reuse → Revise → Retain` theo vector đặc trưng cơ chế 14 chiều (không nhánh theo `case_id`), hỗ trợ loại trừ chính xác khi đánh giá chéo.
  4. **Robust Hybrid Optimizer** (`hybrid_optimizer.py` + `simulator.py`): Kết hợp ứng viên Pure Opt (mở rộng cả `khien-huyen-thoai`, `ao-choang-bang-gia`), Symbolic và CBR; đánh giá 6 trục chuẩn hóa truy vết được (có so sánh cùng ngân sách trung gian và `ra_applicability = 0` khi không chạm được mục tiêu); lọc Pareto + minimax regret + coordinate search ngọc/phù hiệu/phép (tối ưu CDR trong khoảng trống `<= 40%`, không phạt dưới 40%).
  5. **Structured Tactical Planner & Semantic Verifier** (`tactical_planner.py`, `verifier.py`): Kế hoạch 9 trường có điều kiện hiệu lực, chiến thuật `<= 50` từ không cắt ngang câu; Verifier hậu kiểm 9 ràng buộc (tướng đúng đội hình, đồ sở hữu thật, phân biệt cơ chế, cảnh báo thiếu tướng) và tự sửa tối đa 2 vòng.

### Bảng Ablation 66 ca Development (`reports/m6-v2-ablation.json`, LOO CBR, đo chung trên enhanced threat)
| Chế độ | MR S3–4 (/62) | Ra sớm (/9) | Trợ thủ chuẩn | KHT/BG (ca) | Sai cơ chế | Vi phạm CĐ | Nhắc sai tướng | Dùng đồ không có | Cảnh báo thiếu | Chiến thuật cơ chế | Warm p95 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A** (M4.3) | `22/62` (`35.5%`) | `7/9` (`77.8%`) | `54.5%` | `0` | `55/66` (`83.3%`) | `0` | `7` | `1` | `0/6` (`0%`) | `54.5%` | `264.5 ms` |
| **B** (+Graph+Sym) | `62/62` (`100%`) | `9/9` (`100%`) | `100%` | `44` | `0/66` (`0%`) | `9` | `7` | `0` | `0/6` (`0%`) | `54.5%` | `143.9 ms` |
| **C** (+CBR LOO) | `62/62` (`100%`) | `9/9` (`100%`) | `100%` | `45` | `0/66` (`0%`) | `4` | `7` | `1` | `0/6` (`0%`) | `54.5%` | `145.7 ms` |
| **D** (+Joint Opt) | `62/62` (`100%`) | `9/9` (`100%`) | `100%` | `45` | `0/66` (`0%`) | `0` | `7` | `1` | `0/6` (`0%`) | `54.5%` | `146.6 ms` |
| **E** (**Full V2**) | **`62/62` (`100%`)** | **`9/9` (`100%`)** | **`100%`** | **`45`** | **`0/66` (`0%`)** | **`0`** | **`0`** | **`0`** | **`6/6` (`100%`)** | **`100%`** | **`149.2 ms`** |

## 6. Milestone 7 — Đảm bảo chất lượng & Đóng băng Ứng viên V2 cuối cùng
- **Đính chính thước đo nội bộ (`v2_eval.py`)**: Đổi `_has_mechanism_error` / `mechanism_errors` / `support_accuracy` thành `_check_internal_rule_compliance` / `internal_rule_compliance` / `support_rule_compliance`, ghi rõ tuân thủ quy tắc nội bộ không đồng nghĩa độ chính xác cơ chế thực tế.
- **Đánh giá `require_mr_by_slot4` đa yếu tố (`symbolic.py`)**: Tách AP carry khỏi hỗ trợ/đỡ đòn gây sát thương phép nhỏ (`is_magic_carry`); xét tỷ trọng sát thương phép, đỉnh burst/poke, GP nền dự kiến (~`360` với Giày Kiên Cường vs ~`270` với Giày Hộ Vệ), và chi phí cơ hội trước `Ra`/giáp vật lý sớm. Đội thuần phép phụ (như `Helen + Zip`) không còn bị ép lên Gaia/Troy sớm.
- **Kiểm định nguồn gốc `hero_mechanisms_v2.json` (`130` tướng)**: Đính kèm `repo_evidence_layer`, `supplement_evidence_layer` (`28` `inference` `conf<=0,52`, `78` `community_or_unverified` `conf<=0,62`, `24` `official_undated_or_unresolved` `conf<=0,78`; `0` `LIVE_VN`) và `inferred_fields`; độ tin cậy quy tắc suy diễn tính trực tiếp từ bằng chứng tướng kích hoạt.
- **Tối ưu kết hợp Top-5 & độ nhạy giới hạn ứng viên (`hybrid_optimizer.py`, [m7-qa-validation.json](m7-qa-validation.json))**:
  - Đối chứng `max_candidates` trên 33 ca M5 dev cho thấy `26` bị lật `3/33` (`9,09%`, `max_util_gap=0,01749`, `p95=150,55 ms`), còn **`52` đạt `0/33` lật** (`0,00000` utility gap so với `unlimited` `62,3` ứng viên, **`p95=176,39 ms`** vs `189,15 ms`). Chọn mặc định `max_candidates=52`.
  - Thực hiện joint optimization cho **Top 5** build Pareto, đánh giá lại Simulator và tính lại `v2_axes`, `regret`, `scalar_utility` trên cùng một miền đối chứng nhất quán.
- **Đối chứng trực tiếp M4.3 vs V2 trên CÙNG Simulator (66 ca dev)**: `mean_deltas (V2 - M4.3)` cho thấy chống chịu cá nhân giảm nhẹ (`mid=-0,0110`, `late=-0,0130`, `worst=-0,0137`) để đổi lấy **`peel_utility +0,0419`** và **`anti_heal_impact +0,0821`**:
  1. `Thần khiên → Mở trói` (`26` ca): `-0,0201` `midgame_survival` (vì Simulator cộng sẵn `680–1800` khiên cá nhân ở `t=0` cho Thần khiên) nhưng **`+0,0462` `peel_utility`**.
  2. Chuyển slot 3–4 sang `Ra` sớm (`8` ca): `-0,0364` HP cá nhân tại `t=0` nhưng **`+0,3778` `anti_heal_impact`**.
  3. Dùng `Khiên huyền thoại` (`40` ca): `-0,0132` HP thô (`0 HP`, `+360` giáp, `+20%` CDR) nhưng **`+0,0276` `peel_utility`**.
- **Kết quả Ablation cuối (66 ca, `reports/m6-v2-ablation.json`)**: Chế độ **E (Full V2)** đạt **`100%` tuân thủ quy tắc nội bộ** (`57/57` MR S3–4 thực thụ, `9/9` Ra sớm, `100%` trợ thủ theo luật), `0` vi phạm cứng, `0` nhắc sai tướng, `0` hướng dẫn đồ không sở hữu, `6/6` cảnh báo thiếu tướng, **`100%` chiến thuật `<= 50` từ** không cắt câu, **`warm p95 = 189,53 ms`** (`max = 196,75 ms`).
- **Kiểm định tổng hợp & Đóng băng EXE M7**: `ruff` `0` lỗi, `validate` `880` tệp (`0` drift), `pytest` **`86 passed`** (`144,05s`, gồm `test_milestone7_qa.py` quét ngẫu nhiên **50 đội hình 1–5 tướng** với `0` vi phạm & `p95 < 1s`), EXE ghi đè tại `D:\item_build\dist\Thane Intelligence Engine.exe` (`29,01 MB`, parity **`4/4`**, shortcut giữ nguyên). Mọi khẳng định vượt ChatGPT chờ holdout độc lập **Milestone 8** từ giáo sư.

## 7. Milestone 8 — Nghiệm thu cuối cùng (Holdout độc lập 33 ca)
- **Tập holdout & Ứng viên đóng băng**: [evaluations/thane_holdout_v2.json](file:///d:/item_build/evaluations/thane_holdout_v2.json) (`holdout_id = professor_holdout_m8_v2_frozen_v1`, `33` ca `V2-01..V2-33`, SHA-256 `4bb4a6df4c55a269f77f54da2d06295897a2ff1f12bb96dce64c6a2ae6958620`, `0/33` trùng khớp với toàn bộ tập dev/CBR/pilot cũ). Ứng viên **Hybrid V2** giữ nguyên bản đóng băng tại `5ccf526b` (`33/33` `ranker_used=hybrid_v2`, không sửa thuật toán, dữ liệu hay EXE). Báo cáo giải mã chính thức lưu tại [blind-chatgpt-m8-result.json](blind-chatgpt-m8-result.json); kết quả M5 ([blind-chatgpt-result.json](blind-chatgpt-result.json)) được bảo toàn nguyên vẹn.
- **Tính toàn vẹn phiếu chấm**: Xác minh `66/66` dòng hợp lệ (`0` vi phạm gate) ở cả hai kênh từ giám khảo `G1` (`track1_scores_g1.csv` SHA-256 `fddc41ef...`, `track2_scores_g1.csv` SHA-256 `5b236a95...`). Không có giám khảo `G2`.

### Tổng hợp hai kênh chấm mù (Hybrid V2 vs ChatGPT)
| Kênh chấm | Thang điểm | W / T / L (V2 vs ChatGPT) | TB Hybrid V2 | TB ChatGPT | Chênh lệch (`V2 - GPT`) | Bootstrap 95% CI (`2000`, `seed=42`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Track 1 — Build-Only** *(Nghiệm thu chính)* | `4,0` | **`3` – `24` – `6`** | `3,7879` | `3,9091` | **`-0,1212`** | **`[-0,3333, +0,0606]`** *(vắt qua 0)* |
| **Track 2 — Cơ chế, Chiến thuật & Bất định** | `6,0` | **`0` – `2` – `31`** | `4,1818` | `6,0000` | **`-1,8182`** | **`[-2,1212, -1,5152]`** |

### Kết quả theo 5 tiêu chí (thang tối đa `2,0`/tiêu chí)
| Kênh | Tiêu chí | TB Hybrid V2 | TB ChatGPT | Chênh lệch (`V2 - GPT`) |
| :--- | :--- | :---: | :---: | :---: |
| Track 1 | `slot3_4_gold_path` | `1,8182` | `1,9394` | `-0,1212` |
| Track 1 | `support_boots_choice` | `1,9697` | `1,9697` | **`+0,0000`** *(hòa tuyệt đối)* |
| Track 2 | `mechanism_accuracy` | `1,3333` | `2,0000` | `-0,6667` |
| Track 2 | `tactical_quality` | `1,3939` | `2,0000` | `-0,6061` |
| Track 2 | `uncertainty_honesty` | `1,4545` | `2,0000` | `-0,5455` |

### Kết quả theo 11 nhóm tình huống (`3` ca/nhóm)
| Nhóm tình huống | Track 1 (`W/T/L`, `V2` vs `GPT`, Δ) | Track 2 (`W/T/L`, `V2` vs `GPT`, Δ) |
| :--- | :---: | :---: |
| `heavy_healing` | `1/2/0` (`4,000` vs `3,667`, `+0,333`) | `0/0/3` (`4,667` vs `6,000`, `-1,333`) |
| `hp_scaled_true_damage` | `1/2/0` (`4,000` vs `3,667`, `+0,333`) | `0/0/3` (`4,333` vs `6,000`, `-1,667`) |
| `heavy_shielding` | `0/3/0` (`4,000` vs `4,000`, `0,000`) | `0/1/2` (`4,667` vs `6,000`, `-1,333`) |
| `magic_burst` | `0/3/0` (`4,000` vs `4,000`, `0,000`) | `0/0/3` (`4,333` vs `6,000`, `-1,667`) |
| `sustained_poke` | `0/3/0` (`4,000` vs `4,000`, `0,000`) | `0/0/3` (`3,333` vs `6,000`, `-2,667`) |
| `partial_missing_enemies` | `0/3/0` (`4,000` vs `4,000`, `0,000`) | `0/1/2` (`5,333` vs `6,000`, `-0,667`) |
| `mixed_composition` | `1/1/1` (`3,667` vs `3,667`, `0,000`) | `0/0/3` (`4,000` vs `6,000`, `-2,000`) |
| `chain_hard_cc` | `0/2/1` (`3,667` vs `4,000`, `-0,333`) | `0/0/3` (`4,333` vs `6,000`, `-1,667`) |
| `stealth_assassination` | `0/2/1` (`3,667` vs `4,000`, `-0,333`) | `0/0/3` (`3,333` vs `6,000`, `-2,667`) |
| `fixed_true_damage` | `0/2/1` (`3,333` vs `4,000`, `-0,667`) | `0/0/3` (`3,667` vs `6,000`, `-2,333`) |
| `physical_burst` | `0/1/2` (`3,333` vs `4,000`, `-0,667`) | `0/0/3` (`4,000` vs `6,000`, `-2,000`) |

- **Chi tiết thắng/thua Track 1**: V2 thắng ở `V2-14`, `V2-16`, `V2-29` (lên kháng phép kịp trước Natalya/Bolt Baron, chọn `Mở trói` thay `Hồi huyết`); thua ở `V2-02`, `V2-03` (ưu tiên `Gaia` sớm trước 1 pháp sư khi địch có 3 vật lý), `V2-22`, `V2-26` (chọn `Gaia` thay `Troy` trước dồn phép), `V2-12`, `V2-28` (thiếu `Ra` trước hồi/cận chiến).
- **Kết luận nghiệm thu M8**: **KHÔNG ĐẠT** mục tiêu vượt ChatGPT (`Track 1 Δ = -0,1212`, cận dưới 95% CI `-0,3333 <= 0`). Tuy nhiên, về chất lượng quyết định trang bị (**Track 1**), Hybrid V2 cải thiện vượt bậc từ `2W–1T–30L` (M5) lên **`3W–24T–6L` (hòa thống kê, ngang ngửa ở `27/33` ca)** và chạy offline hoàn toàn (`< 200 ms`). Ở **Track 2**, V2 thua rõ (`4,1818` vs `6,0000`) do giải thích ngắn gọn theo mẫu luật, thiếu chi tiết cơ chế từng tướng chưa xác minh.
- **Giới hạn phương pháp chấm (1 giám khảo AI `G1`)**: (1) Không có giám khảo thứ hai nên không đo được độ đồng thuận liên giám khảo (Cohen's kappa / ICC); (2) ChatGPT đạt trần tuyệt đối `6,0000/6,0000` trên cả `33/33` ca ở Track 2, gợi ý nguy cơ hiệu ứng trần và thiên lệch văn phong của giám khảo LLM; (3) Cỡ mẫu `n=33` (`3` ca/nhóm) và thiếu nhãn kết quả thực chiến PvP trên máy chủ `LIVE_VN`. **Kết thúc Milestone 8.**
