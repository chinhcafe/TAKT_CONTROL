"""Whole-stack randomized run on a fake clock: engine, SQLite and summary must agree with each other."""

from __future__ import annotations

import random
from datetime import timedelta

import pytest

from tactmon.config import Settings
from tactmon.core.breaks import to_local_naive
from tactmon.core.clock import FakeClock, parse_iso
from tactmon.core.models import PositionConfig
from tactmon.devsim import RandomSignalSimulator, SimProfile, demo_profiles, seed_demo_data
from tactmon.service.controller import StationController
from tactmon.signals import SimulatedSource
from tactmon.storage.repository import Repository

from conftest import TZ, local


def run_shift(tmp_path, seed: int, hours: float = 8.0, profile: SimProfile | None = None):
    clock = FakeClock(local(6, 0))
    s = Settings()
    s.db_path = str(tmp_path / f"sim{seed}.db")
    s.exports_dir = str(tmp_path / "exports")
    s.require_worker = False
    s.positions = [PositionConfig("p1", "Vị trí 1"), PositionConfig("p2", "Vị trí 2")]
    s.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    repo = Repository(s.db_path)
    ctrl = StationController(s, repo, clock, rng=random.Random(seed))
    src = SimulatedSource(clock)
    src.start(ctrl.handle_signal)
    seed_demo_data(ctrl)
    sim = RandomSignalSimulator(ctrl, src, clock, random.Random(seed), profile)
    ctrl.start_shift(demo_profiles()[0])  # Ca sáng: breaks 09:00-09:15 and 11:30-12:00
    sim.run_virtual(clock, hours * 3600)
    before = {p["position_id"]: p for p in ctrl.snapshot()["positions"]}
    started = ctrl.snapshot()["shift"]["started_utc"]
    ended = ctrl.end_shift()
    return clock, ctrl, repo, sim, before, ended, started


@pytest.fixture(scope="module")
def shift(tmp_path_factory):
    clock, ctrl, repo, sim, before, ended, started = run_shift(tmp_path_factory.mktemp("sim"), seed=7)
    yield clock, ctrl, repo, sim, before, ended, started
    repo.close()


def test_simulated_shift_exercises_every_path(shift):
    _, _, repo, sim, _, _, _ = shift
    assert sim.stats["signals"] > 500 and sim.stats["noise_fired"] > 20
    assert sim.stats["holds"] >= 3 and sim.stats["stalls"] >= 5 and sim.stats["changeovers"] >= 2
    reasons = {e["reason"] for e in repo._db.execute("SELECT reason FROM events WHERE kind='ignored'")}
    assert {"too_short", "debounce"} <= reasons


def test_engine_numbers_equal_numbers_recomputed_from_the_log(shift):
    _, ctrl, _, _, before, ended, _ = shift
    summary = ctrl.shift_summary(ended["shift_id"])
    for p in summary["positions"]:
        live = before[p["position_id"]]
        assert p["actual_qty"] == live["actual_qty"]
        assert p["target_qty"] == live["target_qty"]
        assert p["operating_s"] == pytest.approx(live["operating_s"], abs=1e-6)
        assert p["downtime_s"] == pytest.approx(live["downtime_s"], abs=1e-6)
        assert p["noise_count"] == live["noise_count"]
        assert p["abnormal_count"] == live["abnormal_count"]


def test_time_buckets_add_up_to_the_shift_minus_planned_breaks(shift):
    clock, ctrl, repo, _, _, ended, started = shift
    summary = ctrl.shift_summary(ended["shift_id"])
    t0, t1 = parse_iso(started), parse_iso(summary["ended_utc"])
    sched = demo_profiles()[0].schedule()
    wall = (t1 - t0).total_seconds()
    brk = sched.overlap_seconds(to_local_naive(t0, TZ), to_local_naive(t1, TZ))
    assert brk == pytest.approx(45 * 60)  # both break windows fell inside the 8 h shift
    for p in summary["positions"]:
        total = p["operating_s"] + p["downtime_s"] + p["changeover_s"] + p["idle_s"]
        assert total == pytest.approx(wall - brk, abs=1e-6), p["position_id"]


def test_noise_never_inflates_the_count_beyond_one_artifact_per_run(shift):
    _, ctrl, repo, _, _, ended, _ = shift
    s = ctrl.shift_summary(ended["shift_id"])
    for p in s["positions"]:
        runs = len(p["products"]) and sum(pr["runs"] for pr in p["products"])
        shorts = repo._db.execute(
            "SELECT COUNT(*) c FROM events WHERE kind='normal' AND flag='short' AND position_id=?",
            (p["position_id"],),
        ).fetchone()["c"]
        assert shorts <= runs  # only a run's first cycle may be accepted below the floor
        assert p["noise_count"] > 0


def test_worker_cycle_is_close_to_the_simulated_mean_despite_stalls(shift):
    _, ctrl, _, _, _, ended, _ = shift
    for p in ctrl.shift_summary(ended["shift_id"])["positions"]:
        assert p["abnormal_count"] >= 1
        assert p["worker_cycle_s"] is not None and p["avg_target_tact_s"] is not None
        assert abs(p["worker_cycle_s"] / p["avg_target_tact_s"] - 0.97) < 0.05
        assert p["avg_tact_all_s"] > p["worker_cycle_s"]  # stalls pull the raw mean up, the worker cycle ignores them


def test_same_seed_same_shift(tmp_path):
    a = run_shift(tmp_path / "a", 3, hours=2)
    b = run_shift(tmp_path / "b", 3, hours=2)
    sa = a[1].shift_summary(a[5]["shift_id"])["positions"]
    sb = b[1].shift_summary(b[5]["shift_id"])["positions"]
    key = lambda ps: [(p["actual_qty"], p["noise_count"], round(p["operating_s"], 3)) for p in ps]
    assert key(sa) == key(sb)
    a[2].close()
    b[2].close()
