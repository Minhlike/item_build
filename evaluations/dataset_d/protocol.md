# Giao Thức Thu Thập Dataset D (Phòng Tập Liên Quân Mobile VN)

> **Trạng thái hiện tại**: `calibration_pending`. Chưa có dữ liệu phòng tập thực tế nào được ghi nhận; không tự tạo dữ liệu giả.

## Mục tiêu
Thu thập **18 phép thử có kiểm soát** (12 phép thử hiệu chỉnh `calibration` + 6 phép thử giữ lại kiểm định `validation`) trong chế độ **Đấu Tập** (server VN, đúng bản vá `vn-2026-11-26`) để phân giải các tham số chưa xác minh có độ nhạy cao nhất với quyết định lên đồ Thane SP.

## Quy tắc thực hành cho chủ dự án
1. Mở **Đấu Tập**, chọn **Thane** (hoặc tướng thử sát thương ở phe đối phương), tắt AI tự đánh khi đo cơ bản.
2. Ghi lại **đúng** cấp độ (`1`, `9`, `12`, `15`), bảng ngọc (ưu tiên để trống ngọc nếu đo chỉ số gốc, hoặc ghi đúng tên ngọc), phù hiệu và danh sách trang bị.
3. Chụp màn hình bảng chỉ số (HP tối đa, Giáp, Giáp phép) và con số sát thương/hồi máu bật lên trong giao tranh.
4. Điền kết quả vào bản sao của [template.jsonl](template.jsonl) rồi chạy:
   ```sh
   uv run item-build validate-dataset-d <duong-dan-file.jsonl>
   ```

## Danh sách 18 phép thử bắt buộc

### Nhóm Calibration (12 phép thử: `D-01` .. `D-12`)
1. **`D-01` — Chỉ số gốc Thane (Cấp 1, 9, 12, 15)**: Không đồ, không ngọc, ghi HP tối đa, Giáp, Giáp phép tại từng mốc cấp.
2. **`D-02` — Nội tại Thane (Vương quyền)**: Để trụ/bot đánh xuống dưới ngưỡng kích hoạt nội tại; ghi mốc %HP kích hoạt, tổng hồi máu mỗi nhịp và thời gian hồi nội tại (ICD).
3. **`D-03` — Huân chương Troy (Lá chắn phép theo cấp & điều kiện OOC)**: Đo lượng lá chắn phép tại cấp 9 và cấp 15, xác nhận thời gian rời giao tranh để hồi lại lá chắn và kiểm tra có bị phá bởi 1 đòn cấu rỉa phép hay không.
4. **`D-04` — Giáp Gaia (Hồi phục & Huyết thống)**: Bật nhận 1 đòn ở mức HP cao (~90%) và HP thấp (~30%) tại cấp 12; đo lượng hồi sau 2 giây và xác nhận ICD 10 giây.
5. **`D-05` — Khiên thất truyền vs Giày hộ vệ (Sát thương vật lý đánh thường)**: Cho xạ thủ bot bắn thường ở cấp 12 khi Thane cầm: (a) không đồ, (b) chỉ Giày hộ vệ, (c) chỉ Khiên thất truyền; ghi sát thương mỗi phát bắn và số phát/giây thực tế.
6. **`D-06` — Áo choàng thần Ra (Hỏa diệm & Giảm hồi 40%)**: Cho bot Helen/Florentino đứng trong tầm Hỏa diệm, đo lượng hồi máu khi có và không có Hỏa diệm; kiểm tra tầm đốt thực tế.
7. **`D-07` — Phù chú trường sinh (Trong giao tranh 1% vs Ngoài giao tranh 4%)**: Đo nhịp hồi mỗi 2 giây ngay sau khi nhận sát thương và sau khi thoát giao tranh >= 3 giây; xác nhận hai mức không cộng dồn.
8. **`D-08` — Khiên Thánh Quang (Giá cửa hàng & Lá chắn đồng đội)**: Xác minh giá mua chính xác trong cửa hàng VN và lượng lá chắn tạo cho Thane + đồng minh khi có/không có đồng minh bên cạnh.
9. **`D-09` — Đại địa thần khiên vs Đại địa Mở trói**: Đo lượng lá chắn thực tế của Thần khiên ở cấp 9/15 và kiểm tra Mở trói có giải được chuỗi khống chế mục tiêu (ví dụ Điêu Thuyền / Aleister S1) và giữ cửa sổ miễn khống 0.5s hay không.
10. **`D-10` — Đại địa ma nhãn vs Tàng hình**: Bật Ma nhãn gần Ngộ Không / Kaine đang tàng hình; xác nhận bán kính phát hiện và sát thương %HP hiện tại.
11. **`D-11` — Công thức giáp & xuyên giáp**: Kiểm tra sát thương vật lý nhận vào ở 2 mốc Giáp (ví dụ 300 vs 800) để hiệu chỉnh hằng số `armor_k` (mặc định surrogate `600`).
12. **`D-12` — Trần giảm hồi chiêu (CDR Cap)**: Trang bị Giày thuật sĩ (15%) + Khiên huyền thoại (20%) + Khiên Thánh Quang (10%) (tổng 45%), kiểm tra bảng chỉ số có khóa ở 40% hay không.

### Nhóm Validation giữ lại (6 phép thử: `D-13` .. `D-18`)
13. **`D-13` — Giao tranh liên tiếp 2 đợt (Troy vỡ ở đợt 1)**: Cấu rỉa vỡ khiên Troy ở đợt 1, chờ 4 giây vào đợt 2; so sánh HP còn lại giữa **Troy** và **Giáp Gaia** ở slot 3.
14. **`D-14` — Đối đầu sát thương chuẩn %HP (Florentino)**: Đo HP mất khi cầm **Phù chú (+1500 HP, +150 Giáp)** vs **Khiên thất truyền (+1200 HP, +275 Giáp)** trước combo có múa hoa Florentino.
15. **`D-15` — Giảm hồi phục vs Lá chắn (Alice / Xeniel)**: Kiểm tra Hỏa diệm của **Áo choàng thần Ra** không làm giảm giá trị lá chắn tạo ra.
16. **`D-16` — Sát thương chí mạng + Giày hộ vệ**: Cho Ngộ Không/Violet bắn chí mạng khi Thane mang **Giày hộ vệ** vs **Giày kiên cường**; đo mức giảm sát thương thực tế.
17. **`D-17` — Tương tác Cứu viện (Rừng nguyên sinh) + Giáp Gaia**: Kiểm tra hồi máu từ phù hiệu và nội tại Gaia có chịu đồng thời cùng một cửa sổ giảm hồi 40% hay không.
18. **`D-18` — Lộ trình slot 3–4 ở mốc ~6.850 vàng**: So sánh độ lì thực tế tại cấp 11 với bộ 4 món `(Mở trói + Giày hộ vệ + Khiên thất truyền + Gaia)` so với `(Thần khiên + Giày hộ vệ + Troy + Ra)`.
