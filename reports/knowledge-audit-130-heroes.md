# Kiểm kê Toàn diện Tri thức 130 Tướng & Chẩn đoán Mất Cơ chế

- **Ngày kiểm kê**: `2026-11-30` | **Phiên bản đối chiếu**: `vn-2026-11-26` | **Nhánh**: `phat-trien/thane-intelligence-engine`
- **Script kiểm kê tái lập**: [audit_knowledge_coverage.py](file:///d:/item_build/scripts/audit_knowledge_coverage.py)
- **Dữ liệu kiểm kê chi tiết 130 tướng**: [knowledge-audit-130-heroes.json](file:///d:/item_build/reports/knowledge-audit-130-heroes.json)
- **Trạng thái bảo toàn**: Không sửa mã lõi engine, dữ liệu tri thức, UI, EXE, M5, M8 hay [experiment-freeze-manifest.json](file:///d:/item_build/reports/experiment-freeze-manifest.json).

---

## 1. Kết luận Điều hành & 4 Lỗi Kiến trúc Hệ thống

Kho tri thức hiện có **`130/130`** tệp tướng được lập chỉ mục đủ 4 khóa cơ sở (`passive`, `skill-1`, `skill-2`, `skill-3`), nhưng **không đồng nghĩa hệ thống hiểu đầy đủ bộ kỹ năng**. Kiểm định định lượng xác nhận 4 lỗi kiến trúc mang tính hệ thống:

| STT | Vị trí mã nguồn | Bản chất lỗi | Hậu quả đo được |
| :---: | :--- | :--- | :--- |
| **1** | `src/item_build/engine/mechanism_graph.py:333-335` | `_ingest_pack(l1, "L1")` gọi `fact.get("value")` trong khi L1 JSON lưu trực tiếp dict cơ chế (chỉ L2 bọc `"value"`). | **`0 / 258`** (`0,0%`) fact `LIVE_VN` ở L1 được `MechanismKnowledgeGraph` nạp từ bước L1. |
| **2** | `src/item_build/engine/mechanism_graph.py:431-457` | `HeroMechanismProfile` lưu `nodes` nhưng **100% trường quyết định** (`damage_types`, `damage_basis`, `combat_style`, `cc_types`, `sustain_type`, `sustain_tier`, `concealment_defense`, `is_magic_carry`, v.v.) lại lấy trực tiếp từ bảng tóm tắt phẳng `hero_mechanisms_v2.json` (`prior`). | **`0`** tham chiếu `.nodes` trong toàn bộ `src/item_build/engine/*.py`; **`261`** fact `LIVE_VN` ở L2/L3 không tham gia cấu trúc hóa hồ sơ quyết định V2. |
| **3** | `src/item_build/engine/mechanism_graph.py:441-442, 544-563` | `sustain_type` và `sustain_tier` là đơn trị; dòng `557` ép `sc["healing"] = min(sc["healing"], 0.12)` nếu `sustain_type` là lá chắn. | **`18`** tướng song hành hồi máu + lá chắn bị gãy biểu diễn; **`12`** tướng bị xóa/kìm hồi máu xuống `<= 0,12` (gồm *Maloch, Biron, Arduin, Wonder Woman, Y'bneth, Ignis, Xeniel, Bolt Baron, Astrid, Annette, Max, Toro*). |
| **4** | `src/item_build/engine/mechanism_graph.py:214-318` & `threat.py:164-200` | `_extract_claim_nodes` dùng `if/elif` để sinh tối đa **1** `MechanismNode` cho mỗi claim, làm rơi hiệu ứng thứ cấp (hồi máu, lá chắn, miễn khống, không thể chọn, chuẩn) nhúng trong `detail`/`trigger`; `damage_basis` và `concealment_defense` cũng đơn trị. | **`84 / 970`** claim L3 bị rơi hiệu ứng thứ cấp; **`23`** tướng xuất hiện mâu thuẫn chéo giữa `prior` và dữ liệu L2/L3/mô tả gốc. |

---

## 2. Thống kê Định lượng Độ bao phủ (130 Tướng)

### 2.1. Chỉ số tổng thể (không tính nhầm số tệp là độ hiểu cơ chế)
- **Tướng có đủ 4 khóa `P + S1 + S2 + S3` trong repo**: `130 / 130` (`100,0%`) — *lưu ý: chỉ là khung khóa, nhiều ô ở mức stub hoặc `UNKNOWN`*.
- **Tướng có mô tả văn bản 4 kỹ năng trong `.local/upstream/data/heroes.json`**: `129 / 130` (`516` kỹ năng; thiếu **`edras`** trong snapshot upstream).
- **Tướng có cả 4 ô cấu trúc không phải `effect: "special"` rỗng**: `116 / 130` (`89,2%`).
- **Tướng có công thức (`formula`) cho đủ 4 ô**: **`2 / 130`** (`1,5%`).
- **Tướng có thời gian/hồi chiêu (`timing`) cho đủ 4 ô**: **`3 / 130`** (`2,3%`).
- **Tướng có chỉ số gốc (`stat.*` / `base.*`) trong L3**: **`2 / 130`** (`1,5%`, thiếu ở `128 / 130` tướng).
- **Tướng có bằng chứng `LIVE_VN` ở cả 4 ô**: **`5 / 130`** (`3,85%` — `bolt-baron`, `darcy`, `evita`, `jinna`, `preyta`).
- **Tướng có ít nhất 1 fact `LIVE_VN`**: `85 / 130` (`65,4%`) | **Không có fact `LIVE_VN` nào**: **`45 / 130`** (`34,6%`).
- **Tổng claim kỹ năng L3 (loại trừ `identity.roster` và `tactics.*`)**: **`970`** claim:
  - `LIVE_VN`: **`256`** (`26,39%`)
  - `UNKNOWN` (chưa xác minh phiên bản VN): **`682`** (`70,31%`)
  - `SUPERSEDED` (lỗi thời): **`32`** (`3,30%`)
- **Đa hình thái / chuyển dạng / chiêu cường hóa**: Phát hiện **`22`** tướng, nhưng **`18 / 22`** chưa tách prefix dạng trong L3 (chỉ `dirak`, `edras`, `sinestrea`, `yena` có tách nhánh).

### 2.2. Phân loại theo Đúng 6 Trạng thái Kiểm kê

| Trạng thái | Quy mô định lượng đo được | Chi tiết cụ thể |
| :--- | :--- | :--- |
| **1. Chưa thu thập (`not_collected`)** | `128` tướng thiếu chỉ số gốc; `397` ô thiếu công thức; `399` ô thiếu `timing`; `18/22` tướng đa dạng chưa tách dạng; `1` tướng (`edras`) thiếu ở upstream | `47` ghi thiếu `"Chỉ số gốc"`, `71` thiếu `"Chỉ số gốc theo cấp"`; các kỹ năng dạng Hắc Ám/Quang Minh (*Edras*), Hồ Ly (*Liliana*), Bộ/Phi hành (*Superman*), Vùng địa hình (*Richter*), Chiến mã (*Volkath*) phần lớn chưa tách hết. |
| **2. Đã thu thập nhưng chưa xác minh (`collected_unverified`)** | **`682 / 970`** claim L3 (`70,31%`); **`516`** mô tả upstream; **`130 / 130`** bổ sung V2 | Toàn bộ `hero_mechanisms_v2.json` đều có `supplement_evidence_layer` khác `LIVE_VN` (`inference`, `community_or_unverified`, `official_undated_or_unresolved`); **`45`** tướng không có `LIVE_VN` ở bất kỳ kỹ năng nào. |
| **3. Dữ liệu lỗi thời (`outdated_superseded`)** | **`32 / 970`** claim L3 trên **`21`** tướng | *aoi, arduin, aya, bolt-baron, butterfly, celica, dirak, dyadia, edras, fennik, flowborn-2, grakk, hayate, ignis, jinna, lauriel, preyta, richter, sinestrea, violet, yena*. Ngoài ra snapshot upstream `heroes.json` thiếu các chỉnh sửa cuối 2026 của Garena VN. |
| **4. Dữ liệu mâu thuẫn (`conflicting`)** | `0` `CONFLICT` tường minh ở L3; **`23`** tướng mâu thuẫn chéo giữa `prior` và dữ liệu kỹ năng | Mâu thuẫn chéo: `12` tướng song hành hồi máu + lá chắn bị ép `healing <= 0,12`; `5` tướng `self_heal`/`minor_heal` bị bỏ qua lá chắn (*Arthur, Airi, Roxie, Volkath, Yan*); `1` tướng `sustain_type=none` (*Aoi*); `3` tướng `damage_basis="fixed"` trong khi chiêu có `% máu` (*Mina, Tachi, Triệu Vân*); `3` tướng `concealment_defense="none"` dù chiêu có không thể chọn (*Aya, Baldum, Xeniel*). |
| **5. Đã xác minh nhưng chưa được engine dùng (`verified_unused_by_engine`)** | **`258`** fact `LIVE_VN` L1 bỏ sót bởi `_ingest_pack(l1)`; **`261`** fact `LIVE_VN` L2 chưa đi vào `HeroMechanismProfile` | Toàn bộ `MechanismNode` dựng từ L2/L3 nằm trong `prof.nodes` với **`0` tham chiếu** từ `summarize_team`, `symbolic.py` hay `hybrid_optimizer.py`. |
| **6. Đã xác minh và được engine dùng đúng (`verified_used_correctly`)** | **`0 / 130`** tướng được tổng hợp `HeroMechanismProfile` trực tiếp từ `MechanismNode` `LIVE_VN` | Nhánh `base_threat` (V1 `encode_hero_threat`) có đọc L1 `live` (đúng định dạng dict), nhưng các trục cốt lõi về sau trong `summarize_team` và `symbolic.py` bị ghi đè/clamp từ `prior` (`hero_mechanisms_v2.json`). |

### 2.3. Phân rã Độ phủ Theo Từng Ô Kỹ năng (`130` tướng / ô)

| Ô kỹ năng | Có khóa trong repo | Xác minh `LIVE_VN` | Chỉ có dữ liệu chưa xác minh | Có `formula` | Có `timing` | Rõ loại sát thương | Chỉ là `effect: "special"` rỗng |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `passive` | `130` | `32` (`24,6%`) | `98` | `24` | `21` | `42` | `1` |
| `skill-1` | `130` | `42` (`32,3%`) | `88` | `36` | `29` | `86` | `4` |
| `skill-2` | `130` | `42` (`32,3%`) | `88` | `38` | `32` | `61` | `3` |
| `skill-3` | `130` | `32` (`24,6%`) | `98` | `25` | `39` | `55` | `8` |

---

## 3. Danh sách Nhóm Tướng Chịu Ảnh hưởng Trọng tâm

- **12 tướng mất cơ chế hồi máu do `sustain_type` thiên lá chắn + `mechanism_graph.py:557` (`sc["healing"] = min(..., 0.12)`)**: `annette`, `arduin`, `astrid`, `biron`, `bolt-baron`, `ignis`, `maloch`, `max`, `toro`, `wonder-woman`, `xeniel`, `ybneth`.
- **5 tướng mất cơ chế lá chắn do `sustain_type` thiên hồi máu**: `airi`, `arthur`, `roxie`, `volkath`, `yan` (thêm `aoi` có cả hai trong mô tả nhưng `prior` ghi `none`).
- **18/22 tướng đa hình thái / chuyển dạng / cường hóa chưa tách khóa dạng trong L3**: `aoi`, `aya`, `biron`, `bolt-baron`, `bright`, `charlotte`, `darcy`, `heino`, `liliana`, `maloch`, `omen`, `preyta`, `stuart`, `superman`, `volkath`, `yan`, `yue`, `zill`.
- **45 tướng hoàn toàn chưa có fact `LIVE_VN` kỹ năng nào**: `aleister`, `annette`, `bijan`, `billow`, `capheny`, `charlotte`, `chaugnar`, `cresht`, `dieu-thuyen`, `enzo`, `goverra`, `heino`, `helen`, `iggy`, `kilgroth`, `laville`, `liliana`, `lorion`, `max`, `mganga`, `ming`, `murad`, `nakroth`, `omega`, `omen`, `qi`, `rourke`, `skud`, `stuart`, `superman`, `taara`, `tachi`, `teeri`, `telannas`, `the-flash`, `thorne`, `veera`, `wisp`, `wonder-woman`, `yan`, `yue`, `zephys`, `zill`, `zip`, `zuka`.

---

## 4. Đề xuất Phương án Khắc phục (Chờ Giáo sư Phê duyệt Phạm vi)

1. **Giai đoạn A — Thu thập Tự động Chuẩn nguồn (Nhiệm vụ 2)**:
   - Viết bộ thu thập tự động từ `https://lienquan.garena.vn/hoc-vien/tuong-skin/` (`130` tướng kể cả `edras`) + dòng lịch sử bản vá VN trong `sources/evidence.json` + đối chiếu `.local/upstream/data/heroes.json`, **không nhập tay**.
   - Lưu nguyên văn mô tả gốc tiếng Việt, công thức, hồi chiêu, điều kiện, đối tượng cho đủ 4 ô + các dạng biến hình/cường hóa; giữ nguyên trạng thái bất định (`official_undated_or_unresolved` / `community_or_unverified` / `conflict`) khi chưa có ngày hiệu lực patch VN.
2. **Giai đoạn B — Lược đồ & Tổng hợp Không Mất Cơ chế (Nhiệm vụ 3)**:
   - Sửa `_ingest_pack` hỗ trợ chuẩn cả L1 (dict trực tiếp) lẫn L2 (`fact["value"]`), tách mỗi claim thành **danh sách `MechanismNode`** thay vì đơn nút `if/elif`.
   - Nâng cấp `HeroMechanismProfile` thành **đa trị & truy ngược theo `nodes`**:
     - Giữ đồng thời tập `heal_mechanisms` và `shield_mechanisms` (bỏ dòng kìm `min(sc["healing"], 0.12)` cho tướng song hành hồi máu + lá chắn như Maloch/Biron/Arduin/Wonder Woman).
     - Giữ tập `damage_types`, `damage_bases`, `cc_policies`, `defense_states` (`true_stealth`, `camouflage`, `untargetable`, `cc_immunity`), và tổng hợp trục đe dọa trực tiếp từ `nodes` kèm `evidence_links` (chỉ dùng `prior` như bổ sung có gắn nhãn cho trường chưa có bằng chứng, không bao giờ ghi đè `MechanismNode` có nguồn).
3. **Giai đoạn C — Kiểm định lại Thane SP & Holdout M8**:
   - Đánh giá đối chứng lại trên `33` ca M8 & regression tests (trước khi cân nhắc đóng gói lại EXE).
