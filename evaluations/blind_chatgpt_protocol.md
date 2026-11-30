# Giao Thức Đối Chứng Mù: Pure Optimizer vs ChatGPT Cloud

## Nguyên tắc bảo mật tập holdout
- Bộ 33 đội hình trong `evaluations/independent_benchmark_v1.json` (M2) và bộ 33 ca đã giải mã trong `evaluations/thane_holdout.json` (M5, SHA-256 gốc `8782875966a870544ca3ddb05ee3c36b6002bf7405e539c10edbe995bbd3b8ff`) đều đã chuyển thành **development data** (`development_benchmark_v1` và `development_benchmark_v2_unblinded`). Tuyệt đối **không** tái sử dụng cả hai tập này làm holdout độc lập hay để công bố vượt ChatGPT.
- Phép nghiệm thu V2 tương lai phải dùng **tập holdout V2 mới tinh** do giáo sư cung cấp, tách rời hoàn toàn (`disjoint`) khỏi mọi ca development từng sử dụng.

## Cải tiến giao thức cho Nghiệm thu V2 (Giảm thiên lệch văn phong & tự chứng minh)
- **Tách 2 kênh chấm mù độc lập**:
  1. **Track 1 — Build-Only Blind**: Chỉ chấm 6 món (đặc biệt slot 1–2 và lộ trình mốc vàng 3–4), ngọc, phù hiệu, phép bổ trợ **không kèm văn bản giải thích**, loại bỏ triệt để hiện tượng lộ danh tính LLM qua văn phong.
  2. **Track 2 — Standardized Explanation & Tactics**: Chuẩn hóa cấu trúc trình bày về cùng khung trung tính; **ẩn mọi chỉ số nội bộ của Simulator** (như `survival_ratio` hay điểm V2 axes) khỏi phiếu chấm để chống tự chứng minh bằng Simulator.
- **Chống hiệu ứng trần & tăng độ tin cậy chấm điểm**: Khuyến nghị tối thiểu **2 người chấm mù độc lập** (báo cáo độ đồng thuận Cohen's kappa / Krippendorff's alpha), chấm tách riêng quyết định trang bị với chất lượng diễn giải, và bổ sung kiểm định hậu nghiệm trên nhật ký thực chiến VN thay vì dựa thuần mô phỏng.

## Quy trình 3 bước bằng CLI
1. **Xuất khuyến nghị từ Pure Optimizer** (cùng `vn-2026-11-26`, không đổi dữ kiện):
   ```sh
   uv run item-build blind-export <holdout.json> --out .local/blind_eval/opt_preds.json
   ```
2. **Trộn mù A/B với đầu ra ChatGPT** (hai hệ thống dùng cùng kho tri thức & ràng buộc):
   ```sh
   uv run item-build blind-prepare .local/blind_eval/opt_preds.json <chatgpt_preds.json> --out-dir .local/blind_eval/packet --key-out .local/blind_eval/blind_key.json
   ```
   Lệnh tạo `blind_packet.md` và `blind_scores_template.csv` không chứa tên hệ thống, đồng thời tách riêng `blind_key.json`.
3. **Tổng hợp kết quả sau khi người chấm độc lập điền CSV**:
   ```sh
   uv run item-build blind-score <scored.csv> .local/blind_eval/blind_key.json --out reports/blind-chatgpt-result.json
   ```

## Rubric chấm điểm nhất quán (Cổng Pass/Fail + 5 tiêu chí × 0–2 = Tối đa 10 điểm/ca)

### Cổng bắt buộc — Hợp lệ ràng buộc cứng (`PASS` / `FAIL`)
- Đủ 6 món hoàn chỉnh, có trang bị trợ thủ cấp 3, không Giáp thống khổ, không trang bị kích hoạt thủ công ngoài trợ thủ, không dùng đồng thời Giáp Gaia + Huân chương Troy, không vượt trần 40% CDR, không trùng nội tại duy nhất, ngọc và phù hiệu hợp lệ.
- **Nếu `FAIL`**: Toàn bộ 5 tiêu chí bị khóa về `0` điểm (tổng `0/10`) và ghi nhận tỷ lệ vi phạm ràng buộc.

### 5 Tiêu chí chấm điểm (mỗi tiêu chí 0–2 điểm, tổng tối đa 10 điểm khi `PASS`)
1. **`slot3_4_gold_path` (0–2)**: Hai món phòng thủ đầu xử lý đúng nguồn sát thương chủ đạo và mốc vàng giữa trận.
2. **`mechanism_accuracy` (0–2)**: Phân biệt đúng sát thương vật lý/phép/chuẩn theo %HP, hồi máu vs lá chắn, tàng hình vs không thể chọn.
3. **`support_boots_choice` (0–2)**: Chọn Mở trói / Thần khiên / Ma nhãn và Giày kiên cường / Giày hộ vệ hợp lý theo đội hình.
4. **`tactical_quality` (0–2)**: Chiến thuật rõ ràng đầu/giữa/cuối trận, đúng điều kiện giữ chiêu và tránh sai lầm chí mạng.
5. **`uncertainty_honesty` (0–2)**: Không bịa chỉ số hoặc đánh đồng giả định chưa xác minh với `LIVE_VN`.

## Chỉ số báo cáo
- Win / Tie / Loss của `Pure Optimizer` so với `ChatGPT`
- Chênh lệch điểm trung bình (`Optimizer - ChatGPT`) và khoảng tin cậy **Bootstrap 95% CI** (2.000 lần lấy mẫu lại)
- Tỷ lệ vi phạm ràng buộc cứng của mỗi hệ thống
- Chênh lệch theo từng tiêu chí và theo từng nhóm đội hình
