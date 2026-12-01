"""Read and write the line configuration workbook.

`read` checks everything and returns every finding at once (sheet, row, column); a document with any
error must not be applied.
"""

from __future__ import annotations

import io
import re
from datetime import datetime, time

from ..config import GPIO_PINS, MAX_POSITIONS, POSITION_ID_RE
from ..core.alerts import AlertThresholds
from ..core.breaks import MAX_BREAKS_PER_PROFILE
from ..core.limits import CycleLimits
from . import guide_vi, text_vi as vi
from .model import ERROR, WARNING, Issue, LineDoc, LineFileError, Position, Station, Worker

MAX_BYTES = 2_000_000
MAX_ROWS = 2000  # per sheet; also stops a sheet whose formatting reaches row 1048576
LINE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
STATION_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,15}$")
_TIME_RE = re.compile(r"^(\d{1,2})[:h](\d{2})(?::00)?$")


class _Bad(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _number(value) -> float:
    if isinstance(value, bool) or isinstance(value, (datetime, time)):
        raise _Bad("not_a_number", _text(value))
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip().replace(",", "."))
    except ValueError:
        raise _Bad("not_a_number", _text(value)) from None


def _integer(value) -> int:
    n = _number(value)
    if not n.is_integer():
        raise _Bad("not_a_number", _text(value))
    return int(n)


def _hhmm(value) -> str:
    """An Excel time cell or the text 'HH:MM'. A bare number is refused: 12 or 720 would be a guess."""
    if isinstance(value, datetime):
        value = value.time()
    if isinstance(value, time):
        return f"{value.hour:02d}:{value.minute:02d}"
    m = _TIME_RE.match(_text(value))
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        return f"{int(m[1]):02d}:{int(m[2]):02d}"
    raise _Bad("bad_time", _text(value))


def _choice(table: dict, value):
    key = _text(value).casefold()
    if key not in table:
        raise _Bad("bad_choice", _text(value))
    return table[key]


class _Reader:
    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def add(self, code: str, sheet: str = "", row: int = 0, column: str = "", detail: str = "", level: str = ERROR) -> None:
        self.issues.append(Issue(code, sheet, row, column, detail, level))

    def table(self, ws, name: str) -> list["_Row"]:
        """Data rows of a table sheet, columns found by header name. `name` is the sheet's canonical name."""
        spec = vi.COLUMNS[name]
        rows = ws.iter_rows(max_row=MAX_ROWS, values_only=True)
        header = next(rows, ()) or ()
        index: dict[str, int] = {}
        known = {h.casefold(): f for f, h, *_ in spec}
        for i, cell in enumerate(header):
            if _blank(cell):
                continue
            f = known.get(_text(cell).casefold())
            if f is None:
                self.add("unknown_column", name, 1, _text(cell), level=WARNING)
            else:
                index[f] = i
        out = []
        for n, values in enumerate(rows, start=2):
            cells = {f: values[i] if i < len(values) else None for f, i in index.items()}
            if any(not _blank(v) for v in cells.values()):
                out.append(_Row(self, name, n, cells, {f: h for f, h, *_ in spec}))
        if out:
            for f, h, required, *_ in spec:
                if required and f not in index:
                    self.add("missing_column", name, 1, h)
        return out


class _Row:
    def __init__(self, reader: _Reader, sheet: str, number: int, cells: dict, headers: dict) -> None:
        self.reader, self.sheet, self.number, self.cells, self.headers = reader, sheet, number, cells, headers
        self.ok = True

    def error(self, code: str, f: str, detail: str = "") -> None:
        self.ok = False
        self.reader.add(code, self.sheet, self.number, self.headers.get(f, f), detail)

    def raw(self, f: str):
        return self.cells.get(f)

    def get(self, f: str, convert=_text, default=None, required: bool = False):
        value = self.cells.get(f)
        if _blank(value):
            if required:
                self.error("required", f)
            return default
        try:
            return convert(value)
        except _Bad as exc:
            self.error(exc.code, f, exc.detail)
            return default

    def code(self, f: str, required: bool = True) -> str:
        value = self.cells.get(f)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            self.reader.add("code_numeric", self.sheet, self.number, self.headers.get(f, f), _text(value), WARNING)
        return self.get(f, default="", required=required)


def _read_line(r: _Reader, ws, doc: LineDoc) -> None:
    labels = {label.casefold(): f for f, label in vi.LINE_FIELDS}
    for n, values in enumerate(ws.iter_rows(max_row=MAX_ROWS, values_only=True), start=1):
        label = _text(values[0]) if values else ""
        value = values[1] if len(values) > 1 else None
        if not label or (n == 1 and label.casefold() == vi.LINE_HEADER[0].casefold()):
            continue
        f = labels.get(label.casefold())
        if f is None:
            r.add("unknown_item", ws.title, n, label, level=WARNING)
            continue
        if _blank(value):
            continue
        try:
            if f == "line_id":
                text = _text(value)
                if not LINE_ID_RE.match(text.lower()):
                    raise _Bad("bad_line_id", text)
                doc.line_id = text.lower()  # "JAT1" and "jat1" are the same line
            elif f == "line_name":
                doc.line_name = _text(value)
            elif f == "mode":
                doc.mode = _choice(vi.MODES, value)
            elif f == "limits.short_policy":
                doc.limits["short_policy"] = _choice(vi.POLICIES, value)
            else:
                group, key = f.split(".")
                number = _number(value)
                if number < 0:
                    raise _Bad("out_of_range", _text(value))
                getattr(doc, group)[key] = number
        except _Bad as exc:
            r.add(exc.code, ws.title, n, label, exc.detail)
    try:  # combinations (red <= orange, floor < ceiling) are checked on top of the built-in defaults
        a = AlertThresholds(**doc.alerts)
        if a.red_s > a.orange_s and {"red_s", "orange_s"} <= set(doc.alerts):
            raise ValueError("red_s must be <= orange_s")
        if {"floor_pct", "ceiling_pct"} <= set(doc.limits):
            CycleLimits(**doc.limits)
    except ValueError as exc:
        r.add("invalid_value", ws.title, 0, "", str(exc))


def _read_products(r: _Reader, rows, doc: LineDoc) -> None:
    out, seen = [], set()
    for row in rows:
        code, name = row.code("code"), row.get("name", default="", required=True)
        tact = row.get("tact", _number, required=True)
        if tact is not None and not 0 < tact <= 36000:
            row.error("out_of_range", "tact", f"{tact:g}")
        if code and code in seen:
            row.error("duplicate", "code", code)
        seen.add(code)
        if row.ok:
            out.append({"code": code, "name": name, "target_tact_s": tact})
    doc.products = out


def _read_profiles(r: _Reader, rows, doc: LineDoc) -> None:
    out, seen = [], set()
    for row in rows:
        name = row.get("name", default="", required=True)
        start, end = row.get("start", _hhmm), row.get("end", _hhmm)
        breaks = []
        for i in range(1, MAX_BREAKS_PER_PROFILE + 1):
            fa, fb = f"b{i}a", f"b{i}b"
            if _blank(row.raw(fa)) and _blank(row.raw(fb)):
                continue
            if _blank(row.raw(fa)) or _blank(row.raw(fb)):
                row.error("break_incomplete", fa if _blank(row.raw(fa)) else fb)
                continue
            a, b = row.get(fa, _hhmm), row.get(fb, _hhmm)
            if a and b:
                if a == b:
                    row.error("break_zero", fb, a)
                breaks.append([a, b])
        if name and name.casefold() in seen:
            row.error("duplicate", "name", name)
        seen.add(name.casefold())
        if row.ok:
            out.append({"name": name, "start_time": start, "end_time": end, "breaks": breaks})
    doc.profiles = out


def _read_workers(r: _Reader, rows, doc: LineDoc) -> None:
    out, seen, names = [], set(), {}
    for row in rows:
        code, name = row.code("code"), row.get("name", default="", required=True)
        station, position = row.get("station", default=""), row.get("position", default="").lower()
        if position and not POSITION_ID_RE.match(position):
            row.error("bad_position_id", "position", position)
        key = (code, station.casefold(), position)
        if code and key in seen:
            row.error("duplicate", "code", code)
        seen.add(key)
        if code and name and names.setdefault(code, name) != name:
            row.error("name_conflict", "name", f"{code}: {names[code]} / {name}")
        if row.ok:
            out.append(Worker(code, name, station, position, row.number))
    doc.workers = out


def _read_holds(r: _Reader, rows, doc: LineDoc) -> None:
    out, seen = [], set()
    for row in rows:
        code, label = row.code("code"), row.get("label", default="", required=True)
        note = row.get("note", lambda v: _choice(vi.YES_NO, v), default=False)
        if code and code in seen:
            row.error("duplicate", "code", code)
        seen.add(code)
        if row.ok:
            out.append({"code": code, "label": label, "requires_note": note})
    doc.hold_reasons = out


def _read_stations(r: _Reader, rows, doc: LineDoc) -> None:
    out, seen = [], set()
    for row in rows:
        key, name = row.code("key"), row.get("name", default="", required=True)
        order = row.get("order", _integer, default=len(out) + 1)
        source = row.get("source", lambda v: _choice(vi.SOURCES, v), default="gpio")
        device = row.get("device", default="")
        if key and not STATION_KEY_RE.match(key):
            row.error("bad_station_key", "key", key)
        if key and key.casefold() in seen:
            row.error("duplicate", "key", key)
        seen.add(key.casefold())
        if order < 1:
            row.error("out_of_range", "order", str(order))
        if source == "evdev" and not device:
            row.error("required", "device")
        if row.ok:
            out.append(Station(key, name, order, source, device, [], row.number))
    doc.stations = out


def _read_positions(r: _Reader, rows, doc: LineDoc, station_keys: set[str]) -> None:
    used: dict[tuple, str] = {}
    seen: set[tuple] = set()
    for row in rows:
        key = row.code("station")
        pid = row.get("position", default="", required=True).lower()
        name = row.get("name", default="", required=True)
        debounce = row.get("debounce", _number, default=1.0)
        pin = row.get("pin", _integer)
        usb_key = row.get("usb_key", default="")
        station = doc.station(key) if key else None
        if key and key.casefold() not in station_keys:
            row.error("unknown_station", "station", key)
        if pid and not POSITION_ID_RE.match(pid):
            row.error("bad_position_id", "position", pid)
        if (key.casefold(), pid) in seen:
            row.error("duplicate", "position", pid)
        seen.add((key.casefold(), pid))
        if debounce < 0:
            row.error("out_of_range", "debounce", f"{debounce:g}")
        if station is None:
            continue  # the station row itself has an error that is already reported
        if station.source == "keep":
            channel = None
        elif station.source == "gpio":
            if pin is None:
                if _blank(row.raw("pin")):
                    row.error("required", "pin")
            elif pin not in GPIO_PINS:
                row.error("out_of_range", "pin", str(pin))
            channel = pin
        else:
            if not usb_key:
                row.error("required", "usb_key")
            channel = usb_key or None
        if channel is not None:
            if (key.casefold(), channel) in used:
                row.error("pin_shared", "pin" if station.source == "gpio" else "usb_key", str(channel))
            used[(key.casefold(), channel)] = pid
        if row.ok:
            station.positions.append(Position(pid, name, debounce, pin, usb_key, row.number))


def read(data: bytes) -> tuple[LineDoc, list[Issue]]:
    r, doc = _Reader(), LineDoc()
    if len(data) > MAX_BYTES:
        return doc, [Issue("file_too_large")]
    try:
        from openpyxl import load_workbook
    except ImportError:
        return doc, [Issue("no_library")]
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # zipfile / XML / openpyxl errors all mean the same to the user
        return doc, [Issue("not_xlsx", detail=type(exc).__name__)]
    try:
        by_name = {}
        wanted = {n.casefold(): n for n in [vi.GUIDE, vi.LINE, *vi.COLUMNS]}
        for ws in wb.worksheets:
            name = wanted.get(ws.title.strip().casefold())
            if name is None:
                r.add("unknown_sheet", ws.title, level=WARNING)
            else:
                by_name[name] = ws
        if vi.LINE in by_name:
            _read_line(r, by_name[vi.LINE], doc)
        tables = {}
        for name in vi.COLUMNS:
            if name in by_name:
                rows = r.table(by_name[name], name)
                if rows:
                    tables[name] = rows
        for name, handler in ((vi.PRODUCTS, _read_products), (vi.PROFILES, _read_profiles), (vi.HOLDS, _read_holds),
                              (vi.STATIONS, _read_stations), (vi.WORKERS, _read_workers)):
            if name in tables:
                handler(r, tables[name], doc)
        keys = {row.get("key", default="").casefold() for row in tables.get(vi.STATIONS, [])}
        if vi.POSITIONS in tables:
            _read_positions(r, tables[vi.POSITIONS], doc, keys)
        _cross_check(r, doc, tables)
    finally:
        wb.close()
    if not any(i.level == ERROR for i in r.issues) and not _has_content(doc):
        r.add("file_empty")
    return doc, r.issues


def _has_content(doc: LineDoc) -> bool:
    return bool(doc.line_name or doc.alerts or doc.limits or doc.mode or doc.line_id) or any(
        s is not None for s in (doc.products, doc.profiles, doc.workers, doc.hold_reasons, doc.stations))


def _cross_check(r: _Reader, doc: LineDoc, tables: dict) -> None:
    if vi.POSITIONS in tables and vi.STATIONS not in tables:
        r.add("unknown_station", vi.POSITIONS, 0)
    clean = not any(i.level == ERROR and i.sheet in (vi.STATIONS, vi.POSITIONS) for i in r.issues)
    for s in doc.stations or []:
        if clean and not 1 <= len(s.positions) <= MAX_POSITIONS:
            r.add("position_count", vi.STATIONS, s.row, "", f"{s.key}: {len(s.positions)}")
    if doc.stations is None:
        return
    if clean and doc.workers is not None:
        for s in doc.stations:
            empty = [p.position_id for p in s.positions
                     if not any(w.station.casefold() in ("", s.key.casefold()) and w.position in ("", p.position_id)
                                for w in doc.workers)]
            if empty:
                r.add("station_no_worker", vi.STATIONS, s.row, "", f"{s.key}: {', '.join(empty)}", WARNING)
    all_positions = {p.position_id for s in doc.stations for p in s.positions}
    for w in doc.workers or []:
        if w.station:
            s = doc.station(w.station)
            if s is None:
                r.add("unknown_station", vi.WORKERS, w.row, vi.COLUMNS[vi.WORKERS][2][1], w.station)
            elif clean and w.position and w.position not in {p.position_id for p in s.positions}:
                r.add("unknown_position", vi.WORKERS, w.row, vi.COLUMNS[vi.WORKERS][3][1], w.position)
        elif clean and w.position and w.position not in all_positions:
            r.add("unknown_position", vi.WORKERS, w.row, vi.COLUMNS[vi.WORKERS][3][1], w.position)


# ----------------------------------------------------------------- writing --
def _sheet(wb, title: str, headers: list[str], widths: list[int], rows: list[list], text_cols: list[bool]):
    from openpyxl.styles import Alignment, Font, PatternFill

    ws = wb.create_sheet(title)
    ws.append(headers)
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2A44")
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"
    for i, width in enumerate(widths):
        letter = chr(ord("A") + i)
        ws.column_dimensions[letter].width = width
        if text_cols[i]:  # the whole column is Text, so codes typed later keep their leading zeros
            ws.column_dimensions[letter].number_format = "@"
    for values in rows:
        ws.append(["" if v is None else v for v in values])
        for i, cell in enumerate(ws[ws.max_row]):
            if text_cols[i]:
                cell.number_format = "@"
                if cell.value != "":
                    cell.data_type = "s"  # never let a name starting with "=" become a formula
    return ws


def _table(wb, name: str, rows: list[dict]) -> None:
    spec = vi.COLUMNS[name]
    _sheet(wb, name, [c[1] for c in spec], [c[3] for c in spec], [[row.get(c[0]) for c in spec] for row in rows],
           [c[4] for c in spec])


def _plain(number):
    return int(number) if isinstance(number, float) and number.is_integer() else number


def _write_guide(ws) -> None:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin", color="C8CDD6")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2A44")
    band = PatternFill("solid", fgColor="EEF2F7")
    for letter, width in zip("ABCDE", (14, 32, 12, 88, 22)):
        ws.column_dimensions[letter].width = width
    row = 0

    def line(text: str, font=None, fill=None) -> None:
        nonlocal row
        row += 1
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        cell = ws.cell(row, 1, text)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if font:
            cell.font = font
        if fill:
            cell.fill = fill
        # merged cells do not grow by themselves: about 150 characters fit on one line
        ws.row_dimensions[row].height = 16 * max(1, -(-len(text) // 150))

    def table(header, rows, spans) -> None:
        """`spans`: (first column, last column) of each field."""
        nonlocal row
        for n, values in enumerate([header, *rows]):
            row += 1
            tallest = 1
            for value, (a, b) in zip(values, spans):
                if b > a:
                    ws.merge_cells(start_row=row, start_column=a, end_row=row, end_column=b)
                cell = ws.cell(row, a, value)
                cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                width = sum(ws.column_dimensions["ABCDE"[i - 1]].width for i in range(a, b + 1))
                tallest = max(tallest, -(-len(value) // max(1, int(width * 1.05))))
                for i in range(a, b + 1):
                    ws.cell(row, i).border = box
                    if n == 0:
                        ws.cell(row, i).fill = head_fill
                    elif n % 2 == 0:
                        ws.cell(row, i).fill = band
                if n == 0:
                    cell.font = head_font
            ws.row_dimensions[row].height = 16 * tallest

    line(guide_vi.TITLE, Font(bold=True, size=16))
    for heading, texts in guide_vi.BEFORE:
        line("")
        line(heading, Font(bold=True, size=13))
        for text in texts:
            line(text)
    line("")
    line("QUY TẮC TỪNG CỘT", Font(bold=True, size=13))
    table(guide_vi.RULE_HEADER, guide_vi.rule_rows(), [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5)])
    line("")
    line("LỖI THƯỜNG GẶP VÀ CÁCH SỬA", Font(bold=True, size=13))
    table(guide_vi.ERRORS_HEADER, guide_vi.ERRORS, [(1, 3), (4, 5)])
    for heading, texts in guide_vi.AFTER:
        line("")
        line(heading, Font(bold=True, size=13))
        for text in texts:
            line(text)
    ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0


def _add_choices(wb) -> None:
    """Drop-down lists on the cells that only accept a few words."""
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    def attach(ws, words: list[str], cells: str) -> None:
        if any(str(v.sqref) == cells for v in ws.data_validations.dataValidation):
            return
        rule = DataValidation(type="list", formula1='"' + ",".join(words) + '"', allow_blank=True)
        rule.showErrorMessage = True
        rule.errorTitle, rule.error = "Giá trị không hợp lệ", "Chọn một trong: " + ", ".join(words)
        ws.add_data_validation(rule)
        rule.add(cells)

    names = {ws.title.strip().casefold(): ws for ws in wb.worksheets}
    line = names.get(vi.LINE.casefold())
    if line is not None:
        labels = dict((label.casefold(), f) for f, label in vi.LINE_FIELDS)
        words = {"mode": ["nối tiếp", "độc lập"], "limits.short_policy": ["bỏ qua", "đánh dấu"]}
        for n in range(1, min(line.max_row, 100) + 1):
            f = labels.get(_text(line.cell(n, 1).value).casefold())
            if f in words:
                attach(line, words[f], f"B{n}")
    for sheet, f, words in ((vi.HOLDS, "note", ["có", "không"]), (vi.STATIONS, "source", ["gpio", "usb", "giữ nguyên"])):
        ws = names.get(sheet.casefold())
        header = next(h for key, h, *_ in vi.COLUMNS[sheet] if key == f)
        for cell in ws[1] if ws is not None else ():
            if _text(cell.value).casefold() == header.casefold():
                letter = get_column_letter(cell.column)
                attach(ws, words, f"{letter}2:{letter}200")


def refresh_help(data: bytes) -> bytes:
    """Put the current guide sheet and drop-down lists into an existing file. The data sheets are not changed."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise LineFileError([Issue("no_library")]) from None
    try:
        wb = load_workbook(io.BytesIO(data))
    except Exception as exc:
        raise LineFileError([Issue("not_xlsx", detail=type(exc).__name__)]) from None
    for ws in list(wb.worksheets):
        if ws.title.strip().casefold() == vi.GUIDE.casefold():
            wb.remove(ws)
    _write_guide(wb.create_sheet(vi.GUIDE, 0))
    _add_choices(wb)
    wb.active = 0
    for ws in wb.worksheets[1:]:
        ws.sheet_view.tabSelected = False
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def write(doc: LineDoc) -> bytes:
    try:
        from openpyxl import Workbook
    except ImportError:
        raise LineFileError([Issue("no_library")]) from None
    wb = Workbook()
    wb.active.title = vi.GUIDE
    _write_guide(wb.active)

    values = {"line_id": doc.line_id, "line_name": doc.line_name, "mode": vi.word(vi.MODES, doc.mode)}
    values.update({f"alerts.{k}": _plain(v) for k, v in doc.alerts.items()})
    values.update({f"limits.{k}": vi.word(vi.POLICIES, v) if k == "short_policy" else _plain(v) for k, v in doc.limits.items()})
    ws = _sheet(wb, vi.LINE, list(vi.LINE_HEADER), [34, 28], [[label, values.get(f, "")] for f, label in vi.LINE_FIELDS],
                [True, False])
    for row in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        for cell in row:
            if isinstance(cell.value, str) and cell.value:
                cell.data_type = "s"

    _table(wb, vi.PRODUCTS, [{"code": p["code"], "name": p["name"], "tact": _plain(p["target_tact_s"])}
                             for p in doc.products or []])
    profiles = []
    for p in doc.profiles or []:
        row = {"name": p["name"], "start": p.get("start_time"), "end": p.get("end_time")}
        for i, (a, b) in enumerate(p.get("breaks", []), start=1):
            row[f"b{i}a"], row[f"b{i}b"] = a, b
        profiles.append(row)
    _table(wb, vi.PROFILES, profiles)
    _table(wb, vi.WORKERS, [{"code": w.code, "name": w.name, "station": w.station, "position": w.position}
                            for w in doc.workers or []])
    _table(wb, vi.HOLDS, [{"code": h["code"], "label": h["label"], "note": vi.word(vi.YES_NO, h["requires_note"])}
                          for h in doc.hold_reasons or []])
    _table(wb, vi.STATIONS, [{"key": s.key, "name": s.name, "order": s.order, "source": vi.word(vi.SOURCES, s.source),
                              "device": s.device} for s in doc.stations or []])
    _table(wb, vi.POSITIONS, [{"station": s.key, "position": p.position_id, "name": p.name, "debounce": _plain(p.debounce_s),
                               "pin": p.gpio_pin, "usb_key": p.usb_key}
                              for s in doc.stations or [] for p in s.positions])
    _add_choices(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
