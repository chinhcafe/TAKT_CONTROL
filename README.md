# TAKT_CONTROL — Giám sát Tact Time

Ứng dụng giám sát tact time cho trạm sản xuất, chạy trên **Raspberry Pi 400** (Raspberry Pi OS Bookworm 64-bit). Mỗi Pi quản lý 1–2 vị trí; nhiều Pi ghép thành **dây chuyền** do một trạm kiêm hub tổng hợp; mỗi tín hiệu hoàn thành sản phẩm (GPIO, nút USB, hoặc giả lập) được đếm so với tact mục tiêu, hiển thị realtime cho công nhân và leader.

Giao diện **tiếng Việt**; mã nguồn, tên biến, comment tiếng Anh.

![Màn vận hành compact](docs/screenshots/06_main_compact_820x560.png)

## Tính năng

* **Màn vận hành**: thanh thời gian còn lại (xanh → cam → đỏ → trễ +N s), số lượng mục tiêu/thực tế/chênh lệch, chênh lệch tact, cycle công nhân, thời gian hoạt động và dừng, đồ thị cycle có **đường trần/sàn**. Hai chế độ: **compact** (mặc định, gọn, chỉ chiếm một dải màn hình) và đầy đủ.
* **Dây chuyền, trạm, công nhân**: leader khai báo tên dây chuyền, tên trạm và danh sách công nhân từng vị trí; công nhân phải chọn tên mình khi vào ca. Mọi dòng dữ liệu mang đủ dây chuyền, trạm, vị trí, công nhân, sản phẩm.
* **Mỗi vị trí độc lập**: đổi sản phẩm vào thời điểm khác nhau; đổi mã được tính riêng, không vào mục tiêu.
* **Lọc nhiễu thông minh**: chống nhiễu cứng + **sàn cycle** (tín hiệu quá sớm bị loại mà không làm lệch đồng hồ chu kỳ) + đánh dấu cycle quá dài.
* **Chế độ chờ** (hỏng thiết bị, thiếu vật tư…): đóng băng đồng hồ, tính thời gian dừng, **bắt buộc nêu nguyên nhân** khi kết thúc.
* Giờ nghỉ (kể cả qua nửa đêm), nhiều ca, phục hồi sau mất điện, tổng kết cuối ca + câu khích lệ, CSV tự xuất, lịch sử ca.
* **Dây chuyền (v0.2.0)**: một trạm làm **hub**; các trạm ghép vào bằng mã dùng một lần. Leader khai báo ở hub **cài đặt chung** (tên chuyền, sản phẩm + tact, ca + giờ nghỉ, công nhân, nguyên nhân chờ, ngưỡng) và các trạm nhận về (bị khóa ở trạm); kiểu **nối tiếp** (một takt chung) hoặc độc lập. Dữ liệu từng trạm được **đẩy về hub** (hộp thư đi: hub tắt thì xếp hàng, không mất) để xem **báo cáo cả chuyền**: sản lượng, điểm nghẽn, tồn giữa chuyền, Pareto dừng chờ, đổi mã, công nhân, sẵn sàng/hiệu suất/OEE (chưa có chất lượng), xuất CSV. Một leader có thể phụ trách nhiều chuyền. Công nhân có thể **đổi người giữa ca**.
* Cài đặt của leader bảo vệ bằng mật khẩu (scrypt, bắt buộc đổi mật khẩu mặc định, khóa sau 5 lần sai).
* Nguồn tín hiệu: **GPIO** (gpiozero + lgpio), **USB** (evdev, grab độc quyền), giả lập. Đổi phần cứng bằng file cấu hình, không sửa code.

## Chạy thử trên PC (không cần phần cứng)

```
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -e .[web,dev]
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m tactmon --config config/demo.yaml --db data/demo.db --sim-speed 30 --sim-start 11:44 --random-sim
```
Mở http://127.0.0.1:8000. Chế độ thử nghiệm có công nhân ngẫu nhiên mô phỏng nhiễu, kẹt, chờ, đổi mã. Mật khẩu leader lần đầu: `admin` (bắt buộc đổi). Quên mật khẩu: `bash deploy/pi/takt.sh password reset` (chi tiết: docs/DEPLOY_PI.md mục 7).

Thử **cả dây chuyền** (hub + 3 trạm là 3 tiến trình, tự ghép, tự chạy):

```
.venv\Scripts\python tools\line_demo.py --keep
```
Hub ở http://127.0.0.1:8800 → Cài đặt → Dây chuyền → "Mở quản lý dây chuyền" (`admin` / `hub-admin-demo-1`).

Hoặc chạy bằng một lệnh (tạo .venv lần đầu): `deploy\windows\run_dev.bat` (có cửa sổ), `deploy\windows\run_dev.bat web` (trong trình duyệt), `deploy\windows\run_dev.bat test`.

## Bản exe cho Windows

```
deploy\windows\build_exe.bat          :: dist\TACK_CONTROL\TACK_CONTROL.exe và dist\TACK_CONTROL-win64.zip
```
Exe dạng thư mục (onedir), không có cửa sổ console, có màn hình khởi động. Chép cả thư mục `dist\TACK_CONTROL` (hoặc giải nén zip) sang PC khác là chạy, không cài gì. Exe chạy cấu hình demo (mô phỏng tín hiệu, dữ liệu mẫu); cấu hình nằm trong `config\`, dữ liệu và nhật ký ghi trong `data\` và `history\` cạnh exe. Cần WebView2 (có sẵn trên Windows 10/11). Tên exe và thư mục đi kèm lấy từ `deploy\app.env`.

## Trên Raspberry Pi

```
deploy\windows\deploy_to_pi.bat host pi@<địa-chỉ>    :: một lần
deploy\windows\deploy_to_pi.bat key                  :: một lần
deploy\windows\deploy_to_pi.bat setup                :: chép mã, tạo venv, cài gói
deploy\windows\deploy_to_pi.bat verify all           :: kiểm thử GPIO, evdev, cả ứng dụng, hiệu năng, dây chuyền
deploy\windows\deploy_to_pi.bat verify line          :: chỉ phần dây chuyền (hub + 3 trạm trên Pi)
deploy\windows\deploy_to_pi.bat get VERSION          :: lấy file từ Pi về history\pi_get\
deploy\windows\deploy_to_pi.bat deploy pi@<địa-chỉ>  :: HIỆN TRƯỜNG: cài + tự chạy khi bật Pi (hoặc nhấp đúp deploy_field.bat)
```
Không có mật khẩu admin (cả Ubuntu 22.04 trên Pi 400): dùng gói nén kèm Python 3.11 riêng (`tools\pack_pi.bat pack`, đính kèm mỗi GitHub Release). Tải và cài bằng một lệnh trên terminal của Pi (người dùng thường, không sudo; thêm mã trạm sau `cai_dat.sh` nếu muốn):

```bash
cd ~ && curl -fLO https://github.com/chinhcafe/TAKT_CONTROL/releases/download/v0.8.0/TACK_CONTROL-pi-v0.8.0.tar.gz && tar -xzf TACK_CONTROL-pi-v0.8.0.tar.gz && bash ~/TAKT_CONTROL/cai_dat.sh
```

Không có Internet: chép file `.tar.gz` bằng USB rồi chạy phần sau `&&` thứ nhất. Hướng dẫn: [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md) (mục gói nén và mục Ubuntu 22.04).

Trên chính Pi, mọi việc hằng ngày là một lệnh: `bash deploy/pi/takt.sh` (menu) hoặc `deploy/pi/takt.sh help`. `pi_setup.sh`, `pi_test.sh`, `pi_run.sh` trong `deploy/pi/` là các lối tắt của `takt.sh`.
Triển khai thật (systemd, tự chạy): [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md). Kết quả đã kiểm thử trên Pi 400 thật: [docs/PI_TEST_REPORT.md](docs/PI_TEST_REPORT.md).

> GPIO của Pi chỉ chịu **3,3 V**. Tín hiệu nhà máy 12/24 V phải qua optocoupler hoặc relay.

## Cấu hình dây chuyền bằng một file Excel

Sản phẩm, ca và giờ nghỉ, công nhân, lý do chờ, trạm và vị trí của cả chuyền nằm trong một file `.xlsx`: sao chép, sửa trên PC, rồi nạp trên màn hình (Cài đặt → File cấu hình), ở hub, hoặc bằng `deploy_to_pi.bat line-import`. Luôn có xem trước; có lỗi thì báo theo sheet, dòng, cột và không đổi gì. Xuất ngược cấu hình đang chạy ra file được. Chi tiết: [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md).

```bat
.venv\Scripts\python -m tactmon.linefile template mau.xlsx    :: file mẫu
.venv\Scripts\python -m tactmon.linefile check mau.xlsx       :: chỉ kiểm tra
```

## Tài liệu

| | |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | kiến trúc, quyết định, các giả định đã chọn |
| [docs/REPORT.md](docs/REPORT.md) | báo cáo kết quả và ảnh chụp màn hình |
| [docs/PI_TEST_REPORT.md](docs/PI_TEST_REPORT.md) | kiểm thử trên Raspberry Pi thật |
| [docs/DEPLOY_PI.md](docs/DEPLOY_PI.md) | cài đặt, cấu hình, xử lý sự cố trên Pi |
| [docs/DE_XUAT_DAY_CHUYEN.md](docs/DE_XUAT_DAY_CHUYEN.md) | thiết kế cài đặt chung và thu thập dữ liệu cho cả dây chuyền (đã triển khai ở v0.2.0, kèm trả lời của chủ sở hữu) |
| [CLAUDE.md](CLAUDE.md) | hướng dẫn cho Claude Code khi làm việc với repo |
| [CHANGELOG.md](CHANGELOG.md) | lịch sử thay đổi |
