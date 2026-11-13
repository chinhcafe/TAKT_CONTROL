# Đề xuất: cài đặt chung theo dây chuyền và thu thập dữ liệu về tổng thể

Trạng thái: **bản thảo để thảo luận, chưa có dòng code nào**. Mục đích: chốt hướng trước khi làm. Cuối tài liệu có danh sách câu hỏi cần bạn quyết.

## 1. Vấn đề

Mỗi Pi hiện là một trạm độc lập (1–2 vị trí). Với một dây chuyền nhiều trạm, leader phải nhập lại cùng một thông tin ở từng Pi: tên dây chuyền, giờ nghỉ, giờ vào/ra ca, danh mục sản phẩm, tact. Dễ lệch nhau, và không ai nhìn được cả chuyền. Cần: (a) khai báo **một lần** ở cấp dây chuyền, (b) gom dữ liệu các trạm để phân tích tổng thể.

## 2. Mô hình khái niệm

```
Nhà máy ─ Dây chuyền (line) ─ Trạm (station = 1 Pi) ─ Vị trí (position, 1–2 mỗi Pi) ─ Công nhân
```

Dây chuyền có **chế độ** (`mode`), vì hai kiểu chuyền cần luật khác nhau:

| | `flow` (chuyền nối tiếp: sản phẩm chạy từ đầu đến cuối) | `independent` (các vị trí làm việc độc lập, mỗi trạm một sản phẩm riêng) |
|---|---|---|
| Tact | **một tact chung của chuyền** cho mỗi sản phẩm (takt time); thời gian từng trạm phải ≤ takt | mỗi sản phẩm có tact/cycle riêng; mỗi trạm chạy sản phẩm khác nhau |
| Sản phẩm đang chạy | **một** sản phẩm cho cả chuyền tại một thời điểm; leader (hoặc tổ trưởng) đặt "sản phẩm đang chạy của chuyền", các trạm tự theo | mỗi trạm tự chọn (như hiện nay) |
| Sản lượng chuyền | = sản lượng trạm **cuối** (và tồn giữa chuyền = chênh lệch lũy kế giữa trạm liền kề) | = **tổng** các trạm |
| Điểm nghẽn | trạm có cycle công nhân lớn nhất / dừng nhiều nhất | không có khái niệm nghẽn; so sánh từng trạm với mục tiêu riêng |

Danh mục sản phẩm là **của dây chuyền**: `mã, tên, tact chuyền`, và (chỉ cho chế độ `independent`, hoặc ngoại lệ) `tact riêng của trạm X`.

## 3. Khai báo thông tin chung bằng tài khoản leader

### 3.1. Phân loại cài đặt theo phạm vi

| Phạm vi | Gồm | Ai sửa |
|---|---|---|
| **Dây chuyền** (chung) | tên dây chuyền, chế độ, các ca (giờ bắt đầu/kết thúc, tối đa 3 khoảng nghỉ), danh mục sản phẩm + tact, nguyên nhân chờ, giá trị mặc định ngưỡng cam/đỏ và sàn/trần cycle, danh sách công nhân gốc (mã, họ tên) và phân công công nhân → trạm/vị trí | leader của chuyền |
| **Trạm** (riêng) | tên trạm, số vị trí và tên, ánh xạ kênh tín hiệu → vị trí, chân GPIO/thiết bị, debounce, bố cục màn hình | leader (hoặc kỹ thuật) tại trạm |
| **Ghi đè** (hiếm) | một giá trị chung nhưng trạm cần khác (ví dụ sàn cycle riêng cho trạm có thao tác rất ngắn) | leader, có đánh dấu rõ |

Quy tắc kế thừa: `giá trị trạm = ghi đè của trạm nếu có, ngược lại giá trị dây chuyền, ngược lại mặc định`. Màn hình cài đặt ở trạm hiện **nguồn** của từng giá trị ("Từ dây chuyền" / "Riêng trạm") và khóa ô nào do dây chuyền quản lý.

### 3.2. Cách phân phối (ba mức, làm theo thứ tự)

1. **Mức 1: tệp hồ sơ dây chuyền (không cần mạng).** Leader cấu hình xong trên một trạm, bấm "Xuất hồ sơ chuyền" ra tệp JSON (có số phiên bản và chữ ký), cắm USB/`scp` sang các trạm khác, bấm "Nhập hồ sơ". Rẻ, offline, dùng được ngay. Giống `config export/import` của S-DESK; phần riêng của trạm (GPIO, tên trạm) không bị ghi đè.
2. **Mức 2: máy chủ dây chuyền (hub) trong LAN.** Một thiết bị (một Pi dự phòng hoặc mini-PC ở bàn leader) chạy cùng mã nguồn ở chế độ `--role hub`, giữ cấu hình chuyền và tài khoản leader.
   * Trạm **kéo** cấu hình: khi khởi động và mỗi vài phút gọi `GET /api/v1/line/config` kèm `ETag`; lưu bản cuối cùng chạy được vào SQLite của trạm. **Hub chết thì trạm vẫn chạy bình thường** bằng bản đã lưu.
   * Leader đăng nhập giao diện hub (hoặc nút "Cài đặt chuyền" ở bất kỳ trạm nào, trạm chuyển tiếp sang hub) để sửa; sửa xong tăng `config_version`; trạm nhận ở lần kéo kế tiếp. Ca đang chạy **không bị đổi giữa chừng**: bản mới áp dụng từ ca sau (hoặc khi leader chọn "áp dụng ngay" cho thay đổi an toàn như tên/nguyên nhân chờ).
   * **Ghép đôi (pairing)** một lần: leader tạo mã ghép trên hub, nhập vào trạm; trạm nhận `line_id` và một khóa bí mật để ký yêu cầu. Không dùng mật khẩu leader trên đường truyền giữa máy.
3. **Mức 3 (tùy chọn): nhiều chuyền, nhiều leader, quyền hạn.** Vai trò: *admin nhà máy* (tạo chuyền, tài khoản), *leader* (một hay nhiều chuyền), *công nhân* (không mật khẩu như hiện nay). Chưa cần nếu mỗi leader chỉ phụ trách một chuyền.

Chế độ `flow`: leader đặt **"sản phẩm đang chạy của chuyền"** trên hub; mỗi trạm hiện thanh thông báo "Chuyền đang chạy SP-A, bấm Start" và nút Start chọn sẵn sản phẩm đó (công nhân vẫn bấm xác nhận, để thời điểm Start thật của trạm được ghi đúng; đổi mã vẫn là Dừng → đổi → Start như hiện nay).

## 4. Thu thập dữ liệu về tổng thể

### 4.1. Nguyên tắc: đẩy theo con trỏ, có hộp thư đi, không mất dữ liệu

Nền đã có sẵn: log sự kiện chỉ-thêm có `seq`, mọi dòng đã mang `line_name`, `station_name`, `position_name`, `worker`, `product`, giờ UTC ISO-8601 (schema v3). Đề xuất:

* **Trạm đẩy lô** `POST /api/v1/ingest` lên hub mỗi ~5 giây (tối đa 500 dòng/lô), mang `station_id` + chữ ký. Hub trả `ack_seq`; trạm nhớ `synced_seq` và gửi tiếp từ đó. Mất mạng/hub chết: dữ liệu nằm lại trong SQLite của trạm (đây chính là "hộp thư đi"), có mạng lại thì gửi bù, **không mất, không trùng** (hub khử trùng theo `(station_id, uuid)`).
* Hub cũng có thể **kéo** (`GET /events?after_seq`) khi trạm không tự đẩy được (tường lửa); hai chiều dùng cùng một con trỏ.
* **Một dòng sự kiện duy nhất** cho mọi thay đổi: hiện bảng `runs`, `gaps`, `holds`, `shifts` nằm riêng nên phải đồng bộ nhiều bảng. Nên đưa các mốc vòng đời (mở/đóng ca, mở/đóng run, mở/đóng chờ, đổi mã) vào cùng log `events` (loại `shift_open`, `run_open`, `hold_close`...), để bộ thu thập chỉ cần **một luồng**, và hub dựng lại mọi báo cáo bằng chính `core/summary.py` (đã là hàm thuần, chạy được ở hub không đổi). Đây là thay đổi lớn nhất cần làm ở trạm.
* **Nhịp tim và trạng thái trực tiếp**: mỗi 1–2 giây trạm gửi `snapshot` rút gọn (trạng thái, số lượng, cảnh báo) cho màn hình tổng hợp; mất 15 giây không có tin → hub đánh dấu trạm "mất kết nối" (không phải "ngừng sản xuất").
* **Đồng hồ**: Pi không có RTC nên giờ treo tường lệch được. Đại lượng quan trọng (`tact_s`, thời gian hoạt động/dừng) là thời gian hiệu dụng đo bằng monotonic, **không phụ thuộc giờ treo tường**. Để xếp các trạm lên cùng trục thời gian, hub ghi giờ nhận và ước lượng độ lệch từng trạm; tốt nhất cho hub chạy `chrony` làm máy chủ giờ cho cả chuyền (trạm đồng bộ NTP với hub khi không có Internet).

### 4.2. Lưu trữ ở hub

SQLite (WAL) đủ cho một chuyền: vài chục trạm × khoảng 1 sự kiện/10 giây ≈ vài chục sự kiện/giây khi đẩy lô, rất thấp. Chuyển sang PostgreSQL khi có nhiều chuyền cùng ghi, cần công cụ BI (Grafana/Power BI) hoặc lưu nhiều năm. Hub giữ dữ liệu thô vĩnh viễn (nhẹ) và các bảng tổng hợp theo ca/ngày.

### 4.3. Phân tích tổng thể cho chuyền

Mọi chỉ số tính từ log, không nhập tay:

* **Sản lượng chuyền** (flow: trạm cuối; independent: tổng) so với mục tiêu theo giờ/ca; **chênh lệch số lượng** dùng lại công thức hiện có.
* **Cân bằng chuyền (line balancing)**: biểu đồ cột cycle công nhân từng trạm so với **takt chuyền**; trạm cao nhất là điểm nghẽn.
* **Tồn giữa chuyền (WIP)**: chênh lệch số lượng lũy kế giữa hai trạm liền kề theo thời gian; tăng dần = trạm sau chậm hơn, giảm về 0 = trạm sau đói hàng.
* **Sẵn sàng / hiệu suất kiểu OEE**: *sẵn sàng* = hoạt động / (hoạt động + dừng); *hiệu suất* = (tact mục tiêu × số lượng) / thời gian hoạt động; *chất lượng* cần số NG (xem câu hỏi 5).
* **Pareto dừng chờ** theo nguyên nhân và theo trạm (đã có nguyên nhân bắt buộc); **thời gian đổi mã** theo cặp sản phẩm (cơ sở cải tiến SMED).
* **So sánh ca/ngày/tuần**, bản đồ nhiệt theo giờ, xu hướng cycle công nhân.
* **Nhiễu tín hiệu theo trạm**: số tín hiệu bị loại, giúp phát hiện cảm biến/dây tiếp điểm có vấn đề trước khi hỏng.
* **So sánh công nhân**: dữ liệu có sẵn (mã công nhân trên mọi dòng) nhưng nên dùng để huấn luyện và cân bằng việc, **không** dùng để xếp hạng công khai; cần chính sách rõ trước khi hiển thị.

### 4.4. Màn hình

* **Bảng andon** (màn hình lớn/TV): mỗi trạm một ô màu theo trạng thái (đang chạy, sắp trễ, trễ, chờ, nghỉ, mất kết nối), số lượng thực tế/mục tiêu cả chuyền, điểm nghẽn hiện tại. Cùng phong cách giao diện hiện nay.
* **Trang leader**: tổng kết ca của chuyền (tái dùng màn tổng kết), biểu đồ cân bằng, Pareto, tải CSV tổng hợp.
* **Cảnh báo**: trạm dừng quá X phút, trạm mất kết nối, sản lượng giờ thấp hơn mục tiêu quá Y%.

## 5. Thay đổi kỹ thuật cần làm (ước lượng)

| Việc | Ghi chú |
|---|---|
| Đưa vòng đời (ca, run, chờ, đổi mã) vào log `events` | thay đổi lớn nhất; giữ tương thích, các bảng hiện có vẫn ghi |
| `line_id`, `config_version` trên sự kiện; `synced_seq` ở trạm | migration nhỏ |
| Bảng `settings` có thêm `scope` (line / station / override) và `version` | kế thừa như mục 3.1 |
| `--role hub`: kho dữ liệu chuyền, `ingest`, `line/config`, tài khoản leader, pairing | tái dùng FastAPI, auth, repository |
| Đẩy lô + hộp thư đi + nhịp tim ở trạm | thread nền, thử lại có lùi dần |
| Trang hub: andon, cân bằng chuyền, Pareto | tái dùng `core/summary.py` và canvas chart |

Lộ trình gợi ý: **(1)** xuất/nhập hồ sơ chuyền; **(2)** hub: kéo cấu hình + đẩy dữ liệu; **(3)** trang tổng hợp và andon; **(4)** cảnh báo; **(5)** NG/OEE đầy đủ nếu cần.

## 6. Rủi ro và lưu ý

* Hub là điểm mới có thể hỏng: vì vậy trạm luôn chạy độc lập bằng bản cấu hình đã lưu, hub chỉ cộng thêm. Sao lưu SQLite của hub hằng ngày.
* Ca "của chuyền" không bắt buộc bắt đầu cùng lúc ở mọi trạm: hub gom theo `(line, ngày, profile ca)` chứ không theo `shift_id`.
* Công nhân đổi trạm giữa ca: hiện mỗi vị trí gắn một công nhân cho cả ca. Nếu thực tế có đổi người giữa ca (giao ca ở giờ nghỉ), cần thêm thao tác "đổi công nhân" ghi thành sự kiện.
* Bảo mật: chỉ trong LAN, khóa ký theo trạm, nhật ký thay đổi cấu hình (ai, lúc nào, giá trị cũ/mới).

## 7. Câu hỏi đã được quyết (2026-11-13) và kết quả triển khai

**Trạng thái: đã triển khai ở v0.2.0** (chi tiết kỹ thuật: ARCHITECTURE.md mục 5b; kiểm thử: `tests/test_hub.py`, `pi_verify.py line`). Các mục 1–6 ở trên là bản đề xuất ban đầu; phần triển khai thực tế khác ở chỗ: hub là một trạm (không có `--role hub` riêng), chưa có andon/NG/lệnh sản xuất, đổi công nhân giữa ca đã làm, đẩy dữ liệu bằng hộp thư đi `sync_log` thay vì đọc theo `seq` của từng bảng.

| # | Câu hỏi | Trả lời của chủ sở hữu | Hệ quả trong thiết kế |
|---|---|---|---|
| 1 | Một leader phụ trách một hay nhiều chuyền? | Có thể nhiều chuyền | tài khoản leader gắn danh sách chuyền (mức 3 cần thiết) |
| 2 | Chuyền nối tiếp: tact giống nhau hay riêng từng trạm? | Giống nhau | một tact/sản phẩm hiện hành cho cả chuyền; điểm nghẽn = chu kỳ trạm / takt |
| 3 | Hub đặt ở đâu? | Một trong các trạm | hub là trạm bật `hub.enabled`, cùng tiến trình/SQLite |
| 4 | Cần andon trên TV? | Chưa cần | không làm |
| 5 | Cần đếm NG/làm lại? | Không | OEE không có chất lượng |
| 6 | Công nhân đổi trạm/giao ca giữa chừng? | Có thể phát sinh | thao tác "đổi công nhân" ghi `worker_changes` |
| 7 | Cần lệnh sản xuất? | Không | mục tiêu vẫn lấy từ tact × thời gian hoạt động |

Câu hỏi gốc (giữ để đối chiếu):

1. Một leader phụ trách **đúng một chuyền** hay nhiều chuyền? (quyết mức 3 có cần không)
2. Chuyền nối tiếp: tact **giống hệt nhau** ở mọi trạm (một takt chung) hay mỗi trạm có thời gian trạm riêng nhưng đều ≤ takt? (ảnh hưởng cách đo "đạt tact" của từng trạm)
3. **Hub** đặt ở đâu: một Pi dự phòng, PC của leader, hay một trong các trạm kiêm hub?
4. Có cần **bảng andon** trên TV ngay từ đầu không, hay trang leader trên máy tính là đủ?
5. Có cần đếm **NG/làm lại** (nút "NG" hoặc tín hiệu thứ hai) để tính chất lượng/OEE đầy đủ không?
6. Công nhân có **đổi trạm hoặc giao ca giữa chừng** trong cùng một ca không?
7. Có cần **lệnh sản xuất** (sản phẩm + số lượng kế hoạch cho từng ca) để mục tiêu lấy từ kế hoạch thay vì chỉ từ tact × thời gian?
