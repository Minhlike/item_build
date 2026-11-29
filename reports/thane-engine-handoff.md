# Handoff — Thane Intelligence Engine (Milestone 4 Gate)

- **Phase hiện tại**: Đang thực hiện **Milestone 4 — Thane SP Empirical Validation** (đã hoàn thành phần kiểm toán độc lập + ghi nhận phản hồi sau trận trong app; **dừng tại cổng chờ dữ liệu thực tế Dataset D từ chủ dự án và holdout/đầu ra ChatGPT từ giáo sư**).
- **Branch**: `phat-trien/thane-intelligence-engine`
- **PR**: `https://github.com/Minhlike/item_build/pull/2` (base: `phat-trien/kho-tri-thuc`, chưa merge)
- **Checkpoints & Freeze bảo toàn**: Milestone 1 (`9bac8c6374edc6e58d645bcac004e54ce6ac84a2`), Milestone 2 (`129ff00c6e0537581bffbcd816acf3ccbbafc254`), Milestone 3 (`6ce10bec5c841c0d480cd8b102f5470f71670175`), Milestone 3.1 Freeze (`8321e50635da59b95bd46b70fedf30b84bd3bd47`, `reports/experiment-freeze-manifest.json` 26/26 SHA-256 nguyên vẹn), `models/pilot_v1/`, `models/pilot_v2/`.

## 1. Đối chiếu nguồn ngoài (Milestone 4)
Đã kiểm tra lại trên `lienquan.garena.vn` và `tierlq.com`:
- **Đã xác nhận `LIVE_VN`**: bộ chiêu 1–3 và nội tại Thane (trừ số ngưỡng/chu kỳ nội tại), chỉ số & nội tại *Quang thuẫn* Khiên Thánh Quang (`250–500 + 4% máu tối đa`, `+50%` khi đứng một mình), cơ chế giảm hồi phục 40% trong 3s của Áo choàng thần Ra.
- **Vẫn thiếu trên nguồn công khai (bắt buộc đo trong client VN)**: chỉ số gốc & tăng trưởng cấp 1–15 của Thane (`D-01`), ngưỡng %HP + lượng hồi + hồi chiêu nội tại Thane (`D-02`), lá chắn theo cấp & OOC Huân chương Troy (`D-03`), giá vàng Khiên Thánh Quang trên shop VN (`D-08`, nguồn `tierlq.com` ghi `2.040g` vẫn là `community_or_unverified`), và thứ tự xuyên giáp thực tế (`D-11`).

## 2. Kiểm định quyết định Pure Optimizer hiện tại (`8321e50`, trước hiệu chỉnh Dataset D)
Kiểm tra 9 đội hình đại diện cho 8 câu hỏi thực chiến và các mốc vàng slot 3–4 (`4.640–7.110g`):
- **Điểm đạt**: 0 vi phạm ràng buộc cứng, CDR <= 40% (`13–23%`), giữ bảng ngọc/phù hiệu Rừng nguyên sinh đồng bộ và tính mốc vàng đầu/giữa trận (`4.640–4.920g` tại slot 3, `6.700–7.110g` tại slot 4).
- **5 sai lệch ứng viên cần xử lý có kiểm chứng sau khi có Dataset D (không sửa mò trước dữ liệu)**:
  1. Đội tàng hình (`Kaine`, `Ngộ Không`, `Quillen`) vẫn chọn `Đại địa thần khiên` thay vì `Đại địa ma nhãn`.
  2. Đội 3 hồi phục (`Helen`, `Veres`, `Taara`) đẩy `Áo choàng thần Ra` xuống slot 4 sau `Phù chú trường sinh` thay vì ưu tiên slot 3.
  3. Đội cấu rỉa phép kéo dài (`Yue`, `Kahlii`, `Sephera`) vẫn lấy `Huân chương Troy` thay vì cân nhắc `Giáp Gaia` theo tần suất vỡ khiên.
  4. Đội sát thương chuẩn theo %HP (`Florentino`, `Hayate`, `Maloch`, `Lauriel`) bỏ qua `Phù chú trường sinh` ở slot cuối.
  5. Đội nhiều khống chế phép (`Aleister`, `Grakk`, `Điêu Thuyền`, `Gildur`) vẫn lấy `Giày hộ vệ` thay vì `Giày kiên cường`.

## 3. Học từ sử dụng thực tế (Offline, không auto-tune theo thắng/thua)
- Tích hợp hộp thoại **"Ghi nhận sau trận"** ngay trong `Thane Intelligence Engine.exe` (lưu tại `%LOCALAPPDATA%\ThaneIntelligenceEngine\match_history.jsonl`, hoặc `.local/match_history.jsonl` khi chạy từ mã nguồn), ghi đủ 8 trường: đội hình địch, build đề xuất, build thực tế, thắng/thua, giai đoạn thiếu chống chịu, tướng khó nhất, trang bị chưa phù hợp, nhận xét tùy chọn (`auto_tune_enabled: false`).

## 4. Dữ liệu cần cung cấp để mở khóa nghiệm thu Milestone 4
1. **Từ chủ dự án (ưu tiên ảnh chụp màn hình theo [START_HERE_DATASET_D.md](../START_HERE_DATASET_D.md))**:
   - Ảnh bảng chỉ số Thane cấp `1`, `12`, `15` không đồ (`D-01`) + shop Khiên Thánh Quang & thanh máu khi kích lá chắn solo (`D-08`).
   - Ảnh/clip Huân chương Troy cấp `9`, `15` & thời gian hồi OOC (`D-03`), nhịp hồi Phù chú trong/ngoài giao tranh (`D-07`), hồi Giáp Gaia ở máu cao/thấp (`D-04`), nội tại Thane (`D-02`), sát thương đánh thường ở 2 mốc giáp (`D-11`).
   - Nhật ký vài trận rank thực tế qua nút **"Ghi nhận sau trận"** trên app Windows.
2. **Từ giáo sư giám sát**:
   - Tập holdout độc lập (theo `evaluations/holdout_template.json`) và JSON đầu ra ChatGPT để chạy `blind-prepare` & `blind-score` và báo cáo đầy đủ W/T/L, cơ chế, mốc vàng, chiến thuật, tốc độ và các ca thua ChatGPT.
