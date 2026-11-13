"""CSV export of a closed shift: cycles + summary (+ holds). UTF-8 with BOM so Excel shows Vietnamese correctly.

Every cycle row carries the full production record: line, station, position, worker, product.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from ..core.clock import parse_iso


def _s(x: float | None, nd: int = 2) -> str:
    return "" if x is None else f"{x:.{nd}f}"


def write_shift_csv(summary: dict, events: list[dict], runs: list[dict], out_dir: Path, tz) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    started = parse_iso(summary["started_utc"]).astimezone(tz)
    stem = f"shift_{started:%Y%m%d_%H%M}_{summary['shift_id'][:8]}"
    undone = {e["ref_uuid"] for e in events if e["kind"] == "undo"}
    run_info = {r["id"]: r for r in runs}
    pos_info = {p["position_id"]: p for p in summary["positions"]}
    line, station = summary.get("line_name", ""), summary.get("station_name", "")

    cycles = out_dir / f"{stem}_cycles.csv"
    with cycles.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["seq", "time_local", "time_utc", "line", "station", "position", "position_name",
                    "worker_code", "worker_name", "product_code", "product_name", "kind", "reason", "flag",
                    "tact_s", "target_tact_s", "cancelled", "shift_id", "run_id", "uuid", "ref_uuid"])
        for e in events:
            r = run_info.get(e["run_id"] or "", {})
            p = pos_info.get(e["position_id"], {})
            local: datetime = parse_iso(e["ts_utc"]).astimezone(tz)
            w.writerow([e["seq"], f"{local:%Y-%m-%d %H:%M:%S}", e["ts_utc"],
                        e.get("line_name") or line, e.get("station_name") or station, e["position_id"],
                        e.get("position_name") or p.get("name", ""),
                        e.get("worker_code") or p.get("worker_code", ""),
                        e.get("worker_name") or p.get("worker_name", ""),
                        e.get("product_code") or r.get("product_code", ""),
                        e.get("product_name") or r.get("product_name", ""),
                        e["kind"], e["reason"] or "", e["flag"] or "", _s(e["tact_s"]), _s(e["target_tact_s"]),
                        "1" if e["uuid"] in undone else "", summary["shift_id"], e["run_id"] or "",
                        e["uuid"], e["ref_uuid"] or ""])

    summ = out_dir / f"{stem}_summary.csv"
    with summ.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["shift_id", "line", "station", "shift_profile", "started_utc", "ended_utc"])
        w.writerow([summary["shift_id"], line, station, summary.get("profile_name", ""),
                    summary["started_utc"], summary.get("ended_utc") or ""])
        w.writerow([])
        w.writerow(["position", "name", "worker_code", "worker_name", "actual_qty", "target_qty", "qty_diff",
                    "worker_cycle_s", "avg_target_tact_s", "tact_diff_s", "pct_on_tact", "fastest_s", "slowest_s",
                    "operating_s", "downtime_s", "changeover_s", "idle_s", "late_s", "abnormal_cycles",
                    "noise_signals", "manual_count"])
        for p in summary["positions"]:
            w.writerow([p["position_id"], p["name"], p.get("worker_code", ""), p.get("worker_name", ""),
                        p["actual_qty"], p["target_qty"], p["qty_diff"],
                        _s(p["worker_cycle_s"]), _s(p["avg_target_tact_s"]), _s(p["tact_diff_s"]),
                        _s(p["pct_on_tact"], 1), _s(p["fastest_s"]), _s(p["slowest_s"]),
                        _s(p["operating_s"], 1), _s(p["downtime_s"], 1), _s(p["changeover_s"], 1),
                        _s(p["idle_s"], 1), _s(p["late_s"], 1), p["abnormal_count"], p["noise_count"],
                        p["manual_count"]])
        w.writerow([])
        w.writerow(["position", "product_code", "product_name", "target_tact_s", "runs", "run_s",
                    "actual_qty", "target_qty", "worker_cycle_s"])
        for p in summary["positions"]:
            for pr in p["products"]:
                w.writerow([p["position_id"], pr["product_code"], pr["product_name"], _s(pr["target_tact_s"]),
                            pr["runs"], _s(pr["run_s"], 1), pr["actual_qty"], pr["target_qty"],
                            _s(pr["worker_cycle_s"])])
        w.writerow([])
        w.writerow(["position", "worker_code", "hold_started_utc", "hold_ended_utc", "effective_s", "reason", "note"])
        for p in summary["positions"]:
            for h in p["holds"]:
                w.writerow([p["position_id"], p.get("worker_code", ""), h["started_utc"], h["ended_utc"] or "",
                            _s(h["effective_s"], 1), h["reason"], h["note"]])
    return [cycles, summ]
