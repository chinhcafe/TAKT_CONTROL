"""Admin password set/reset from the machine (tactmon.admin_tool) for the station and for the line hub."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tactmon import admin_tool
from tactmon.config import Settings
from tactmon.core.clock import FakeClock
from tactmon.hub.store import HubStore
from tactmon.service.auth import (
    DEFAULT_PASSWORD,
    AdminAuth,
    InvalidPassword,
    WeakPassword,
    reset_station_password,
    set_station_password,
    verify_password,
)
from tactmon.storage.repository import Repository

CONFIG = Path(__file__).resolve().parents[1] / "config" / "demo.yaml"
TZ = timezone(timedelta(hours=7))


@pytest.fixture
def repo(tmp_path):
    clock = FakeClock(datetime(2026, 3, 2, 8, 0, tzinfo=TZ))
    r = Repository(str(tmp_path / "t.db"))
    AdminAuth(r, clock, Settings())  # first run: admin / must change
    yield r
    r.close()


def test_first_run_password_is_the_default_and_must_change(repo):
    assert verify_password(DEFAULT_PASSWORD, repo.get_meta("admin_password_hash"))
    assert repo.get_meta("admin_must_change") == "1"


def test_set_needs_the_current_password(repo):
    with pytest.raises(InvalidPassword):
        set_station_password(repo, "sai-hoan-toan", "matkhau-moi-1")
    assert verify_password(DEFAULT_PASSWORD, repo.get_meta("admin_password_hash"))


def test_set_rejects_weak_and_default_new_passwords(repo):
    with pytest.raises(WeakPassword):
        set_station_password(repo, DEFAULT_PASSWORD, "abc")
    with pytest.raises(WeakPassword):
        set_station_password(repo, DEFAULT_PASSWORD, DEFAULT_PASSWORD)


def test_set_stores_only_a_hash_and_clears_must_change(repo):
    set_station_password(repo, DEFAULT_PASSWORD, "matkhau-moi-1")
    stored = repo.get_meta("admin_password_hash")
    assert verify_password("matkhau-moi-1", stored) and "matkhau-moi-1" not in stored
    assert repo.get_meta("admin_must_change") == "0"


def test_reset_brings_back_default_and_forces_change(repo):
    set_station_password(repo, DEFAULT_PASSWORD, "matkhau-moi-1")
    reset_station_password(repo)
    assert verify_password(DEFAULT_PASSWORD, repo.get_meta("admin_password_hash"))
    assert repo.get_meta("admin_must_change") == "1"


def test_cli_set_and_reset_on_a_station_database(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "cli.db")
    Repository(db).close()  # migrations only; the admin row is created by the first AdminAuth
    clock = FakeClock(datetime(2026, 3, 2, 8, 0, tzinfo=TZ))
    r = Repository(db)
    AdminAuth(r, clock, Settings())
    r.close()

    answers = iter([DEFAULT_PASSWORD, "matkhau-moi-1", "matkhau-moi-1"])
    monkeypatch.setattr(admin_tool.getpass, "getpass", lambda prompt="": next(answers))
    assert admin_tool.main(["set", "--config", str(CONFIG), "--db", db]) == 0
    assert "Đã đổi" in capsys.readouterr().out

    assert admin_tool.main(["reset", "--config", str(CONFIG), "--db", db]) == 0
    r = Repository(db)
    assert verify_password(DEFAULT_PASSWORD, r.get_meta("admin_password_hash"))
    assert r.get_meta("admin_must_change") == "1"
    r.close()


def test_cli_set_refuses_mismatched_confirmation(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "cli2.db")
    r = Repository(db)
    AdminAuth(r, FakeClock(datetime(2026, 3, 2, 8, 0, tzinfo=TZ)), Settings())
    r.close()
    answers = iter([DEFAULT_PASSWORD, "matkhau-moi-1", "khac-di-2"])
    monkeypatch.setattr(admin_tool.getpass, "getpass", lambda prompt="": next(answers))
    assert admin_tool.main(["set", "--config", str(CONFIG), "--db", db]) == 1
    assert "Chưa đổi gì" in capsys.readouterr().out


@pytest.fixture
def hub(tmp_path):
    clock = FakeClock(datetime(2026, 3, 2, 8, 0, tzinfo=TZ))
    r = Repository(str(tmp_path / "hub.db"))
    store = HubStore(r, clock)
    store.ensure_default_admin()
    yield store
    store.close()
    r.close()


def test_hub_set_needs_current_password_and_keeps_leaders(hub):
    hub.create_user("leader1", "leader-pass-1", "leader", lines=[])
    with pytest.raises(InvalidPassword):
        admin_tool.set_hub_password(hub, "sai-hoan-toan", "matkhau-moi-1")
    admin_tool.set_hub_password(hub, DEFAULT_PASSWORD, "matkhau-moi-1")
    assert verify_password("matkhau-moi-1", hub.get_user("admin")["password_hash"])
    assert hub.get_user("admin")["must_change"] == 0
    assert verify_password("leader-pass-1", hub.get_user("leader1")["password_hash"])


def test_hub_reset_restores_admin_default_and_keeps_leaders(hub):
    hub.create_user("leader1", "leader-pass-1", "leader", lines=[])
    admin_tool.set_hub_password(hub, DEFAULT_PASSWORD, "matkhau-moi-1")
    admin_tool.reset_hub_password(hub)
    admin = hub.get_user("admin")
    assert verify_password(DEFAULT_PASSWORD, admin["password_hash"]) and admin["must_change"] == 1
    assert verify_password("leader-pass-1", hub.get_user("leader1")["password_hash"])
