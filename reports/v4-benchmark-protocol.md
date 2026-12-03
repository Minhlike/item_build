# GIAO THỨC KIỂM ĐỊNH ĐỘC LẬP V4 FINAL (ĐĂNG KÝ TRƯỚC)

- **Trạng thái**: Đăng ký trước khi đóng băng V4 và trước khi giáo sư cung cấp tập holdout mới (`0` rò rỉ dữ liệu).
- **Bốn hệ thống đối chứng**:
  1. `V2 Frozen` (`5ccf526bb4d173891ad2899665be4dcf7ca94658`)
  2. `V3.1` (`30a92eaeab61046c5035fa600e95324986898ace`)
  3. `V4 Final` (ứng viên đóng băng hiện tại)
  4. `ChatGPT Independent` (cùng kho tri thức VN và ràng buộc, độc lập hoàn toàn)

## 1. Cỡ mẫu, Phân tầng & Chống rò rỉ
- **Cỡ mẫu**: Mục tiêu `N = 36` ca (tối thiểu `33`, tối đa `40`), phủ 9 nhóm tình huống: vật lý/chí mạng, sốc/cấu rỉa phép, hồi máu + lá chắn song song, thuần lá chắn không hồi máu nặng, tàng hình thật vs ngụy trang/không thể chọn, áp chế vs khống chế giải được, chuẩn cố định vs chuẩn %HP, cơ động cấu rỉa vs lao dồn, và đội hình khuyết `1–4` tướng.
- **Độc lập tuyệt đối**: Khớp 0% với `evaluations/thane_holdout_v2.json` (M8), `GOLDEN_CASES`, kho CBR gốc, và 24 ca chẩn đoán trong `run_v4_ablation.py`.

## 2. Chấm mù & Tách tính hợp lệ khỏi chất lượng quyết định
- Gán nhãn ngẫu nhiên `Sys-A..D` theo từng ca với khóa niêm phong; chuẩn hóa cùng định dạng Markdown card để tránh thiên lệch văn phong/độ dài; ẩn toàn bộ điểm nội bộ simulator và nhãn nhóm tình huống.
- **Không dùng Simulator hoặc Symbolic Reasoner của V4 làm giám khảo duy nhất**: bắt buộc giám khảo độc lập chấm theo rubric cố định (khuyến nghị 2 giám khảo hoặc đối soát kiểm định độc lập kèm độ đồng thuận).
- **Track 0 — Cổng hợp lệ (Tách riêng)**: Ghi nhận độc lập lỗi vi phạm trang bị cứng, trần CDR 40% và chính sách ngọc 4%/10% MS (`!= 0% MS`). Các ca vi phạm 0% MS của `V2 Frozen` và `V3.1` nguyên bản được ghi rõ ở Track 0 nhưng vẫn chấm Track 1 & Track 2 đầy đủ để không đánh đồng lỗi định dạng ngọc cũ với chất lượng lên đồ.

## 3. Rubric & Trọng số (Tổng 10.0 điểm)
- **Track 1 — Chất lượng quyết định trang bị & cấu hình (6.0 điểm; trọng số 60% — Tiêu chí nghiệm thu chính)**:
  1. Hỗ trợ & Giày (`1.0đ`)
  2. Thứ tự slot 3–4 & đường cong vàng (`1.5đ`)
  3. Kháng phép mốc 3–4 & Gaia vs Troy (`1.0đ`)
  4. Giảm hồi máu & bảo vệ chống lên Ra nhầm trên đội thuần khiên (`1.0đ`)
  5. Ngọc tím 4%/10% MS thích ứng & Xanh/Đỏ chuẩn CDR (`1.0đ`)
  6. Phép bổ trợ & Phù hiệu (`0.5đ`)
- **Track 2 — Cơ chế, Chiến thuật & Trung thực bất định (4.0 điểm; trọng số 40%)**:
  7. Cơ chế kỹ năng & tương tác phối hợp địch (`1.5đ`)
  8. Chiến thuật thực chiến, Mid đầu trận & Fast Draft `<= 50` từ (`1.5đ`)
  9. Trung thực bất định, cảnh báo khuyết đội hình & không bịa `LIVE_VN` (`1.0đ`)

## 4. Quy tắc thống kê & Nghiệm thu (Paired Bootstrap `B = 10.000`, `seed = 20261130`, `95% CI`)
- **Xử lý trường hợp hòa**: Báo cáo đồng thời **Exact W/T/L** (`|delta| < 1e-9`) và **Tolerance-band W/T/L** (`|delta| <= 0.25`), kết hợp kiểm định non-inferiority khi tỷ lệ hòa cao.
- **Tiêu chí vượt trội (Superiority) so với `ChatGPT Independent`**:
  - `V4 Final` đạt `0` vi phạm Track 0;
  - Chênh lệch trung bình ghép cặp (`V4 Final - ChatGPT`) **dương** và cận dưới `95% CI > 0` ở cả **Track 1 (6.0đ)** lẫn **Tổng điểm (10.0đ)**;
  - **Track 2 (4.0đ)** đạt tối thiểu non-inferiority (cận dưới `95% CI >= -0.20`).
- **Cổng không thoái lui so với `V2 Frozen` & `V3.1`**: Cận dưới `95% CI >= -0.15` ở Track 1 & Track 2, đồng thời cải thiện rõ rệt Track 0 (ngọc 4%/10% MS) và các nhóm cơ chế hồi máu kép/tàng hình/áp chế.
