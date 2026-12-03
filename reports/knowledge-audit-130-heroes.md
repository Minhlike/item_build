# Kiểm kê Toàn diện Tri thức 130 Tướng & Nghiệm thu Knowledge Foundation V3.1

- **Ngày kiểm kê**: `2026-11-30` | **Phiên bản đối chiếu**: `vn-2026-11-26` | **Nhánh**: `phat-trien/thane-intelligence-engine`
- **Script kiểm kê tái lập**: [audit_knowledge_coverage.py](file:///d:/item_build/scripts/audit_knowledge_coverage.py)
- **Dữ liệu kiểm kê chi tiết 130 tướng**: [knowledge-audit-130-heroes.json](file:///d:/item_build/reports/knowledge-audit-130-heroes.json)
- **Kho tri thức V3.1 sinh tự động**: [hero_knowledge_v3.json](file:///d:/item_build/src/item_build/engine/data/hero_knowledge_v3.json)
- **Trạng thái bảo toàn**: Giữ nguyên giao diện UI, shortcut Desktop, kết quả M5/M8 và [experiment-freeze-manifest.json](file:///d:/item_build/reports/experiment-freeze-manifest.json).

---

## 1. Đối chiếu Trước (V2 Baseline `92f237e`) vs Sau (Knowledge Foundation V3.1)

| Hạng mục đo kiểm | Trước (V2 Baseline) | Sau (Knowledge V3.1) |
| :--- | :---: | :---: |
| L1 live mechanism facts accounted cleanly (distinct + merged/upgraded + excluded_reason + missed) | `0 ingested / 258 (L1 _unwrap bug)` | `253 distinct + 0 merged/upgraded + 5 excluded_tactics + 0 missed (= 258/258)` |
| Engine active .nodes references synthesizing profiles | `0` | `1` |
| Dual-sustain heroes with healing suppressed <= 0.12 | `12` | `0` |
| Cross-layer prior-vs-skill contradictions (heroes) | `23` | `0` |
| Structured full-kit V3.1 corpus (130 official Garena VN pages + 22 VN patches + L3 + Dataset D) | `0 (hero_knowledge_v3.json absent)` | `130/130 heroes, 538 skills, 2017 condition-aware effects (243 LIVE_VN, 1156 official_undated, 32 SUPERSEDED isolated)` |
| Multi-form heroes with >1 form separated in V3 corpus | `4 / 22` | `25 multi-form heroes with >=2 forms` |

### Giải trình Toàn phần 258 Fact L1 `live` (Không gộp ngây thơ `nodes / facts`)
- Tổng khóa `live` trong `packs/l1/heroes/*.json`: **`258`**
  1. **Giữ làm node `L1:LIVE_VN` độc lập**: **`253`**
  2. **Hợp nhất hợp lệ cùng khóa điều kiện trong L1**: **`0`** | **Nâng cấp/giải quyết cùng khóa ở tầng chi tiết hơn**: **`0`**
  3. **Loại có lý do (chuỗi chiến thuật `tactics.*`, không phải node cơ chế)**: **`5`** (*butterfly, fennik, hayate, kaine, thane*)
  4. **Thực sự bị bỏ sót**: **`0`**
  - **Tổng kiểm**: `253 + 0 + 0 + 5 + 0 = 258 / 258`.

---

## 2. Thu thập 130 Trang Chính thức Garena VN & Đối chiếu Lịch sử VN (`patches/*.json`)

- **Số trang tướng Garena VN thu thập thành công**: **`130 / 130`** (nhãn trung thực `official_undated_or_unresolved`, không gán nhầm `LIVE_VN`).
- **Số bản ghi cân bằng VN từ `22` tệp `patches/*.json`**: **`261`** thay đổi.
- **Đối chiếu Garena VN hiện hành vs `.local/upstream` snapshot**:
  - Mới từ Garena (`new_from_garena`): **`1`** (*edras*)
  - Cập nhật so với upstream (`updated_vs_upstream`): **`8`** (trong đó `6` tướng đổi cơ chế trọng yếu như `%HP` / `miễn thương`: *florentino, flowborn, flowborn-2, liliana, ngo-khong, richter*)
  - Khớp văn bản chuẩn hóa (`matched_upstream`): **`121`** | Mâu thuẫn rõ rệt với L3: **`0`**

---

## 3. Phân rã 6 Trạng thái Định lượng Sau V3.1 (Đo trực tiếp từ Runtime Trace)

| Trạng thái | Quy mô định lượng (V3.1) |
| :--- | :--- |
| **1. Chưa thu thập (`not_collected`)** | `26` tướng chưa có chỉ số gốc; `397` ô thiếu `formula`; `399` ô thiếu `timing`. |
| **2. Đã thu thập nhưng chưa xác minh (`collected_unverified`)** | `682` claim L3 `UNKNOWN`; `1774` / `2017` effect V3.1 chưa gắn `LIVE_VN` (gồm `1156` `official_undated_or_unresolved`). |
| **3. Dữ liệu lỗi thời (`outdated_superseded`)** | `32` claim trên `21` tướng được cô lập hoàn toàn sang `historical_effects`. |
| **4. Dữ liệu mâu thuẫn (`conflicting`)** | `0` `CONFLICT` tường minh; `0` tướng còn mâu thuẫn chéo hồi máu/lá chắn với hồ sơ. |
| **5. Đã xác minh nhưng chưa được engine dùng (`verified_unused_by_engine`)** | `0` fact L1 bỏ sót; `0 / 255` claim `LIVE_VN` L3 không xuất hiện trong `prof.nodes`. |
| **6. Đã xác minh và được engine dùng đúng (`verified_used_correctly`)** | `85` / `130` tướng có `MechanismNode LIVE_VN` tổng hợp trực tiếp vào `HeroMechanismProfile` và `decision_trace` (cường độ hồi phục tính thuần từ node kỹ năng, `prior` chỉ là fallback khi thiếu node). |

---

## 4. Kiểm định Quyết định Ra vs Không-Ra & Hồi quy 33 ca M8

- **Đội hình `Erin, Maloch, Hayate, Ryoma, Lữ Bố`**: `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → khien-thanh-quang → khien-huyen-thoai → giap-gaia` (`constraint_violations = 0`).
  - Có Ra (`scalar_utility = 0.69867`, `regret = 0.04737`) > Không Ra (`scalar_utility = 0.66737`, `regret = 0.07957`).
- **Kiểm tra thiên lệch chống hồi phục**: Toàn bộ `3` đội hình thiên lá chắn / ít hồi máu (`Alice+Zip`, `Krixi+Raz`, `Tulen+Hayate+Alice+Zip`) đều **không** mua nhầm *Áo choàng thần Ra*; ngược lại `3` đội hình có hồi máu cận chiến thực thụ đều lên Ra đúng mốc.
- **Hồi quy 33 ca M8**: **`0`** vi phạm ràng buộc, **`warm_p50_ms = 367.59 ms`**, **`warm_p95_ms = 438.44 ms`** (< `500 ms`), **`14 / 33`** ca đổi build so với snapshot V2 đóng băng:

| Mã ca | Đội hình | Build V3.1 | Đánh giá trung thực | Cơ chế & Nguồn giải thích |
| :--- | :--- | :--- | :--- | :--- |
| `V2-02` | `astrid / enzo / fennik / krixi / lumburr` | `dai-dia-mo-troi → giay-kien-cuong → khien-that-truyen → khien-thanh-quang → giap-gaia → phu-chu-truong-sinh` | `mechanism_rebalanced_swap` | Đổi ['khien-huyen-thoai'] -> ['khien-that-truyen'] dựa trên tách biệt hồi máu/lá chắn & tốc đánh (healers=['astrid'], shields=['lumburr'], rules=['A1-physical-pressure', 'A3-fixed-or-ad-true-damage', 'B1-real-healing-and-ra', 'B2-shield-not-heal', 'C2-cleansable-cc-chain', 'D3-untargetable-frames', 'F1-attack-speed-scope']). |
| `V2-05` | `roxie / keera / darcy / valhein / gildur` | `dai-dia-mo-troi → giay-kien-cuong → huan-chuong-troy → khien-thanh-quang → khien-that-truyen → phu-chu-truong-sinh` | `mechanism_rebalanced_swap` | Đổi ['khien-huyen-thoai'] -> ['khien-that-truyen'] dựa trên tách biệt hồi máu/lá chắn & tốc đánh (healers=[], shields=['gildur', 'roxie'], rules=['A1-physical-pressure', 'A2-magic-pressure', 'B2-shield-not-heal', 'C2-cleansable-cc-chain', 'D3-untargetable-frames', 'E1-troy-for-magic-burst', 'F1-attack-speed-scope']). |
| `V2-08` | `bijan / aoi / preyta / elsu / annette` | `dai-dia-mo-troi → giay-kien-cuong → khien-thanh-quang → giap-gaia → khien-that-truyen → phu-chu-truong-sinh` | `mechanism_rebalanced_swap` | Đổi ['khien-huyen-thoai'] -> ['khien-that-truyen'] dựa trên tách biệt hồi máu/lá chắn & tốc đánh (healers=['annette', 'bijan'], shields=[], rules=['A1-physical-pressure', 'A2-magic-pressure', 'A3-fixed-or-ad-true-damage', 'B1-real-healing-and-ra', 'C2-cleansable-cc-chain', 'D2-camouflage-not-stealth-ambush', 'D3-untargetable-frames', 'E2-gaia-for-poke-sustained', 'F1-attack-speed-scope']). |
| `V2-09` | `ybneth / billow / flowborn-2 / yorn / alice` | `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → giap-gaia → khien-huyen-thoai → phu-chu-truong-sinh` | `improvement_dual_sustain_or_team_heal_recovered` | Phục hồi hồi máu thật (['billow', 'flowborn-2', 'ybneth']) không còn bị kìm bởi lá chắn/prior, kích hoạt Áo choàng thần Ra (ra_reachable=1.505). |
| `V2-10` | `maloch / nakroth / ignis / hayate / mina` | `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → khien-thanh-quang → khien-huyen-thoai → phu-chu-truong-sinh` | `improvement_dual_sustain_or_team_heal_recovered` | Phục hồi hồi máu thật (['ignis', 'maloch']) không còn bị kìm bởi lá chắn/prior, kích hoạt Áo choàng thần Ra (ra_reachable=0.735). |
| `V2-13` | `florentino / aoi / raz / telannas / toro` | `dai-dia-mo-troi → giay-kien-cuong → khien-thanh-quang → huan-chuong-troy → khien-huyen-thoai → phu-chu-truong-sinh` | `tradeoff_needs_review` | V3 giữ 1 nguồn hồi máu chính (['florentino']) và ưu tiên chống sốc/áp lực phép-AD khác; cần theo dõi thêm ngưỡng ép Ra đơn mục tiêu. |
| `V2-14` | `florentino / trieu-van / natalya / fennik / lumburr` | `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → khien-thanh-quang → khien-huyen-thoai → phu-chu-truong-sinh` | `mechanism_rebalanced_swap` | Đổi ['huan-chuong-troy'] -> ['khien-thanh-quang'] dựa trên tách biệt hồi máu/lá chắn & tốc đánh (healers=['florentino', 'trieu-van'], shields=['lumburr', 'natalya'], rules=['A1-physical-pressure', 'A4-hp-scaled-true-damage', 'B1-real-healing-and-ra', 'B2-shield-not-heal', 'C2-cleansable-cc-chain', 'D3-untargetable-frames', 'F1-attack-speed-scope']). |
| `V2-19` | `xeniel / kriknak / dirak / violet / aya` | `dai-dia-mo-troi → giay-kien-cuong → khien-thanh-quang → giap-gaia → khien-that-truyen → phu-chu-truong-sinh` | `mechanism_rebalanced_swap` | Đổi ['khien-huyen-thoai'] -> ['khien-that-truyen'] dựa trên tách biệt hồi máu/lá chắn & tốc đánh (healers=['xeniel'], shields=['aya', 'dirak', 'xeniel'], rules=['A1-physical-pressure', 'A2-magic-pressure', 'B1-real-healing-and-ra', 'B2-shield-not-heal', 'C2-cleansable-cc-chain', 'D3-untargetable-frames', 'E2-gaia-for-poke-sustained', 'F1-attack-speed-scope']). |
| `V2-23` | `astrid / ngo-khong / natalya / celica / krizzix` | `dai-dia-ma-nhan → giay-kien-cuong → khien-thanh-quang → huan-chuong-troy → khien-huyen-thoai → phu-chu-truong-sinh` | `mechanism_rebalanced_swap` | Đổi ['khien-that-truyen'] -> ['khien-huyen-thoai'] dựa trên tách biệt hồi máu/lá chắn & tốc đánh (healers=['astrid'], shields=['celica', 'natalya'], rules=['A1-physical-pressure', 'A2-magic-pressure', 'A3-fixed-or-ad-true-damage', 'B1-real-healing-and-ra', 'B2-shield-not-heal', 'C2-cleansable-cc-chain', 'D1-true-stealth-ambush', 'D2-camouflage-not-stealth-ambush', 'E1-troy-for-magic-burst', 'F1-attack-speed-scope']). |
| `V2-25` | `baldum / aoi / dieu-thuyen / stuart / grakk` | `dai-dia-mo-troi → giay-kien-cuong → khien-thanh-quang → giap-gaia → khien-huyen-thoai → phu-chu-truong-sinh` | `neutral_slot_order_adjustment` | Cùng bộ 6 trang bị; V3 điều chỉnh thứ tự lên đồ giữa trận dựa trên vector cơ chế đa nhãn (healers=[], shields=['dieu-thuyen']). |
| `V2-26` | `maloch / zill / aleister / laville / arum` | `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → giap-gaia → khien-huyen-thoai → phu-chu-truong-sinh` | `improvement_dual_sustain_or_team_heal_recovered` | Phục hồi hồi máu thật (['arum', 'maloch']) không còn bị kìm bởi lá chắn/prior, kích hoạt Áo choàng thần Ra (ra_reachable=1.14). |
| `V2-29` | `tamyn / butterfly / bolt-baron / teeri / omega` | `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → giap-gaia → khien-huyen-thoai → phu-chu-truong-sinh` | `improvement_dual_sustain_or_team_heal_recovered` | Phục hồi hồi máu thật (['bolt-baron', 'tamyn']) không còn bị kìm bởi lá chắn/prior, kích hoạt Áo choàng thần Ra (ra_reachable=1.14). |
| `V2-32` | `dyadia / ngo-khong` | `dai-dia-ma-nhan → giay-kien-cuong → giap-gaia → khien-that-truyen → khien-thanh-quang → phu-chu-truong-sinh` | `tradeoff_needs_review` | V3 giữ 1 nguồn hồi máu chính (['dyadia']) và ưu tiên chống sốc/áp lực phép-AD khác; cần theo dõi thêm ngưỡng ép Ra đơn mục tiêu. |
| `V2-33` | `florentino / flowborn-2 / moren` | `dai-dia-mo-troi → giay-kien-cuong → ao-choang-than-ra → giap-gaia → khien-huyen-thoai → phu-chu-truong-sinh` | `improvement_dual_sustain_or_team_heal_recovered` | Phục hồi hồi máu thật (['florentino', 'flowborn-2']) không còn bị kìm bởi lá chắn/prior, kích hoạt Áo choàng thần Ra (ra_reachable=0.685). |

---

## 5. Khoảng trống `LIVE_VN` Công khai Chưa Giải quyết Được — Danh sách Ưu tiên Theo Tác động Quyết định

- **[P1] Tỷ lệ hồi máu & lá chắn định lượng LIVE_VN của tướng song hành (Maloch, Biron, Sinestrea, Arduin, Wonder Woman, Y'bneth)**: Quyết định trực tiếp ngưỡng ép Áo choàng thần Ra (giảm 40% phần hồi máu) vs Giáp Gaia / Khiên Thánh Quang.
- **[P1] Xác minh client %HP & hồi phục trên các tướng Garena VN vừa phát hiện sai khác upstream (Florentino, Flowborn, Flowborn-2, Liliana, Ngộ Không, Richter)**: Phân biệt chuẩn/sát thương %HP và trạng thái miễn thương để tối ưu bể máu thực vs hộ mệnh.
- **[P2] Công thức Hồi phục ngoài giao tranh Huân chương Troy & thứ tự xuyên giáp (cố định vs %)**: Quyết định điểm hòa vốn slot 3-4 giữa Giáp Gaia và Huân chương Troy.
- **[P2] Xác minh LIVE_VN lượng sát thương/hồi chiêu 45-50 tướng chưa có claim LIVE_VN (đặc biệt xạ thủ/pháp sư meta như Erin, Stuart, Dolia, Yue, Bonnie)**: Nâng độ tin cậy luật symbolic A2/B1/C2 từ official_undated/community lên LIVE_VN.
