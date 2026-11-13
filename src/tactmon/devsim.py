"""Random worker simulator (dev / demo only).

Plays the role of the worker + the sensors against a StationController so the whole stack can be
exercised without hardware. It runs in *effective* time: it polls the engine snapshot and fires a
signal when the cycle clock reaches the cycle length it drew for the current product, so planned
breaks and holds pause it exactly like a real worker.

Randomness (all configurable in SimProfile):
  * cycle length ~ Normal(mean_pct * tact, sd_pct * tact)
  * stall: occasionally a cycle takes 2.1-3.0x tact (an undeclared wait -> abnormal 'long' cycle)
  * noise: after a real signal, 1-4 spurious signals (contact bounce <1 s, or chatter 1-8 s later)
  * hold: occasionally the worker pauses (equipment failure ...) for 15-150 s, then ends it with a cause
  * product change: after ~40 cycles Stop -> changeover (60-150 s) -> Start another product

Two drivers share the same logic:
  * run_virtual(): steps a FakeClock - a whole 8-hour shift in about a second (tests, report)
  * start()/stop(): background thread on a real or ScaledClock (live demo behind the web UI)
"""

from __future__ import annotations

import logging
import random
import threading
from dataclasses import dataclass, field
from datetime import time

from .core.breaks import BreakWindow
from .core.clock import Clock, FakeClock
from .core.models import ProductSpec, ShiftProfile
from .service.controller import StationController
from .signals.simulated import SimulatedSource

log = logging.getLogger(__name__)

DEMO_PRODUCTS = (
    ProductSpec("SP-A", "Bộ van điều áp A", 30.0),
    ProductSpec("SP-B", "Cụm cảm biến B", 45.0),
    ProductSpec("SP-C", "Giá đỡ động cơ C", 20.0),
)


def demo_profiles() -> list[ShiftProfile]:
    return [
        ShiftProfile("Ca sáng", (BreakWindow(time(9, 0), time(9, 15)), BreakWindow(time(11, 30), time(12, 0))),
                     time(6, 0), time(14, 0)),
        ShiftProfile("Ca chiều", (BreakWindow(time(17, 30), time(18, 0)), BreakWindow(time(20, 0), time(20, 10))),
                     time(14, 0), time(22, 0)),
        ShiftProfile("Ca đêm", (BreakWindow(time(23, 30), time(0, 15)), BreakWindow(time(3, 0), time(3, 20))),
                     time(22, 0), time(6, 0)),
    ]


DEMO_WORKERS = (
    ("NV001", "Nguyễn Văn An"),
    ("NV002", "Trần Thị Bình"),
    ("NV003", "Lê Quốc Cường"),
    ("NV004", "Phạm Thị Dung"),
)


def seed_demo_data(controller: StationController) -> None:
    """Insert demo products, profiles and worker rosters into an empty database (dev mode only)."""
    repo, now = controller.repo, controller.clock.now().utc
    if not repo.list_workers():
        for i, pc in enumerate(controller.settings.positions):
            for code, name in DEMO_WORKERS[i * 2: i * 2 + 2] or DEMO_WORKERS[:2]:  # two people per position
                repo.add_worker(pc.position_id, code, name, now)
    if not repo.list_products():
        for p in DEMO_PRODUCTS:
            repo.upsert_product(p, now)
    if not repo.list_profiles():
        for prof in demo_profiles():
            repo.save_profile(prof)


@dataclass
class SimProfile:
    mean_pct: float = 0.97  # average cycle as a fraction of target tact
    sd_pct: float = 0.10
    p_stall: float = 0.04  # per cycle
    p_noise: float = 0.10  # per cycle: a burst of spurious signals follows the real one
    p_hold: float = 0.02  # per cycle
    hold_s: tuple[float, float] = (15.0, 150.0)
    cycles_per_product: float = 40.0
    changeover_s: tuple[float, float] = (60.0, 150.0)
    reasons: tuple[str, ...] = ("equipment_failure", "material_shortage", "upstream_wait", "quality_check", "other")


@dataclass
class _Worker:
    position_id: str
    channel: str
    product_idx: int = 0
    phase: str = "start"  # start | running | changeover
    cycle_len: float = 0.0  # effective seconds this cycle will take
    noise_at: list[float] = field(default_factory=list)  # cycle-elapsed values at which a spurious signal fires
    hold_at: float | None = None
    hold_until: float | None = None  # clock mono time when the hold ends
    changeover_until: float = 0.0
    cycles_left: int = 0
    last_noise_count: int = 0


class RandomSignalSimulator:
    def __init__(
        self,
        controller: StationController,
        source: SimulatedSource,
        clock: Clock,
        rng: random.Random | None = None,
        profile: SimProfile | None = None,
        step_s: float = 0.5,
    ) -> None:
        self.ctrl = controller
        self.source = source
        self.clock = clock
        self.rng = rng or random.Random()
        self.p = profile or SimProfile()
        self.step_s = step_s
        self.products = controller.repo.list_products() or list(DEMO_PRODUCTS)
        inv = {pos: ch for ch, pos in controller.settings.signals.channel_map.items()}
        self.workers = {
            pc.position_id: _Worker(pc.position_id, inv[pc.position_id], product_idx=i % len(self.products))
            for i, pc in enumerate(controller.settings.positions)
            if pc.position_id in inv
        }
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.stats = {"signals": 0, "noise_fired": 0, "stalls": 0, "holds": 0, "changeovers": 0}

    # ------------------------------------------------------------- one tick --
    def _draw_cycle(self, w: _Worker, product: ProductSpec) -> None:
        r, t = self.rng, product.target_tact_s
        if r.random() < self.p.p_stall:
            w.cycle_len = t * r.uniform(2.1, 3.0)
            self.stats["stalls"] += 1
        else:
            w.cycle_len = max(t * 0.5, r.gauss(t * self.p.mean_pct, t * self.p.sd_pct))
        w.noise_at = []
        if r.random() < self.p.p_noise:
            for _ in range(r.randint(1, 4)):
                # a mix of contact bounce (< 1 s) and chatter further out (still below the cycle floor)
                w.noise_at.append(r.uniform(0.2, 0.9) if r.random() < 0.4 else r.uniform(1.2, 0.28 * t))
            w.noise_at.sort()
        w.hold_at = r.uniform(0.2, 0.8) * w.cycle_len if r.random() < self.p.p_hold else None

    def ensure_shift(self, profile: ShiftProfile | None = None) -> None:
        snap = self.ctrl.snapshot()
        if snap["recovery"]:
            self.ctrl.resume_shift()
        elif snap["shift"] is None:
            prof = profile
            if prof is None:
                suggested = self.ctrl.suggest_profile_id()
                profs = self.ctrl.repo.list_profiles()
                prof = next((x for x in profs if x.profile_id == suggested), profs[0] if profs else ShiftProfile("Ca mô phỏng"))
            workers = {}
            for pc in self.ctrl.settings.positions:
                roster = self.ctrl.list_workers(pc.position_id)
                if roster:
                    workers[pc.position_id] = roster[0]["code"]
            self.ctrl.start_shift(prof, workers)

    def step(self) -> None:
        """Advance every simulated worker by one poll."""
        snap = self.ctrl.snapshot()
        if snap["shift"] is None:
            return
        by_id = {p["position_id"]: p for p in snap["positions"]}
        now = self.clock.now().mono
        for pid, w in self.workers.items():
            s = by_id.get(pid)
            if s is None:
                continue
            product = self.products[w.product_idx]
            if w.phase == "start":
                if s["state"] == "idle":
                    self.ctrl.start_position(pid, product.code)
                elif s["state"] in ("running", "hold") and s["product_code"]:
                    # a person already pressed Start in the UI: adopt that product
                    codes = [p.code for p in self.products]
                    if s["product_code"] in codes:
                        w.product_idx = codes.index(s["product_code"])
                        product = self.products[w.product_idx]
                else:
                    continue
                self._draw_cycle(w, product)
                w.phase = "running"
                w.cycles_left = max(3, int(self.rng.gauss(self.p.cycles_per_product, 8)))
                continue
            if w.phase == "changeover":
                if now >= w.changeover_until:
                    w.product_idx = (w.product_idx + 1) % len(self.products)
                    w.phase = "start"
                continue
            # running
            if s["state"] == "hold":
                if w.hold_until is not None and now >= w.hold_until:
                    reason = self.rng.choice(self.p.reasons)
                    self.ctrl.end_hold(pid, reason, "mô phỏng" if reason == "other" else "")
                    w.hold_until = None
                continue
            if s["on_break"]:
                continue  # workers stand down; the engine froze the clock
            elapsed = s["cycle_elapsed_s"]
            if w.hold_at is not None and elapsed >= w.hold_at:
                self.ctrl.start_hold(pid)
                self.stats["holds"] += 1
                w.hold_at = None
                w.hold_until = now + self.rng.uniform(*self.p.hold_s)
                continue
            while w.noise_at and elapsed >= w.noise_at[0] and elapsed < w.cycle_len:
                w.noise_at.pop(0)
                self.source.trigger(w.channel)
                self.stats["noise_fired"] += 1
            if elapsed >= w.cycle_len:
                self.source.trigger(w.channel)
                self.stats["signals"] += 1
                w.cycles_left -= 1
                if w.cycles_left <= 0 and len(self.products) > 1:
                    self.ctrl.stop_position(pid)
                    self.stats["changeovers"] += 1
                    w.phase = "changeover"
                    w.changeover_until = now + self.rng.uniform(*self.p.changeover_s)
                else:
                    self._draw_cycle(w, product)

    # ------------------------------------------------------------- drivers ---
    def run_virtual(self, clock: FakeClock, duration_s: float, heartbeat_every_s: float = 5.0) -> None:
        """Drive a FakeClock: `duration_s` of shift time, as fast as the CPU allows."""
        self.ensure_shift()
        steps = int(duration_s / self.step_s)
        hb_every = max(1, int(heartbeat_every_s / self.step_s))
        for i in range(steps):
            clock.advance(self.step_s)
            self.step()
            if i % hb_every == 0:
                self.ctrl.heartbeat()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self.ensure_shift()
        self._stop.clear()
        speed = float(getattr(self.clock, "speed", 1.0))

        def loop() -> None:
            while not self._stop.wait(self.step_s / speed):
                try:
                    self.step()
                except Exception:
                    log.exception("simulator step failed")

        self._thread = threading.Thread(target=loop, name="random-sim", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())
