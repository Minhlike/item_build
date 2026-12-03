# V4.1 · Phân tích lỗi từ 36 ca V4 đã giải mù

Bản đối chiếu là commit `5307e0633039d4600812b014ef6d829de6743bd3`. SHA-256 của CSV chấm gốc là `78d909d3336bfef08ade71e4fa1bc6b5d42cda7ed331d94833e325873a108db5`. Các điểm dưới đây lấy từ [kết quả V4](v4-final-blind-results.md). Đây là dữ liệu phát triển của V4.1. Kết quả giải mù, rubric và kết luận V4 được giữ tại checkpoint gốc.

## c4 · Quyết định giảm hồi phục

V4 mất điểm ở 28/36 ca. Cả 28 build thắng trong V4 đều thiếu Ra. Replay tại checkpoint cho thấy cả 28 ca đã đánh giá ít nhất một build có Ra. Vì vậy, sự vắng mặt của Ra trong build thắng không bắt nguồn từ việc cả tập ứng viên thiếu Ra. Chất lượng shortlist ở mốc 3–4, tín hiệu về lượng hồi và tiếp xúc, và thứ tự ưu tiên trong xếp hạng vẫn ảnh hưởng đến kết quả. Ghi chú chấm ở vài ca chấp nhận giữ món chống chịu, nhưng cần giải thích vì sao.

| Ca V4 | c4 | Nguồn hồi hoặc trạng thái cần phân biệt | Lớp gây sai lệch quan sát được |
|---|---:|---|---|
| 01 | 0,25 | Maloch hồi khi kiếm cường hóa. Bốn tướng chưa lộ. | Planner dặn dùng Hỏa diệm khi build thiếu Ra. Tín hiệu lúc xếp hạng chưa gắn với nhịp đánh cường hóa. |
| 02 | 0,50 | Butterfly hồi khi gây sát thương lên mục tiêu mang dấu. | Tổng hợp theo ngưỡng bỏ hồi khỏi suy luận c4 dù dữ liệu đã có điều kiện. |
| 04 | 0,75 | Annette hồi cho đồng đội. Airi và Erin có phần hút máu theo điều kiện. | Threat encoder và symbolic gom về Annette, thiếu lượng hồi trên người nhận Thane có thể chạm. |
| 05 | 0,75 | Bijan có hồi cận chiến theo điều kiện. | Đã nhận diện nguồn. Nhận định chưa so lượng hồi chặn được với món phòng thủ cùng mốc. |
| 06 | 0,75 | Ryoma hồi theo nhát chạm tướng. Alice cấp lá chắn. | Ngưỡng heal bỏ nguồn Ryoma khỏi symbolic. |
| 07 | 0,50 | Qi hồi từ đòn nối sau khi chiêu trúng. Annette hồi cho đồng đội. | Threat encoder bỏ Qi khỏi nhóm hồi mạnh. Symbolic chưa nối từ kỹ năng đến cửa sổ áp dụng Ra. |
| 08 | 0,50 | Qi và Ignis hồi theo điều kiện. Zip có cả lá chắn và hồi. | Tín hiệu tổng hợp chủ yếu giữ Ignis, làm mờ phần hồi của Qi và Zip. |
| 09 | 0,25 | Maloch hồi khi cường hóa. Kriknak hồi khi húc trúng tướng. | V4 có ứng viên Ra mốc 4. Xếp hạng chọn chống chịu, planner vẫn dặn dùng Ra. |
| 11 | 0,75 | Qi hồi sau chuỗi chiêu và đòn thường. | Nguồn hồi đã có trong kỹ năng nhưng dưới ngưỡng symbolic. |
| 12 | 0,25 | Lauriel hồi khi nổ dấu. Butterfly hồi từ mục tiêu đánh dấu. Alice cấp lá chắn. | Có ứng viên Ra mốc 4. Xếp hạng và diễn giải đánh giá thiếu nhịp hồi chồng lên giao tranh kéo dài. |
| 13 | 0,75 | Bijan hồi theo điều kiện. TeeMee phục sinh. | Build Ra dẫn đầu nhóm có Ra ở mốc 6. Thiếu giải thích về nhịp hồi và chi phí mua sớm. |
| 14 | 0,50 | Quillen hồi khi rút trong ẩn thân. Ryoma và Ormarr hồi qua nhịp chạm. | Threat encoder mất các nguồn dưới ngưỡng. Cần chiết khấu tiếp xúc với Quillen riêng. |
| 15 | 0,75 | Arthur tự hồi theo nhịp. Cơ hội tiếp xúc Keera phụ thuộc trạng thái. | Xếp hạng bỏ Ra sau khi đã có ứng viên mốc 4. Giải thích cũ thiếu so sánh với áp lực phép. |
| 16 | 0,50 | Ryoma cần chạm tướng. Kriknak hồi khi húc. Khiên Alice tính riêng. | Ngưỡng symbolic che cả hai nguồn hồi. Ứng viên Ra tốt nhất trong replay xuất hiện ở mốc 5. |
| 18 | 0,25 | Roxie hồi từ mục tiêu mang dấu trong lửa. Lá chắn Chiêu 2 tính riêng. | Tín hiệu văn bản đã có nhưng symbolic bỏ ngưỡng, thiếu kiểm tra người nhận có ở trong tầm Hỏa diệm. |
| 20 | 0,50 | Paine hồi một phần phép đã nhận. Bijan và Annette có cửa sổ hồi riêng. | Dữ liệu Paine gộp phần hồi với nội năng và câm lặng. Build Ra mốc 4 đã được xếp hạng. |
| 21 | 0,50 | Qi hồi từ đòn nối. Kriknak cần húc trúng tướng. | Ngưỡng tổng hợp bỏ cả hai nguồn khỏi lý do mua. |
| 24 | 0,25 | Florentino hồi khi Đột kích trúng, có thể lặp bằng hoa. Annette hồi cho đồng đội. | Đã có ứng viên Ra mốc 3. Xếp hạng chưa gắn giá trị giảm hồi với các nhịp Đột kích có thể chặn. |
| 25 | 0,25 | Maloch hồi khi cường hóa. Lumburr có khiên. | Planner rơi qua kiểm tra sở hữu Ra. Chống phép Aleister đến mốc 5 vì ngưỡng kháng phép bỏ qua kèo dồn trong áp chế. |
| 26 | 0,75 | Aoi có hồi theo điều kiện. TeeMee phục sinh. | Tín hiệu hồi dưới ngưỡng. Trùng lặp cảnh báo làm mờ lý do giữ kháng phép trước Yue. |
| 27 | 0,50 | Florentino có hồi lặp. Paine hồi theo phép nhận. | Thiếu node hồi của Paine. Ra có trong tập so sánh nhưng phương án tốt nhất có Ra về mốc 5. |
| 29 | 0,75 | Hút máu Erin phụ thuộc nhánh chỉ số. Ba tướng chưa lộ. | Thiếu bằng chứng về lượng hồi thực chiến, không thể kết luận lợi ích lớn chỉ từ nhãn hút máu. |
| 30 | 0,50 | Arthur hồi theo nhịp. Aoi hồi theo điều kiện. Veera và Grakk có áp lực phép. | Symbolic nhận Arthur, thiếu điều kiện và lượng hồi chặn được. Xếp hạng chọn chống phép. |
| 31 | 0,50 | Ignis và Butterfly hồi qua cửa sổ khác nhau. TeeMee phục sinh. | Ngưỡng hồi loại Butterfly khỏi tín hiệu dùng để so Ra. |
| 32 | 0,50 | Quillen hồi khi ẩn thân và Erin hút máu theo nhánh. | Signal dưới ngưỡng và thiếu tách khả năng tiếp xúc. So trực tiếp kháng phép trước Raz. |
| 33 | 0,50 | Bijan, Butterfly, Erin hồi theo các điều kiện khác nhau. | Threat encoder giữ chủ yếu Bijan. Ngưỡng cũ làm mất phần hồi từ đích mang dấu. |
| 34 | 0,25 | Arum, Qi, Kriknak có nguồn hồi cận chiến. Natalya dồn phép. | Symbolic chủ yếu nhận Arum. Có ứng viên Ra mốc 3, nhưng kháng phép và giáp thắng trong xếp hạng. Planner nhầm việc ngăn tung với việc phá liên kết. |
| 35 | 0,50 | Astrid có hồi/hút máu và lá chắn. | Ngưỡng lượng/tầm cũ chưa đủ để giải thích phần hồi thực sự có thể chặn trước dồn phép. |

V4.1 xét mỗi kỹ năng hồi, gộp bản ghi trùng, giới hạn lượng hồi theo HP đã mất trong cửa sổ 6 giây và nhân xác suất nhịp kích hoạt, phần tiếp xúc với **người nhận** cùng hiệu lực Tróc nã 40%. Các giá trị đầu vào khi thiếu số liệu là giả định kịch bản. Hồi ngoài giao tranh, hệ số trúng quái và lá chắn được tách khỏi phép tính. Các mốc chung 4.800 và 6.900 vàng phân biệt mua sớm với mua muộn. Cùng bộ xếp hạng đối chiếu chống chịu, kháng phép và bảo kê để tính phần đánh đổi. Phép mô phỏng và không gian tìm kiếm giữ nguyên.

## c7 · Nối cơ chế với quyết định

V4 đạt 0,50/1,50 ở 01, 09, 12, đạt 0,75 ở 07, 34, đạt 1,25 ở 10, 19, 22, 36, và đạt 1,00 ở 27 ca còn lại. Các điểm thấp nhất tập trung ở ba lỗi. Hướng dẫn dùng Ra tách rời build ở 01 và 09. Sát Vực bị gộp vào choáng giải được ở 12. Tàng hình của Ngộ Không bị đọc thành miễn sát thương ở 07, còn Arum bị đọc thành kênh có thể đẩy ngắt ở 34. Các ca 02 và 21 cũng cho thấy nhãn theo công làm mất điều kiện đạn tím cường hóa theo HP đã mất của Thorne.

V4.1 kiểm tra từng TacticalAction theo đích, chiêu, trạng thái kích hoạt, điều kiện và mốc thực sở hữu. Áp chế, khóa vùng, kéo mục tiêu, miễn khống, lá chắn và miễn sát thương có xử lý riêng. Trước khi áp chế, Thane có thể đẩy nếu đủ tầm và còn Chiêu 1. Khi áp chế đang khóa, hành động được sinh là chắn phần sát thương bồi. Giải thích chọn các node kỹ năng ảnh hưởng quyết định, ghi cơ chế, điều kiện, tác động, cách đối phó và nguồn.

## c9 · Bất định ảnh hưởng đến quyết định

Toàn bộ 36 ca V4 đạt 0,75/1,00. Các ghi chú cũ lặp phần thông số Thane, Troy, xuyên giáp và đánh dấu bất định chung, kể cả khi các cơ chế đó ít ảnh hưởng đến lựa chọn. V4.1 giữ lớp bằng chứng theo node, tách dữ liệu LIVE_VN khỏi mô tả ứng viên và phép ước tính HP ngăn chặn. Ghi chú nhắm vào trường hợp thực sự đổi hành động hoặc mốc mua, chẳng hạn khả năng dùng Chiêu 1 với áp chế đang khóa, tầm chạm Ra, trường hợp thiếu tướng, thời điểm hồi lá chắn Troy khi bị cấu rỉa, hoặc số phi tiêu Hayate khi gặp giảm tốc đánh.

Các hồi quy này xác nhận tính nhất quán của hành động và build. V4.1 là công cụ hỗ trợ quyết định cá nhân. Các ca đã giải mù chỉ dùng để phát triển và kiểm tra lỗi.

## Kiểm định phát hành

- V4-25 đưa Giáp Gaia lên món 4, chặn Aleister trước khi tung áp chế và che sát thương bồi nếu đã khóa. Build không mua Ra nên chiến thuật không gọi Hỏa diệm.
- V4-34 ưu tiên Huân chương Troy món 3. Chiêu 1 dùng để đẩy Arum trước khi áp chế. Sau khi liên kết đã hoạt động, Thane chặn nhịp bồi sát thương.
- Compile và validate kiểm tra 880 tệp. Pytest đạt 118/118. Replay 36 ca với socket bị chặn qua toàn bộ kiểm tra hành động và ràng buộc.
- Mã nguồn và EXE khớp trên 39 ca, gồm các biến thể sở hữu trang bị và đội hình thiếu tướng. Warm p95 trên lượt chạy thứ hai là 329,18 ms ở mã nguồn và 328,21 ms ở EXE. Tám tài nguyên icon nhúng khớp từng byte. Shortcut Desktop giữ checksum cũ.
- SHA-256 EXE phát hành là `80f9dd0198bcbc9b4190e4d74a643e0c5d330bc8604723878040bbd809bc9b9a`.
