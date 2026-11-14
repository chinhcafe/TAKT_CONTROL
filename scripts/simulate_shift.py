"""Simulate a whole 8-hour shift with the random worker on a fake clock (takes ~10 s) and print a report.

    .venv\\Scripts\\python scripts\\simulate_shift.py [--seed 7] [--hours 8] [--out data/sim_shift]

Everything goes through the real stack: signal source -> controller -> engine -> SQLite -> summary -> CSV.
"""

from __future__ import annotations

import argparse
import random
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tactmon.config import Settings  # noqa: E402
from tactmon.core.clock import FakeClock  # noqa: E402
from tactmon.core.models import PositionConfig  # noqa: E402
from tactmon.devsim import DEMO_WORKERS, RandomSignalSimulator, demo_profiles, seed_demo_data  # noqa: E402
from tactmon.service.controller import StationController  # noqa: E402
from tactmon.signals import SimulatedSource  # noqa: E402
from tactmon.storage.repository import Repository  # noqa: E402


def dur(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="tactmon_sim_"))
    out.mkdir(parents=True, exist_ok=True)
    tz = timezone(timedelta(hours=7))
    clock = FakeClock(datetime(2026, 3, 2, 6, 0, tzinfo=tz))
    s = Settings()
    s.db_path = str(out / "sim.db")
    s.exports_dir = str(out / "exports")
    s.messages_path = str(Path(__file__).resolve().parent.parent / "config" / "messages.json")
    s.positions = [PositionConfig("p1", "Vị trí 1"), PositionConfig("p2", "Vị trí 2")]
    s.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    repo = Repository(s.db_path)
    ctrl = StationController(s, repo, clock, rng=random.Random(args.seed))
    src = SimulatedSource(clock)
    src.start(ctrl.handle_signal)
    seed_demo_data(ctrl)
    sim = RandomSignalSimulator(ctrl, src, clock, random.Random(args.seed))
    # same roster as seed_demo_data: position i gets DEMO_WORKERS[2i] (the first of its two people)
    workers = {p.position_id: DEMO_WORKERS[2 * i][0] for i, p in enumerate(s.positions)}
    ctrl.start_shift(demo_profiles()[0], workers)  # Ca sáng 06:00-14:00, breaks 09:00-09:15 and 11:30-12:00
    sim.run_virtual(clock, args.hours * 3600)
    ended = ctrl.end_shift()
    summary = ctrl.shift_summary(ended["shift_id"])

    print(f"seed={args.seed} shift={summary['profile_name']} {args.hours} h simulated")
    print("simulator events:", sim.stats)
    for p in summary["positions"]:
        print(f"\n== {p['name']}: actual {p['actual_qty']} / target {p['target_qty']} ({p['qty_diff']:+d})")
        print(f"   worker cycle {p['worker_cycle_s']:.1f}s vs target {p['avg_target_tact_s']:.1f}s ({p['tact_diff_s']:+.1f}s)"
              f" | raw mean {p['avg_tact_all_s']:.1f}s | on tact {p['pct_on_tact']:.0f}%")
        print(f"   fastest {p['fastest_s']:.1f}s slowest {p['slowest_s']:.1f}s | operating {dur(p['operating_s'])}"
              f" downtime {dur(p['downtime_s'])} changeover {dur(p['changeover_s'])} idle {dur(p['idle_s'])} late {dur(p['late_s'])}")
        print(f"   noise rejected {p['noise_count']} (ignored by reason: {p['ignored']}) | abnormal cycles {p['abnormal_count']}")
        print("   holds:", {k: f"{v['count']}x {dur(v['seconds'])}" for k, v in p["holds_by_reason"].items()})
        for pr in p["products"]:
            cyc = "-" if pr["worker_cycle_s"] is None else f"{pr['worker_cycle_s']:.1f}s"
            print(f"   - {pr['product_code']} tact {pr['target_tact_s']:.0f}s: runs {pr['runs']}, {dur(pr['run_s'])}, actual {pr['actual_qty']}/target {pr['target_qty']}, worker {cyc}")
    t = summary["totals"]
    print(f"\nTOTAL actual {t['actual_qty']} / target {t['target_qty']}  ratio {t['ratio']:.3f}  on tact {t['pct_on_tact']:.0f}%")
    print("message:", summary["message"])
    print("files:", *ended["files"], sep="\n  ")
    repo.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
