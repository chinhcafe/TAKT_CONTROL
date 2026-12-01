"""Line file over HTTP: the station settings tab, the line hub, and a paired station."""

from __future__ import annotations

import pytest

from tactmon.linefile import load, write
from tactmon.linefile.sample import sample
from tactmon.service.auth import DEFAULT_PASSWORD

from test_hub import HUB, PROFILE, admin_token, lan  # noqa: F401  (lan is a fixture)

BIN = {"Content-Type": "application/octet-stream"}


def station_admin(client) -> dict:
    token = client.post("/api/v1/admin/login", json={"password": DEFAULT_PASSWORD}).json()["token"]
    client.post("/api/v1/admin/password", headers={"X-Admin-Token": token},
                json={"old": DEFAULT_PASSWORD, "new": "station-pass-1"})
    return {"X-Admin-Token": token, **BIN}


def test_station_endpoints_need_the_admin_password(lan):
    data = write(sample())
    for url in ("/api/v1/admin/linefile/preview", "/api/v1/admin/linefile/apply?digest=x"):
        assert lan.client.post(url, content=data, headers=BIN).status_code == 401
    for url in ("/api/v1/admin/linefile/export", "/api/v1/admin/linefile/template"):
        assert lan.client.get(url).status_code == 401


def test_station_preview_apply_export(lan):
    head = station_admin(lan.client)
    data = write(sample())
    base = "/api/v1/admin/linefile"
    first = lan.client.post(f"{base}/preview", content=data, headers=head).json()
    assert first["plan"]["deferred"] and [s["key"] for s in first["stations"]] == ["T1", "T2"]
    plan = lan.client.post(f"{base}/preview?station=T1", content=data, headers=head).json()["plan"]
    assert not plan["empty"]
    stale = lan.client.post(f"{base}/apply?station=T1&digest=0000", content=data, headers=head)
    assert stale.status_code == 409 and stale.json()["error"] == "line_file_changed"
    done = lan.client.post(f"{base}/apply?station=T1&digest={plan['digest']}", content=data, headers=head)
    assert done.status_code == 200, done.text
    assert lan.settings.station_name == "Trạm 1" and len(lan.settings.positions) == 2
    out = lan.client.get(f"{base}/export", headers=head)
    assert load(out.content)[0].stations[0].name == "Trạm 1"
    assert load(lan.client.get(f"{base}/template", headers=head).content)[0].line_id == "lapa"


def test_station_reports_file_errors_with_their_place(lan):
    head = station_admin(lan.client)
    d = sample()
    d.products[0]["target_tact_s"] = -1
    r = lan.client.post("/api/v1/admin/linefile/preview", content=write(d), headers=head)
    assert r.status_code == 422 and r.json()["error"] == "line_file_invalid"
    assert {"sheet": "Sản phẩm", "row": 2, "code": "out_of_range"}.items() <= r.json()["issues"][0].items()
    bad = lan.client.post("/api/v1/admin/linefile/preview", content=b"nope", headers=head)
    assert bad.json()["issues"][0]["code"] == "not_xlsx"


# ------------------------------------------------------------------- the hub --
def hub_headers(lan) -> dict:
    admin_token(lan)
    token = lan.client.post("/api/v1/hub/login", json={"username": "admin", "password": "hub-admin-1"}).json()["token"]
    return {"X-Hub-Token": token, **BIN}


def import_at_hub(lan, head, data, url):
    preview = lan.client.post(f"{url}/preview", content=data, headers=head)
    assert preview.status_code == 200, preview.text
    done = lan.client.post(f"{url}/apply?digest={preview.json()['plan']['digest']}", content=data, headers=head)
    assert done.status_code == 200, done.text
    return preview.json()


def test_hub_creates_a_line_from_the_file_and_keeps_only_the_shared_part(lan):
    head = hub_headers(lan)
    seen = import_at_hub(lan, head, write(sample()), "/api/v1/hub/linefile")
    assert seen["creates_line"] and seen["line_id"] == "lapa"
    assert {n["code"] for n in seen["plan"]["notices"]} == {"hub_station_part"}
    line = lan.store.get_line("lapa")
    assert line["name"] == "Dây chuyền lắp ráp A" and line["mode"] == "flow"
    assert [p["code"] for p in line["config"]["products"]] == ["SP-001", "SP-002"]
    assert [w["code"] for w in line["config"]["workers"]] == ["001", "002"]  # 003 belongs to T2 p1
    again = lan.client.post("/api/v1/hub/lines/lapa/linefile/preview", content=write(sample()), headers=head).json()
    assert again["plan"]["empty"]
    out = lan.client.get("/api/v1/hub/lines/lapa/linefile/export", headers=head)
    exported = lan.client.post("/api/v1/hub/lines/lapa/linefile/preview", content=out.content, headers=head).json()
    assert exported["plan"]["empty"], exported


def test_hub_warns_when_the_file_names_another_line(lan):
    head = hub_headers(lan)
    seen = lan.client.post("/api/v1/hub/lines/lap_b/linefile/preview", content=write(sample()), headers=head).json()
    assert seen["plan"]["notices"][0]["code"] == "line_id_differs"


def test_hub_refuses_to_drop_the_running_product_and_changes_nothing(lan):
    head = hub_headers(lan)
    import_at_hub(lan, head, write(sample()), "/api/v1/hub/linefile")
    lan.store.update_line("lapa", current_product="SP-002")
    d = sample()
    d.line_name, d.products = "Tên mới", d.products[:1]
    r = lan.client.post("/api/v1/hub/lines/lapa/linefile/preview", content=write(d), headers=head)
    assert r.status_code == 422 and r.json()["issues"][0]["code"] == "current_product_removed"
    assert lan.store.get_line("lapa")["name"] == "Dây chuyền lắp ráp A"


def test_a_leader_cannot_import_into_another_line_or_create_one(lan):
    lan.store.create_user("to_truong", "leader-pass-1", "leader", lines=["lap_a"], must_change=False)
    token = lan.client.post("/api/v1/hub/login", json={"username": "to_truong", "password": "leader-pass-1"}).json()["token"]
    head = {"X-Hub-Token": token, **BIN}
    data = write(sample())
    assert lan.client.post("/api/v1/hub/lines/lap_a/linefile/preview", content=data, headers=head).status_code == 200
    assert lan.client.post("/api/v1/hub/lines/lap_b/linefile/preview", content=data, headers=head).status_code == 403
    assert lan.client.post("/api/v1/hub/linefile/preview", content=data, headers=head).status_code == 403
    assert lan.client.post("/api/v1/hub/linefile/preview", content=data, headers=BIN).status_code == 401


def test_paired_station_gets_the_line_from_the_hub_and_only_its_own_part_from_the_file(lan):
    head = hub_headers(lan)
    data = write(sample())
    import_at_hub(lan, head, data, "/api/v1/hub/linefile")
    st = lan.station("st2", "Chưa đặt tên")
    st.sync.pair(HUB, lan.store.create_pairing("lapa", 2)["code"])
    st.sync.run_once()
    assert [p.code for p in st.repo.list_products()] == ["SP-001", "SP-002"]

    doc = load(data)[0]
    doc.products = [{"code": "LOCAL", "name": "Không được nạp ở trạm", "target_tact_s": 9}]
    plan = st.ctrl.preview_line_file(doc, "T2")
    assert {c.section for c in plan.changes} <= {"station", "positions", "workers"}
    assert "skipped_line_managed" in {n.code for n in plan.notices}
    st.ctrl.apply_line_file(doc, "T2", plan.digest)
    assert [p.code for p in st.repo.list_products()] == ["SP-001", "SP-002"]  # the hub's catalogue is untouched
    assert st.settings.station_name == "Trạm 2" and st.settings.line_name == "Dây chuyền lắp ráp A"
    assert [w["code"] for w in st.repo.list_workers("p1")] == ["001", "002", "003"]
    st.sync.run_once()
    assert [w["code"] for w in st.repo.list_workers("p1")] == ["001", "002", "003"]
    # export of the paired station imports back without changes
    assert st.ctrl.preview_line_file(load(write(st.ctrl.export_line_doc()))[0]).empty
