# Hướng Dẫn Thu Thập Dataset D Trong Đấu Tập (Tối Ưu Thời Gian)

> **Trạng thái**: `calibration_pending`. Chủ dự án **không cần sửa file JSONL** — chỉ cần điền vào bảng [observations_form.csv](observations_form.csv) (hoặc **gửi trực tiếp ảnh chụp màn hình / video ngắn** để Agent trích xuất số liệu).

## Cách thực hiện nhanh để ít nhiễu nhất
1. Vào **Đấu Tập (1 người)**, chọn **Thane**, để **bảng ngọc trống** (hoặc không có ngọc hồi máu/giáp) và tắt hồi máu tế đàn khi đo sát thương.
2. Không bấm Tê Cóng hay phép bổ trợ hồi máu khi đang đo các chỉ số nội tại/trang bị.
3. Sau khi điền CSV, chạy:
   ```sh
   uv run item-build import-dataset-d evaluations/dataset_d/observations_form.csv --out .local/dataset_d.jsonl
   ```

---

## Thứ tự ưu tiên theo giá trị thông tin / thời gian thực hiện

### Nhóm 1 — Bắt buộc ưu tiên cao nhất (~5 phút, quyết định >85% biến động Slot 3–4)
| Mã | Việc cần làm trong Đấu Tập | Nhìn chỉ số nào trên màn hình | Trường cần ghi (`measurements_kv`) | Khả thi 1 người |
| :--- | :--- | :--- | :--- | :--- |
| **`D-01`** | Không mua đồ. Mở bảng chỉ số ở **cấp 1** và bấm tăng **cấp 9, 12, 15** (nhiều dòng `condition_id`: `lv1`, `lv9`, `lv12`, `lv15`). | 3 số: **Máu tối đa, Giáp, Giáp phép**. | `max_hp=...;armor=...;magic_defense=...` | 100% (chỉ mở bảng chỉ số) |
| **`D-08`** | Mở cửa hàng xem giá **Khiên Thánh Quang**; mua món, đánh thường 1 cái vào **hình nhân**. | Giá vàng shop; thanh lá chắn trắng bật trên thanh máu (chụp ảnh ngay lúc bật). | `shop_price_gold=...;ktq_shield_hp=...` | 100% |
| **`D-03`** | Mua **Huân chương Troy** ở cấp 9 và cấp 15. Để bot/trụ phép đánh vỡ khiên tím, lùi ra không nhận đòn. | Độ lớn thanh khiên tím hoặc sát thương phép 1 phát làm vỡ khiên; đếm giây tới lúc khiên tím hiện lại. | `troy_shield_hp=...;ooc_refresh_s=...` | 100% |
| **`D-11`** | Ở cấp 12, cho **trụ** (hoặc 1 skill cố định của bot) bắn 1 phát ở 2 mức giáp: không đồ vs mua **Khiên thất truyền** (`condition_id`: `no_armor`, `with_ktt`). | Số sát thương vật lý bật lên trên đầu Thane và số Giáp hiện tại. | `raw_damage=...;observed_damage=...;target_armor=...` | 100% |
| **`D-02`** | Để trụ bắn tụt máu tới khi thấy hiệu ứng nội tại Thane bật sáng; bấm đồng hồ tới khi hồi máu dừng và tới khi nội tại sáng lại. | Mốc %HP kích hoạt, tổng HP hồi lại (HP sau - HP trước), thời gian hồi nội tại. | `trigger_hp_ratio=...;heal_total_hp=...;passive_icd_s=...` | 100% |
| **`D-04`** | Mua **Giáp Gaia**, cho trụ/bot bắn 1 phát ở ~80% HP (`high_hp`) và ~35% HP (`low_hp`). | Tổng lượng máu xanh lá bật lên trong 2 giây & thời gian chờ kích hoạt lại. | `gaia_heal_hp=...;gaia_icd_s=...` | 100% |
| **`D-07`** | Mua **Phù chú trường sinh**, đọc số `+HP` xanh lá mỗi 2 giây ngay sau khi dính đòn vs sau khi đứng yên >3 giây ngoài giao tranh. | Số `+HP` xanh lá mỗi nhịp 2s trong giao tranh và ngoài giao tranh. | `in_combat_tick_hp=...;ooc_tick_hp=...` | 100% |
| **`D-12`** | Mua **Giày thuật sĩ + Khiên huyền thoại + Khiên Thánh Quang** (15% + 20% + 10%). | Mục **Giảm hồi chiêu** trong bảng chỉ số. | `displayed_cdr_ratio=...` | 100% |

### Nhóm 2 — Thực hiện tiếp để hoàn tất Calibration & Validation (~5–7 phút)
- **`D-05`** *(1 người — bot xạ thủ)*: Cấp 12, để bot bắn thường khi: không đồ vs chỉ **Giày hộ vệ** vs chỉ **Khiên thất truyền** (`baseline_hit_dmg=...;reduced_hit_dmg=...`).
- **`D-09`** *(1 người — hình nhân / 1 bot khống chế)*: Bấm **Đại địa thần khiên** đọc khiên trắng; kiểm tra **Mở trói** trước choáng bot (`than_khien_shield_hp=...`).
- **`D-13`** *(Validation, 1 người)*: Cấp 12, ăn 1 đòn vỡ khiên **Troy** rồi chờ 4s ăn đợt 2; so HP còn lại với **Giáp Gaia** ở cùng kịch bản (`troy_wave2_hp_after=...;gaia_wave2_hp_after=...`).
- **`D-16`** *(Validation, 1 người — bot Ngộ Không/Violet)*: Đo sát thương chí mạng nhận vào với **Giày kiên cường** vs **Giày hộ vệ** (`crit_dmg_kien_cuong=...;crit_dmg_ho_ve=...`).
- **`D-18`** *(Validation, 1 người)*: Cấp 11, so HP còn lại sau cùng chuỗi đòn với `(Mở trói + Giày hộ vệ + Khiên thất truyền + Gaia)` vs `(Thần khiên + Giày hộ vệ + Troy + Ra)` (`hp_after_path_a=...;hp_after_path_b=...`).

### Nhóm 3 — Kiểm tra khả thi với Bot (Nếu bot không ra đúng chiêu trong Đấu Tập, dùng 1v1 hoặc ghi chú để loại khỏi solo)
- **`D-06`** *(bot Helen/Florentino)*: Đứng sát bot để Hỏa diệm **Áo choàng thần Ra** đốt khi bot hồi máu (`heal_without_ra=...;heal_with_ra=...`).
- **`D-10`** *(bot Ngộ Không/Kaine)*: Bấm **Ma nhãn** khi bot tàng hình (`reveal_duration_s=...`).
- **`D-14`** *(Validation — bot Florentino)*: Đo HP mất sau 1 chuỗi múa hoa với **Phù chú** vs **Khiên thất truyền** (`hp_loss_phu_chu=...;hp_loss_ktt=...`).
- **`D-15`** *(Validation — bot Alice/Xeniel)*: Kiểm tra Hỏa diệm của Ra không trừ lượng khiên bot tạo (`shield_without_ra=...;shield_with_ra=...`). *Lưu ý: bot trong Đấu Tập có thể không tự bật khiên theo ý muốn; có thể test 1v1 với bạn bè.*
- **`D-17`** *(Validation)*: Rừng nguyên sinh (Cứu viện) + Gaia dưới giảm hồi (`combined_heal_observed=...`). *Cần nguồn giảm hồi ổn định từ đối phương.*

> **Gửi ảnh/video thay cho điền tay**: Chỉ cần chụp ảnh bảng chỉ số hoặc quay clip ngắn 10 giây cho các bài thử Nhóm 1 và đính kèm ở bước tiếp theo.
