"""Holds via the controller, summary/CSV, encouragement, auth, tunables, migration."""

from __future__ import annotations

import csv
import random
import sqlite3
from datetime import time
from pathlib import Path

import pytest

from tactmon.config import ConfigError
from tactmon.core.clock import FakeClock
from tactmon.core.encourage import load_messages, pick_message
from tactmon.core.limits import CycleLimits
from tactmon.core.models import HoldReasonRequired, ProductSpec, ShiftProfile
from tactmon.service.auth import (
    DEFAULT_PASSWORD,
    AdminAuth,
    InvalidPassword,
    Locked,
    PasswordChangeRequired,
    TokenInvalid,
    WeakPassword,
    verify_password,
)
from tactmon.service.controller import SettingsLocked, StationController, UnknownHoldReason
from tactmon.signals import SimulatedSource
from tactmon.storage.repository import Repository
from tactmon.storage.schema import MIGRATIONS

from conftest import local, win
from test_controller import PROFILE, boot, make_settings, pos


@pytest.fixture
def env(tmp_path):
    clock = FakeClock(local(8, 0))
    settings = make_settings(tmp_path)
    ctrl, src, repo = boot(settings, clock)
    repo.upsert_product(ProductSpec("A", "Sản phẩm A", 30), clock.now().utc)
    yield clock, settings, ctrl, src, repo
    repo.close()


# ------------------------------------------------------------------- hold ---
def test_hold_flow_requires_cause_and_is_persisted(env):
    clock, _, ctrl, src, repo = env
    sid = ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(20)
    ctrl.start_hold("p1")
    assert pos(ctrl.snapshot(), "p1")["state"] == "hold"
    clock.advance(90)
    for reason, note, exc in [("", "", HoldReasonRequired), ("  ", "", HoldReasonRequired),
                              ("nonsense", "", UnknownHoldReason), ("other", "", HoldReasonRequired)]:
        with pytest.raises(exc):
            ctrl.end_hold("p1", reason, note)
    assert pos(ctrl.snapshot(), "p1")["state"] == "hold"  # all refused: still on hold
    ctrl.end_hold("p1", "other", "belt snapped")
    p = pos(ctrl.snapshot(), "p1")
    assert p["state"] == "running" and p["downtime_s"] == 90 and p["operating_s"] == 20
    rows = repo.list_holds(sid)
    assert [(r["reason"], r["note"], r["effective_s"]) for r in rows] == [("other", "belt snapped", 90)]


def test_hold_open_at_crash_is_recovered(env):
    clock, settings, ctrl, src, repo = env
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    ctrl.start_hold("p1")
    clock.advance(50)
    ctrl.heartbeat()
    repo.close()
    new = FakeClock(clock.now().utc, start_mono=2.0)
    repo2 = Repository(settings.db_path)
    ctrl2 = StationController(settings, repo2, new)
    ctrl2.resume_shift()
    new.advance(10)
    p = pos(ctrl2.snapshot(), "p1")
    assert p["state"] == "hold" and p["hold_elapsed_s"] == pytest.approx(60)
    ctrl2.end_hold("p1", "equipment_failure")
    assert repo2.list_holds(ctrl2.snapshot()["shift"]["shift_id"])[0]["effective_s"] == pytest.approx(60)
    repo2.close()


# ---------------------------------------------------------------- summary ---
def run_scenario(env):
    clock, settings, ctrl, src, repo = env
    sid = ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    for dt in (30, 28, 75):
        clock.advance(dt)
        src.trigger("ch1")
    clock.advance(3)
    src.trigger("ch1")  # noise: 3 s < floor 9 s
    clock.advance(27)
    src.trigger("ch1")  # real: 30 s after the true boundary
    clock.advance(10)
    ctrl.start_hold("p1")
    clock.advance(40)
    ctrl.end_hold("p1", "equipment_failure")
    clock.advance(5)
    return sid, ctrl.end_shift()


def test_summary_numbers_are_recomputed_from_the_log(env):
    sid, ended = run_scenario(env)
    _, _, ctrl, _, _ = env
    s = ctrl.shift_summary(sid)
    p = s["positions"][0]
    assert (p["actual_qty"], p["target_qty"], p["qty_diff"]) == (4, 5, -1)  # floor(178 / 30)
    assert p["worker_cycle_s"] == pytest.approx((30 + 28 + 30) / 3)  # the 75 s stall is removed
    assert p["avg_tact_all_s"] == pytest.approx((30 + 28 + 75 + 30) / 4)
    assert (p["fastest_s"], p["slowest_s"]) == (28, 30)
    assert p["pct_on_tact"] == pytest.approx(75.0)
    assert p["abnormal_count"] == 1 and p["noise_count"] == 1
    assert p["operating_s"] == pytest.approx(178) and p["downtime_s"] == pytest.approx(40)
    assert p["late_s"] == pytest.approx(45)  # only the 75 s cycle overshoots (by 45 s)
    assert p["holds_by_reason"] == {"equipment_failure": {"count": 1, "seconds": pytest.approx(40)}}
    assert p["products"][0]["actual_qty"] == 4 and p["products"][0]["target_qty"] == 5
    assert p["ignored"] == {"too_short": 1}
    assert s["message"]["level"] in {"keep_going", "encourage", "fair"} and s["message"]["text"]
    assert s["totals"]["qty_diff"] == -1


def test_csv_is_auto_exported_at_end_of_shift(env):
    sid, ended = run_scenario(env)
    files = [Path(f) for f in ended["files"]]
    assert len(files) == 2 and all(f.exists() for f in files)
    cycles = next(f for f in files if f.name.endswith("_cycles.csv"))
    summary = next(f for f in files if f.name.endswith("_summary.csv"))
    rows = list(csv.DictReader(cycles.open(encoding="utf-8-sig")))
    assert [r["kind"] for r in rows] == ["normal"] * 3 + ["ignored", "normal"]
    assert rows[2]["flag"] == "long" and rows[3]["reason"] == "too_short"
    text = summary.read_text(encoding="utf-8-sig")
    assert "p1,P1,,,4,5,-1" in text and "equipment_failure" in text


# ------------------------------------------------------------ encouragement --
def test_encouragement_levels_follow_the_rules():
    msgs = load_messages(Path(__file__).parent.parent / "config" / "messages.json")
    assert len(msgs["levels"]) == 5 and all(len(lv["messages"]) >= 3 for lv in msgs["levels"])
    rng = random.Random(1)
    cases = [(1.1, 90, "excellent"), (1.0, 70, "good"), (0.9, 50, "fair"), (0.75, 10, "keep_going"),
             (0.5, 0, "encourage"), (None, None, "excellent"), (1.2, 30, "keep_going")]
    for ratio, ok, level in cases:
        got = pick_message(msgs, ratio, ok, rng)
        assert got["level"] == level, (ratio, ok)
        assert got["text"] in next(lv for lv in msgs["levels"] if lv["key"] == level)["messages"]


def test_missing_messages_file_falls_back(tmp_path):
    msgs = load_messages(tmp_path / "nope.json")
    assert pick_message(msgs, 0.1, 0)["text"]


# ------------------------------------------------------------------- auth ---
def test_auth_first_run_forces_password_change_and_stores_only_a_hash(env):
    clock, settings, ctrl, _, repo = env
    auth = AdminAuth(repo, clock, settings)
    stored = repo.get_meta("admin_password_hash")
    assert stored.startswith("scrypt$") and DEFAULT_PASSWORD not in stored
    r = auth.login(DEFAULT_PASSWORD)
    assert r["must_change"] is True
    with pytest.raises(PasswordChangeRequired):
        auth.check(r["token"])  # every admin call is refused until the default is replaced
    auth.check(r["token"], allow_change_only=True)
    for weak in ("abc", DEFAULT_PASSWORD):
        with pytest.raises(WeakPassword):
            auth.change_password(r["token"], DEFAULT_PASSWORD, weak)
    auth.change_password(r["token"], DEFAULT_PASSWORD, "s3cret-pass")
    auth.check(r["token"])  # now fully unlocked
    assert not auth.must_change and verify_password("s3cret-pass", repo.get_meta("admin_password_hash"))
    with pytest.raises(InvalidPassword):
        auth.login(DEFAULT_PASSWORD)


def test_auth_locks_for_30s_after_5_failures(env):
    clock, settings, _, _, repo = env
    auth = AdminAuth(repo, clock, settings)
    left = []
    for _ in range(4):
        with pytest.raises(InvalidPassword) as e:
            auth.login("wrong")
        left.append(e.value.attempts_left)
    assert left == [4, 3, 2, 1]
    with pytest.raises(Locked):
        auth.login("wrong")  # 5th failure triggers the lock
    with pytest.raises(Locked):
        auth.login(DEFAULT_PASSWORD)  # even the right password is refused while locked
    clock.advance(31)
    assert auth.login(DEFAULT_PASSWORD)["token"]


def test_auth_token_expires_after_idle_and_is_refreshed_by_use(env):
    clock, settings, _, _, repo = env
    auth = AdminAuth(repo, clock, settings)
    tok = auth.login(DEFAULT_PASSWORD)["token"]
    clock.advance(100)
    auth.check(tok, allow_change_only=True)  # used within 120 s: timer restarts
    clock.advance(100)
    auth.check(tok, allow_change_only=True)
    clock.advance(121)
    with pytest.raises(TokenInvalid):
        auth.check(tok, allow_change_only=True)
    with pytest.raises(TokenInvalid):
        auth.check(None)
    auth.logout(tok)


# --------------------------------------------------------------- tunables ---
def test_tunables_persist_validate_and_apply_live(env):
    clock, settings, ctrl, src, repo = env
    ctrl.start_shift(PROFILE)
    ctrl.start_position("p1", "A")
    clock.advance(30)
    src.trigger("ch1")
    clock.advance(5)
    src.trigger("ch1")  # 5 s < default floor 9 s -> noise
    assert pos(ctrl.snapshot(), "p1")["noise_count"] == 1

    ctrl.set_tunables({"limits": {"floor_pct": 10}, "chart_points": 120})  # floor now 3 s
    clock.advance(5)
    src.trigger("ch1")  # 10 s since the boundary, 5 s... real cycle accepted
    assert pos(ctrl.snapshot(), "p1")["floor_s"] == pytest.approx(3.0)

    with pytest.raises(ConfigError):
        ctrl.set_tunables({"limits": {"floor_pct": 500}})
    with pytest.raises(ConfigError):
        ctrl.set_tunables({"bogus": 1})
    assert settings.limits.floor_pct == 10  # refused edits change nothing
    with pytest.raises(SettingsLocked):
        ctrl.set_tunables({"positions": [{"id": "p1", "name": "X"}]})

    ctrl.end_shift()
    ctrl.set_tunables({"positions": [{"id": "p1", "name": "Trạm lắp ráp", "debounce_s": 0.5},
                                     {"id": "p2", "name": "Trạm kiểm"}]})
    repo.close()

    # a restart reloads the manager's edits on top of the defaults
    s2 = make_settings(Path(settings.db_path).parent)
    repo2 = Repository(s2.db_path)
    c2 = StationController(s2, repo2, FakeClock(local(9, 0)))
    assert s2.limits.floor_pct == 10 and s2.chart_points == 120
    assert [p.name for p in s2.positions] == ["Trạm lắp ráp", "Trạm kiểm"]
    assert c2.public_config()["limits"]["floor_pct"] == 10
    repo2.close()


def test_profile_suggestion_by_current_time_including_midnight(env):
    clock, _, ctrl, _, repo = env
    repo.save_profile(ShiftProfile("Sáng", (win("12:00", "12:30"),), time(6, 0), time(14, 0)))
    repo.save_profile(ShiftProfile("Đêm", (), time(22, 0), time(6, 0)))
    names = {p.profile_id: p.name for p in repo.list_profiles()}
    assert names[ctrl.suggest_profile_id()] == "Sáng"  # 08:00
    clock.advance(16 * 3600)  # 00:00 next day
    assert names[ctrl.suggest_profile_id()] == "Đêm"
    clock.advance(8 * 3600)  # 08:00 again... after the night window
    assert names[ctrl.suggest_profile_id()] == "Sáng"


# -------------------------------------------------------------- migration ---
def test_migration_from_v1_keeps_data_and_adds_new_tables(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for stmt in MIGRATIONS[1].split(";"):
        if stmt.strip():
            db.execute(stmt)
    db.execute("INSERT INTO schema_version VALUES (1)")
    db.execute("INSERT INTO products(code, name, target_tact_s, updated_utc) VALUES ('A','A',30,'x')")
    db.commit()
    db.close()
    repo = Repository(path)
    assert repo.get_product("A").target_tact_s == 30
    cols = {r["name"] for r in repo._db.execute("PRAGMA table_info(events)")}
    assert "flag" in cols
    repo.set_setting("k", {"v": 1}, FakeClock(local(8)).now().utc)
    assert repo.get_setting("k") == {"v": 1}
    repo.close()
