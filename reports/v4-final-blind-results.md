# Kết quả giải mù Thane Intelligence Engine V4

**V4 thấp hơn ChatGPT Independent trên cả hai track và tổng điểm. Không đạt điều kiện vượt trội đã đăng ký.** Checkpoint V4 `b81e27c883990542cc05e97dd52565bf8beea860`.

SHA-256 CSV, khóa, holdout và manifest đều khớp. Đạt 42/42 mục freeze, 9/9 tệp bộ chấm, 144 bài duy nhất, 1.296 điểm đúng miền và 0 sai lệch Track 0. Bootstrap ghép theo ca, 10.000 mẫu, seed 20261130, CI percentile 95%. [Giao thức](v4-benchmark-protocol.md) · [Kết quả từng ca và đủ sáu cặp](v4-final-blind-results.json)

| Điểm trung bình | V2 Frozen | V3.1 | V4 Final | ChatGPT Independent |
|---|---:|---:|---:|---:|
| Track 0 đạt/36 | 1 | 1 | 36 | 36 |
| c1 · Trợ thủ và giày | 0,972 | 0,972 | 0,972 | 0,868 |
| c2 · Slot 3–4 và vàng | 1,257 | 1,278 | 1,264 | 1,354 |
| c3 · Kháng phép | 0,868 | 0,882 | 0,875 | 0,854 |
| c4 · Giảm hồi | 0,646 | 0,618 | 0,618 | 0,938 |
| c5 · Ngọc | 0,271 | 0,271 | 0,965 | 1,000 |
| c6 · Phép và phù hiệu | 0,500 | 0,500 | 0,479 | 0,500 |
| c7 · Cơ chế | 0,931 | 0,972 | 0,972 | 1,493 |
| c8 · Chiến thuật | 1,104 | 1,118 | 1,118 | 1,250 |
| c9 · Bất định | 0,750 | 0,750 | 0,750 | 1,000 |
| **Track 1 /6** | **4,514** | **4,521** | **5,174** | **5,514** |
| **Track 2 /4** | **2,785** | **2,840** | **2,840** | **3,743** |
| **Tổng /10** | **7,299** | **7,361** | **8,014** | **9,257** |

| V4 trừ ChatGPT | Chênh lệch [CI 95%] | Thắng/Hòa/Thua exact | Thắng/Hòa/Thua ±0,25 |
|---|---:|---:|---:|
| Track 1 | −0,340 [−0,590; −0,097] | 9/4/23 | 3/17/16 |
| Track 2 | −0,903 [−1,028; −0,792] | 0/0/36 | 0/0/36 |
| Tổng | −1,243 [−1,556; −0,938] | 3/0/33 | 2/2/32 |

**Cổng nghiệm thu.** Track 0 đạt. Track 1 và tổng trượt superiority. Track 2 trượt biên −0,20. So với V2, CI Track 1 là [0,486; 0,826], Track 2 [−0,056; 0,167]. So với V3.1, tương ứng [0,583; 0,715] và [0; 0]. Cả hai qua biên −0,15 và cải thiện Track 0. Cổng không thoái lui đầy đủ chưa đạt vì ba mục chẩn đoán đều ngang bản cũ: hồi kép 5/5, tàng hình 2/2, áp chế 1/1. [Calibrations đã đóng băng](v4-final-calibration.json)

**Phân tích phụ.** Bỏ toàn bộ c5, Track 1 /5 của V4 là 4,208, V2 4,243, V3.1 4,250, ChatGPT 4,514. CSV chỉ có điểm c5 gộp.

**Ba điểm mạnh** gồm hợp lệ 36/36, c1 cao hơn 0,104 và c3 cao hơn 0,021 so với ChatGPT. **Ba hụt điểm lớn nhất** là c7 −0,521, c4 −0,319 và c9 −0,250. Ca V4-25 (5,50–9,75) gặp Maloch/Aleister, Gaia slot 5 và dặn đốt giảm hồi khi thiếu Ra. V4-34 dặn dùng Chiêu 1 cắt áp chế Arum. V4-28 gặp Natalya, Gaia slot 6.

Một giám khảo AI, có thấy Track 0. CI phản ánh biến thiên giữa 36 ca theo điểm của giám khảo này. Kết quả chưa đo tỉ lệ thắng rank.
