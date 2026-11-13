# Changelog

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
