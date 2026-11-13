"""Phase 1 walk-through on a fake clock (no waiting). Run:  python scripts/demo_phase1.py"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tactmon.config import Settings  # noqa: E402
from tactmon.core.breaks import BreakWindow  # noqa: E402
from tactmon.core.clock import FakeClock  # noqa: E402
from tactmon.core.models import PositionConfig, ProductSpec, ShiftProfile  # noqa: E402
from tactmon.service.controller import StationController  # noqa: E402
from tactmon.signals import SimulatedSource  # noqa: E402
from tactmon.storage.repository import Repository  # noqa: E402

VN = timezone(timedelta(hours=7))


def show(title: str, ctrl: StationController) -> None:
    print(f"\n== {title}")
    for p in ctrl.snapshot()["positions"]:
        print(
            f"  {p['position_id']}: {p['state']:7} {p['alert']:8} prod={p['product_code']} "
            f"elapsed={p['cycle_elapsed_s']:.0f}s actual={p['actual_qty']} target={p['target_qty']} "
            f"diff={p['qty_diff']:+d} avg={p['avg_tact_s']} tact_diff={p['tact_diff_s']}"
        )


def main() -> None:
    clock = FakeClock(datetime(2026, 3, 2, 11, 50, tzinfo=VN))
    settings = Settings()
    settings.db_path = str(Path(tempfile.mkdtemp()) / "demo.db")
    settings.positions = [PositionConfig("p1", "Vị trí 1"), PositionConfig("p2", "Vị trí 2")]
    settings.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock)
    src = SimulatedSource(clock)
    src.start(ctrl.handle_signal)
    repo.upsert_product(ProductSpec("A", "Sản phẩm A", 30), clock.now().utc)
    repo.upsert_product(ProductSpec("B", "Sản phẩm B", 60), clock.now().utc)

    ctrl.start_shift(ShiftProfile("Ca sáng", (BreakWindow(time(12, 0), time(12, 30)),)))
    ctrl.start_position("p1", "A")
    ctrl.start_position("p2", "B")
    for _ in range(4):
        clock.advance(28)
        src.trigger("ch1")
    show("11:51:52 - p1 fast (28s vs 30s), p2 waiting", ctrl)

    clock.advance(8 * 60 + 18)  # 11:51:52 + 8m18s = 12:00:10 -> on break
    show("12:00:10 - on break, clocks frozen", ctrl)
    src.trigger("ch1")  # ignored: on break

    clock.advance(30 * 60 - 10 + 45)  # break ends 12:30:00, then 45 s of work
    show("12:30:45 - after the break, p1 is overdue", ctrl)

    ctrl.stop_position("p1")
    clock.advance(90)
    ctrl.start_position("p1", "B")
    clock.advance(60)
    src.trigger("ch1")
    show("product change on p1 (changeover not counted in target)", ctrl)

    print("\n== event log (what a central collector would poll)")
    for e in repo.events_after(0):
        print(f"  seq={e['seq']:2} {e['position_id']} {e['kind']:8} tact={e['tact_s']} reason={e['reason']}")


if __name__ == "__main__":
    main()
