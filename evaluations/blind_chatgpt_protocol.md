# Giao Thức Đối Chứng Mù: Pure Optimizer vs ChatGPT Cloud

## Nguyên tắc bảo mật tập holdout
- Bộ 33 đội hình trong `evaluations/independent_benchmark_v1.json` đã được dùng để phân tích sai lệch ở Milestone 2 nên nay chuyển thành **development benchmark**, không dùng làm bằng chứng kiểm định mù cuối cùng.
- Kiểm định mù cuối cùng sử dụng **tập holdout mới do giáo sư giám sát cung cấp** theo mẫu [holdout_template.json](holdout_template.json).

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
