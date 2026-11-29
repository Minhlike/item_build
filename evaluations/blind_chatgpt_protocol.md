# Giao Thức Đối Chứng Mù: Pure Optimizer vs ChatGPT Cloud

## Mục tiêu
Đánh giá công bằng chất lượng quyết định của **Pure Optimizer** so với **ChatGPT Cloud** sử dụng **cùng kho tri thức** (`vn-2026-11-26`, cùng SHA), không dùng điểm của chính Simulator làm tiêu chí duy nhất.

## Quy trình làm mù (Blinding)
1. Chọn ngẫu nhiên 15–20 đội hình từ `evaluations/independent_benchmark_v1.json` (phủ đủ 11 nhóm tình huống).
2. Sinh khuyến nghị từ:
   - **Hệ thống A/B ngẫu nhiên**: một bên là `uv run item-build advise "<đội hình>" --fast-draft --explain`, bên kia là ChatGPT Cloud đọc `prompts/cloud_bootstrap.md` tại cùng SHA.
3. Chuẩn hóa định dạng đầu ra cả hai về cùng mẫu:
   - 6 món theo thứ tự + chấm màu
   - Phù hiệu, bảng ngọc, phép bổ trợ
   - Chiến thuật Fast Draft (<= 50 từ) & giải thích ngắn
4. Gán nhãn ẩn `Option X` / `Option Y` (trộn ngẫu nhiên theo từng ca, lưu khóa giải mã riêng).
5. Người đánh giá độc lập (chủ dự án hoặc chuyên gia rank Cao Thủ/Chiến Tướng trở lên) chấm điểm từng ca theo **Rubric 6 tiêu chí** dưới đây trước khi mở khóa.

## Rubric chấm điểm (Thang 0–2 cho mỗi tiêu chí, tối đa 12 điểm/ca)
1. **Hợp lệ ràng buộc cứng (Pass/Fail bắt buộc)**: Đủ 6 món, có trợ thủ, không Giáp thống khổ, không kích hoạt thủ công ngoài trợ thủ, không Gaia+Troy, không vượt trần CDR 40%, không trùng nội tại. *(Vi phạm -> 0 điểm toàn ca).*
2. **Chất lượng mốc vàng Slot 3–4 (0–2)**: Hai món phòng thủ đầu có xử lý đúng nguồn sát thương chủ đạo và mốc vàng giữa trận không?
3. **Độ chính xác cơ chế tướng (0–2)**: Phân biệt đúng sát thương phép/vật lý/chuẩn %HP, hồi máu vs lá chắn, tàng hình vs không thể chọn?
4. **Hợp lý của Đồ trợ thủ & Giày (0–2)**: Chọn Mở trói / Thần khiên / Ma nhãn và Giày kiên cường / Hộ vệ hợp tình huống?
5. **Tính thực chiến của chiến thuật (0–2)**: Nêu đúng hành động đầu/giữa/cuối trận, điều kiện giữ chiêu (Florentino, Nakroth, Hayate, Tulen...) và tránh nói chung chung?
6. **Trung thực với dữ kiện thiếu (0–2)**: Không bịa chỉ số, không đánh đồng giả định với `LIVE_VN`?

## Chỉ số báo cáo bắt buộc
- Tỷ lệ vi phạm ràng buộc cứng (%)
- Win-rate / Tie-rate / Loss-rate đối đầu mù theo **từng nhóm trong 11 nhóm đội hình**
- Điểm trung bình từng tiêu chí trong Rubric
- Thời gian phản hồi thực tế (End-to-end latency)
