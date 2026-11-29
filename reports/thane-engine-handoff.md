# Handoff — Thane Intelligence Engine (Milestone 4.2)

- **Phase hiện tại**: Hoàn thành **Milestone 4.2 (Khai thác dữ liệu thô client VN, Hiệu chỉnh cục bộ & Tối ưu Thane SP)**; **chỉ còn chờ holdout độc lập + đầu ra ChatGPT từ giáo sư để chạy đối chứng mù** (chưa công bố chấp nhận thực chiến chính thức cho tới khi có đối chứng mù).
- **Branch**: `phat-trien/thane-intelligence-engine`
- **PR**: `https://github.com/Minhlike/item_build/pull/2` (base: `phat-trien/kho-tri-thuc`, chưa merge)
- **Checkpoints bảo toàn**: M1 (`9bac8c6374edc6e58d645bcac004e54ce6ac84a2`), M2 (`129ff00c6e0537581bffbcd816acf3ccbbafc254`), M3 (`6ce10bec5c841c0d480cd8b102f5470f71670175`), M3.1 Freeze (`8321e50635da59b95bd46b70fedf30b84bd3bd47`, `reports/experiment-freeze-manifest.json`), Release Beta (`9558a7ec86bb3714f8cb1a001d072c0efd6c818b`), `models/pilot_v1/`, `models/pilot_v2/`.

## 1. Dữ liệu trích xuất & Phân loại bằng chứng (7 ảnh + 6 video client VN)
Lưu truy vết đầy đủ tại `evaluations/dataset_d/vn_client_observations_m4_2.jsonl` và `reports/m3-external-knowledge-audit.md`:
- **Quan sát trực tiếp client VN**: Chỉ số gốc Thane cấp `1 / 12 / 15`: HP `3835 / 8015 / 9155`, Giáp `166 (21.6%) / 485 (44.7%) / 572 (48.8%)`, Giáp phép `80 (11.7%) / 228 (27.5%) / 269 (30.9%)`; công thức giáp `k=600`; giá & mô tả Khiên Thánh Quang (`2040g`, `250-530 + 4% max HP`, `+50%` solo, 3s, 10s ICD), Troy (`2320g`, OOC `~9s`), Gaia (`2180g`, `10s ICD`, Huyết thống `+5%/10%` máu mất không giới hạn 25%), Phù chú (`2190g`), Ra (`2060g`, icon tim vỡ `40%` giảm hồi trên Taara cấp 15); ngọc/phù hiệu Rừng nguyên sinh khớp `balanced_tank` + `forest_bind_river`.
- **Suy luận / Ước lượng**: `raw_damage=1463` từ đòn Valhein (`749` -> `615` khi thêm KTT), hồi nội tại Thane ước lượng bảo thủ `18% max HP / 6s` (chịu giảm hồi) từ tick `+345` + hào quang xanh lục 6s.
- **Chưa xác định (không tạo dữ liệu giả)**: các phép thử 2 người (`D-09, D-10, D-14, D-15, D-17`), đối chứng trực tiếp `Giày hộ vệ vs KTT` (`D-05`), trần CDR HUD (`D-12`), thứ tự xuyên giáp VN (`D-11` pen order), và validation split (`D-13..D-18`).

## 2. Kết quả kiểm định Trước → Sau (Simulator vs Thực chiến)
> **Phân biệt bắt buộc**: Các chỉ số dưới đây là **cải thiện trong mô phỏng đã hiệu chỉnh một phần từ client VN (`partial_calibration_fitted`) trên bộ development**, chưa phải kết quả thắng thực chiến trên holdout mù.

- **Development benchmark (33 đội hình)**:
  - **Trước (M3.1 `8321e50`)**: `mean_s3 = 0.7916`, `mean_s4 = 0.8295`, `mean_s6 = 0.8794`, vi phạm `0`, `p95 = 448.82 ms`.
  - **Sau (M4.2)**: `mean_s3 = 0.7758`, `mean_s4 = 0.8313`, `mean_s6 = 0.8984` (trên thước đo mới có sát thương phục kích tàng hình & hồi nội tại), vi phạm `0`, warm 100-run `p50 = 693.45 ms`, `p95 = 854.98 ms` (`< 1.0 s`).
- **5 sai lệch quyết định ứng viên (9 tình huống thực chiến)**:
  - Đội tàng hình (`Kaine, Ngộ Không, Quillen`): `Đại địa thần khiên` → **`Đại địa ma nhãn`**.
  - Đội nhiều hồi phục (`Helen, Veres, Taara`): `Áo choàng thần Ra` slot 4 → **`Áo choàng thần Ra` slot 3**.
  - Đội cấu rỉa phép (`Yue, Kahlii, Sephera`): dời `Huân chương Troy` khỏi slot 3 vì bị rỉa vỡ trước giao tranh → ưu tiên `Khiên Thánh Quang` + `Ra`.
  - Đội sát thương chuẩn %HP (`Florentino, Hayate, Maloch, Lauriel`): bổ sung **`Phù chú trường sinh`** (slot 4) thay vì bỏ qua.
  - Đội nhiều khống chế phép (`Aleister, Grakk, Điêu Thuyền, Gildur`): `Giày hộ vệ` → **`Giày kiên cường`**.
- **Độ nhạy tham số chưa xác minh**: `ra_antiheal_uptime` (`0.63` top-1 flip) và `pen_order` / `enemy_penetration_regime` (`0.37` flip) là hai yếu tố nhạy cảm nhất cần lưu ý trong đối chứng mù.
- **Kỹ thuật & Ứng dụng**: `validate` `880` tệp (`0` drift), `ruff` `0` lỗi, `pytest` **`74 passed`**, EXE ghi đè tại `D:\item_build\dist\Thane Intelligence Engine.exe` (`28.93 MB`), shortcut Desktop mở trực tiếp (`tcp_conns=0`), parity `4/4` với CLI.
