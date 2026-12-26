# tools/

| Tool | Việc | Lệnh không tương tác | Lưu ý |
|---|---|---|---|
| `pack_pi.bat` | Đóng gói triển khai Pi: mã + file cấu hình chuyền + Python 3.11 riêng cho Pi (`runtime/`, aarch64) với thư viện cài sẵn + `cai_dat.sh` thành `dist\TACK_CONTROL-pi-v<VERSION>.tar.gz` | `pack [FILE.xlsx] [--force]`, `check [GÓI]`, `list` | Cần Internet để tải thư viện và Python (Python lưu lại trong `build\pi_runtime\`, kiểm SHA-256). Không ghi đè: `--force` chuyển bản cũ vào `dist\OLD\`. Gói chứa tên công nhân. Nhật ký: `history\pack_pi.log`. Mẫu trong gói: `pi_package/` |
| `line_demo.py` | Hub + 3 trạm chạy thử trên PC (cổng 8800..) | `python tools\line_demo.py --keep` | |
| `pi_verify.py` | Bộ kiểm chứng trên Pi (cũng chạy trên PC) | `python tools\pi_verify.py line` | |

Nhấp đúp `.bat` = menu số (0 = thoát). `NOPAUSE=1` bỏ lệnh dừng cuối (script, test).
