# Kiểm kê Toàn diện Tri thức 130 Tướng & Tái cấu trúc Knowledge Foundation V3

- **Ngày kiểm kê**: `2026-11-30` | **Phiên bản đối chiếu**: `vn-2026-11-26` | **Nhánh**: `phat-trien/thane-intelligence-engine`
- **Script kiểm kê tái lập**: [audit_knowledge_coverage.py](file:///d:/item_build/scripts/audit_knowledge_coverage.py)
- **Dữ liệu kiểm kê chi tiết 130 tướng**: [knowledge-audit-130-heroes.json](file:///d:/item_build/reports/knowledge-audit-130-heroes.json)
- **Kho tri thức V3 sinh tự động**: [hero_knowledge_v3.json](file:///d:/item_build/src/item_build/engine/data/hero_knowledge_v3.json)
- **Trạng thái bảo toàn**: Không chỉnh sửa UI ([gui.py](file:///d:/item_build/src/item_build/engine/gui.py), [desktop_app.py](file:///d:/item_build/packaging/desktop_app.py)), EXE, kết quả M5/M8 hay [experiment-freeze-manifest.json](file:///d:/item_build/reports/experiment-freeze-manifest.json).

---

## 1. Đối chiếu Trước (V2 Baseline `92f237e`) vs Sau (Knowledge Foundation V3)

| Hạng mục đo kiểm | Trước (V2 Baseline) | Sau (Knowledge V3) |
| :--- | :---: | :---: |
| L1 live LIVE_VN facts ingested by MechanismKnowledgeGraph | `0 / 258 (0.0%)` | `229 / 258 (88.8%)` |
| Engine active .nodes references synthesizing profiles | `0` | `1` |
| Dual-sustain heroes with healing suppressed <= 0.12 | `12` | `0` |
| Cross-layer prior-vs-skill contradictions (heroes) | `23` | `0` |
| Structured full-kit V3 corpus (130 heroes with >=4 skills & effects) | `0 (hero_knowledge_v3.json absent)` | `130/130 heroes, 538 skills, 1291 effects (189 LIVE_VN, 32 SUPERSEDED isolated)` |
| Multi-form heroes with >1 form separated in V3 corpus | `4 / 22` | `25 multi-form heroes with >=2 forms` |

Cả 4 lỗi kiến trúc phát hiện ở đợt kiểm kê trước đã được xử lý trực tiếp tại nguồn và nối thông qua `MechanismNode -> HeroMechanismProfile -> TeamMechanismSummary -> SymbolicReasoner / HybridThaneOptimizer -> decision_trace`:
1. **`_unwrap_live_fact`**: Nạp đủ `229/258` fact `LIVE_VN` của L1.
2. **Tổng hợp trực tiếp từ `.nodes`**: Xoá phụ thuộc độc tôn vào bảng prior tĩnh (`1` tham chiếu `.nodes` hoạt động); `prior` chỉ còn làm fallback cho trường chưa có node.
3. **Tách độc lập Hồi máu & Lá chắn**: `heal_mechanisms` và `shield_mechanisms` độc lập; **`0`** tướng bị kìm hồi máu `<= 0,12`.
4. **Trích xuất đa hiệu ứng & bảo toàn `UNKNOWN` / `SUPERSEDED`**: Tách riêng `historical_effects` (`32` claim lỗi thời), không ép `UNKNOWN` thành `0`/`none`.

---

## 2. Phân rã 6 Trạng thái Sau V3 (130 Tướng)

| Trạng thái | Quy mô định lượng (V3) |
| :--- | :--- |
| **1. Chưa thu thập (`not_collected`)** | `26` tướng chưa có chỉ số gốc; `397` ô thiếu `formula`; `399` ô thiếu `timing`. |
| **2. Đã thu thập nhưng chưa xác minh (`collected_unverified`)** | `682` claim L3 `UNKNOWN`; `1102` / `1291` effect V3 chưa gắn `LIVE_VN`; `45` tướng chưa có claim `LIVE_VN` kỹ năng nào. |
| **3. Dữ liệu lỗi thời (`outdated_superseded`)** | `32` claim trên `21` tướng được cô lập hoàn toàn sang `historical_effects`. |
| **4. Dữ liệu mâu thuẫn (`conflicting`)** | `0` `CONFLICT` tường minh; `0` tướng còn mâu thuẫn chéo hồi máu/lá chắn với hồ sơ. |
| **5. Đã xác minh nhưng chưa được engine dùng (`verified_unused_by_engine`)** | `0` fact `LIVE_VN` bị bỏ sót do sai schema L1; `0` fact `LIVE_VN` L3 bị ghi đè bởi prior. |
| **6. Đã xác minh và được engine dùng đúng (`verified_used_correctly`)** | `85` / `130` tướng có `MechanismNode LIVE_VN` tham gia tổng hợp trực tiếp vào `HeroMechanismProfile` và `decision_trace`. |

---

## 3. Phân tích Đội hình Tái kiểm: `Erin, Maloch, Hayate, Ryoma, Lữ Bố`

- **Nhận diện cơ chế V3**: `heavy_healer_ids = ['lu-bo', 'maloch']` | `shield_hero_ids = ['maloch']` | `ra_reachable_heal = 1.42` | `real_heal_pressure = 1.82`
- **Trang bị đề xuất (6 món)**: `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → khien-thanh-quang → khien-huyen-thoai → giap-gaia` (`constraint_violations = 0`)
- **Đối chứng có Ra vs không Ra (trên cùng Simulator & ngân sách)**:
  - **Có Áo choàng thần Ra**: `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → khien-thanh-quang → khien-huyen-thoai → giap-gaia` | `scalar_utility = 0.70102` | `regret = 0.04737` | `slot_3_gold = 4660` | `slot_4_gold = 6700`
  - **Không Áo choàng thần Ra**: `dai-dia-mo-troi → giay-kien-cuong → khien-huyen-thoai → giap-gaia → khien-thanh-quang → phu-chu-truong-sinh` | `scalar_utility = 0.66737` | `regret = 0.08107` | `slot_3_gold = 4780` | `slot_4_gold = 6960`
- **Kết luận cơ chế**: Khác biệt đến hoàn toàn từ việc bỏ kìm hồi máu `Maloch` (từ `<=0,12` lên `0,64` kèm `shield_to_heal` và `self_shield=0,52`), không gán cứng theo tên tướng.

---

## 4. Hồi quy 33 ca M8 (Read-Only đối chiếu Holdout V2)

- **Số ca kiểm tra**: `33` | **Vi phạm ràng buộc**: `0`
- **Độ trễ warm**: `p50 = 387.06 ms` | `p95 = 470.28 ms` (< `500 ms`)
- **Sai khác build so với snapshot V2 đóng băng**: `12` / `33` ca (tiêu biểu: `V2-26` có *Maloch + Arum* và `V2-33` có *Florentino + Flowborn Trợ thủ* tự nhiên bổ sung *Áo choàng thần Ra*; các ca *Florentino* (`V2-14`) và *Sinestrea* (`V2-18`) bảo toàn đúng cơ chế hồi máu/tàng hình thực).

---

## 5. Khoảng trống `LIVE_VN` Thực sự Ảnh hưởng Quyết định Cần Ưu tiên Bổ sung

- **[P1] Tỷ lệ hồi máu & lá chắn định lượng LIVE_VN của tướng song hành (Maloch, Biron, Sinestrea, Arduin, Wonder Woman, Y'bneth)**: Quyết định trực tiếp ngưỡng ép Áo choàng thần Ra (giảm 40% phần hồi máu) vs Giáp Gaia / Khiên Thánh Quang.
- **[P1] Trạng thái %HP / chuẩn mục tiêu trên kỹ năng còn UNKNOWN ở L3 (Hayate, Florentino, Maloch, Marja, Yorn)**: Phân biệt chuẩn cố định/AD với chuẩn %HP để cân đối bể HP thực vs miễn thương/hộ mệnh.
- **[P2] Công thức Hồi phục ngoài giao tranh Huân chương Troy & thứ tự xuyên giáp (cố định vs %)**: Quyết định điểm hòa vốn slot 3-4 giữa Giáp Gaia và Huân chương Troy.
- **[P2] Xác minh LIVE_VN lượng sát thương/hồi chiêu 45 tướng chưa có bất kỳ claim LIVE_VN nào (đặc biệt xạ thủ/pháp sư meta như Erin, Stuart, Dolia, Yue, Bonnie)**: Nâng độ tin cậy luật symbolic A2/B1/C2 từ community_or_unverified/inference lên LIVE_VN.
