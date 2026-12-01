"""The "Hướng dẫn" sheet: every rule for filling in a line file, written for the person who prepares it.

Keep it in step with the checks in xlsx.py (a test requires one rule row for every column and every item).
"""

from __future__ import annotations

from . import text_vi as vi

TITLE = "HƯỚNG DẪN NHẬP FILE CẤU HÌNH DÂY CHUYỀN"

# (heading, [lines])
BEFORE = [
    ("CÁCH LÀM", [
        "1. Sao chép file của chuyền tương tự, đổi tên file (ví dụ JAT1.xlsx), rồi sửa trên máy tính bằng Excel.",
        "2. Kiểm tra: khi nạp, chương trình kiểm tra CẢ FILE trước. Có một lỗi thì không đổi gì; lỗi ghi rõ sheet, dòng, cột.",
        "3. Nạp trên màn hình trạm (Cài đặt > File cấu hình), ở hub, hoặc từ máy tính bằng deploy_field.bat / deploy_to_pi.bat line-import.",
        "4. Luôn đọc bản xem trước (thêm / sửa / ngừng dùng) rồi mới Áp dụng. Không nạp được khi đang có ca làm việc.",
    ]),
    ("QUY TẮC CHUNG", [
        "• MỘT dòng ở sheet Trạm = MỘT máy Pi. Một Pi đếm 1 đến 4 vị trí. Công đoạn nào không đếm sản phẩm thì KHÔNG khai ở sheet Trạm.",
        "• File chứa cả chuyền. Khi nạp ở mỗi Pi, bạn chọn Mã trạm của đúng máy đó.",
        "• Sheet CÓ dữ liệu: THAY TOÀN BỘ phần đó (mục không còn trong file chuyển sang ngừng dùng; lịch sử ca không đổi).",
        "• Sheet chỉ có dòng tiêu đề (hoặc không có sheet): phần đó giữ nguyên. Ở sheet Chuyền, ô để trống giữ nguyên giá trị đang dùng.",
        "• KHÔNG đổi tên sheet và tên cột. Được đổi thứ tự cột, thứ tự sheet. Dòng trống bị bỏ qua. Tối đa 2000 dòng mỗi sheet.",
        "• Mã có số 0 ở đầu (ví dụ 02772): ô phải ở dạng văn bản (Text). Các cột mã trong file mẫu đã đặt sẵn; khi dán từ file khác, dùng Dán giá trị (Paste Values).",
        "• Giờ: ghi 07:30 (cũng nhận 7:30, 7h30, hoặc ô kiểu giờ của Excel). Không ghi số trơn như 7 hay 730.",
        "• Số thập phân: dùng dấu chấm hoặc dấu phẩy đều được (45.5 hoặc 45,5).",
    ]),
]

RULE_HEADER = ("Sheet", "Cột / Mục", "Bắt buộc", "Quy tắc nhập", "Ví dụ")

_ID = "chữ KHÔNG DẤU, số, dấu gạch dưới _ ; bắt đầu bằng chữ; tối đa 16 ký tự; không phân biệt hoa thường"

# sheet "Chuyền": field -> (required, rule, example)
LINE_RULES = {
    "line_id": ("Khi có hub", f"Mã ngắn của chuyền: {_ID}. Không có khoảng trắng, không có dấu - . Chương trình lưu bằng chữ thường.", "JAT1"),
    "line_name": ("Không", "Tên hiển thị trên màn hình và ghi vào dữ liệu ca. Được dùng tiếng Việt có dấu.", "JATCO CBO_CVT"),
    "mode": ("Không", "nối tiếp (mọi trạm chung một takt, sản lượng chuyền = trạm cuối) hoặc độc lập (mỗi trạm riêng). Chỉ hub dùng.", "nối tiếp"),
    "alerts.orange_s": ("Không", "Thanh thời gian chuyển màu cam khi còn lại từng này giây. Số từ 0.", "20"),
    "alerts.red_s": ("Không", "Chuyển đỏ khi còn lại từng này giây. Phải nhỏ hơn hoặc bằng số giây cam.", "5"),
    "alerts.orange_max_frac": ("Không", "Giới hạn cho tact ngắn: ngưỡng cam không quá phần này của tact. Ghi số từ 0 đến 1.", "0.4"),
    "alerts.red_max_frac": ("Không", "Như trên cho ngưỡng đỏ. Ghi số từ 0 đến 1.", "0.15"),
    "limits.floor_pct": ("Không", "Cycle ngắn hơn % này của tact bị coi là nhiễu. 0 = tắt. Phải nhỏ hơn mức quá dài.", "30"),
    "limits.ceiling_pct": ("Không", "Cycle dài hơn % này của tact bị đánh dấu bất thường.", "200"),
    "limits.short_policy": ("Không", "bỏ qua (không đếm) hoặc đánh dấu (vẫn đếm, ghi là bất thường). Chọn trong danh sách.", "bỏ qua"),
}

# table sheets: (sheet, field) -> (rule, example); "required" comes from text_vi.COLUMNS unless given as a third item
COLUMN_RULES = {
    (vi.PRODUCTS, "code"): ("Mã sản phẩm, không trùng. Được có khoảng trắng và dấu.", "31040 X260A"),
    (vi.PRODUCTS, "name"): ("Tên hiển thị khi công nhân chọn sản phẩm.", "CBO_CVT"),
    (vi.PRODUCTS, "tact"): ("Tact mục tiêu tính bằng giây: lớn hơn 0, tối đa 36000.", "45"),
    (vi.PROFILES, "name"): ("Tên ca, không trùng (không phân biệt hoa thường).", "Ca sáng"),
    (vi.PROFILES, "start"): ("Giờ bắt đầu ca. Dùng để gợi ý ca khi bắt đầu.", "06:00"),
    (vi.PROFILES, "end"): ("Giờ kết thúc ca. Ca qua đêm ghi bình thường (22:00 đến 06:00).", "14:00"),
    **{(vi.PROFILES, f"b{i}{side}"): (f"Khoảng nghỉ {i}: {'giờ bắt đầu' if side == 'a' else 'giờ hết'} nghỉ. Mỗi khoảng phải có ĐỦ hai ô và hai giờ khác nhau. "
                                      "Thời gian nghỉ không tính vào tact. Được qua nửa đêm.",
                                      {"1a": "08:00", "1b": "08:10", "2a": "11:00", "2b": "11:30", "3a": "", "3b": ""}[f"{i}{side}"])
       for i in (1, 2, 3) for side in "ab"},
    (vi.WORKERS, "code"): ("Mã công nhân (mã thẻ). Một người làm được ở 2 trạm trở lên: thêm mỗi trạm một dòng, cùng mã và cùng họ tên. "
                           "Không được trùng cả mã + trạm + vị trí.", "02772"),
    (vi.WORKERS, "name"): ("Họ tên. Cùng một mã thì họ tên ở mọi dòng phải giống hệt nhau.", "Nguyễn Văn A"),
    (vi.WORKERS, "station"): ("Mã trạm đúng như sheet Trạm. ĐỂ TRỐNG = chọn được ở mọi trạm (ví dụ leader, người đứng thay).", "SA1"),
    (vi.WORKERS, "position"): ("Mã vị trí đúng như sheet Vị trí. ĐỂ TRỐNG = mọi vị trí của trạm. Mỗi vị trí phải có ít nhất một công nhân chọn được, "
                               "nếu không sẽ không bắt đầu ca được.", "SA1"),
    (vi.HOLDS, "code"): ("Mã nguyên nhân, không trùng. Giữ nguyên mã cũ để báo cáo gộp đúng.", "equipment_failure"),
    (vi.HOLDS, "label"): ("Nội dung công nhân thấy khi kết thúc chờ.", "Hỏng thiết bị"),
    (vi.HOLDS, "note"): ("có = công nhân phải ghi thêm lời giải thích; không (hoặc trống) = không cần.", "không"),
    (vi.STATIONS, "key"): ("Tên gọi của trạm trong file, không trùng: chữ không dấu, số, _ . - ; bắt đầu bằng chữ hoặc số; tối đa 16 ký tự; "
                           "không có khoảng trắng. Đây là mã bạn chọn khi nạp ở mỗi Pi.", "SA1"),
    (vi.STATIONS, "name"): ("Tên trạm hiển thị trên màn hình.", "Sub assy 1"),
    (vi.STATIONS, "order"): ("Số nguyên từ 1, thứ tự trong chuyền. Trống = theo thứ tự dòng.", "1"),
    (vi.STATIONS, "source"): ("gpio (công tắc nối chân GPIO và GND; trống = gpio), usb (nút hoặc bàn đạp USB), "
                              "hoặc giữ nguyên (chỉ đổi vị trí, không đụng tới tín hiệu trên trạm). Chọn trong danh sách.", "gpio"),
    (vi.STATIONS, "device"): ("Chỉ cần khi loại tín hiệu là usb: đường dẫn /dev/input/by-id/... hoặc name:Tên thiết bị.", "name:USB Foot Switch"),
    (vi.POSITIONS, "station"): ("Mã trạm đúng như sheet Trạm. MỖI trạm ở sheet Trạm phải có từ 1 đến 4 dòng ở sheet này.", "SA1"),
    (vi.POSITIONS, "position"): (f"Mã vị trí: {_ID}. Không trùng trong cùng một trạm. Ví dụ p1, p2 hoặc SA1. "
                                 "Đừng đổi mã sau khi đã có dữ liệu ca.", "SA1"),
    (vi.POSITIONS, "name"): ("Tên vị trí hiển thị trên màn hình.", "Sub assy 1"),
    (vi.POSITIONS, "debounce"): ("Hai tín hiệu gần nhau hơn số giây này chỉ tính một. Từ 0; trống = 1.", "1"),
    (vi.POSITIONS, "pin"): ("Bắt buộc khi loại tín hiệu là gpio: số chân BCM từ 2 đến 27 (không phải số thứ tự chân trên đầu cắm). "
                            "Các vị trí CÙNG trạm phải khác chân; trạm khác nhau (Pi khác nhau) được dùng cùng số chân.", "26"),
    (vi.POSITIONS, "usb_key"): ("Bắt buộc khi loại tín hiệu là usb: phím mà thiết bị phát ra; các vị trí cùng trạm phải khác phím.", "KEY_A"),
}

# "required" shown for columns whose requirement depends on something else
CONDITIONAL = {(vi.POSITIONS, "pin"): "Khi gpio", (vi.POSITIONS, "usb_key"): "Khi usb", (vi.STATIONS, "device"): "Khi usb"}

ERRORS_HEADER = ("Chương trình báo", "Cách sửa")
ERRORS = [
    ("Mã không hợp lệ", "Bỏ dấu tiếng Việt, khoảng trắng và ký tự lạ. Xem quy tắc của cột đó ở bảng trên."),
    ("Mỗi trạm cần 1 đến 4 vị trí (… : 0)", "Trạm này chưa có dòng nào ở sheet Vị trí. Thêm dòng vị trí, hoặc xóa trạm khỏi sheet Trạm nếu nó không đếm sản phẩm."),
    ("Mã trạm không có trong sheet Trạm", "Mã trạm ở sheet Công nhân hoặc Vị trí viết khác sheet Trạm, hoặc trạm đã bị xóa. Sửa cho giống, hoặc để trống ở sheet Công nhân."),
    ("Mã vị trí không có ở trạm này", "Mã vị trí ở sheet Công nhân phải là một vị trí của đúng trạm đó ở sheet Vị trí, hoặc để trống."),
    ("Vị trí không có công nhân nào (chú ý)", "Thêm công nhân cho trạm/vị trí đó, hoặc để một người trống Mã trạm. Vẫn nạp được, nhưng trạm đó chưa bắt đầu ca được."),
    ("Mã bị Excel lưu thành số (chú ý)", "Kiểm tra số 0 ở đầu. Đặt ô thành Text rồi gõ lại mã."),
    ("Giờ không hợp lệ", "Ghi dạng 07:30."),
    ("Hai vị trí dùng chung một chân", "Trong cùng một trạm, mỗi vị trí một chân GPIO (hoặc một phím USB) riêng."),
    ("Hãy chọn trạm cần nạp", "File có nhiều trạm: nhập đúng Mã trạm của máy đang cài (ví dụ SA1)."),
]

AFTER = [
    ("LƯU Ý", [
        "• Có hub: nạp file ở hub trước (phần chung), ghép các trạm, rồi nạp cùng file đó ở từng trạm. Hub chỉ giữ công nhân dùng chung (trống cả Mã trạm và Mã vị trí); "
        "công nhân ghi riêng trạm được nạp tại trạm.",
        "• Sau khi đã sửa gì trên màn hình, hãy XUẤT cấu hình ra rồi mới sửa tiếp, để không mất thay đổi. File xuất từ một trạm chỉ chứa trạm đó: giữ file gốc của cả chuyền làm bản chính.",
        "• File này chứa họ tên công nhân: giữ cẩn thận. File không chứa mật khẩu, mã ghép hub hay mã máy.",
    ]),
]


def rule_rows() -> list[tuple[str, str, str, str, str]]:
    """One row per item of the line sheet and per column of every table sheet, in the order of the file."""
    rows = [(vi.LINE, label, *LINE_RULES[f]) for f, label in vi.LINE_FIELDS]
    for sheet in (vi.PRODUCTS, vi.PROFILES, vi.WORKERS, vi.HOLDS, vi.STATIONS, vi.POSITIONS):
        for f, header, required, *_ in vi.COLUMNS[sheet]:
            rule, example = COLUMN_RULES[(sheet, f)]
            rows.append((sheet, header, CONDITIONAL.get((sheet, f), "Có" if required else "Không"), rule, example))
    return rows
