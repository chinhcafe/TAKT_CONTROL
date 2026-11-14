# Báo cáo kết quả — Giám sát Tact Time

Ngày: 2026-11-13 · Bản: v0.2.0 · Gồm vòng 1 (engine, giao diện, cài đặt, tổng kết, lọc nhiễu, chế độ chờ), **vòng 2** (dây chuyền/trạm/công nhân, đổi sản phẩm từng vị trí, giao diện compact, kiểm thử trên Raspberry Pi thật) và **vòng 3** (cài đặt chung theo dây chuyền, hub, thu thập dữ liệu, báo cáo cả chuyền, đổi công nhân giữa ca).

## 1. Tóm tắt

| Hạng mục | Kết quả |
|---|---|
| Kiểm thử tự động trên PC | **135 test đạt** (~27 s) |
| Kiểm thử trên **Raspberry Pi 400 thật** (Python 3.11.2) | 135/135 test đạt; GPIO thật, evdev thật, e2e 29/29, hiệu năng, **dây chuyền 3 tiến trình 15/15**, giao diện trên màn hình thật: xem [PI_TEST_REPORT.md](PI_TEST_REPORT.md) |
| Ca mô phỏng ngẫu nhiên 8 giờ | engine = log, các nhóm thời gian cộng đúng: xem mục 4 |
| Công cụ triển khai Pi | `deploy\windows\deploy_to_pi.bat` + `deploy/pi/takt.sh` + `tools/pi_verify.py` |
| Chưa kiểm chứng | pywebview/ghim cửa sổ (cần X11), WebAudio ra loa, cảm biến/cáp thật, tự chạy sau reboot Pi, **dây chuyền nhiều Pi thật qua LAN** (mới thử nhiều tiến trình trên một máy) |

## 2. Vòng 2: đối chiếu từng yêu cầu

| Yêu cầu | Đã làm | Bằng chứng |
|---|---|---|
| **1. Cài đặt của leader**: tên dây chuyền, tên trạm, danh sách công nhân từng vị trí (thêm từng người: mã số + họ tên) | Cài đặt (Leader) → Hệ thống (tên dây chuyền, tên trạm) và tab **Công nhân** (chọn vị trí, thêm/xóa từng người) | ảnh 18, 19; `tests/test_traceability.py` |
| Tên dây chuyền/trạm hiển thị trên giao diện; công nhân phải chọn tên khi vào ca | Thanh trên cùng hiện Dây chuyền · Trạm; mỗi panel hiện công nhân; hộp **Bắt đầu ca** buộc chọn tên cho từng vị trí; backend từ chối nếu thiếu | ảnh 02, 03, 06; e2e: "shift refused without worker names" |
| Dữ liệu lưu đủ dây chuyền, trạm, công nhân, sản phẩm + lý lịch sản xuất | Schema v3: `events`, `runs`, `holds` mang dây chuyền/trạm/vị trí/công nhân/sản phẩm; CSV và tổng kết có đủ; lịch sử không bị ghi đè khi sửa danh sách sau này | `test_every_record_carries_line_station_position_worker_product`, `test_history_keeps_the_names_of_the_time_even_after_edits`, `test_csv_and_summary_have_the_full_production_record` |
| **2. Công nhân chọn chuyển sản phẩm**, các trạm đổi vào lúc khác nhau | Nút **Đổi sản phẩm** (dừng + chọn sản phẩm mới, đánh dấu "Vừa chạy"); các vị trí độc lập hoàn toàn | ảnh 11, 12, 13; `test_stations_change_product_at_different_times`; e2e trên Pi |
| **3. Giao diện compact** cho màn vận hành, đủ thông tin, mặc định khi mở app, nút chuyển qua lại; không áp dụng cho đăng nhập vào ca / kết thúc ca / cài đặt | Compact (820×560 cho 2 vị trí) giữ đủ mọi chỉ số; nút ở thanh trên cùng; cửa sổ tự đổi cỡ; các màn khác luôn kiểu đầy đủ | ảnh 05–10, 13, 14, 25–27, 30; `test_window_is_resized_...` |
| **4. Thử trên Pi thật qua SSH** (dùng chung Pi với S-DESK), công cụ chép/triển khai | `deploy_to_pi.bat` + `takt.sh` học từ S-DESK; chạy đủ bộ kiểm thử trên Pi | [PI_TEST_REPORT.md](PI_TEST_REPORT.md) |
| **5. Cài đặt chung theo dây chuyền + thu thập dữ liệu** (vòng 2: chỉ thảo luận; vòng 3: đã triển khai) | xem mục 2b | [DE_XUAT_DAY_CHUYEN.md](DE_XUAT_DAY_CHUYEN.md), `tests/test_hub.py`, `verify line` |

### 2b. Vòng 3: dây chuyền và hub (theo 7 câu trả lời của bạn)

| Yêu cầu | Đã làm | Bằng chứng |
|---|---|---|
| Hub là một trong các trạm; một leader quản lý nhiều chuyền | `--hub`/`hub.enabled`; tài khoản leader gắn nhiều dây chuyền; admin đổi mật khẩu bắt buộc | `tests/test_hub.py` (quyền theo chuyền), ảnh 35, 40 |
| Cài đặt chung theo chuyền: tên, sản phẩm + tact, ca + giờ nghỉ, công nhân, nguyên nhân chờ, ngưỡng; nối tiếp = một takt, độc lập = khác nhau | Khai báo ở hub, trạm kéo về và **khóa** (chỉ xem); mất hub vẫn chạy bằng bản đã lưu | ảnh 33, 34, 36; `verify line` (HTTP 409) |
| Thu thập từ các trạm để phân tích cả chuyền | Hộp thư đi trong cùng transaction, đẩy theo lô, hub xác nhận mốc; hub tắt rồi bật không mất dòng nào | `verify line`: kill hub → trạm vẫn đếm → hộp thư 11 dòng → hub trở lại: số hub = số trạm, hộp thư 0 |
| Phân tích tổng thể | Sản lượng chuyền, takt, **điểm nghẽn**, tồn giữa chuyền (WIP), Pareto dừng chờ, đổi mã, công nhân, sẵn sàng/hiệu suất/OEE (chưa có chất lượng), CSV | ảnh 38, 39; `tests/test_hub.py` |
| Công nhân đổi trạm/giao ca giữa chừng | Nút công nhân → chọn người mới (không cần mật khẩu); dữ liệu mang công nhân của thời điểm đó | ảnh 31, 32; `verify line` |
| Không làm: andon, NG/làm lại, lệnh sản xuất | không làm theo trả lời của bạn | — |

![](screenshots/38_hub_report_1920x1080.png)

### Giao diện compact

| Compact 820×560 (mặc định) | Đầy đủ 1366×768 |
|---|---|
| ![](screenshots/06_main_compact_820x560.png) | ![](screenshots/09_main_full_1366x768.png) |

Cùng một dữ liệu và đủ mọi chỉ số; compact dùng nhãn ngắn, bố cục dày (hero + thanh nằm một hàng, 7 chỉ số 2 hàng, đồ thị bên phải), chữ ≥ 12 px. Trên màn hình thật của Pi: ![](pi_test/pi_screen_compact.png)

## 3. Vòng 1 (tóm lược, vẫn đúng)

Lọc nhiễu nhiều lớp (sàn cycle không làm lệch đồng hồ chu kỳ), chế độ chờ bắt buộc nguyên nhân, chỉ số hoạt động/dừng/cycle công nhân, đường trần/sàn trên đồ thị, giờ nghỉ qua nửa đêm, phục hồi mất điện, tổng kết + CSV, mật khẩu leader. Chi tiết: [ARCHITECTURE.md](../ARCHITECTURE.md).

## 4. Ca mô phỏng ngẫu nhiên 8 giờ (seed 7)

`python scripts/simulate_shift.py --seed 7` (ca sáng, 2 vị trí, 3 sản phẩm tact 30/45/20 s). Kết quả không đổi so với vòng 1 (engine không đổi): vị trí 1 thực tế 714 / mục tiêu 739, vị trí 2 684 / 720; cycle công nhân 30,4 s và 31,3 s so với tact mục tiêu 31,2 s và 31,9 s; 369/373 tín hiệu nhiễu chèn vào bị loại, 4 lọt vào dưới dạng cycle đầu sau Start (đã đánh dấu, không vào "cycle công nhân"). `tests/test_simulator.py` kiểm chéo: số trên màn hình lúc kết thúc ca = số tính lại từ log; hoạt động + dừng + đổi mã + trống = thời gian ca − giờ nghỉ.

## 5. Ảnh chụp màn hình (`docs/screenshots/`)

| # | Nội dung |
|---|---|
| [01](screenshots/01_no_shift_1366x768.png) | Chưa có ca (màn kiểu đầy đủ) |
| [02](screenshots/02_start_shift_workers_empty_1366x768.png) · [03](screenshots/03_start_shift_workers_picked_1366x768.png) | Bắt đầu ca: **chọn công nhân từng vị trí** + chọn ca |
| [04](screenshots/04_pick_product_1366x768.png) | Chọn sản phẩm |
| [05](screenshots/05_break_compact_820x560.png) | Giờ nghỉ (compact) |
| [06](screenshots/06_main_compact_820x560.png) · [07](screenshots/07_main_compact_1366x768.png) · [08](screenshots/08_main_compact_narrow_560x720.png) | Màn vận hành compact: 820×560, cửa sổ rộng, cửa sổ hẹp |
| [09](screenshots/09_main_full_1366x768.png) · [10](screenshots/10_main_full_1920x1080.png) | Giao diện đầy đủ |
| [11](screenshots/11_change_product_confirm_820x560.png) · [12](screenshots/12_change_product_pick_820x560.png) · [13](screenshots/13_changeover_p1_while_p2_runs_820x560.png) | **Đổi sản phẩm**: xác nhận, chọn sản phẩm mới, vị trí 1 đang đổi mã khi vị trí 2 chạy việc khác |
| [14](screenshots/14_hold_active_820x560.png) · [15](screenshots/15_hold_end_dialog_1366x768.png) | Chế độ chờ và hộp chọn nguyên nhân |
| [16](screenshots/16_settings_login_1366x768.png) · [17](screenshots/17_settings_change_password_1366x768.png) | Mật khẩu leader, bắt buộc đổi mật khẩu mặc định |
| [18](screenshots/18_settings_workers_1366x768.png) · [19](screenshots/19_settings_line_station_system_1366x768.png) · [20](screenshots/20_settings_alerts_limits_1366x768.png) | **Công nhân**, **tên dây chuyền/trạm**, cảnh báo & sàn/trần |
| [21](screenshots/21_summary_top_1366x768.png) · [22](screenshots/22_summary_bottom_1366x768.png) · [23](screenshots/23_summary_1920x1080.png) | Tổng kết ca (có dây chuyền, trạm, công nhân) |
| [24](screenshots/24_settings_history_1366x768.png) | Lịch sử ca (có dây chuyền, trạm) |
| [25](screenshots/25_alert_orange_compact_820x560.png) · [26](screenshots/26_alert_red_compact_820x560.png) · [27](screenshots/27_alert_overdue_compact_820x560.png) · [28](screenshots/28_alert_overdue_full_1366x768.png) | Cảnh báo cam, đỏ, trễ |
| [29](screenshots/29_recovery_dialog_1366x768.png) · [30](screenshots/30_after_resume_compact_820x560.png) | Phục hồi sau mất điện |
| [31](screenshots/31_line_station_compact_900x330.png) · [32](screenshots/32_handover_dialog_1366x768.png) | Trạm trong dây chuyền (compact, biểu ngữ chuyền) · đổi công nhân giữa ca |
| [33](screenshots/33_station_line_tab_1366x768.png) · [34](screenshots/34_products_read_only_1366x768.png) | Cài đặt → Dây chuyền · mục do chuyền quản lý chỉ xem |
| [35](screenshots/35_hub_overview_1366x768.png) · [36](screenshots/36_hub_line_config_1366x768.png) · [37](screenshots/37_hub_stations_pairing_1366x768.png) | Hub: tổng quan · cấu hình chuyền · mã ghép trạm |
| [38](screenshots/38_hub_report_1920x1080.png) · [39](screenshots/39_hub_report_wip_pareto_1920x1080.png) · [40](screenshots/40_hub_users_1366x768.png) | Hub: báo cáo (điểm nghẽn, WIP, Pareto, công nhân) · tài khoản |

## 6. Lỗi tìm thấy khi làm vòng 3 và đã sửa

* Báo cáo hub **thiếu thời gian hoạt động/mục tiêu của ca còn mở** (hiệu suất ra 153%, 201%): một run đang chạy chưa có `effective_s` trong log. Sửa: mỗi lần đẩy kèm bộ cộng dồn sống của ca, hub dùng cho ca đang mở; có test hồi quy.
* Hub và luồng điều khiển của trạm **dùng chung một kết nối SQLite**: thỉnh thoảng đọc ra dòng thiếu cột. Sửa: kết nối riêng + khóa cho hub (chỉ lộ khi chạy hub và trạm là tiến trình thật).
* Cột "Kết nối" ở hub báo mất kết nối sai trong demo vì đồng hồ ×30 làm nhịp đẩy 5 s dài hơn ngưỡng 20 s: demo dùng nhịp 0,3 s (ngoài đời đồng hồ thật nên không ảnh hưởng).
* Màn trạm hiển thị "Cycle công nhân" của lần chạy hiện tại còn báo cáo hub tính trung bình cả ca (nhiều sản phẩm): hai số khác nhau là đúng định nghĩa, không phải lỗi.

## 6b. Lỗi tìm thấy khi làm vòng 2 và đã sửa

* **Chỉ lộ trên Pi**: venv thấy `python3-websockets` cũ của Debian làm uvicorn không khởi động → thêm `websockets>=13`.
* Chromium hiện hộp "Dịch trang" → `notranslate` + cờ tắt Translate.
* Chân hộp thoại bị cắt ở màn thấp (nút "Bắt đầu ca" nằm ngoài tầm nhìn) → chân dính đáy.
* Danh sách công nhân demo trùng nhau giữa hai vị trí → mỗi vị trí hai người riêng.
* Bẫy Pi dùng chung (rút từ S-DESK): `~/socket.py` che thư viện chuẩn khi chạy python từ thư mục home, CRLF trong script, `/usr/sbin` không có trong PATH qua SSH: đã xử lý trong công cụ (xem PI_TEST_REPORT mục 3).

## 7. Cần bạn xem lại sau khi chạy thử

**Vòng 3:** thử với **hai Pi thật** nối LAN (chưa thử qua mạng thật); mở cổng của hub cho LAN; sao lưu SQLite của hub; xem báo cáo cả chuyền có đúng cách tính "điểm nghẽn" và "tồn giữa chuyền" như bạn hình dung (mục 5b của ARCHITECTURE.md); cân nhắc có cần TLS nếu mạng không tin cậy.

**Vòng 1–2:**

* Chế độ chờ **loại khỏi mục tiêu**; tín hiệu dưới sàn **bị loại, không đếm** (`short_policy: flag` để đếm nhưng đánh dấu).
* Mỗi vị trí **một công nhân cho cả ca**; danh sách công nhân **theo vị trí**.
* Compact **không được nhớ** qua lần mở sau (luôn mở compact).
* Các câu hỏi mở về dây chuyền ở cuối [DE_XUAT_DAY_CHUYEN.md](DE_XUAT_DAY_CHUYEN.md).
