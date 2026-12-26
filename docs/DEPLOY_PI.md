# Triển khai lên Raspberry Pi 400

Mục tiêu: Raspberry Pi OS **Bookworm 64-bit** hoặc **Ubuntu 22.04 64-bit** (Pi 400, aarch64); backend tự chạy khi bật nguồn (systemd), cửa sổ giao diện tự mở khi đăng nhập màn hình. Ubuntu 22.04: xem mục [Ubuntu 22.04 trên Pi 400](#ubuntu-2204-trên-pi-400-cài-và-chạy-lần-đầu).

## Triển khai hiện trường (cách khuyên dùng)

### Pi tự kéo mã từ GitHub và cài (có Internet, không cần PC)

Một lệnh trên Pi (repo công khai, không cần tài khoản hay khóa):

    bash <(curl -fsSL https://raw.githubusercontent.com/chinhcafe/TAKT_CONTROL/main/deploy/pi/bootstrap_pi.sh)

Script cài git nếu thiếu, tải mã vào `~/TAKT_CONTROL` rồi chạy `takt.sh deploy` (cài gói, cấu hình, dịch vụ, cửa sổ, kiểm tra). Thêm `max` hoặc `kiosk` sau lệnh nếu cần.

Cập nhật sau này: `bash ~/TAKT_CONTROL/deploy/pi/bootstrap_pi.sh` (git pull rồi cài lại; cấu hình và dữ liệu giữ nguyên). Đang có ca thì `deploy` từ chối, như mục dưới.

### Gói nén mang sang Pi (không cần Internet, không cần mạng tới PC)

Trên PC: nhấp đúp `tools\pack_pi.bat`, chọn 1 (hoặc `tools\pack_pi.bat pack [line_configs\TEN.xlsx] [--force]`). Kết quả: `dist\TACK_CONTROL-pi-v<VERSION>.tar.gz` (~37 MB) gồm mã đã commit, file cấu hình chuyền trong `line_configs\` (tự chọn khi chỉ có một file, bỏ qua `*.backup.xlsx`; được kiểm tra trước; chỉ có file mẫu `MAU.xlsx` thì gói mang file mẫu; có thêm file thật thì chọn file hoặc ghi tên trong lệnh), **Python riêng** `runtime/` (CPython 3.11 aarch64 của python-build-standalone, ghim URL và SHA-256 trong `tools/pack_pi.py`) với thư viện đã cài sẵn (đúng phiên bản trong `.venv` của PC, thêm gpiozero 2 và lgpio; `tactmon.pth` trỏ tới `src/`), `cai_dat.sh` và `HUONG_DAN.txt`. Python tải một lần vào `build\pi_runtime\` (cần Internet ở PC lần đầu). Gói đã có thì không ghi đè: `--force` chuyển bản cũ vào `dist\OLD\`. `pack_pi.bat check` giải nén thử, kiểm tra quyền chạy/LF, file cấu hình chuyền, Python và các `.so` đúng aarch64/cp311, `tactmon.pth` trỏ đúng `src/`. Mẫu hai file chỉ có trong gói: `tools/pi_package/`.

Gói đính kèm GitHub Release chỉ mang file mẫu `line_configs/MAU.xlsx` (dữ liệu bịa); repo công khai: **không** đính kèm gói có file cấu hình chuyền thật (có tên công nhân). Gói có file mẫu: `cai_dat.sh` hỏi `Áp dụng? (y/N)` trước khi nạp; gõ `y` để thử với trạm `T1`/`T2` (vd `cai_dat.sh T1`), gõ Enter để bỏ qua và nạp file thật sau bằng `takt.sh line-import`. Tải thẳng trên Pi (có Internet):

    cd ~ && curl -fLO https://github.com/chinhcafe/TAKT_CONTROL/releases/download/v<VERSION>/TACK_CONTROL-pi-v<VERSION>.tar.gz

Hoặc chép gói bằng USB/scp. Trên Pi:

    cd ~ && tar -xzf TACK_CONTROL-pi-v<VERSION>.tar.gz
    bash ~/TAKT_CONTROL/cai_dat.sh FA1          # mã trạm; bỏ trống = chọn trên màn hình Pi; thêm max|kiosk nếu cần

`cai_dat.sh` chạy `takt.sh deploy` rồi `takt.sh line-import`. Có `runtime/` thì `takt.sh` dùng `runtime/bin/python3` thay cho `.venv`: bước cài chỉ kiểm tra Python kèm gói chạy được và đủ thư viện, **không tạo `.venv`, không chạy pip, không apt, không cần Internet, không hỏi mật khẩu sudo**, không phụ thuộc Python của hệ điều hành (chạy được cả Pi OS Bookworm lẫn Ubuntu 22.04; cần glibc >= 2.17, aarch64). Không có trong gói: evdev (nguồn nút USB; GPIO vẫn chạy) và grim (chụp màn hình). Việc vẫn cần admin một lần: quyền đọc `/dev/gpiochip*` (nhóm người dùng), linger, tự đăng nhập desktop. `.venv` của lần cài cũ không còn dùng, có thể xóa. Gói chứa tên công nhân: không chia sẻ ra ngoài.

Cài từ git (`bootstrap_pi.sh`, `deploy_to_pi.bat`) vẫn tạo `.venv` từ `python3` của máy (3.10 trở lên): thiếu `python3-venv` thì tạo `--without-pip` rồi cài pip; gpiozero 2 + lgpio cài vào `.venv` khi hệ thống không có; gói apt tùy chọn chỉ cài bằng `sudo -n`, không được thì in lệnh cho admin rồi đi tiếp.

Chuẩn bị Pi: Raspberry Pi OS Bookworm có desktop, **tự đăng nhập desktop** bật, SSH bật, có Internet ở lần cài đầu (apt, pip).

Trên PC: nhấp đúp `deploy\windows\deploy_field.bat`, nhập địa chỉ Pi (lần đầu nhập mật khẩu Pi một lần để cài khóa SSH), rồi trả lời `y` khi được hỏi khởi động lại để kiểm chứng. Hoặc gõ lệnh:

```bat
deploy\windows\deploy_to_pi.bat deploy pi@<địa-chỉ-Pi>        :: thêm max hoặc kiosk để đổi kiểu cửa sổ
deploy\windows\deploy_to_pi.bat reboot                        :: khởi động lại, chờ, rồi kiểm tra mọi thứ tự chạy
deploy\windows\deploy_to_pi.bat check                         :: kiểm tra bất cứ lúc nào
```

Không có PC: trên Pi chạy `bash deploy/pi/takt.sh deploy` (menu: `d`).

`deploy` chạy lại được nhiều lần (cũng là cách cập nhật mã). Nó làm các việc sau:

| Phần | Kết quả |
|---|---|
| Môi trường | gói nén: chỉ kiểm tra `runtime/` (Python kèm gói); cài từ git: gói apt còn thiếu (chỉ khi sudo không cần mật khẩu), `.venv`, cài ứng dụng (cập nhật khi không có mạng vẫn được nếu thư viện đã có) |
| Cấu hình | tạo `config/config.yaml` từ `deploy/pi/config.field.yaml` **chỉ khi chưa có**: GPIO 26 và 19, 2 vị trí, `station_id` lấy từ số seri máy, dữ liệu `data/tactmon.db` |
| Chương trình đếm | dịch vụ `takt-control` (systemd của user, có linger): chạy ngay khi bật Pi, không cần đăng nhập, chết thì chạy lại |
| Màn hình | tự mở cửa sổ khi vào desktop (`window` 820x560, `max`, `kiosk`); biểu tượng TACK_CONTROL để mở lại. Sau khi bật máy, cửa sổ cần thêm vài chục giây để hiện |
| Kiểm tra | in bảng OK/LỖI; `SẴN SÀNG` khi không còn lỗi |

Nếu Pi tạm không trả lời (Wi-Fi chập chờn), công cụ thử lại 3 lần rồi dừng, không chép và không đổi gì. Chỉ khi Pi báo thiếu khóa (`Permission denied`) mới hỏi mật khẩu để cài khóa SSH.

Đang có ca thì `deploy` từ chối (qua PC: không chép gì), vì khởi động lại dịch vụ sẽ ngừng đếm cho tới khi bấm "Tiếp tục ca". Thêm `force` nếu vẫn muốn. Các lệnh chép mã khác (`push`, `test`, `verify`) **không** có chốt này: không dùng trên trạm đang sản xuất.

Việc làm một lần trên màn hình trạm sau khi cài: đổi mật khẩu admin (mặc định `admin`), đặt tên chuyền và trạm, thêm sản phẩm + tact, ca làm, công nhân, rồi thử công tắc ở Cài đặt → Tín hiệu → Kiểm tra phần cứng.

Khi dịch vụ hiện trường đang chạy, `verify gpio|ui|all` và các lệnh demo (`--dev`) bị từ chối. Chạy `takt.sh stop` trước (khi không có ca), xong thì `takt.sh start`.

Các mục 1 đến 3 bên dưới (`install_pi.sh`, `/opt/tactmon`) là cách cài cũ cho máy chuyên dụng; **chưa được thử trên Pi thật**. Không dùng chung với `deploy`. Với cách khuyên dùng, đường dẫn là `~/TAKT_CONTROL` và cổng 8100.

## Ubuntu 22.04 trên Pi 400: cài và chạy lần đầu

Dùng gói nén (mục trên): gói kèm Python 3.11 nên Python 3.10 của Ubuntu không ảnh hưởng, và người vận hành không cần mật khẩu admin để cài. Trạng thái: gói đã kiểm tra trên PC (`pack_pi.bat check`: Python và thư viện đúng aarch64/cp311); **chưa chạy trên Pi Ubuntu thật**. Lần đầu ở hiện trường, làm đủ các bước dưới và ghi kết quả vào [PI_TEST_REPORT.md](PI_TEST_REPORT.md).

**A. Kiểm tra trước, admin chỉ làm phần còn thiếu.** Người dùng thường tự kiểm tra (không sudo):

```bash
uname -m      # phải là aarch64 (Ubuntu 64-bit). armv7l = bản 32-bit: gói không chạy
ls -l /dev/gpiochip0; id; [ -r /dev/gpiochip0 ] && [ -w /dev/gpiochip0 ] && echo "GPIO: CÓ QUYỀN" || echo "GPIO: KHÔNG CÓ QUYỀN"
command -v chromium || echo "chưa có Chromium"
```

Chỉ khi thiếu, admin làm một lần (cần mật khẩu admin):

```bash
sudo usermod -aG <nhóm> <user>             # GPIO: KHÔNG CÓ QUYỀN; <nhóm> = cột thứ 4 của ls -l ở trên (vd dialout, gpio)
sudo snap install chromium                 # chưa có Chromium (cửa sổ trạm)
sudo loginctl enable-linger <user>         # CHỈ khi máy KHÔNG tự đăng nhập (xem dưới)
```

Linger: máy đã tự đăng nhập sau khi khởi động thì **không cần**, vì dịch vụ của người dùng chạy theo phiên đăng nhập tự động; `check` khi đó chỉ ghi `??` (không tính lỗi). Không có linger thì đăng xuất là dừng đếm.

Bật tự đăng nhập: Settings > Users > Unlock > Automatic Login (hoặc `AutomaticLoginEnable=true` và `AutomaticLogin=<user>` trong `/etc/gdm3/custom.conf`). Đổi nhóm xong phải đăng xuất rồi đăng nhập lại. Không có admin: vẫn cài và chạy được; thiếu quyền GPIO thì nguồn tín hiệu GPIO không khởi động (`check` báo LỖI ở dòng nguồn tín hiệu).

**B. Người dùng thường tải và cài** (không sudo). Một dòng trên terminal của Pi, có Internet:

```bash
cd ~ && curl -fLO https://github.com/chinhcafe/TAKT_CONTROL/releases/download/v0.8.0/TACK_CONTROL-pi-v0.8.0.tar.gz && tar -xzf TACK_CONTROL-pi-v0.8.0.tar.gz && bash ~/TAKT_CONTROL/cai_dat.sh
```

Thêm mã trạm sau `cai_dat.sh` để nạp luôn (gói phát hành mang file mẫu: `cai_dat.sh T1` hoặc `T2`), thêm `max` hoặc `kiosk` để đổi kiểu cửa sổ. Bản mới hơn: thay `v0.8.0` (hai chỗ) bằng số bản ở trang Releases. Không có Internet: chép file `.tar.gz` vào thư mục nhà bằng USB, rồi `cd ~ && tar -xzf TACK_CONTROL-pi-v0.8.0.tar.gz && bash ~/TAKT_CONTROL/cai_dat.sh`.

Kết quả mong đợi: dòng `Python kèm gói: Python 3.11.18`, mục `Python kèm gói (runtime/)` không có `Lỗi:`, rồi cấu hình, dịch vụ, cửa sổ, và bảng kiểm tra. `evdev không có trong gói` và `Không có grim` là thông báo, không phải lỗi.

**C. Chạy lần đầu và kiểm tra:**

```bash
bash ~/TAKT_CONTROL/deploy/pi/takt.sh check        # bảng OK/LỖI; SẴN SÀNG khi không còn lỗi
bash ~/TAKT_CONTROL/deploy/pi/takt.sh status       # python: Python 3.11.18; fastapi, gpiozero, lgpio: có
bash ~/TAKT_CONTROL/deploy/pi/takt.sh verify env   # phiên bản, thư viện, cổng
```

Rồi trên màn hình trạm: đổi mật khẩu admin (mặc định `admin`), chọn trạm nếu chưa ghi mã, thử công tắc ở Cài đặt > Tín hiệu > Kiểm tra phần cứng. Cuối cùng khởi động lại máy để thấy dịch vụ và cửa sổ tự chạy.

**Khác Pi OS, cần để ý ở lần chạy đầu:**

| Việc | Ubuntu 22.04 |
|---|---|
| Chromium | bản snap: hồ sơ cửa sổ đặt trong `~/snap/chromium/common/takt-chromium` (snap không ghi được thư mục ẩn trong `$HOME`) |
| Tự đăng nhập | GDM, không phải lightdm/raspi-config; `check` đọc `/etc/gdm3/custom.conf` |
| Desktop | GNOME (Wayland hoặc Xorg): ghim cửa sổ lên trên (mục 3) và `grim` (chỉ chạy trên desktop họ wlroots) chưa thử trên GNOME |
| GPIO | qua `/dev/gpiochip*` bằng lgpio trong gói; nhóm sở hữu khác Pi OS, xem `ls -l` |
| Nút USB (evdev) | không có trong gói; cần build trên aarch64, chưa làm |

## Cấu hình một dây chuyền mới bằng file Excel

1. Lấy file mẫu (Cài đặt → File cấu hình → "Tải file mẫu") hoặc xuất cấu hình của chuyền tương tự ("Xuất cấu hình hiện tại").
2. Sửa trên PC bằng Excel. Sheet "Hướng dẫn" trong file ghi quy tắc cho từng cột (file cũ: `.venv\Scripts\python -m tactmon.linefile guide <file.xlsx>` để cập nhật hướng dẫn, dữ liệu giữ nguyên). Một file chứa cả chuyền: phần chung và từng trạm (T1, T2, …) với vị trí, chân GPIO.
3. Nạp, một trong hai cách:
   - **Trên màn hình:** Cài đặt → File cấu hình → chọn file (USB) → chọn trạm của máy này → xem trước → Áp dụng.
   - **Từ PC:** `deploy\windows\deploy_to_pi.bat line-import <file.xlsx> T1` (kiểm tra trên PC, chép sang Pi, xem trước, hỏi xác nhận, dừng dịch vụ, nạp, chạy lại). `deploy_field.bat` cũng hỏi file này sau khi cài. Thêm `--yes` ở chỗ mã trạm nếu file chỉ có một trạm và không muốn bị hỏi.
   - **Cùng một file cho mọi Pi (không nêu mã trạm):** máy nạp phần chung (chuyền, sản phẩm, ca, lý do chờ, ngưỡng, công nhân dùng chung) và **giữ cả file** trong cơ sở dữ liệu của nó. Máy **chưa bắt đầu ca được** cho tới khi leader mở Cài đặt → Công nhân → khung \"Trạm của máy này\", chọn trạm, đọc bản xem trước (vị trí, chân tín hiệu, danh sách công nhân sẽ đổi gì) rồi xác nhận. Sau này vẫn đổi được ở đúng chỗ đó (không đổi được khi đang có ca); đổi trạm không ghi đè sản phẩm, ca hay ngưỡng đã chỉnh trên màn hình. Nạp lại file đã cập nhật mà không nêu trạm thì máy giữ trạm đang có.
4. Có hub: nạp file ở **hub** trước (Quản lý dây chuyền → File cấu hình; chuyền chưa có thì được tạo từ Mã chuyền), ghép các trạm, rồi nạp cùng file đó tại từng trạm để lấy vị trí và tín hiệu.
5. Thử công tắc: Cài đặt → Tín hiệu → Kiểm tra phần cứng.

Trên Pi cũng có `takt.sh line-import | line-export | line-template` (menu `n`, `x`). Lấy cấu hình đang chạy về PC: `deploy_to_pi.bat line-export` (lưu vào `line_configs\`).

Cần biết:
- Không nạp được khi đang có ca. Một lỗi trong file thì không đổi gì.
- Sheet có dữ liệu **thay toàn bộ** phần đó: xem kỹ mục "ngừng dùng" ở bản xem trước. Nếu đã sửa trên màn hình sau lần nạp trước, hãy xuất ra file trước rồi sửa trên file đó.
- File xuất từ một trạm chỉ chứa trạm đó: giữ file gốc của cả chuyền.
- File chứa họ tên công nhân. `*.xlsx` và `line_configs/` không được đưa vào git. Ngoại lệ duy nhất: `line_configs/MAU.xlsx`, file mẫu dữ liệu bịa (chuyền `lapa`, trạm `T1`/`T2`, công nhân mẫu A/B/C; tạo lại bằng `python -m tactmon.linefile template line_configs\MAU.xlsx`). Sao chép nó thành file của chuyền thật, đặt cạnh nó trong `line_configs\` (file thật vẫn bị `.gitignore` chặn).
- Pi cần thư viện `openpyxl` (tự cài khi `deploy` có Internet).

## 0. Chuẩn bị phần cứng (đọc trước khi nối dây)

> **GPIO của Pi chỉ chịu 3,3 V.** Tín hiệu hoàn thành của nhà máy thường là 12 V hoặc 24 V: bắt buộc đi qua **optocoupler** (ví dụ PC817 + điện trở hạn dòng) hoặc **relay** để ra tiếp điểm khô. Nối trực tiếp 12/24 V vào chân GPIO sẽ làm hỏng Pi.

* Kiểu nối mặc định (`GpioSource`): tiếp điểm giữa **chân GPIO** và **GND**, điện trở kéo lên (pull-up) bên trong Pi, phần mềm bắt **cạnh xuống** (tiếp điểm đóng).
* Chống nhiễu: cáp dài trong xưởng cần dây xoắn đôi/bọc chống nhiễu; có thể thêm tụ 100 nF song song tiếp điểm. Phần mềm lọc thêm 3 lớp: `bounce_time` (gpiozero), `debounce_s` (khoảng tối thiểu giữa 2 tín hiệu), sàn cycle (`limits.floor_pct`).
* Nút/footswitch USB giả lập bàn phím: dùng `EvdevSource` (mục 4).

## 0b. Thử nhanh từ máy Windows (không cài hệ thống): `deploy_to_pi.bat`

Để thử và phát triển trên Pi (nhất là Pi dùng chung với dự án khác), dùng bộ công cụ chép mã qua SSH, cùng cách với S-DESK. Mã nằm trong `~/TAKT_CONTROL`, venv riêng, cổng 8100, không đụng hệ thống ngoài việc `apt` cài gói còn thiếu:

```bat
deploy\windows\deploy_to_pi.bat host pi@<địa-chỉ-Pi>   :: một lần (ghi deploy\windows\pi_target.ini, không commit)
deploy\windows\deploy_to_pi.bat key                    :: một lần: cài khóa SSH, khỏi nhập mật khẩu
deploy\windows\deploy_to_pi.bat setup                  :: chép mã + tạo venv (system-site-packages) + cài ứng dụng
deploy\windows\deploy_to_pi.bat test                   :: pytest trên Pi (kiểm tra Python 3.11 thật)
deploy\windows\deploy_to_pi.bat verify all             :: env, gpio (cạnh thật qua pinctrl), evdev (uinput), e2e, perf
deploy\windows\deploy_to_pi.bat verify ui              :: mở giao diện trên màn hình Pi, chụp ảnh (grim)
deploy\windows\deploy_to_pi.bat run | stop | window | shot | logs | fetch | shell
deploy\windows\deploy_to_pi.bat sh status              :: chạy lệnh của deploy/pi/takt.sh trên Pi, không chép mã
deploy\windows\deploy_to_pi.bat get <đường-dẫn>        :: lấy file/thư mục từ Pi về history\pi_get\
```
Mỗi lệnh chép mã mới trước. Pi ghi `~/TAKT_CONTROL/.push_manifest` (danh sách file đã chép): lần sau, file có trong danh sách cũ mà đã bị xóa trên PC cũng bị xóa trên Pi. File Pi tự tạo (`history`, `data`, `config/config.yaml`, `.venv`) không bao giờ bị đụng.

Trên Pi, lệnh gom là `deploy/pi/takt.sh` (từ gốc dự án có lối tắt `bash deploy/pi/takt.sh`; `bash deploy/pi/takt.sh help` có hướng dẫn chi tiết theo thứ tự). `deploy/pi/pi_setup.sh`, `pi_test.sh`, `pi_run.sh` là lối tắt tới `install`, `verify`/`test`, `run`. Bẫy đã gặp và đã được công cụ xử lý: `~/socket.py` che thư viện chuẩn nếu chạy python ở thư mục home (luôn `cd` vào dự án), CRLF trong script, `/usr/sbin` không có trong PATH qua SSH, `websockets` cũ của Debian (đã khai báo `websockets>=13`). Chi tiết và kết quả: [PI_TEST_REPORT.md](PI_TEST_REPORT.md).

## 1. Cài đặt tự động

Chép thư mục dự án lên Pi (USB, `scp`, hoặc `git clone`), rồi:

```bash
cd tactmon
sudo bash deploy/pi/install_pi.sh
```

Script: cài gói apt (`python3-lgpio`, `python3-evdev`, `python3-gi`, `gir1.2-webkit2-4.1`, `wmctrl`, `chromium-browser`…), tạo user hệ thống `tactmon` (nhóm `gpio`, `input`), chép ứng dụng vào `/opt/tactmon`, tạo venv `--system-site-packages`, cài ứng dụng, bật dịch vụ `tactmon.service`, và đặt autostart cửa sổ cho user màn hình. Chạy lại script an toàn: nó giữ `config/config.yaml` và `data/`.

## 2. Cấu hình

Sửa `/opt/tactmon/config/config.yaml` (mẫu có chú thích đầy đủ: `config/config.example.yaml`). Tối thiểu:

```yaml
station_id: tram-lap-01           # duy nhất cho mỗi Pi
positions:
  - { id: p1, name: "Vị trí 1" }
  - { id: p2, name: "Vị trí 2" }  # bỏ nếu chỉ có 1 vị trí
signals:
  source: gpio
  channel_map: { ch1: p1, ch2: p2 }
  gpio:
    bounce_time: 0.05
    channels: { ch1: 17, ch2: 27 }  # số chân theo BCM
```

Sau khi sửa: `sudo systemctl restart tactmon`. Xem nhật ký: `journalctl -u tactmon -f`.

Các giá trị quản lý chỉnh trên giao diện (Cài đặt) được lưu trong cơ sở dữ liệu và **ghi đè** giá trị trong file.

### 2b. Dây chuyền nhiều Pi (hub)

Chọn **một trạm làm hub** (mặc định mọi trạm đều là trạm thường):

```yaml
host: 0.0.0.0          # hub phải nghe trên LAN để các trạm khác tới được (trạm thường để 127.0.0.1)
hub:
  enabled: true        # chỉ trạm kiêm hub; hoặc chạy với --hub
  sync_interval_s: 5   # nhịp đẩy dữ liệu của trạm đã ghép
```

1. Trên hub: mở giao diện → Cài đặt → Dây chuyền → "Mở quản lý dây chuyền" → đăng nhập `admin`/`admin` và **đổi mật khẩu ngay** (bắt buộc). Tạo dây chuyền (mã, tên, kiểu nối tiếp/độc lập), khai báo cấu hình chung (sản phẩm + tact, ca + giờ nghỉ, công nhân…) ở tab Cấu hình chuyền.
2. Tab **Trạm** → "Tạo mã ghép" (chọn thứ tự trạm): mã dùng một lần, hiệu lực 15 phút.
3. Trên từng Pi (kể cả chính hub): Cài đặt → Dây chuyền → nhập địa chỉ hub (`http://<IP-hub>:8000`) và mã. Pi nhận cấu hình chuyền; các mục do chuyền quản lý chuyển sang chỉ xem.
4. Hub tắt hoặc mạng đứt: trạm vẫn đếm bằng cấu hình đã lưu, dữ liệu xếp hàng trong `sync_log` và tự đẩy khi hub trở lại. **Sao lưu file SQLite của hub hằng ngày** (chứa dữ liệu cả chuyền).
5. Tài khoản **leader** (một người nhiều chuyền được): tab Tài khoản ở hub.

Mạng: chỉ dùng trong LAN nhà máy (HTTP, không TLS). `host: 0.0.0.0` mở **toàn bộ** giao diện của trạm hub ra LAN (các lệnh quản lý vẫn cần mật khẩu leader/hub): không nối hub ra Internet. Mở cổng 8000 của hub cho các trạm; đặt IP tĩnh/đặt chỗ DHCP cho hub. Hai trạm không cùng `station_id`. Thử nhanh không cần nhiều Pi: `tools/line_demo.py` (3 tiến trình trên một máy) hoặc `deploy\windows\deploy_to_pi.bat verify line`.

## 3. Ghim cửa sổ lên trên (always-on-top) và Wayland

Bookworm mặc định dùng **Wayland (labwc)**: ứng dụng không tự ghim được cửa sổ của chính nó. Để nút ghim hoạt động, chuyển Pi sang **X11**:

```
sudo raspi-config  →  Advanced Options  →  Wayland  →  X11   (khởi động lại)
```

Cửa sổ chạy bằng `python -m tactmon.window_client` (pywebview/GTK; nếu thiếu pywebview thì dự phòng Chromium `--app` + `wmctrl`). Nó gửi cho backend mỗi giây một nhịp "tôi ghim được / không" nên giao diện biết có bật nút ghim hay không. Dưới Wayland nút ghim bị làm mờ kèm giải thích; mọi tính năng khác vẫn dùng bình thường.

> Mục này **chưa được thử trên Pi thật** trong giai đoạn phát triển (làm trên PC Windows). Hãy kiểm tra: (1) nút ghim bật/tắt đúng, (2) cửa sổ vẫn kéo/thu nhỏ/đổi kích thước được, (3) tiếng bíp phát sau lần chạm đầu tiên.

## 4. USB footswitch / nút bấm giả lập bàn phím

```bash
ls -l /dev/input/by-id/        # tìm thiết bị, ví dụ usb-PCsensor_FootSwitch-event-kbd
```

```yaml
signals:
  source: evdev
  channel_map: { ch1: p1 }
  evdev:
    device: /dev/input/by-id/usb-PCsensor_FootSwitch-event-kbd   # hoặc "name:FootSwitch"
    grab: true                    # độc quyền: phím không lọt vào ứng dụng khác
    keys: { KEY_A: ch1 }          # xem mã phím: sudo evtest
```

Dịch vụ chạy bằng user có nhóm `input` (script đã thêm). Rút/cắm lại thiết bị: phần mềm tự kết nối lại sau ~2 giây.

## 4b. Công tắc hoàn thành sản phẩm (chân GPIO hoặc USB)

Cài đặt (nút bánh răng, mật khẩu quản trị) → tab **Tín hiệu**:

- **Chân GPIO trên Pi**: mỗi vị trí một chân BCM (2 đến 27; không dùng 0 và 1). Công tắc nối giữa chân và GND. Chân được kéo lên trong máy (pull-up), nên công tắc hở là "Hở", nhấn xuống là "Đang nối GND". Đấu ví dụ: vị trí 1 dùng chân 26, vị trí 2 dùng chân 19.
- **USB (công tắc gõ phím)**: công tắc đạp hoặc nút USB giả làm bàn phím. Nhập đường dẫn `/dev/input/by-id/...` và phím phát ra cho từng kênh.
- **USB serial**: khung cấu hình đã có, chưa nối với phần cứng (sắp có).

Đổi loại hoặc chân có hiệu lực ngay, không cần khởi động lại. Không đổi được khi đang có ca; nếu chân mới không chạy được, máy giữ nguồn cũ và báo lỗi.

**Kiểm tra phần cứng** (cùng tab): bấm "Bắt đầu kiểm tra", rồi nhấn từng công tắc. Bảng cho thấy số lần nhận được theo vị trí và trạng thái chân ngay lúc này. Trong lúc kiểm tra, các lần nhấn chỉ được đếm, không tính sản phẩm; bấm "Dừng kiểm tra" để trở lại làm việc bình thường.

Lưu ý: chân GPIO của Pi chỉ chịu **3,3 V**. Tín hiệu 12 V / 24 V của nhà máy phải qua optocoupler hoặc relay.

## 5. Giờ hệ thống (Pi không có RTC)

Pi không có pin đồng hồ: khi mới bật nguồn mà chưa có mạng, giờ có thể sai cho tới khi NTP đồng bộ.

* **Số lượng, tact, thời gian hiệu dụng không bị ảnh hưởng** (đo bằng đồng hồ monotonic).
* Giờ nghỉ và dấu thời gian trong CSV phụ thuộc giờ treo tường. Dịch vụ khai báo `After=time-sync.target`; nếu sau khi khởi động lại giờ nhỏ hơn lần chạy trước, hộp thoại phục hồi ca hiện cảnh báo "giờ máy có thể chưa đồng bộ".
* Nếu nhà máy không có mạng: gắn module RTC DS3231 (`dtoverlay=i2c-rtc,ds3231` trong `/boot/firmware/config.txt`) hoặc đặt giờ bằng `sudo timedatectl set-time` mỗi sáng trước khi bắt đầu ca.

## 6. Mất điện

Trạng thái ca được lưu liên tục (mỗi thao tác và mỗi `heartbeat_s` = 5 giây). Khi có điện lại, màn hình hỏi **Tiếp tục ca** hoặc **Kết thúc ca**; khoảng gián đoạn không tính vào mục tiêu. Tối đa mất khoảng 5 giây sổ sách. Tín hiệu đến trong lúc hộp thoại đang chờ **không** được đếm. Nên dùng thẻ nhớ chất lượng cao hoặc SSD USB và tắt máy bằng nút nguồn có UPS nếu có thể (SQLite chế độ WAL chịu được mất điện nhưng thẻ SD kém có thể hỏng).

## 7. Mật khẩu quản lý

- **Lần đầu**: mật khẩu mặc định là `admin`. Ứng dụng bắt buộc đổi ở lần đăng nhập đầu (ít nhất 6 ký tự, khác `admin`). Có thể đặt ngay trên Pi, không cần mở giao diện:
  ```bash
  cd ~/TAKT_CONTROL && bash deploy/pi/takt.sh password set        # hỏi mật khẩu hiện tại (admin), mật khẩu mới hai lần
  ```
  Trong menu của `takt.sh`: mục **2** (đặt mật khẩu trạm).
- **Sai 5 lần** thì khóa 30 giây. Phiên đăng nhập hết hạn sau 2 phút không thao tác. Mật khẩu chỉ lưu dạng băm scrypt.
- **Hub (dây chuyền)**: tài khoản `admin` của hub có mật khẩu riêng: `password set --hub` (menu **14**). Các leader khác không bị ảnh hưởng.
- **Quên mật khẩu**: chạy `bash deploy/pi/takt.sh password reset` (menu **13** cho trạm, **14** chọn "reset" cho hub). Lệnh đặt tài khoản về `admin` và bắt buộc đổi ở lần đăng nhập tới. Lệnh chạy trên chính máy (SSH hoặc màn hình Pi), nên người ngoài không đặt lại được qua mạng. Đặt lại không xóa dữ liệu ca hay cấu hình.
- **Bản exe Windows**: không có lệnh đặt lại trong exe (không có cửa sổ console để nhập). Trên PC có mã nguồn: `deploy\windows\run_dev.bat password reset`, rồi chép lại thư mục `data\` cạnh exe. Hoặc xóa `data\demo.db` (mất dữ liệu ca).

## 8. Âm thanh

Bíp tạo bằng WebAudio (không cần file âm thanh). Cắm loa/tai nghe vào Pi và chọn đầu ra mặc định trong menu âm lượng. Trình duyệt chỉ cho phát âm thanh sau cú chạm/phím đầu tiên (luôn có: "Bắt đầu ca", "Start"…). Chromium chạy với `--autoplay-policy=no-user-gesture-required`.

## 9. Kiểm tra nhanh sau khi cài

```bash
systemctl status tactmon              # active (running)
curl -s localhost:8000/api/v1/config  # trả JSON
sudo evtest                           # (nếu dùng footswitch) bấm thử, thấy KEY_...
journalctl -u tactmon -n 50
```

Bấm tín hiệu thật khi **chưa** có ca: nhật ký ghi "signal on ch1 ignored: no open shift" (bình thường). Bắt đầu ca, chọn sản phẩm, Start, bấm tín hiệu: số lượng tăng 1.

## 10. Dữ liệu và xuất CSV

* Cơ sở dữ liệu: `/opt/tactmon/data/tactmon.db` (SQLite). Sao lưu bằng cách chép file khi dịch vụ tắt, hoặc `sqlite3 tactmon.db ".backup backup.db"` khi đang chạy.
* CSV tự xuất cuối ca vào `/opt/tactmon/data/exports/` (`*_cycles.csv`, `*_summary.csv`, mã hóa UTF-8 BOM để Excel đọc đúng tiếng Việt).
* Chuẩn bị cho trạm tập trung (chưa cài): `GET /api/v1/events?after_seq=N` trả sự kiện theo con trỏ `seq`, mọi giờ ISO-8601 UTC, kèm `station_id`.
