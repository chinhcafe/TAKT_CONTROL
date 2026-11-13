"""Line-level analysis, a pure function over the stations' recomputed shift summaries and raw rows.

Definitions (see docs/DE_XUAT_DAY_CHUYEN.md):
  stage            one station of the line (flow: stages in series, ordered by station_order).
                   Positions of the same station work in parallel: stage cycle = mean worker cycle / positions.
  line output      flow: quantity of the LAST stage;  independent: sum of all stages
  line target      flow: the highest stage target (what the best-running stage was due to make);  independent: sum
  takt             quantity-weighted mean target tact (flow: the one takt of the line)
  utilisation      stage cycle / takt  (1.0 = the stage uses the whole takt; > 1 = it cannot keep up)
  bottleneck       flow only: the stage with the highest utilisation
  availability     operating / (operating + downtime)
  performance      target tact x quantity / operating   (can exceed 100 %: faster than target)
  OEE (no quality) availability x performance  (no NG counting, by decision)
  WIP              flow: cumulative quantity of stage i minus that of stage i+1, sampled over time
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Sequence

from .clock import parse_iso, iso_utc

_ADD = ("actual_qty", "target_qty", "operating_s", "downtime_s", "changeover_s", "idle_s", "late_s",
        "noise_count", "abnormal_count", "manual_count")


def _wmean(pairs: Sequence[tuple[float | None, float]]) -> float | None:
    pairs = [(v, w) for v, w in pairs if v is not None and w > 0]
    tw = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / tw if tw else None


def _stage(st: dict) -> dict:
    """Aggregate one station's positions over all of its shifts in the window."""
    pos: dict[str, dict] = {}
    holds: dict[str, dict] = {}
    for summ in st["summaries"]:
        for p in summ["positions"]:
            a = pos.setdefault(p["position_id"], {k: 0.0 for k in _ADD} | {"cyc": [], "tgt": [], "name": p["name"]})
            for k in _ADD:
                a[k] += p[k] or 0
            a["cyc"].append((p["worker_cycle_s"], p["actual_qty"]))
            a["tgt"].append((p["avg_target_tact_s"], p["actual_qty"]))
            for reason, v in p["holds_by_reason"].items():
                h = holds.setdefault(reason, {"count": 0, "seconds": 0.0})
                h["count"] += v["count"]
                h["seconds"] += v["seconds"]
    tot = {k: sum(a[k] for a in pos.values()) for k in _ADD}
    cyc = _wmean([c for a in pos.values() for c in a["cyc"]])
    tgt = _wmean([c for a in pos.values() for c in a["tgt"]])
    active = sum(1 for a in pos.values() if a["actual_qty"] > 0) or 1
    op, down = tot["operating_s"], tot["downtime_s"]
    avail = op / (op + down) if op + down > 0 else None
    perf = (tot["actual_qty"] * tgt / op) if (tgt and op > 0) else None
    return {
        "station_id": st["station_id"], "station_name": st["station_name"], "order": st["order"],
        "connected": st.get("connected"), "last_seen_utc": st.get("last_seen_utc"),
        "positions": len(pos), "actual_qty": int(tot["actual_qty"]), "target_qty": int(tot["target_qty"]),
        "operating_s": op, "downtime_s": down, "changeover_s": tot["changeover_s"], "idle_s": tot["idle_s"],
        "late_s": tot["late_s"], "noise_count": int(tot["noise_count"]), "abnormal_count": int(tot["abnormal_count"]),
        "worker_cycle_s": cyc, "stage_cycle_s": (cyc / active) if cyc else None, "avg_target_tact_s": tgt,
        "availability": avail, "performance": perf,
        "oee": (avail * perf) if avail is not None and perf is not None else None,
        "holds": holds,
    }


def _counted_times(events: Sequence[dict]) -> list[datetime]:
    undone = {e["ref_uuid"] for e in events if e["kind"] == "undo"}
    return sorted(parse_iso(e["ts_utc"]) for e in events
                  if e["kind"] in ("normal", "manual") and e["uuid"] not in undone)


def _wip(stages: list[dict], times: dict[str, list[datetime]], bucket_s: int = 300, max_points: int = 96) -> list[dict]:
    out = []
    for up, down in zip(stages, stages[1:]):
        tu, td = times.get(up["station_id"], []), times.get(down["station_id"], [])
        allt = tu + td
        if not allt:
            out.append({"from": up["station_name"], "to": down["station_name"], "max": 0, "avg": 0.0, "last": 0, "series": []})
            continue
        t0, t1 = min(allt), max(allt)
        step = max(bucket_s, int(((t1 - t0).total_seconds() / max_points) + 1))
        series, i, j, t = [], 0, 0, t0
        while t <= t1 + timedelta(seconds=step):
            while i < len(tu) and tu[i] <= t:
                i += 1
            while j < len(td) and td[j] <= t:
                j += 1
            series.append([iso_utc(t), i - j])
            t += timedelta(seconds=step)
        vals = [v for _, v in series]
        out.append({"from": up["station_name"], "to": down["station_name"], "max": max(vals),
                    "avg": sum(vals) / len(vals), "last": vals[-1], "series": series})
    return out


def _changeovers(st: dict) -> list[dict]:
    """(from product -> to product, seconds) for every changeover gap, matched to the runs around it."""
    runs = sorted(st.get("runs", []), key=lambda r: r["started_utc"])
    out = []
    for g in st.get("gaps", []):
        if g["kind"] != "changeover":
            continue
        prev = [r for r in runs if r["position_id"] == g["position_id"] and r.get("ended_utc") and r["ended_utc"] <= g["started_utc"]]
        nxt = [r for r in runs if r["position_id"] == g["position_id"] and r["started_utc"] >= g["ended_utc"]]
        if prev and nxt:
            out.append({"from": prev[-1]["product_code"], "to": nxt[0]["product_code"], "seconds": g["effective_s"]})
    return out


def _workers(stations: list[dict]) -> list[dict]:
    acc: dict[str, dict] = {}
    for st in stations:
        undone = {e["ref_uuid"] for e in st["events"] if e["kind"] == "undo"}
        for e in st["events"]:
            if e["kind"] not in ("normal", "manual") or e["uuid"] in undone or not e.get("worker_code"):
                continue
            w = acc.setdefault(e["worker_code"], {"worker_code": e["worker_code"], "worker_name": e.get("worker_name", ""),
                                                  "qty": 0, "tacts": [], "stations": set()})
            w["qty"] += 1
            w["stations"].add(st["station_name"])
            if e["tact_s"] is not None and not e["flag"]:
                w["tacts"].append(e["tact_s"])
    out = []
    for w in acc.values():
        out.append({"worker_code": w["worker_code"], "worker_name": w["worker_name"], "qty": w["qty"],
                    "worker_cycle_s": sum(w["tacts"]) / len(w["tacts"]) if w["tacts"] else None,
                    "stations": sorted(w["stations"])})
    return sorted(out, key=lambda w: -w["qty"])


def build_line_report(line: dict, stations: list[dict], window: dict | None = None) -> dict:
    """`line`: {id, name, mode}. `stations`: see module docstring + keys events/runs/gaps/worker_changes."""
    flow = line["mode"] == "flow"
    stages = sorted((_stage(s) for s in stations), key=lambda s: (s["order"], s["station_id"]))
    live = [s for s in stages if s["actual_qty"] or s["target_qty"]]
    takt = _wmean([(s["avg_target_tact_s"], s["actual_qty"]) for s in stages])
    for s in stages:
        s["utilisation"] = (s["stage_cycle_s"] / takt) if (s["stage_cycle_s"] and takt) else None

    if flow:
        output = live[-1]["actual_qty"] if live else 0
        target = max((s["target_qty"] for s in stages), default=0)
    else:
        output = sum(s["actual_qty"] for s in stages)
        target = sum(s["target_qty"] for s in stages)
    bottleneck = None
    if flow:
        cand = [s for s in stages if s["utilisation"] is not None]
        if cand:
            b = max(cand, key=lambda s: s["utilisation"])
            bottleneck = {"station_id": b["station_id"], "station_name": b["station_name"],
                          "stage_cycle_s": b["stage_cycle_s"], "utilisation": b["utilisation"]}

    pareto: dict[str, dict] = {}
    for s in stages:
        for reason, v in s["holds"].items():
            p = pareto.setdefault(reason, {"reason": reason, "count": 0, "seconds": 0.0, "by_station": {}})
            p["count"] += v["count"]
            p["seconds"] += v["seconds"]
            p["by_station"][s["station_name"]] = p["by_station"].get(s["station_name"], 0.0) + v["seconds"]
    pareto_list = sorted(pareto.values(), key=lambda p: -p["seconds"])

    co: dict[tuple, dict] = {}
    for st in stations:
        for c in _changeovers(st):
            k = (c["from"], c["to"])
            a = co.setdefault(k, {"from": c["from"], "to": c["to"], "count": 0, "total_s": 0.0})
            a["count"] += 1
            a["total_s"] += c["seconds"]
    changeovers = sorted(({**a, "avg_s": a["total_s"] / a["count"]} for a in co.values()), key=lambda a: -a["total_s"])

    times = {st["station_id"]: _counted_times(st["events"]) for st in stations}
    ops, downs = sum(s["operating_s"] for s in stages), sum(s["downtime_s"] for s in stages)
    avail = ops / (ops + downs) if ops + downs else None
    perf = _wmean([(s["performance"], s["operating_s"]) for s in stages])
    handovers = sum(len(st.get("worker_changes", [])) for st in stations)
    return {
        "line": {"id": line["id"], "name": line["name"], "mode": line["mode"]},
        "window": window or {},
        "takt_s": takt,
        "output": output, "target": target, "diff": output - target,
        "bottleneck": bottleneck,
        "availability": avail, "performance": perf,
        "oee": (avail * perf) if avail is not None and perf is not None else None,
        "operating_s": ops, "downtime_s": downs,
        "stages": [{k: v for k, v in s.items() if k != "holds"} | {"holds": s["holds"]} for s in stages],
        "pareto": pareto_list,
        "changeovers": changeovers,
        "wip": _wip(stages, times) if flow else [],
        "workers": _workers(stations),
        "handovers": handovers,
        "noise_total": sum(s["noise_count"] for s in stages),
        "generated_utc": iso_utc(datetime.now(timezone.utc)),
    }
