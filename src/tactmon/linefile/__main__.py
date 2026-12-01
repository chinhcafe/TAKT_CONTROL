"""Command line of the line file.

    python -m tactmon.linefile template line.xlsx            example file with made-up data
    python -m tactmon.linefile check line.xlsx               read and check, change nothing
    python -m tactmon.linefile guide line.xlsx               refresh the guide sheet and drop-downs (data untouched,
                                                             a copy is kept as line.backup.xlsx)
    python -m tactmon.linefile import line.xlsx --station T1 [--preview] [--yes]
    python -m tactmon.linefile export line.xlsx              current settings of this station

import / export take --config and --db like the application. Stop the running station before an import:
it keeps its settings in memory (takt.sh line-import does that for you).
Exit code: 0 done, 1 the file has errors, 2 refused (open shift, not confirmed), 3 preview found nothing to change.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..config import load_settings
from ..core.models import TactError
from ..storage.repository import Repository
from . import text_vi as vi
from .model import ERROR, Issue, LineFileError
from .sample import sample
from .xlsx import read, refresh_help, write

NOTHING_TO_DO = 3  # --preview only: lets takt.sh leave the running station alone


def describe(issue: Issue) -> str:
    where = " ".join(x for x in (issue.sheet, f"dòng {issue.row}" if issue.row else "", f"cột «{issue.column}»" if issue.column else "") if x)
    text = vi.MESSAGES.get(issue.code, issue.code)
    if issue.detail:
        text += f" ({issue.detail})"
    return f"{'LỖI ' if issue.level == ERROR else 'chú ý'} {where + ': ' if where else ''}{text}"


def _print_plan(plan) -> None:
    for n in plan.notices:
        print(describe(n))
    if plan.empty:
        print("Không có gì thay đổi.")
        return
    names = {"line": "Chuyền", "products": vi.PRODUCTS, "profiles": vi.PROFILES, "workers": vi.WORKERS,
             "hold_reasons": vi.HOLDS, "station": vi.STATIONS, "positions": vi.POSITIONS}
    for c in plan.changes:
        print(f"\n{names.get(c.section, c.section)}: thêm {len(c.added)}, sửa {len(c.changed)}, ngừng dùng {len(c.removed)}")
        settings = c.section in ("line", "station")  # listed by field name: print words, not codes

        def entry(text):
            if not settings:
                return text
            item, _, value = text.partition(" · ")
            return f"{vi.ITEMS.get(item, item)}: {vi.VALUES.get(value, value)}"

        for item in c.added:
            print(f"  + {entry(item)}")
        for item, before, after in c.changed:
            if settings:
                item, before, after = vi.ITEMS.get(item, item), vi.VALUES.get(before, before), vi.VALUES.get(after, after)
            print(f"  ~ {item}: {before}  ->  {after}")
        for item in c.removed:
            print(f"  - {entry(item)}")


def _controller(args):
    from ..service.controller import StationController

    path = args.config or ("config/config.yaml" if Path("config/config.yaml").exists() else "config/demo.yaml")
    settings = load_settings(path)
    if args.db:
        settings.db_path = args.db
    return StationController(settings, Repository(settings.db_path))


def _refresh_guide(path: Path) -> int:
    backup, n = path.with_name(f"{path.stem}.backup{path.suffix}"), 2
    while backup.exists():  # never overwrite an older copy
        backup, n = path.with_name(f"{path.stem}.backup{n}{path.suffix}"), n + 1
    data = path.read_bytes()
    try:
        fresh = refresh_help(data)
        backup.write_bytes(data)
        path.write_bytes(fresh)
    except LineFileError as exc:
        for issue in exc.issues:
            print(describe(issue))
        return 1
    except PermissionError:
        print(f"Không ghi được {path}: file đang mở trong Excel? Đóng lại rồi chạy tiếp.")
        return 1
    print(f"Đã cập nhật sheet Hướng dẫn và danh sách chọn trong {path}. Bản cũ: {backup.name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="tactmon.linefile", description="File cấu hình dây chuyền (.xlsx)")
    ap.add_argument("action", choices=["template", "check", "guide", "import", "export"])
    ap.add_argument("file")
    ap.add_argument("--station", help="mã trạm trong sheet Trạm (bỏ được khi file chỉ có một trạm)")
    ap.add_argument("--config")
    ap.add_argument("--db")
    ap.add_argument("--preview", action="store_true", help="chỉ xem trước, không ghi")
    ap.add_argument("--yes", action="store_true", help="áp dụng không hỏi lại")
    args = ap.parse_args(argv)
    path = Path(args.file)

    if args.action == "template":
        if path.exists():
            print(f"Đã có {path}, không ghi đè.")
            return 2
        path.write_bytes(write(sample()))
        print(f"Đã tạo file mẫu: {path}")
        return 0
    if args.action == "export":
        ctrl = _controller(args)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(write(ctrl.export_line_doc()))
        print(f"Đã xuất cấu hình hiện tại: {path}")
        return 0

    if not path.is_file():
        print(f"Không thấy file {path}.")
        return 1
    if args.action == "guide":
        return _refresh_guide(path)
    doc, issues = read(path.read_bytes())
    for issue in issues:
        print(describe(issue))
    if any(i.level == ERROR for i in issues):
        print(f"\nFile có {sum(i.level == ERROR for i in issues)} lỗi. Chưa đổi gì.")
        return 1
    if args.action == "check":
        stations = ", ".join(f"{s.key} ({s.name}, {len(s.positions)} vị trí)" for s in doc.stations or [])
        print(f"File hợp lệ. Trạm: {stations or 'không có sheet Trạm'}")
        if args.station and doc.stations is not None and doc.station(args.station) is None:
            print(describe(Issue("unknown_station", detail=args.station)))
            return 1
        return 0

    try:
        ctrl = _controller(args)
        plan = ctrl.preview_line_file(doc, args.station)
        _print_plan(plan)
        if plan.empty:
            return NOTHING_TO_DO if args.preview else 0
        if args.preview:
            return 0
        if not args.yes:
            if not sys.stdin.isatty() or input("\nÁp dụng? (y/N): ").strip().lower() != "y":
                print("Chưa đổi gì.")
                return 2
        ctrl.apply_line_file(doc, args.station, plan.digest)
    except LineFileError as exc:
        for issue in exc.issues:
            print(describe(issue))
        return 1
    except TactError as exc:
        print("Đang có ca làm việc (hoặc ca chờ phục hồi): kết thúc ca rồi nạp lại. Chưa đổi gì."
              if exc.code == "settings_locked_during_shift" else f"Không nạp được: {exc}")
        return 2
    print("\nĐã áp dụng.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
