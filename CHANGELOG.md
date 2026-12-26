# Changelog

## v0.8.0 (2026-12-26) - file cấu hình chuyền mẫu trong repo và trong gói

- `line_configs/MAU.xlsx`: file cấu hình chuyền mẫu, dữ liệu bịa (`python -m tactmon.linefile template`: chuyền `lapa`, sản phẩm SP-001/SP-002, ca sáng/đêm, công nhân mẫu A/B/C, trạm `T1` 2 vị trí GPIO 26/19, `T2` 1 vị trí). Là `.xlsx` duy nhất được `.gitignore` cho vào repo; file cấu hình thật trong `line_configs/` vẫn bị chặn.
- `pack_pi`: không còn chép `line_configs/` theo danh sách file git (file mẫu chỉ vào gói một lần, khi là file cấu hình được chọn). Gói phát hành mang file mẫu: `cai_dat.sh` hỏi trước khi nạp.
- Gói: `TACK_CONTROL-pi-v0.8.0.tar.gz` (36.4 MB, mang file mẫu `line_configs/MAU.xlsx`), SHA-256 `d6de0363320d4d7a17c423998c8b738cc8e223c352e6369a6b067454f193823b`, đính kèm GitHub Release v0.8.0. Tải và cài trên Pi:
  `cd ~ && curl -fLO https://github.com/chinhcafe/TAKT_CONTROL/releases/download/v0.8.0/TACK_CONTROL-pi-v0.8.0.tar.gz && tar -xzf TACK_CONTROL-pi-v0.8.0.tar.gz && bash ~/TAKT_CONTROL/cai_dat.sh`

## v0.7.1 (2026-12-26) - linger không bắt buộc khi máy tự đăng nhập, lệnh tải một dòng

- `takt.sh check`: linger tắt nhưng máy tự đăng nhập desktop (lightdm hoặc GDM) thì chỉ ghi `??`, không còn tính LỖI (dịch vụ của người dùng chạy theo phiên đăng nhập tự động). Không tự đăng nhập thì vẫn là LỖI.
- Tài liệu: README và `docs/DEPLOY_PI.md` mục Ubuntu 22.04 có nguyên dòng lệnh tải từ GitHub Release và cài; mục admin đổi thành "kiểm tra trước, chỉ làm phần thiếu" (lệnh tự kiểm tra quyền `/dev/gpiochip0` không cần sudo; linger chỉ khi không tự đăng nhập).
- Gói: `TACK_CONTROL-pi-v0.7.1.tar.gz` (36.4 MB, không có file cấu hình chuyền), SHA-256 `ea80516c166272f4536cc4b420906e2fe5fe8903c647be2b1d4956d186759056`, đính kèm GitHub Release v0.7.1. Tải và cài trên Pi:
  `cd ~ && curl -fLO https://github.com/chinhcafe/TAKT_CONTROL/releases/download/v0.7.1/TACK_CONTROL-pi-v0.7.1.tar.gz && tar -xzf TACK_CONTROL-pi-v0.7.1.tar.gz && bash ~/TAKT_CONTROL/cai_dat.sh`

## v0.7.0 (2026-12-26) - gói nén kèm Python riêng, Ubuntu 22.04, cài không cần mật khẩu admin

- **Gói nén kèm Python 3.11** (`tools\pack_pi.bat`): `runtime/` là CPython 3.11.18 aarch64 của python-build-standalone (ghim URL + SHA-256, đối chiếu `SHA256SUMS` của bản phát hành; tải một lần vào `build\pi_runtime\`), thư viện cài sẵn vào `runtime/` trên PC (`pip --target`, đúng phiên bản trong `.venv`, thêm gpiozero 2 và lgpio), `tactmon.pth` trỏ tới `src/`. Gói ~37 MB, không còn `wheels/`. `check` kiểm tra Python và mọi `.so` là aarch64/cp311, `tactmon.pth` trỏ đúng `src/`.
- Trên Pi: có `runtime/` thì `takt.sh` dùng `runtime/bin/python3`; bước cài chỉ kiểm tra, không tạo `.venv`, không pip, không apt, không cần Internet, không hỏi mật khẩu. Chạy được trên Pi OS Bookworm và Ubuntu 22.04 (aarch64) bất kể Python của máy. `cai_dat.sh` dừng sớm nếu máy không phải aarch64 hoặc gói thiếu `runtime/`.
- Cài từ git: mã chạy trên Python 3.10 (`requires-python >=3.10`; `core.clock.parse_iso` chấp nhận hậu tố `Z` mà `fromisoformat` của 3.10 không đọc được; `test_version` không dùng `tomllib`). `takt.sh install` kiểm tra theo chức năng thay cho tên gói apt; thiếu `python3-venv` thì tạo `.venv --without-pip` rồi cài pip; gpiozero 2 + lgpio vào `.venv` khi hệ thống không có; apt và linger chỉ qua `sudo -n`, không được thì in lệnh cho admin rồi đi tiếp.
- Ubuntu 22.04: Chromium snap dùng hồ sơ trong `~/snap/chromium/common/takt-chromium`; `check` nhận tự đăng nhập GDM (`/etc/gdm3/custom.conf`). Hướng dẫn cài và chạy lần đầu: `docs/DEPLOY_PI.md` mục Ubuntu 22.04, `HUONG_DAN.txt` trong gói.
- 252 test đạt trên Python 3.12 (PC) và 3.10. **Chưa chạy trên Pi thật** (cả Pi OS lẫn Ubuntu) với gói có `runtime/`.
- Sửa lệch phiên bản: `pyproject.toml` và `tactmon.__version__` còn 0.5.1 ở v0.6.0.
- Gói: `TACK_CONTROL-pi-v0.7.0.tar.gz` (36.4 MB, không có file cấu hình chuyền), SHA-256 `369fc01009600d53ff626f51148bb33c349d4ec4671154877af593e69a778fb3`, đính kèm GitHub Release v0.7.0. Tải và cài trên Pi:
  `cd ~ && curl -fLO https://github.com/chinhcafe/TAKT_CONTROL/releases/download/v0.7.0/TACK_CONTROL-pi-v0.7.0.tar.gz && tar -xzf TACK_CONTROL-pi-v0.7.0.tar.gz && bash ~/TAKT_CONTROL/cai_dat.sh`

## v0.6.0 (2026-12-08) - gói nén cài Pi không cần Internet

- **`tools\pack_pi.bat`** (nhấp đúp: menu 1 đóng gói, 2 kiểm tra, 3 danh sách; hoặc `pack [FILE.xlsx] [--force]`, `check [GÓI]`, `list`): tạo `dist\TACK_CONTROL-pi-v<VERSION>.tar.gz` gồm mã đã commit, file cấu hình chuyền trong `line_configs\` (được kiểm tra trước; bỏ qua `*.backup.xlsx`), thư viện Python cho Pi (`wheels/`, aarch64 Python 3.11, ghim đúng phiên bản trong `.venv` của PC), `cai_dat.sh` và `HUONG_DAN.txt`. Không ghi đè gói đã có (`--force` chuyển bản cũ vào `dist\OLD\`); ghi vào `.part` rồi mới đổi tên. `check` giải nén thử, kiểm tra quyền chạy và LF của script, file cấu hình chuyền, cài và build offline từ `wheels/`.
- Trên Pi: `tar -xzf` rồi `bash ~/TAKT_CONTROL/cai_dat.sh [MÃ_TRẠM] [max|kiosk]`: chạy `takt.sh deploy` với thư viện từ `wheels/`, rồi `takt.sh line-import`. Hướng dẫn trong `docs/DEPLOY_PI.md`.

## v0.5.1 (2026-12-03) - Pi cài bằng một lệnh, repo công khai

- `deploy/pi/bootstrap_pi.sh` dùng HTTPS, không còn khóa SSH hay Deploy key: `bash <(curl -fsSL https://raw.githubusercontent.com/chinhcafe/TAKT_CONTROL/main/deploy/pi/bootstrap_pi.sh)`. Repo bị từ chối (chưa công khai) thì dừng ngay, không hỏi tài khoản.

## v0.5.0 (2026-12-03) - Pi hiện trường tự kéo mã từ GitHub

- **Cài Pi không cần PC:** `deploy/pi/bootstrap_pi.sh` chạy trên Pi có Internet: tạo khóa SSH của Pi, chờ thêm khóa vào repo dưới dạng Deploy key chỉ đọc, tải mã vào `~/TAKT_CONTROL` (lần đầu `git clone`, sau đó `git pull --ff-only`), rồi chạy `takt.sh deploy`. Chạy lại để cập nhật; cấu hình và dữ liệu không bị đụng. Từ chối thư mục đã có nhưng không phải bản git.
- Hướng dẫn mới trong `docs/DEPLOY_PI.md`.

## v0.4.1 (2026-12-02) - sửa kiểm tra kết nối khi triển khai hiện trường

- **Triển khai hiện trường không còn báo "chưa có khóa" khi Pi chỉ tạm mất mạng:** `deploy_to_pi.bat` (và `deploy_field.bat`) kiểm tra kết nối tối đa 3 lần, mỗi lần chờ 15 giây. Chỉ cài khóa SSH khi Pi báo `Permission denied`; lỗi mạng thì in lỗi của ssh và dừng, không chép gì.

## v0.4.0 (2026-12-01) - file cấu hình dây chuyền, chọn trạm ngay tại Pi

- **Đổi trạm ngay tại Pi:** một file cấu hình dùng cho mọi Pi (nạp không nêu mã trạm: nạp phần chung, giữ cả file). Tab Công nhân có khung "Trạm của máy này": chọn trạm, xem trước và xác nhận trước khi tải vị trí, chân tín hiệu, danh sách công nhân của trạm đó. Máy chưa chọn trạm không bắt đầu ca được và có banner báo. `deploy_field.bat` để trống mã trạm là chọn sau tại máy.
- **Mật khẩu quản lý không còn "chờ sẵn":** Chromium trên Pi đã lưu và tự điền mật khẩu. Ô mật khẩu báo trình duyệt không điền, hồ sơ trình duyệt của trạm được dọn mỗi lần mở cửa sổ (xóa mật khẩu đã lưu, tắt chức năng lưu, xóa bộ nhớ đệm), và giao diện luôn được tải lại từ máy chủ (trước đó có thể chạy bản cũ vài phút sau khi cập nhật).
- **Cửa sổ trạm tự co theo chế độ:** chưa có ca 820×560; compact co đúng vừa nội dung; chế độ đầy đủ là toàn màn hình (Esc hoặc nút để quay về). Chỉ khi chưa có chương trình cửa sổ của máy tính (Windows tự co cửa sổ bằng launcher).
- **Biểu tượng "Giám sát Tact Time"** (đồng hồ bấm giờ có nút Start) cho shortcut trên desktop Pi, menu và file exe (`deploy/icon/`). Bấm khi cửa sổ đang mở thì hỏi đóng cửa sổ cũ và mở lại (chương trình đếm không bị gián đoạn): `takt.sh app`. Windows (exe, `run_dev.bat`): mở bản thứ hai thì hỏi đóng bản đang chạy.

- **File cấu hình dây chuyền (.xlsx):** nạp sản phẩm, ca và giờ nghỉ, công nhân, lý do chờ, ngưỡng, trạm, vị trí và chân tín hiệu từ một file; xem trước thêm / sửa / ngừng dùng; lỗi báo theo sheet, dòng, cột; xuất cấu hình đang chạy; tải file mẫu.
- Nạp được ở tab mới "File cấu hình" của trạm và của hub (tạo được chuyền mới từ file), bằng `python -m tactmon.linefile`, `takt.sh line-import|line-export|line-template`, `deploy_to_pi.bat line-import|line-export`; `deploy_field.bat` hỏi file sau khi cài.
- Sheet "Hướng dẫn" ghi quy tắc cho từng cột, lỗi thường gặp và cách sửa; có danh sách chọn cho kiểu chuyền, xử lý cycle ngắn, bắt buộc ghi chú, loại tín hiệu. `python -m tactmon.linefile guide FILE` cập nhật hai phần này cho file đã có, giữ dữ liệu và lưu bản sao.
- Mã chuyền không phân biệt hoa thường (`JAT1` = `jat1`). Lỗi mã nói rõ quy tắc. Cảnh báo khi một vị trí không có công nhân nào để chọn.
- Thêm thư viện `openpyxl` (chỉ nạp khi đọc, ghi file). `*.xlsx` và `line_configs/` bị loại khỏi git và khỏi gói chép sang Pi.

## v0.3.0 (2026-12-01) - triển khai hiện trường trên Pi, cài tín hiệu trong app

- Triển khai hiện trường một lệnh: `deploy_to_pi.bat deploy` (nhấp đúp: `deploy_field.bat`) hoặc `takt.sh deploy`; thêm `check`, `ui`, `reboot`. Chương trình đếm tự chạy khi bật Pi (dịch vụ user), cửa sổ tự mở khi vào desktop.
- Tách cấu hình hiện trường (`config/config.yaml`, `data/tactmon.db`, GPIO) khỏi demo. Chặn `deploy` khi đang có ca; chặn demo và `verify gpio|ui|all` khi dịch vụ hiện trường đang chạy.
- Đã kiểm trên Pi 400: tự chạy sau khởi động lại, cạnh GPIO 26/19 qua dịch vụ, tự chạy lại sau `kill -9`, 171 pytest.
- Các cửa sổ phụ tự điều chỉnh kích thước theo nội dung và theo cửa sổ: màn đăng nhập và đổi mật khẩu là thẻ nhỏ; cửa sổ cài đặt rộng hết cửa sổ, cột tab thu hẹp dưới 900 px; các hộp thoại khác rộng theo nội dung (tối đa 720 px). Nút chế độ gọn chỉ áp dụng cho thẻ vị trí, dialog luôn ở kích thước đầy đủ.
- Tín hiệu hoàn thành sản phẩm cài được ngay trong app (tab Tín hiệu): chân GPIO cho từng vị trí, hoặc USB (công tắc gõ phím), đổi có hiệu lực ngay. Có kiểm tra phần cứng: bảng đếm số lần nhận được và trạng thái chân, không tính sản phẩm trong lúc kiểm tra. Máy giữ nguồn cũ nếu chân mới không chạy.
- Khung USB serial (`signals/serial_source.py`): đọc dòng văn bản, đổi thành kênh; có kiểm thử với cổng giả. Chưa nối phần cứng.
- Bỏ nhãn "chế độ thử nghiệm" trên thanh trên (chế độ mô phỏng vẫn có khi chạy thử, chỉ không hiện nhãn).
- Đã kiểm trên Pi thật: công tắc giả lập bằng pinctrl trên chân 26, 3 lần nhấn đếm đúng, đổi nguồn và áp dụng lại đều được.
- Nút **Giới thiệu** trên thanh trên: tên phần mềm, phiên bản, dây chuyền và trạm (phiên bản lấy từ `tactmon.__version__`, có test khớp với `pyproject.toml`).
- Đặt và đặt lại mật khẩu quản trị khi không có giao diện: `tactmon.admin_tool` (trạm và hub), `takt.sh password set|reset`, `run_dev.bat password`. Quên mật khẩu không cần sửa cơ sở dữ liệu bằng tay.
- `deploy_to_pi.bat push` loại `dist/` và `build/` khỏi gói gửi (trước đó gửi gần 1000 file, mất vài phút); số file báo cáo lấy từ manifest.
- Bố cục triển khai theo skill win-pi-deploy: `deploy/windows/` (`run_dev.bat`, `build_exe.bat`, `make_splash.ps1`, `tact_exe.py`, `deploy_to_pi.bat`, mẫu địa chỉ Pi) và `deploy/pi/` (`takt.sh` lệnh gom, `pi_setup.sh`, `pi_test.sh`, `pi_run.sh`, `install_pi.sh`, file dịch vụ và biểu tượng). `deploy/app.env` là tham số dự án.
- Bản exe Windows: `build_exe.bat` tạo `dist\TACK_CONTROL\TACK_CONTROL.exe` (onedir, không console, có màn hình khởi động) và zip. Đã kiểm: subsystem GUI, chạy từ thư mục sạch không có `.venv`, backend trả lời sau 4,6 s, cửa sổ WebView2 có tiêu đề đúng.
- `run_dev.bat` chạy từ mã nguồn trên PC (cửa sổ, `web`, `test`).
- `deploy_to_pi.bat`: đẩy mã có manifest (file đã xóa trên PC cũng bị xóa trên Pi), thêm `sh` (lệnh takt không chép mã) và `get` (lấy file từ Pi).
- `deploy/pi/takt.sh` là file duy nhất cho mọi việc trên Pi (thay `pi.sh`, `takt.sh`, `taktControl.sh`): menu theo giai đoạn, `help`, đặt và đặt lại mật khẩu, khóa git lần đầu, cửa sổ, kiểm thử. Sửa: kiểm tra cổng và tiến trình trước khi chạy, cài venv có thư viện GPIO/evdev của hệ thống, dừng sạch khi Ctrl+C, chụp màn hình Pi bằng grim.
- `scripts/simulate_shift.py` chọn công nhân theo roster demo (trước đó lỗi WorkerRequired). `tools/line_demo.py` không in traceback khi kết thúc bằng Enter/Ctrl+C.
- Kiểm tra tính di động: 0 lỗi, 0 cảnh báo (các đường dẫn `/proc`, `/dev` chỉ dùng trên Pi được đánh dấu có chủ ý).

## v0.2.0 (2026-11-13) - dây chuyền và hub

### Thêm
- **Dây chuyền nhiều trạm**: một trạm làm hub (`--hub`, `hub.enabled`); trạm ghép bằng mã dùng một lần; cài đặt chung của chuyền (tên, sản phẩm + tact, ca + giờ nghỉ, công nhân, nguyên nhân chờ, ngưỡng cảnh báo, sàn/trần) do leader khai báo ở hub và bị khóa ở trạm; kiểu nối tiếp (một takt) hoặc độc lập; một leader quản lý nhiều chuyền.
- **Thu thập dữ liệu**: hộp thư đi `sync_log` (cùng transaction), đẩy theo lô, hub xác nhận mốc, chịu được hub/mạng đứt; trạng thái sống của ca đang mở.
- **Báo cáo cả chuyền** (`core/line_report.py`): sản lượng, takt, điểm nghẽn, tồn giữa chuyền (WIP), Pareto dừng chờ, đổi mã, công nhân, sẵn sàng/hiệu suất/OEE (chưa có chất lượng), CSV.
- **Đổi công nhân giữa ca** (`worker_changes`), dữ liệu mang công nhân của thời điểm đó.
- Giao diện: nút công nhân, tab Cài đặt → Dây chuyền, quản lý dây chuyền ở hub (tổng quan, cấu hình, trạm, báo cáo, tài khoản).
- Schema v4; `tools/line_demo.py`; `config/demo_line.yaml`; `pi_verify.py line` và `deploy_to_pi.bat verify line`; ảnh 31–40.

### Sửa
- Hub dùng kết nối SQLite riêng + khóa (kết nối chung với luồng điều khiển làm hỏng con trỏ đọc).
- Báo cáo hub dùng bộ cộng dồn sống cho ca còn mở (run chưa đóng chưa có thời gian hiệu dụng trong log).

### Kiểm thử
- 135 test trên PC và trên Raspberry Pi 400 (Python 3.11); `verify line` 15/15 và `verify all` 67/67 trên Pi thật (hub + 3 trạm là 3 tiến trình, tắt/bật hub, khóa cài đặt, báo cáo, đổi công nhân). Chưa thử nhiều Pi qua LAN thật.

## v0.1.0 (2026-11-13) - bản đầu tiên

### Thêm
- **Dây chuyền / trạm / công nhân**: `line_name`, `station_name` do leader cài; danh sách công nhân theo vị trí (mã số + họ tên, thêm từng người một); bắt buộc chọn công nhân cho từng vị trí khi bắt đầu ca (`worker_required`, `unknown_worker`).
- **Lý lịch sản xuất** (schema v3): mọi dòng `events`/`runs`/`holds` mang dây chuyền, trạm, vị trí, công nhân, sản phẩm; CSV, tổng kết, lịch sử và API `events` có đủ các trường.
- **Giao diện compact** cho màn vận hành (mặc định khi mở app) + nút chuyển sang giao diện đầy đủ; cửa sổ tự đổi kích thước theo chế độ.
- **Đổi sản phẩm** từng vị trí độc lập: nút "Đổi sản phẩm", "Start sản phẩm mới", đánh dấu "Vừa chạy".
- Công cụ triển khai Pi: `deploy/deploy_to_pi.bat`, `deploy/takt.sh`, `tools/pi_verify.py` (env, gpio, evdev, e2e, perf, ui); tài liệu `docs/PI_TEST_REPORT.md`.
- `docs/DE_XUAT_DAY_CHUYEN.md`: đề xuất cài đặt chung và thu thập dữ liệu cho cả dây chuyền (chỉ thảo luận).
- README, CLAUDE.md, ARCHITECTURE.md, DEPLOY_PI.md, REPORT.md cập nhật.

### Sửa
- Phụ thuộc `websockets>=13` (trên Raspberry Pi OS venv thấy gói Debian cũ làm uvicorn lỗi khi khởi động).
- Chromium không còn hiện hộp "Dịch trang".
- Chân hộp thoại (nút hành động) dính đáy khi nội dung dài.

### Kiểm thử
- 117 test đạt trên PC; 117 trên Raspberry Pi 400 thật (Python 3.11.2); GPIO thật, evdev + uinput thật, e2e 29/29.

## Lịch sử phát triển trước bản đầu tiên

- Giai đoạn 2–5: giao diện web realtime, cài đặt + mật khẩu, tổng kết/CSV/lịch sử, GPIO/evdev, lọc nhiễu thông minh, chế độ chờ, chỉ số vận hành/dừng, sàn/trần cycle, bộ mô phỏng ngẫu nhiên, hướng dẫn triển khai Pi.
- Giai đoạn 0–1: engine lõi, SQLite, lớp tín hiệu, phục hồi mất điện, kiến trúc.
