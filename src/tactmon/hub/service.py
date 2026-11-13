"""Hub use-cases: line reports assembled from the rows the stations pushed."""

from __future__ import annotations

import csv
import io
import json
from datetime import timedelta
from typing import Callable

from ..config import Settings
from ..core.clock import Clock, parse_iso
from ..core.line_report import build_line_report
from ..core.summary import build_shift_summary
from .store import HubStore

CONNECTED_WITHIN_S = 20.0


class HubService:
    def __init__(self, store: HubStore, settings: Settings, clock: Clock) -> None:
        self.store, self.settings, self.clock = store, settings, clock

    # ---------------------------------------------------------------- live ----
    def stations_status(self, line_id: str) -> list[dict]:
        now = self.clock.now().utc
        out = []
        for s in self.store.list_stations(line_id):
            seen = parse_iso(s["last_seen_utc"]) if s["last_seen_utc"] else None
            s["connected"] = bool(seen and (now - seen).total_seconds() <= CONNECTED_WITHIN_S)
            out.append(s)
        return out

    # --------------------------------------------------------------- report ---
    def _shifts_in_window(self, station_id: str, date: str, profile: str | None) -> list[dict]:
        tz = self.settings.tzinfo()
        out = []
        for sh in self.store.rows(station_id, "shifts"):
            local = parse_iso(sh["started_utc"]).astimezone(tz)
            if f"{local:%Y-%m-%d}" != date:
                continue
            name = json.loads(sh["profile_json"]).get("name", "")
            if profile and name != profile:
                continue
            out.append({**sh, "profile_name": name})
        return sorted(out, key=lambda s: s["started_utc"])

    def line_report(self, line_id: str, date: str | None = None, profile: str | None = None) -> dict:
        line = self.store.get_line(line_id)
        tz = self.settings.tzinfo()
        date = date or f"{self.clock.now().utc.astimezone(tz):%Y-%m-%d}"
        stations = []
        for s in self.stations_status(line_id):
            sid = s["station_id"]
            shifts = self._shifts_in_window(sid, date, profile)
            ids = [x["id"] for x in shifts]
            events = self.store.rows(sid, "events", ids)
            runs, gaps = self.store.rows(sid, "runs", ids), self.store.rows(sid, "gaps", ids)
            holds, changes = self.store.rows(sid, "holds", ids), self.store.rows(sid, "worker_changes", ids)
            workers = self.store.rows(sid, "shift_workers", ids)
            summaries = []
            live = (s.get("status") or {})
            for sh in shifts:
                pos = [(w["position_id"], w["position_name"]) for w in workers if w["shift_id"] == sh["id"]]
                sel = lambda rows: [r for r in rows if r.get("shift_id") == sh["id"]]  # noqa: E731
                summ = build_shift_summary(sh, pos, sel(runs), sel(gaps), sel(holds), sel(events))
                if sh.get("status") == "open" and live.get("shift_id") == sh["id"]:
                    # shift in progress: open runs have no effective time in the log yet -> use the live figures
                    by = {p["position_id"]: p for p in live.get("positions", [])}
                    for p in summ["positions"]:
                        lp = by.get(p["position_id"])
                        if lp:
                            for k in ("operating_s", "downtime_s", "changeover_s", "target_qty"):
                                p[k] = lp[k]
                            p["qty_diff"] = p["actual_qty"] - p["target_qty"]
                summaries.append(summ)
            stations.append({
                "station_id": sid, "station_name": s["station_name"] or sid, "order": s["station_order"],
                "connected": s["connected"], "last_seen_utc": s["last_seen_utc"],
                "summaries": summaries, "events": events, "runs": runs, "gaps": gaps, "worker_changes": changes,
                "shift_count": len(shifts),
            })
        rep = build_line_report({"id": line["id"], "name": line["name"], "mode": line["mode"]}, stations,
                                {"date": date, "profile": profile})
        rep["stations_without_data"] = [s["station_name"] for s in stations if s["shift_count"] == 0]
        return rep

    @staticmethod
    def report_csv(rep: dict) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        f = lambda v, nd=1: "" if v is None else f"{v:.{nd}f}"  # noqa: E731
        w.writerow(["line", rep["line"]["name"], "mode", rep["line"]["mode"], "date", rep["window"].get("date", ""),
                    "shift", rep["window"].get("profile") or "all"])
        w.writerow(["output", rep["output"], "target", rep["target"], "diff", rep["diff"], "takt_s", f(rep["takt_s"]),
                    "availability", f(rep["availability"], 3), "performance", f(rep["performance"], 3), "oee_no_quality", f(rep["oee"], 3)])
        w.writerow([])
        w.writerow(["order", "station", "actual", "target", "worker_cycle_s", "stage_cycle_s", "utilisation",
                    "operating_s", "downtime_s", "changeover_s", "availability", "performance", "oee", "noise", "abnormal"])
        for s in rep["stages"]:
            w.writerow([s["order"], s["station_name"], s["actual_qty"], s["target_qty"], f(s["worker_cycle_s"]),
                        f(s["stage_cycle_s"]), f(s["utilisation"], 3), f(s["operating_s"], 0), f(s["downtime_s"], 0),
                        f(s["changeover_s"], 0), f(s["availability"], 3), f(s["performance"], 3), f(s["oee"], 3),
                        s["noise_count"], s["abnormal_count"]])
        w.writerow([])
        w.writerow(["downtime_reason", "count", "seconds"])
        for p in rep["pareto"]:
            w.writerow([p["reason"], p["count"], f(p["seconds"], 0)])
        w.writerow([])
        w.writerow(["changeover_from", "to", "count", "avg_s"])
        for c in rep["changeovers"]:
            w.writerow([c["from"], c["to"], c["count"], f(c["avg_s"], 0)])
        w.writerow([])
        w.writerow(["worker_code", "worker_name", "qty", "worker_cycle_s", "stations"])
        for x in rep["workers"]:
            w.writerow([x["worker_code"], x["worker_name"], x["qty"], f(x["worker_cycle_s"]), " / ".join(x["stations"])])
        return "﻿" + buf.getvalue()
