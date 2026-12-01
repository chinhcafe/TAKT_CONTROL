"""Vietnamese words of the line file: sheet names, column headers, cell values and the sentences the command
line prints (the guide sheet is in guide_vi.py). The web UI has its own sentences in strings.vi.js (same codes).
"""

GUIDE = "Hướng dẫn"
LINE = "Chuyền"
PRODUCTS = "Sản phẩm"
PROFILES = "Ca"
WORKERS = "Công nhân"
HOLDS = "Lý do chờ"
STATIONS = "Trạm"
POSITIONS = "Vị trí"

# sheet -> [(field, header, required, width, is_text)]
COLUMNS = {
    PRODUCTS: [("code", "Mã", True, 16, True), ("name", "Tên sản phẩm", True, 34, True),
               ("tact", "Tact (giây)", True, 14, False)],
    PROFILES: [("name", "Tên ca", True, 18, True), ("start", "Bắt đầu", False, 10, True), ("end", "Kết thúc", False, 10, True),
               ("b1a", "Nghỉ 1 từ", False, 11, True), ("b1b", "Nghỉ 1 đến", False, 11, True),
               ("b2a", "Nghỉ 2 từ", False, 11, True), ("b2b", "Nghỉ 2 đến", False, 11, True),
               ("b3a", "Nghỉ 3 từ", False, 11, True), ("b3b", "Nghỉ 3 đến", False, 11, True)],
    WORKERS: [("code", "Mã công nhân", True, 16, True), ("name", "Họ tên", True, 30, True),
              ("station", "Mã trạm", False, 12, True), ("position", "Mã vị trí", False, 12, True)],
    HOLDS: [("code", "Mã", True, 22, True), ("label", "Nội dung", True, 36, True),
            ("note", "Bắt buộc ghi chú", False, 18, True)],
    STATIONS: [("key", "Mã trạm", True, 12, True), ("name", "Tên trạm", True, 26, True), ("order", "Thứ tự", False, 9, False),
               ("source", "Loại tín hiệu", False, 15, True), ("device", "Thiết bị USB", False, 44, True)],
    POSITIONS: [("station", "Mã trạm", True, 12, True), ("position", "Mã vị trí", True, 12, True),
                ("name", "Tên vị trí", True, 24, True), ("debounce", "Chống nhiễu (giây)", False, 19, False),
                ("pin", "Chân GPIO", False, 12, False), ("usb_key", "Phím USB", False, 14, True)],
}

# the "Chuyền" sheet is a two-column list: label -> field
LINE_HEADER = ("Mục", "Giá trị")
LINE_FIELDS = [
    ("line_id", "Mã chuyền"), ("line_name", "Tên chuyền"), ("mode", "Kiểu chuyền"),
    ("alerts.orange_s", "Cảnh báo cam (giây)"), ("alerts.red_s", "Cảnh báo đỏ (giây)"),
    ("alerts.orange_max_frac", "Cam tối đa (phần của tact, 0-1)"), ("alerts.red_max_frac", "Đỏ tối đa (phần của tact, 0-1)"),
    ("limits.floor_pct", "Cycle quá ngắn (% tact)"), ("limits.ceiling_pct", "Cycle quá dài (% tact)"),
    ("limits.short_policy", "Xử lý cycle quá ngắn"),
]

# accepted words (casefolded) -> value; the first word of each value is what export writes
MODES = {"nối tiếp": "flow", "flow": "flow", "độc lập": "independent", "independent": "independent"}
SOURCES = {"gpio": "gpio", "usb": "evdev", "evdev": "evdev", "giữ nguyên": "keep", "keep": "keep"}
POLICIES = {"bỏ qua": "reject", "reject": "reject", "đánh dấu": "flag", "flag": "flag"}
YES_NO = {"có": True, "x": True, "yes": True, "true": True, "1": True,
          "không": False, "no": False, "false": False, "0": False, "": False}


def word(table: dict, value) -> str:
    return next((k for k, v in table.items() if v == value), "")


ITEMS = {
    "name": "Tên", "mode": "Kiểu chuyền", "source": "Tín hiệu", "device": "Thiết bị USB",
    "alerts.orange_s": "Cảnh báo cam (giây)", "alerts.red_s": "Cảnh báo đỏ (giây)",
    "alerts.orange_max_frac": "Cam tối đa (phần của tact)", "alerts.red_max_frac": "Đỏ tối đa (phần của tact)",
    "limits.floor_pct": "Cycle quá ngắn (% tact)", "limits.ceiling_pct": "Cycle quá dài (% tact)",
    "limits.short_policy": "Xử lý cycle quá ngắn",
}
VALUES = {"gpio": "chân GPIO", "evdev": "nút USB", "simulated": "giả lập", "serial": "USB serial",
          "flow": "chuyền nối tiếp", "independent": "vị trí độc lập", "reject": "bỏ qua", "flag": "đánh dấu"}

MESSAGES = {
    "not_xlsx": "không đọc được: đây không phải file Excel .xlsx",
    "file_too_large": "file quá lớn",
    "file_empty": "file không có phần nào để nạp",
    "missing_column": "thiếu cột",
    "unknown_column": "cột lạ, bị bỏ qua",
    "unknown_sheet": "sheet lạ, bị bỏ qua",
    "unknown_item": "mục lạ, bị bỏ qua",
    "required": "thiếu giá trị",
    "duplicate": "bị trùng",
    "not_a_number": "không phải số",
    "out_of_range": "ngoài khoảng cho phép",
    "bad_time": "giờ không hợp lệ (ghi dạng 07:30)",
    "break_incomplete": "khoảng nghỉ thiếu giờ từ hoặc giờ đến",
    "break_zero": "khoảng nghỉ có giờ từ trùng giờ đến",
    "bad_choice": "giá trị không nằm trong danh sách cho phép",
    "bad_line_id": "mã chuyền chỉ gồm chữ không dấu, số, gạch dưới; bắt đầu bằng chữ; tối đa 16 ký tự",
    "bad_position_id": "mã vị trí chỉ gồm chữ không dấu, số, gạch dưới; bắt đầu bằng chữ; tối đa 16 ký tự",
    "bad_station_key": "mã trạm chỉ gồm chữ không dấu, số, _ . - ; không có khoảng trắng; tối đa 16 ký tự",
    "unknown_station": "mã trạm không có trong sheet Trạm",
    "unknown_position": "mã vị trí không có ở trạm này",
    "position_count": "mỗi trạm cần 1 đến 4 vị trí ở sheet Vị trí (hoặc xóa trạm không đếm sản phẩm khỏi sheet Trạm)",
    "station_no_worker": "vị trí không có công nhân nào để chọn: trạm này chưa bắt đầu ca được",
    "pin_shared": "hai vị trí dùng chung một chân GPIO hoặc phím",
    "name_conflict": "cùng một mã công nhân nhưng khác họ tên",
    "code_numeric": "mã bị Excel lưu thành số (số 0 ở đầu có thể đã mất): hãy kiểm tra",
    "invalid_value": "giá trị không hợp lệ",
    "station_required": "hãy chọn trạm cần nạp",
    "skipped_line_managed": "phần này do hub quản lý, không nạp tại trạm",
    "skipped_other_station": "công nhân của trạm khác, không nạp ở đây",
    "skipped_no_station": "dòng ghi mã trạm nhưng file không có sheet Trạm, bỏ qua",
    "hub_station_part": "hub không giữ phần này: nạp tại từng trạm",
    "current_product_removed": "sản phẩm đang chạy của chuyền không còn trong danh mục",
    "station_deferred": "file có nhiều trạm và máy này chưa có trạm: chỉ nạp phần chung. Chọn trạm của máy ở Cài đặt > Công nhân (cho tới lúc đó máy chưa bắt đầu ca được)",
    "no_library": "máy chưa cài thư viện openpyxl: chạy lại cài đặt khi có Internet",
    "line_id_required": "file chưa ghi Mã chuyền (sheet Chuyền)",
    "line_id_differs": "mã chuyền trong file khác chuyền đang chọn",
}
