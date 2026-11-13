"""End-of-shift summary, recomputed purely from the persisted log rows.

Input rows are plain dicts (as returned by the repository), so the same function serves the
end-of-shift screen, the history view and the CSV export - and proves that every number can
be rebuilt from the event log alone.

Definitions (see ARCHITECTURE.md section 9):
  * counted cycle   = `normal`/`manual` event not cancelled by an `undo` row
  * worker cycle    = mean tact of counted *timed* cycles that are not flagged abnormal
  * % on tact       = share of timed cycles with tact <= target, excluding 'short' artefacts
  * late time       = sum of overshoot of timed cycles + overshoot of the unfinished cycle
                      that was abandoned at Stop / end of shift
  * operating time  = sum of run effective seconds (no breaks, no holds)
  * downtime        = sum of hold effective seconds (no breaks)
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Iterable, Sequence

_EPS = 1e-9


def _mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def build_shift_summary(
    shift: dict,
    positions: Iterable[tuple[str, str]],
    runs: Sequence[dict],
    gaps: Sequence[dict],
    holds: Sequence[dict],
    events: Sequence[dict],
) -> dict:
    undone = {e["ref_uuid"] for e in events if e["kind"] == "undo"}
    out_positions: list[dict] = []
    for pid, name in positions:
        p_runs = sorted((r for r in runs if r["position_id"] == pid), key=lambda r: r["run_no"])
        p_events = [e for e in events if e["position_id"] == pid]
        counted = [e for e in p_events if e["kind"] in ("normal", "manual") and e["uuid"] not in undone]
        timed = [e for e in counted if e["tact_s"] is not None]
        normal = [e for e in timed if not e["flag"]]
        normal_t = [e["tact_s"] for e in normal]
        ok_pool = [e for e in timed if e["flag"] != "short"]
        run_target = {r["id"]: r["target_tact_s"] for r in p_runs}

        target_units = sum((r["effective_s"] or 0.0) / r["target_tact_s"] for r in p_runs)
        target_qty = math.floor(target_units + _EPS)
        actual_qty = len(counted)

        late = sum(max(0.0, e["tact_s"] - e["target_tact_s"]) for e in timed)
        late += sum(max(0.0, (r["abandoned_cycle_s"] or 0.0) - r["target_tact_s"]) for r in p_runs)

        worker = _mean(normal_t)
        avg_target = _mean([e["target_tact_s"] for e in normal])
        ignored = defaultdict(int)
        for e in p_events:
            if e["kind"] == "ignored":
                ignored[e["reason"] or "unknown"] += 1

        p_holds = [h for h in holds if h["position_id"] == pid]
        by_reason: dict[str, dict] = {}
        for h in p_holds:
            slot = by_reason.setdefault(h["reason"] or "unknown", {"count": 0, "seconds": 0.0})
            slot["count"] += 1
            slot["seconds"] += h["effective_s"] or 0.0

        products: list[dict] = []
        for code in dict.fromkeys(r["product_code"] for r in p_runs):  # keep first-seen order
            rs = [r for r in p_runs if r["product_code"] == code]
            ids = {r["id"] for r in rs}
            cyc = [e for e in counted if e["run_id"] in ids]
            t_norm = [e["tact_s"] for e in cyc if e["tact_s"] is not None and not e["flag"]]
            units = sum((r["effective_s"] or 0.0) / r["target_tact_s"] for r in rs)
            products.append(
                {
                    "product_code": code,
                    "product_name": rs[-1]["product_name"],
                    "target_tact_s": rs[-1]["target_tact_s"],
                    "runs": len(rs),
                    "run_s": sum(r["effective_s"] or 0.0 for r in rs),
                    "actual_qty": len(cyc),
                    "target_qty": math.floor(units + _EPS),
                    "worker_cycle_s": _mean(t_norm),
                }
            )

        out_positions.append(
            {
                "position_id": pid,
                "name": name,
                "actual_qty": actual_qty,
                "target_qty": target_qty,
                "qty_diff": actual_qty - target_qty,
                "ratio": (actual_qty / target_qty) if target_qty else None,
                "worker_cycle_s": worker,
                "avg_target_tact_s": avg_target,
                "tact_diff_s": (worker - avg_target) if worker is not None and avg_target is not None else None,
                "avg_tact_all_s": _mean([e["tact_s"] for e in timed]),
                "pct_on_tact": (
                    100.0 * sum(1 for e in ok_pool if e["tact_s"] <= e["target_tact_s"] + _EPS) / len(ok_pool)
                    if ok_pool else None
                ),
                "fastest_s": min(normal_t) if normal_t else None,
                "slowest_s": max(normal_t) if normal_t else None,
                "operating_s": sum(r["effective_s"] or 0.0 for r in p_runs),
                "downtime_s": sum(h["effective_s"] or 0.0 for h in p_holds),
                "changeover_s": sum(g["effective_s"] for g in gaps if g["position_id"] == pid and g["kind"] == "changeover"),
                "idle_s": sum(g["effective_s"] for g in gaps if g["position_id"] == pid and g["kind"] == "idle"),
                "late_s": late,
                "manual_count": sum(1 for e in counted if e["kind"] == "manual"),
                "abnormal_count": sum(1 for e in counted if e["flag"]),
                "noise_count": sum(1 for e in p_events if e["kind"] == "ignored" and e["reason"] == "too_short"),
                "ignored": dict(ignored),
                "hold_count": len(p_holds),
                "holds_by_reason": by_reason,
                "holds": [
                    {
                        "started_utc": h["started_utc"],
                        "ended_utc": h["ended_utc"],
                        "effective_s": h["effective_s"] or 0.0,
                        "reason": h["reason"],
                        "note": h["note"] or "",
                    }
                    for h in p_holds
                ],
                "products": products,
            }
        )

    tot_actual = sum(p["actual_qty"] for p in out_positions)
    tot_target = sum(p["target_qty"] for p in out_positions)
    pooled_ok: list[float] = []
    for p in out_positions:
        if p["pct_on_tact"] is not None:
            pooled_ok.append(p["pct_on_tact"])
    return {
        "shift_id": shift["id"],
        "profile_name": shift.get("profile_name", ""),
        "started_utc": shift["started_utc"],
        "ended_utc": shift.get("ended_utc"),
        "status": shift.get("status"),
        "positions": out_positions,
        "totals": {
            "actual_qty": tot_actual,
            "target_qty": tot_target,
            "qty_diff": tot_actual - tot_target,
            "ratio": (tot_actual / tot_target) if tot_target else None,
            "pct_on_tact": _mean(pooled_ok),
        },
    }
