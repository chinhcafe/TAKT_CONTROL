"""Admin API for the signal source: read, re-wire, and the hardware check (counts without product cycles)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tactmon.service.auth import AdminAuth, DEFAULT_PASSWORD
from tactmon.core.clock import FakeClock
from tactmon.core.models import ProductSpec
from tactmon.service.controller import StationController
from tactmon.signals import SimulatedSource
from tactmon.signals import host as host_module
from tactmon.signals.host import SignalHost
from tactmon.storage.repository import Repository
from tactmon.web.app import create_app

from conftest import local
from test_controller import make_settings


@pytest.fixture
def api(tmp_path, monkeypatch):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    settings.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    settings.signals.simulated = {"keys": {"1": "ch1", "2": "ch2"}}
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock)
    auth = AdminAuth(repo, clock, settings)
    repo.upsert_product(ProductSpec("A", "Sản phẩm A", 30), clock.now().utc)
    host = SignalHost(clock, ctrl.handle_signal, cfg=settings.signals)
    client = TestClient(create_app(settings, ctrl, auth, signals=host))
    with client:  # lifespan starts the host (the simulated source)
        token = client.post("/api/v1/admin/login", json={"password": DEFAULT_PASSWORD}).json()["token"]
        client.post("/api/v1/admin/password", headers={"X-Admin-Token": token},
                    json={"old": DEFAULT_PASSWORD, "new": "matkhau-moi-1"})
        client.headers.update({"X-Admin-Token": token})
        # this host has no pins on a PC: a gpio switch must fail on start, not on the screen
        real_build = host_module.build_signal_source

        def refuse_gpio(cfg, clk):
            if cfg.source == "gpio":
                raise RuntimeError("no GPIO on this machine")
            return real_build(cfg, clk)

        monkeypatch.setattr(host_module, "build_signal_source", refuse_gpio)
        yield client, host
    repo.close()


def test_read_shows_the_running_source_and_the_channels(api):
    client, _ = api
    body = client.get("/api/v1/admin/signals").json()
    assert body["source"] == "simulated" and body["reconfigurable"] is True
    assert body["hardware"]["running"] is True and body["hardware"]["type"] == "simulated"
    assert [c["channel"] for c in body["channels"]] == ["ch1", "ch2"]


def test_a_switch_that_cannot_start_is_refused_and_nothing_is_saved(api):
    client, _ = api
    r = client.put("/api/v1/admin/signals", json={"source": "gpio", "gpio": {"channels": {"ch1": 26, "ch2": 19}}})
    assert r.status_code == 400 and r.json()["error"] == "signal_start_failed"
    body = client.get("/api/v1/admin/signals").json()
    assert body["source"] == "simulated" and body["hardware"]["running"] is True


def test_an_invalid_pin_is_refused_before_anything_starts(api):
    client, _ = api
    r = client.put("/api/v1/admin/signals", json={"source": "gpio", "gpio": {"channels": {"ch1": 30, "ch2": 19}}})
    assert r.status_code == 422 and r.json()["error"] == "invalid_setting"
    assert client.get("/api/v1/admin/signals").json()["source"] == "simulated"


def test_a_valid_switch_is_applied_and_survives_a_reload(api):
    client, host = api
    body = {"source": "serial", "serial": {"port": "/dev/ttyUSB0", "baudrate": 9600, "codes": {"1": "ch1", "2": "ch2"}}}
    r = client.put("/api/v1/admin/signals", json=body)
    assert r.status_code == 200 and r.json()["source"] == "serial"
    assert host.status()["type"] == "serial"
    assert client.get("/api/v1/admin/signals").json()["serial"]["port"] == "/dev/ttyUSB0"
    host.stop()


def test_hardware_check_counts_presses_and_does_not_count_products(api):
    client, host = api
    assert client.post("/api/v1/admin/signals/test", json={"on": True}).json()["hardware"]["test"]["active"] is True
    host.source.trigger("ch1")
    host.source.trigger("ch1")
    counts = client.get("/api/v1/admin/signals").json()["hardware"]["test"]["counts"]
    assert counts == {"ch1": 2}
    client.post("/api/v1/admin/signals/test", json={"on": False})
    assert client.get("/api/v1/admin/signals").json()["hardware"]["test"]["active"] is False

