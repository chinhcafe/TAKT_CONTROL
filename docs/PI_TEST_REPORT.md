# Báo cáo kiểm thử trên Raspberry Pi thật

Ngày: 2026-11-13. Thiết bị: **Raspberry Pi 400 Rev 1.1**, Raspberry Pi OS **Bookworm 64-bit**, kernel 6.12 (aarch64), **Python 3.11.2**, 4 GB RAM, màn hình HDMI 1920×1080, desktop Wayland (labwc). Pi này dùng chung với dự án S-DESK: ứng dụng nằm trong thư mục riêng `~/TAKT_CONTROL`, venv riêng, cổng 8100, không đụng tới thứ khác (chỉ `apt` cài thêm khi thiếu gói).

Cách làm: `deploy\windows\deploy_to_pi.bat` (chép mã qua `tar | ssh`, cùng cách S-DESK) rồi `takt.sh setup|test|verify` chạy trên Pi. Mọi lệnh dưới đây chạy lại được: xem mục 5.

## 1. Kết quả

| Hạng mục | Kết quả |
|---|---|
| Bộ test đơn vị (pytest) trên **Python 3.11 thật** | **135/135 đạt**, 2 phút 25 giây (bộ mô phỏng ca 8 giờ chiếm phần lớn); v0.1.0: 117/117 |
| `verify env` | đạt: gói fastapi/uvicorn/yaml/pydantic/sqlite 3.40, gpiozero/lgpio/evdev, `pinctrl`, không bị giảm xung/sụt áp (`get_throttled=0x0`) |
| `verify gpio` (**cạnh xuống GPIO thật**) | đạt: `GpioSource` mở chân GPIO26 kéo lên (pull-up) qua lgpio; `pinctrl` kéo chân xuống GND → 1 sự kiện; cạnh lên không đếm; 5 lần đóng tiếp điểm → 5 sự kiện; dấu thời gian tăng đều; chân được trả về trạng thái cũ |
| `verify evdev` (**phím USB giả bằng uinput, nhân Linux thật**) | đạt: 3 lần bấm → `ch1, ch2, ch1`; **grab độc quyền**: người đọc thứ hai trên cùng thiết bị không nhận phím nào |
| `verify e2e` (cả ứng dụng, tiến trình riêng, qua HTTP, đồng hồ nhanh) | **29/29 đạt**: luồng leader (bắt buộc đổi mật khẩu mặc định, đặt tên dây chuyền/trạm, thêm công nhân), ca bị từ chối khi chưa chọn công nhân, tín hiệu thật và nhiễu, hai vị trí **đổi sản phẩm lệch nhau**, chờ phải có nguyên nhân, thêm thủ công/hoàn tác, **mất điện giả (kill -9) rồi tiếp tục ca**, kết thúc ca + CSV + tổng kết + log sự kiện có đủ tên công nhân/trạm/dây chuyền/sản phẩm, bộ giả lập ngẫu nhiên, bộ nhớ máy chủ 50 MB, không có exception |
| `verify perf` | **191–336 tín hiệu/giây** qua engine + SQLite trên thẻ nhớ (≈ 3–5 ms/tín hiệu); `snapshot()` với 3000 cycle: 2,8 ms; `chart(1000 điểm)`: 24 ms |
| `verify line` (v0.2.0, **dây chuyền thật gồm 3 tiến trình** trên Pi, qua HTTP, đồng hồ ×30) | **15/15 đạt**: hub + 2 trạm khởi động riêng (2,7 s), cả 3 ghép bằng mã dùng một lần, sai mật khẩu hub → 401, danh mục sản phẩm của chuyền tới mọi trạm (nguồn "chuyền"), sửa khóa do chuyền quản lý ở trạm → 409, hub gom số liệu trong lúc ca còn mở (thời gian hoạt động tức thời, không bằng 0), **điểm nghẽn đúng là trạm 2 chậm có chủ đích**, đổi công nhân không cần mật khẩu, **kill hub: trạm 3 vẫn đếm (25→31, hộp thư 11 dòng), bật lại hub: số hub = số trạm, hộp thư về 0**, đổi công nhân có trong báo cáo, CSV 5–16 ms, không có exception trong log |
| `verify all` | **67/67 + evdev 3/3 đạt** |
| `verify ui` (giao diện trên **màn hình thật của Pi**) | đạt: Chromium `--app` trên Wayland, cửa sổ compact 820×560 hiển thị đúng; ảnh chụp bằng `grim`: [pi_test/pi_screen_compact.png](pi_test/pi_screen_compact.png) |

![Màn vận hành compact trên màn hình Pi](pi_test/pi_screen_compact.png)

## 2. Lỗi chỉ lộ ra trên Pi (đã sửa)

| Lỗi | Nguyên nhân | Sửa |
|---|---|---|
| Máy chủ không khởi động: `cannot import name 'ServerProtocol' from 'websockets.server'` | venv dùng `--system-site-packages` nên thấy `python3-websockets` cũ của Debian; uvicorn cần bản mới. Trên PC không lộ vì đã cài `uvicorn[standard]` | thêm `websockets>=13` vào phụ thuộc `web` trong `pyproject.toml` |
| Hub: lỗi `TypeError: the JSON object must be ... not NoneType` thỉnh thoảng trong log (chỉ lộ khi chạy hub và trạm là tiến trình thật) | hub dùng chung kết nối SQLite với luồng điều khiển của trạm; COMMIT/ROLLBACK chồng nhau làm hỏng con trỏ đang đọc | hub có kết nối SQLite riêng + khóa, kết quả đọc xong trong khóa; test hồi quy `test_hub_store_is_safe_against_the_stations_own_threads`; kiểm thử `verify line` thêm điều kiện "không có exception trong log" |
| Hộp "Dịch trang" của Chromium che giao diện | Chromium offline-locale tiếng Anh đề nghị dịch trang tiếng Việt | `<meta name="google" content="notranslate">` và cờ `--disable-features=Translate,TranslateUI` |

## 3. Bẫy của Pi dùng chung (rút từ S-DESK và gặp lại ở đây)

* **`~/socket.py` trên Pi che mất thư viện chuẩn** khi chạy python từ thư mục home (lỗi lạ khi `import asyncio/evdev`). Mọi lệnh của `takt.sh` đều `cd` vào thư mục dự án và đặt `PYTHONSAFEPATH=1`.
* Script chép từ Windows có thể mang CRLF → `bad interpreter`. `deploy_to_pi.bat` xóa CR sau khi giải nén, `.gitattributes` ép `*.sh` dùng LF, `takt.sh setup` kiểm lại.
* `/usr/sbin` không nằm trong PATH qua SSH: `takt.sh` tự thêm.
* venv phải `--system-site-packages` để thấy `python3-lgpio`/`python3-evdev` của apt (không dùng được wheel PyPI).
* Wayland: phải tự đặt `WAYLAND_DISPLAY=wayland-0`, `XDG_RUNTIME_DIR`, và bỏ `DISPLAY` cho client Wayland.
* `/dev/uinput` chỉ root truy cập được: phần kiểm thử evdev chạy bằng `sudo`.

## 4. Chưa kiểm chứng

* **pywebview/GTK**: Pi test chưa có `gir1.2-webkit2-4.1` (không cài thêm vào Pi dùng chung); đường dự phòng Chromium `--app` đã chạy. `install_pi.sh` cài gói này cho bản triển khai thật.
* **Ghim cửa sổ**: desktop là Wayland (labwc) và không có `wmctrl` → nút ghim bị làm mờ kèm giải thích (đúng thiết kế). Chưa thử trên X11.
* **Bíp** (WebAudio) chưa nghe thử trên loa.
* **Nhiễu thật ngoài nhà máy**: GPIO được kiểm bằng cách tự kéo chân qua `pinctrl`, không có tiếp điểm/cáp dài thật; thông số 30%/200%, `bounce_time`, `debounce_s` vẫn cần chỉnh khi có cảm biến thật.
* Tự chạy sau khi khởi động lại Pi (systemd + autostart) chưa thử trên Pi này.
* **Dây chuyền nhiều Pi thật qua LAN**: mới thử 3 tiến trình trên một Pi (localhost). Chưa thử mất mạng thật (rút cáp), nhiều Pi khác đồng hồ, hoặc tải nhiều trạm đẩy cùng lúc; giao diện hub chỉ được chụp ảnh trên PC.

## 5. Chạy lại

```bat
deploy\windows\deploy_to_pi.bat host pi@<địa-chỉ-Pi>   :: một lần
deploy\windows\deploy_to_pi.bat key                    :: một lần, khỏi nhập mật khẩu
deploy\windows\deploy_to_pi.bat setup                  :: venv + gói
deploy\windows\deploy_to_pi.bat test                   :: pytest trên Pi
deploy\windows\deploy_to_pi.bat verify all             :: env, gpio, evdev, e2e, perf, line  (verify ui: màn hình thật)
deploy\windows\deploy_to_pi.bat verify line            :: chỉ dây chuyền (hub + 3 trạm)
deploy\windows\deploy_to_pi.bat fetch                  :: lấy báo cáo về history\pi_verify\
```
