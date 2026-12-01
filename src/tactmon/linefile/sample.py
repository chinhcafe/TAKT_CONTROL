"""The example document behind `python -m tactmon.linefile template` (made-up data, no real people)."""

from __future__ import annotations

from .model import LineDoc, Position, Station, Worker


def sample() -> LineDoc:
    return LineDoc(
        line_id="lapa", line_name="Dây chuyền lắp ráp A", mode="flow",
        alerts={"orange_s": 20, "red_s": 5, "orange_max_frac": 0.4, "red_max_frac": 0.15},
        limits={"floor_pct": 30, "ceiling_pct": 200, "short_policy": "reject"},
        products=[{"code": "SP-001", "name": "Sản phẩm mẫu 1", "target_tact_s": 45},
                  {"code": "SP-002", "name": "Sản phẩm mẫu 2", "target_tact_s": 60}],
        profiles=[{"name": "Ca sáng", "start_time": "06:00", "end_time": "14:00",
                   "breaks": [["08:00", "08:10"], ["11:00", "11:30"]]},
                  {"name": "Ca đêm", "start_time": "22:00", "end_time": "06:00", "breaks": [["23:45", "00:15"]]}],
        workers=[Worker("001", "Công nhân mẫu A"), Worker("002", "Công nhân mẫu B"),
                 Worker("003", "Công nhân mẫu C", station="T2", position="p1")],
        hold_reasons=[{"code": "equipment_failure", "label": "Hỏng thiết bị", "requires_note": False},
                      {"code": "material_shortage", "label": "Thiếu vật tư / linh kiện", "requires_note": False},
                      {"code": "other", "label": "Khác (ghi rõ)", "requires_note": True}],
        stations=[
            Station("T1", "Trạm 1", 1, "gpio", positions=[Position("p1", "Vị trí 1", 1.0, 26),
                                                          Position("p2", "Vị trí 2", 1.0, 19)]),
            Station("T2", "Trạm 2", 2, "gpio", positions=[Position("p1", "Vị trí 1", 1.0, 26)]),
        ],
    )
