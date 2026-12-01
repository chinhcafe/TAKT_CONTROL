"""Line configuration file (.xlsx): reading and checking, preview / apply at a station, export round trip."""

from __future__ import annotations

import io
from datetime import time

import pytest
from openpyxl import load_workbook

from tactmon.core.clock import FakeClock
from tactmon.core.models import ProductSpec, ShiftProfile
from tactmon.linefile import LineFileError, load, read, write
from tactmon.linefile.__main__ import main as cli
from tactmon.linefile.sample import sample
from tactmon.service.controller import PlanChanged, SettingsLocked
from tactmon.storage.repository import Repository

from conftest import local
from test_controller import boot, make_settings


def edit(data: bytes, change) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    change(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def book(change=None) -> bytes:
    data = write(sample())
    return edit(data, change) if change else data


def errors(data: bytes) -> list[tuple]:
    return [(i.code, i.sheet, i.row, i.column) for i in read(data)[1] if i.level == "error"]


def setcell(sheet: str, ref: str, value, fmt: str | None = None):
    def change(wb):
        wb[sheet][ref] = value
        if fmt:
            wb[sheet][ref].number_format = fmt
    return change


# ------------------------------------------------------------------ the file --
def test_sample_round_trips_through_xlsx():
    doc, issues = load(book())
    assert issues == []
    again = sample()
    assert doc.products == again.products and doc.profiles == again.profiles and doc.hold_reasons == again.hold_reasons
    assert doc.alerts == again.alerts and doc.limits == again.limits and (doc.line_id, doc.mode) == ("lapa", "flow")
    assert [(w.code, w.name, w.station, w.position) for w in doc.workers] == \
           [(w.code, w.name, w.station, w.position) for w in again.workers]
    assert [(s.key, s.name, [(p.position_id, p.gpio_pin) for p in s.positions]) for s in doc.stations] == \
           [("T1", "Trạm 1", [("p1", 26), ("p2", 19)]), ("T2", "Trạm 2", [("p1", 26)])]
    assert doc.workers[0].code == "001"  # leading zeros survive


def test_excel_time_cells_and_decimal_comma_are_accepted():
    doc, _ = load(book(lambda wb: (setcell("Ca", "B2", time(6, 30), "hh:mm")(wb), setcell("Sản phẩm", "C2", "45,5")(wb))))
    assert doc.profiles[0]["start_time"] == "06:30"
    assert doc.products[0]["target_tact_s"] == 45.5


def test_numeric_worker_code_is_kept_but_warned():
    doc, issues = load(book(setcell("Công nhân", "A2", 1)))
    assert doc.workers[0].code == "1"
    assert [(i.code, i.sheet, i.row, i.level) for i in issues] == [("code_numeric", "Công nhân", 2, "warning")]


@pytest.mark.parametrize("sheet,ref,value,code,row,column", [
    ("Sản phẩm", "C3", 0, "out_of_range", 3, "Tact (giây)"),
    ("Sản phẩm", "C3", "nhanh", "not_a_number", 3, "Tact (giây)"),
    ("Sản phẩm", "A3", "SP-001", "duplicate", 3, "Mã"),
    ("Sản phẩm", "B2", None, "required", 2, "Tên sản phẩm"),
    ("Ca", "B2", 720, "bad_time", 2, "Bắt đầu"),
    ("Ca", "E2", None, "break_incomplete", 2, "Nghỉ 1 đến"),
    ("Ca", "E2", "08:00", "break_zero", 2, "Nghỉ 1 đến"),
    ("Công nhân", "C4", "T9", "unknown_station", 4, "Mã trạm"),
    ("Công nhân", "D4", "p2", "unknown_position", 4, "Mã vị trí"),
    ("Vị trí", "E3", 26, "pin_shared", 3, "Chân GPIO"),
    ("Vị trí", "E3", 40, "out_of_range", 3, "Chân GPIO"),
    ("Vị trí", "E3", None, "required", 3, "Chân GPIO"),
    ("Vị trí", "B3", "p1", "duplicate", 3, "Mã vị trí"),
    ("Trạm", "D2", "wifi", "bad_choice", 2, "Loại tín hiệu"),
    ("Lý do chờ", "C2", "chắc vậy", "bad_choice", 2, "Bắt buộc ghi chú"),
])
def test_errors_name_the_sheet_row_and_column(sheet, ref, value, code, row, column):
    found = errors(book(setcell(sheet, ref, value)))
    assert (code, sheet, row, column) in found, found


def test_all_errors_are_reported_at_once():
    def change(wb):
        setcell("Sản phẩm", "C2", -1)(wb)
        setcell("Ca", "B2", "25:00")(wb)
    assert {e[0] for e in errors(book(change))} == {"out_of_range", "bad_time"}


def test_station_without_positions_and_missing_column():
    def change(wb):
        wb["Vị trí"].delete_rows(4)  # T2 loses its only position
        wb["Sản phẩm"]["C1"] = "Giây"
    codes = [e[0] for e in errors(book(change))]
    assert "position_count" in codes and "missing_column" in codes


def test_not_an_excel_file():
    assert [e[0] for e in errors(b"products,tact\n")] == ["not_xlsx"]
    with pytest.raises(LineFileError):
        load(b"")


def test_a_name_starting_with_equals_stays_text():
    d = sample()
    d.products[0]["name"] = "=1+1"
    assert load(write(d))[0].products[0]["name"] == "=1+1"


# ------------------------------------------------------------ at a station ----
@pytest.fixture
def env(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    ctrl, src, repo = boot(settings, clock)
    now = clock.now().utc
    repo.upsert_product(ProductSpec("OLD", "Sản phẩm cũ", 30), now)
    repo.save_profile(ShiftProfile("Ca cũ"))
    repo.add_worker("p1", "900", "Người cũ", now)
    yield clock, settings, ctrl, repo, tmp_path
    repo.close()


def codes(repo):
    return [p.code for p in repo.list_products()]


def test_an_unknown_station_is_refused_and_no_station_means_choose_later(env):
    ctrl = env[2]
    with pytest.raises(LineFileError) as exc:
        ctrl.preview_line_file(load(book())[0], "T9")
    assert exc.value.issues[0].code == "unknown_station"
    plan = ctrl.preview_line_file(load(book())[0], None)  # two stations, none named: the choice is left for the Pi's screen
    assert plan.deferred and plan.station == ""
    assert "station_deferred" in {n.code for n in plan.notices}


def test_preview_changes_nothing_and_apply_does_what_it_showed(env):
    _, settings, ctrl, repo, _ = env
    doc = load(book())[0]
    plan = ctrl.preview_line_file(doc, "T1")
    assert codes(repo) == ["OLD"] and len(settings.positions) == 2
    by = {c.section: c for c in plan.changes}
    assert by["products"].removed == ["OLD · Sản phẩm cũ · 30 s"] and len(by["products"].added) == 2
    assert "workers" in by and "positions" in by

    ctrl.apply_line_file(doc, "T1", plan.digest)
    assert codes(repo) == ["SP-001", "SP-002"]
    assert [p.name for p in repo.list_profiles()] == ["Ca sáng", "Ca đêm"]
    assert settings.line_name == "Dây chuyền lắp ráp A" and settings.station_name == "Trạm 1"
    assert [p.position_id for p in settings.positions] == ["p1", "p2"]
    assert settings.signals.source == "gpio" and settings.signals.gpio["channels"] == {"ch1": 26, "ch2": 19}
    # line-wide workers on every position, the T2 worker not here, the old one retired
    assert [w["code"] for w in repo.list_workers("p1")] == ["001", "002"]
    assert ctrl.preview_line_file(doc, "T1").empty  # importing the same file again does nothing


def test_other_station_gets_its_own_positions_and_workers(env):
    _, settings, ctrl, repo, _ = env
    ctrl.apply_line_file(load(book())[0], "t2")  # station keys are case-insensitive
    assert settings.station_name == "Trạm 2" and [p.position_id for p in settings.positions] == ["p1"]
    assert [w["code"] for w in repo.list_workers("p1")] == ["001", "002", "003"]


def test_imported_settings_survive_a_restart(env):
    clock, settings, ctrl, repo, tmp = env
    ctrl.apply_line_file(load(book())[0], "T1")
    repo.close()
    fresh = make_settings(tmp)
    _, _, repo2 = boot(fresh, clock)
    assert fresh.station_name == "Trạm 1" and fresh.signals.gpio["channels"] == {"ch1": 26, "ch2": 19}
    repo2.close()


def test_a_sheet_with_only_headers_or_a_missing_sheet_keeps_that_part(env):
    _, settings, ctrl, repo, _ = env

    def change(wb):
        wb["Sản phẩm"].delete_rows(2, 10)
        for name in ("Ca", "Trạm", "Vị trí", "Công nhân", "Chuyền", "Lý do chờ"):
            del wb[name]
        wb.create_sheet("Ca").append(["Tên ca"])

    assert [e[0] for e in errors(book(change))] == ["file_empty"]

    def products_only(wb):
        for name in ("Ca", "Trạm", "Vị trí", "Công nhân", "Chuyền", "Lý do chờ"):
            del wb[name]
    names_before = settings.station_name
    ctrl.apply_line_file(load(book(products_only))[0])
    assert codes(repo) == ["SP-001", "SP-002"]
    assert [p.name for p in repo.list_profiles()] == ["Ca cũ"] and settings.station_name == names_before
    assert [w["code"] for w in repo.list_workers("p1")] == ["900"]


def test_retired_shift_name_comes_back(env):
    ctrl, repo = env[2], env[3]
    repo.deactivate_profile(repo.list_profiles()[0].profile_id)
    d = sample()
    d.profiles = [{"name": "Ca cũ", "start_time": "07:00", "end_time": "15:00", "breaks": []}]
    ctrl.apply_line_file(load(write(d))[0], "T1")
    assert [p.name for p in repo.list_profiles()] == ["Ca cũ"]


def test_refused_during_a_shift_and_history_is_untouched(env):
    clock, _, ctrl, repo, _ = env
    ctrl.start_shift(repo.list_profiles()[0], {"p1": "900"})
    doc = load(book())[0]
    ctrl.preview_line_file(doc, "T1")  # looking is allowed
    with pytest.raises(SettingsLocked):
        ctrl.apply_line_file(doc, "T1")
    assert codes(repo) == ["OLD"]
    shift_id = ctrl.snapshot()["shift"]["shift_id"]
    ctrl.end_shift()
    ctrl.apply_line_file(doc, "T1")
    assert repo.shift_context(shift_id)[2]["p1"]["worker_name"] == "Người cũ"


def test_apply_refuses_when_the_data_moved_after_the_preview(env):
    clock, _, ctrl, repo, _ = env
    doc = load(book())[0]
    plan = ctrl.preview_line_file(doc, "T1")
    repo.upsert_product(ProductSpec("NEW", "Thêm trên màn hình", 10), clock.now().utc)
    with pytest.raises(PlanChanged):
        ctrl.apply_line_file(doc, "T1", plan.digest)
    assert codes(repo) == ["NEW", "OLD"]


def test_a_failure_while_writing_changes_nothing(env, monkeypatch):
    _, settings, ctrl, repo, _ = env
    before = settings.station_name

    def boom(*a, **k):
        raise RuntimeError("disk")

    monkeypatch.setattr(repo, "replace_local_workers", boom)
    with pytest.raises(RuntimeError):
        ctrl.apply_line_file(load(book())[0], "T1")
    assert codes(repo) == ["OLD"] and settings.station_name == before


def test_export_then_import_changes_nothing(env):
    ctrl = env[2]
    ctrl.apply_line_file(load(book())[0], "T2")
    doc, issues = load(write(ctrl.export_line_doc()))
    assert not issues
    assert [s.key for s in doc.stations] == ["T2"] and doc.line_id == "lapa"
    plan = ctrl.preview_line_file(doc, None)
    assert plan.empty, plan.to_dict()


def test_export_of_a_station_that_never_imported(env):
    ctrl = env[2]
    ctrl.apply_line_file(load(book())[0], "T1")
    ctrl.set_tunables({"station_name": "Đổi trên màn hình"})
    doc = load(write(ctrl.export_line_doc()))[0]
    assert doc.stations[0].name == "Đổi trên màn hình"
    assert ctrl.preview_line_file(doc, None).empty


# ------------------------------------------------------------- command line ----
def test_command_line_template_check_import_export(tmp_path, capsys):
    cfg = tmp_path / "c.yaml"
    cfg.write_text("signals: {source: simulated, channel_map: {ch1: p1}}\n", encoding="utf-8")
    file, db, out = tmp_path / "line.xlsx", tmp_path / "s.db", tmp_path / "out.xlsx"
    common = ["--config", str(cfg), "--db", str(db)]
    assert cli(["template", str(file)]) == 0
    assert cli(["template", str(file)]) == 2  # never overwrites
    assert cli(["check", str(file)]) == 0
    assert cli(["import", str(file), "--station", "T1", "--preview", *common]) == 0
    repo = Repository(db)
    assert repo.list_products() == []
    repo.close()
    assert cli(["import", str(file), "--station", "T1", *common]) == 2  # no terminal and no --yes
    assert cli(["import", str(file), *common]) == 2  # no station named: shows the shared part, then asks (nobody answers)
    assert cli(["import", str(file), "--station", "T1", "--yes", *common]) == 0
    assert cli(["import", str(file), "--station", "T1", "--preview", *common]) == 3  # nothing left to change
    assert cli(["export", str(out), *common]) == 0
    assert [p["code"] for p in load(out.read_bytes())[0].products] == ["SP-001", "SP-002"]
    file.write_bytes(book(setcell("Sản phẩm", "C2", 0)))
    assert cli(["import", str(file), "--station", "T1", "--yes", *common]) == 1
    assert "dòng 2" in capsys.readouterr().out


def test_a_station_without_openpyxl_says_so_and_keeps_running(env, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "openpyxl", None)  # makes `import openpyxl` raise ImportError
    assert [i.code for i in read(b"x")[1]] == ["no_library"]
    with pytest.raises(LineFileError):
        write(sample())
    ctrl, repo = env[2], env[3]
    ctrl.start_shift(repo.list_profiles()[0], {"p1": "900"})  # counting does not need the library


def test_export_of_a_simulated_station_does_not_rewire_it_on_import(env):
    _, settings, ctrl, _, _ = env
    assert settings.signals.source == "simulated"
    doc = load(write(ctrl.export_line_doc()))[0]
    assert doc.stations[0].source == "keep"
    plan = ctrl.preview_line_file(doc)
    assert plan.empty, plan.to_dict()
    doc.stations[0].positions[0].name = "Tên mới"
    doc.stations[0].positions.pop()  # one position fewer, wiring untouched
    ctrl.apply_line_file(doc)
    assert settings.signals.source == "simulated" and settings.signals.channel_map == {"ch1": "p1"}
    assert [p.name for p in settings.positions] == ["Tên mới"]


# ------------------------------------------------ what people really type ----
def test_line_id_is_not_case_sensitive():
    doc, issues = load(book(setcell("Chuyền", "B2", "JAT1")))
    assert doc.line_id == "jat1" and not issues
    assert [e[0] for e in errors(book(setcell("Chuyền", "B2", "JAT-1")))] == ["bad_line_id"]


def test_position_ids_may_be_station_names_in_capitals():
    d = sample()
    d.stations = [d.stations[1]]
    d.stations[0].positions[0].position_id = "SA1"
    d.workers = [type(d.workers[0])("007", "Công nhân", "T2", "SA1")]
    doc, issues = load(write(d))
    assert not issues and doc.stations[0].positions[0].position_id == "sa1" and doc.workers[0].position == "sa1"


def test_a_position_nobody_can_be_picked_for_is_warned():
    d = sample()
    d.workers = [w for w in d.workers if w.station]  # only the T2 worker is left
    doc, issues = load(write(d))
    assert [(i.code, i.sheet, i.row, i.detail, i.level) for i in issues] == [
        ("station_no_worker", "Trạm", 2, "T1: p1, p2", "warning")]


def test_the_guide_has_a_rule_for_every_item_and_column():
    from tactmon.linefile import guide_vi, text_vi

    rows = guide_vi.rule_rows()  # raises KeyError when a rule is missing
    assert len(rows) == len(text_vi.LINE_FIELDS) + sum(len(c) for c in text_vi.COLUMNS.values())
    ws = load_workbook(io.BytesIO(book()))["Hướng dẫn"]
    text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
    for _, label, _, rule, _ in rows:
        assert label in text and rule in text


def test_refreshing_the_guide_keeps_the_data(tmp_path):
    def old_guide(wb):
        ws = wb["Hướng dẫn"]
        wb.remove(ws)
        wb.create_sheet("Hướng dẫn", 0)["A1"] = "bản cũ"
        wb["Công nhân"]["B2"] = "Tên đã sửa tay"
    file = tmp_path / "chuyen.xlsx"
    file.write_bytes(book(old_guide))
    before = load(file.read_bytes())[0]
    assert cli(["guide", str(file)]) == 0 and cli(["guide", str(file)]) == 0
    assert load(file.read_bytes())[0] == before
    wb = load_workbook(file)
    assert wb.sheetnames[0] == "Hướng dẫn" and wb["Hướng dẫn"]["A1"].value != "bản cũ"
    assert len(wb["Trạm"].data_validations.dataValidation) == 1  # not added twice
    assert load_workbook(tmp_path / "chuyen.backup.xlsx")["Hướng dẫn"]["A1"].value == "bản cũ"
    assert (tmp_path / "chuyen.backup2.xlsx").exists()
