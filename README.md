# TAKT_CONTROL — Giám sát Tact Time

Ứng dụng giám sát tact time cho trạm sản xuất, chạy trên **Raspberry Pi 400** (Raspberry Pi OS Bookworm 64-bit). Mỗi Pi quản lý 1–2 vị trí; mỗi tín hiệu hoàn thành sản phẩm (GPIO, nút USB, hoặc giả lập) được đếm so với tact mục tiêu, hiển thị realtime cho công nhân và leader.

Giao diện **tiếng Việt**; mã nguồn, tên biến, comment tiếng Anh.

![Màn vận hành compact](docs/screenshots/06_main_compact_820x560.png)

## Tính năng

* **Màn vận hành**: thanh thời gian còn lại (xanh → cam → đỏ → trễ +N s), số lượng mục tiêu/thực tế/chênh lệch, chênh lệch tact, cycle công nhân, thời gian hoạt động và dừng, đồ thị cycle có **đường trần/sàn**. Hai chế độ: **compact** (mặc định, gọn, chỉ chiếm một dải màn hình) và đầy đủ.
* **Dây chuyền, trạm, công nhân**: leader khai báo tên dây chuyền, tên trạm và danh sách công nhân từng vị trí; công nhân phải chọn tên mình khi vào ca. Mọi dòng dữ liệu mang đủ dây chuyền, trạm, vị trí, công nhân, sản phẩm.
* **Mỗi vị trí độc lập**: đổi sản phẩm vào thời điểm khác nhau; đổi mã được tính riêng, không vào mục tiêu.
* **Lọc nhiễu thông minh**: chống nhiễu cứng + **sàn cycle** (tín hiệu quá sớm bị loại mà không làm lệch đồng hồ chu kỳ) + đánh dấu cycle quá dài.
* **Chế độ chờ** (hỏng thiết bị, thiếu vật tư…): đóng băng đồng hồ, tính thời gian dừng, **bắt buộc nêu nguyên nhân** khi kết thúc.
* Giờ nghỉ (kể cả qua nửa đêm), nhiều ca, phục hồi sau mất điện, tổng kết cuối ca + câu khích lệ, CSV tự xuất, lịch sử ca.
* Cài đặt của leader bảo vệ bằng mật khẩu (scrypt, bắt buộc đổi mật khẩu mặc định, khóa sau 5 lần sai).
* Nguồn tín hiệu: **GPIO** (gpiozero + lgpio), **USB** (evdev, grab độc quyền), giả lập. Đổi phần cứng bằng file cấu hình, không sửa code.

## Chạy thử trên PC (không cần phần cứng)

```
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -e .[web,dev]
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m tactmon --config config/demo.yaml --db data/demo.db --sim-speed 30 --sim-start 11:44 --random-sim
```
Mở http://127.0.0.1:8000. Chế độ thử nghiệm có công nhân ngẫu nhiên mô phỏng nhiễu, kẹt, chờ, đổi mã. Mật khẩu leader lần đầu: `admin` (bắt buộc đổi).

## Trên Raspberry Pi

```
deploy\deploy_to_pi.bat host pi@<địa-chỉ>    :: một lần
deploy\deploy_to_pi.bat key                  :: một lần
deploy\deploy_to_pi.bat setup                :: chép mã, tạo venv, cài gói
deploy\deploy_to_pi.bat verify all           :: kiểm thử GPIO, evdev, cả ứng dụng, hiệu năng
```
Triển khai thật (systemd, tự chạy): [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md). Kết quả đã kiểm thử trên Pi 400 thật: [docs/PI_TEST_REPORT.md](docs/PI_TEST_REPORT.md).

> GPIO của Pi chỉ chịu **3,3 V**. Tín hiệu nhà máy 12/24 V phải qua optocoupler hoặc relay.

## Tài liệu

| | |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | kiến trúc, quyết định, các giả định đã chọn |
| [docs/REPORT.md](docs/REPORT.md) | báo cáo kết quả và ảnh chụp màn hình |
| [docs/PI_TEST_REPORT.md](docs/PI_TEST_REPORT.md) | kiểm thử trên Raspberry Pi thật |
| [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md) | cài đặt, cấu hình, xử lý sự cố trên Pi |
| [docs/DE_XUAT_DAY_CHUYEN.md](docs/DE_XUAT_DAY_CHUYEN.md) | đề xuất: cài đặt chung và thu thập dữ liệu cho cả dây chuyền (thảo luận) |
| [CLAUDE.md](CLAUDE.md) | hướng dẫn cho Claude Code khi làm việc với repo |
| [CHANGELOG.md](CHANGELOG.md) | lịch sử thay đổi |
