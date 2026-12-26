"""Verification suite for a real Raspberry Pi (also runs on a PC, skipping what needs Pi hardware).

    .venv/bin/python tools/pi_verify.py [env|gpio|evdev|e2e|perf|line|all] [--pin 26] [--report DIR]

Parts
  env    versions, Python 3.10+ check, libraries (gpiozero/lgpio/evdev), free port
  gpio   REAL GPIO edge: GpioSource listens on a pin; `pinctrl` drives that pin low (no wiring needed),
         the falling edge must arrive through lgpio -> gpiozero -> GpioSource. The pin is restored afterwards.
  evdev  REAL kernel path: a virtual USB keyboard is created with uinput (needs root), EvdevSource grabs it by
         name, key presses must arrive and must NOT reach other readers (exclusive grab)
  e2e    the whole application as a separate process, driven over HTTP on a fast fake clock: leader flow, workers,
         shift, signals + noise, independent product changes, hold, undo/manual, summary, CSV, power cut + recovery
  perf   events/s through controller + SQLite on this machine's storage, snapshot latency
  line   a whole line as 3 separate processes (hub station + 2), paired over HTTP: pairing, line settings pushed and
         locked, store-and-forward (hub killed and restarted), flow bottleneck report, worker hand-over, CSV
Exit code 0 = everything passed.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""), flush=True)
    return bool(ok)


def skip(name: str, why: str) -> None:
    RESULTS.append((name, True, f"SKIPPED: {why}"))
    print(f"  [SKIP] {name}  -- {why}", flush=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def is_pi() -> bool:
    try:
        return "Raspberry Pi" in Path("/proc/device-tree/model").read_text(errors="ignore")  # portable: ok (OSError on Windows)
    except OSError:
        return False


# --------------------------------------------------------------------------- env
def part_env(args) -> None:
    print("== env")
    model = Path("/proc/device-tree/model").read_text(errors="ignore").strip("\x00\n ") if is_pi() else platform.platform()  # portable: ok (is_pi() guards it)
    check("machine", True, f"{model}; python {platform.python_version()}; {platform.machine()}")
    check("python >= 3.10", sys.version_info >= (3, 10), platform.python_version())
    for mod in ("fastapi", "uvicorn", "yaml", "pydantic", "sqlite3"):
        try:
            m = __import__(mod)
            check(f"import {mod}", True, getattr(m, "__version__", getattr(m, "sqlite_version", "")))
        except Exception as exc:
            check(f"import {mod}", False, str(exc))
    if is_pi():
        for mod in ("gpiozero", "lgpio", "evdev"):
            try:
                __import__(mod)
                check(f"import {mod}", True)
            except Exception as exc:
                check(f"import {mod}", False, str(exc))
        check("pinctrl present", shutil.which("pinctrl") is not None)
    try:
        t = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True).stdout.strip()
        check("power/thermal (get_throttled == 0x0)", t.endswith("0x0"), t)
    except OSError:
        pass
    check("a free TCP port exists", free_port() > 0)


# --------------------------------------------------------------------------- gpio
def pinctrl(*a: str) -> str:
    return subprocess.run(["pinctrl", *a], capture_output=True, text=True).stdout.strip()


def part_gpio(args) -> None:
    print("== gpio (real edge through lgpio, pin driven by pinctrl)")
    if not (is_pi() and shutil.which("pinctrl")):
        skip("gpio", "needs a Raspberry Pi with pinctrl")
        return
    from tactmon.core.clock import SystemClock
    from tactmon.signals.gpio import GpioSource

    pin = args.pin
    before = pinctrl("get", str(pin))
    print(f"  GPIO{pin} before: {before}")
    got: list = []
    src = GpioSource(SystemClock(), {"ch1": pin}, bounce_time=0.02)
    try:
        src.start(got.append)
        time.sleep(0.4)
        check("GpioSource armed pull-up input", "pu" in pinctrl("get", str(pin)), pinctrl("get", str(pin)))
        pinctrl("set", str(pin), "op", "dl")  # contact closes: pin pulled to GND
        time.sleep(0.4)
        check("falling edge -> 1 event on ch1", len(got) == 1 and got[0].channel_id == "ch1", f"{len(got)} event(s)")
        pinctrl("set", str(pin), "op", "dh")  # contact opens (rising edge must NOT count)
        time.sleep(0.4)
        check("rising edge ignored", len(got) == 1, f"{len(got)} event(s)")
        for _ in range(4):  # four more closures, spaced beyond the bounce time
            pinctrl("set", str(pin), "op", "dl")
            time.sleep(0.15)
            pinctrl("set", str(pin), "op", "dh")
            time.sleep(0.15)
        check("5 closures -> 5 events", len(got) == 5, f"{len(got)} event(s)")
        if len(got) >= 2:
            gaps = [round(b.at.mono - a.at.mono, 2) for a, b in zip(got, got[1:])]
            check("event timestamps are monotonic", all(g > 0 for g in gaps), f"gaps {gaps}")
    finally:
        src.stop()
        pinctrl("set", str(pin), "ip", "pd")  # back to the state we found it in
    check("pin restored", "ip" in pinctrl("get", str(pin)), pinctrl("get", str(pin)))


# --------------------------------------------------------------------------- evdev
def part_evdev(args) -> None:
    print("== evdev (virtual USB keyboard via uinput, exclusive grab)")
    if not is_pi():
        skip("evdev", "needs Linux with /dev/uinput (run on the Pi)")
        return
    if os.geteuid() != 0:
        skip("evdev", "needs root for /dev/uinput: run `takt.sh verify evdev` (it uses sudo)")
        return
    import evdev
    from evdev import UInput, ecodes as e

    from tactmon.core.clock import SystemClock
    from tactmon.signals.evdev_source import EvdevSource

    got: list = []
    ui = UInput({e.EV_KEY: [e.KEY_A, e.KEY_B]}, name="takt-test-kbd")
    time.sleep(0.5)
    src = EvdevSource(SystemClock(), "name:takt-test-kbd", {"KEY_A": "ch1", "KEY_B": "ch2"}, grab=True)
    try:
        src.start(got.append)
        time.sleep(1.0)
        for key in (e.KEY_A, e.KEY_B, e.KEY_A):
            ui.write(e.EV_KEY, key, 1)
            ui.write(e.EV_KEY, key, 0)
            ui.syn()
            time.sleep(0.1)
        time.sleep(0.5)
        check("3 key presses -> channels ch1, ch2, ch1", [x.channel_id for x in got] == ["ch1", "ch2", "ch1"], str([x.channel_id for x in got]))
        # exclusive grab: a second reader on the same device must see nothing while grabbed
        path = next(p for p in evdev.list_devices() if evdev.InputDevice(p).name == "takt-test-kbd")
        other = evdev.InputDevice(path)
        ui.write(e.EV_KEY, e.KEY_A, 1)
        ui.write(e.EV_KEY, e.KEY_A, 0)
        ui.syn()
        time.sleep(0.3)
        leaked = []
        try:
            while True:
                ev = other.read_one()
                if ev is None:
                    break
                leaked.append(ev)
        except BlockingIOError:
            pass
        key_leaks = [x for x in leaked if x.type == e.EV_KEY]
        check("grab is exclusive (no key leaks to other readers)", len(key_leaks) == 0, f"{len(key_leaks)} leaked")
        check("4th press still counted", len(got) == 4)
    finally:
        src.stop()
        ui.close()


# --------------------------------------------------------------------------- e2e
class Server:
    def __init__(self, db: Path, port: int, speed: float, start: str = "10:00"):
        self.db, self.port, self.speed, self.start = db, port, speed, start
        self.proc: subprocess.Popen | None = None
        self.base = f"http://127.0.0.1:{port}"
        self.log = db.parent / f"server_{port}.log"

    def up(self) -> None:
        cmd = [sys.executable, "-m", "tactmon", "--config", str(ROOT / "config" / "demo.yaml"), "--db", str(self.db),
               "--port", str(self.port), "--sim-speed", str(self.speed), "--sim-start", self.start, "--seed", "5"]
        env = {**os.environ, "PYTHONSAFEPATH": "1"}
        self.proc = subprocess.Popen(cmd, cwd=ROOT, stdout=open(self.log, "ab"), stderr=subprocess.STDOUT, env=env)
        for _ in range(120):
            try:
                urllib.request.urlopen(self.base + "/api/v1/config", timeout=1).read()
                return
            except OSError:
                time.sleep(0.25)
        raise RuntimeError(f"server did not start, see {self.log}")

    def kill(self) -> None:  # hard kill = power cut
        if self.proc:
            self.proc.kill()
            self.proc.wait()

    def call(self, method: str, path: str, body=None, token: str | None = None) -> tuple[int, dict | list | None]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        if token:
            req.add_header("X-Admin-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, None


def part_e2e(args) -> None:
    print("== e2e (application process driven over HTTP, fast fake clock)")
    tmp = Path(tempfile.mkdtemp(prefix="takt_e2e_"))
    speed = 20.0  # 30 s of shift time = 1.5 s of real time
    srv = Server(tmp / "e2e.db", free_port(), speed)
    try:
        srv.up()
    except RuntimeError as exc:
        check("application process starts", False, f"{exc}: " + srv.log.read_text(errors="ignore")[-300:])
        return

    def tick(sim_s: float) -> None:
        time.sleep(sim_s / speed)

    def sig(ch: str) -> None:
        srv.call("POST", "/api/dev/signal", {"channel": ch})

    def pos(pid: str) -> dict:
        return next(p for p in srv.call("GET", "/api/v1/state")[1]["positions"] if p["position_id"] == pid)

    try:
        st, cfg = srv.call("GET", "/api/v1/config")
        check("config served", st == 200 and cfg["positions"][0]["id"] == "p1", f"line={cfg.get('line_name')!r}")

        # ---- leader: forced password change, names, roster
        st, login = srv.call("POST", "/api/v1/admin/login", {"password": "admin"})
        tok = login["token"]
        check("first login must change the default password", login["must_change"] is True)
        check("admin API refused before the change", srv.call("GET", "/api/v1/admin/settings", token=tok)[0] == 403)
        check("password changed", srv.call("POST", "/api/v1/admin/password", {"old": "admin", "new": "leader-Pi-400"}, tok)[0] == 200)
        st, _ = srv.call("PUT", "/api/v1/admin/settings", {"line_name": "Chuyền kiểm thử Pi", "station_name": "Trạm Pi 400"}, tok)
        check("leader sets line + station names", st == 200)
        for pid, code, name in (("p1", "PI01", "Công nhân Pi một"), ("p2", "PI02", "Công nhân Pi hai")):
            srv.call("POST", "/api/v1/admin/workers", {"position_id": pid, "code": code, "name": name}, tok)
        check("roster has the new workers", any(w["code"] == "PI01" for w in srv.call("GET", "/api/v1/workers?position_id=p1")[1]))

        # ---- shift needs a worker per position
        st, body = srv.call("POST", "/api/v1/shift/start", {})
        check("shift refused without worker names", st == 422 and body["error"] == "worker_required")
        st, body = srv.call("POST", "/api/v1/shift/start", {"workers": {"p1": "PI01", "p2": "PI02"}})
        check("shift starts with workers picked", st == 200)
        snap = srv.call("GET", "/api/v1/state")[1]
        check("state shows line/station/worker", snap["line_name"] == "Chuyền kiểm thử Pi"
              and snap["positions"][0]["worker_name"] == "Công nhân Pi một", snap["positions"][0]["worker_name"])

        # ---- two positions, different products
        srv.call("POST", "/api/v1/positions/p1/start", {"product_code": "SP-A"})  # tact 30 s
        srv.call("POST", "/api/v1/positions/p2/start", {"product_code": "SP-B"})  # tact 45 s
        for i in range(4):
            tick(30)
            sig("ch1")
            if i % 2 == 0:  # chatter after a real signal: must be rejected
                tick(3)
                sig("ch1")
        tick(45)
        sig("ch2")
        p1, p2 = pos("p1"), pos("p2")
        check("p1 counted 4 real cycles, noise rejected", p1["actual_qty"] == 4 and p1["noise_count"] >= 1,
              f"actual={p1['actual_qty']} noise={p1['noise_count']}")
        check("p1 worker cycle near 30 s", p1["worker_cycle_s"] is not None and 20 < p1["worker_cycle_s"] < 40, str(p1["worker_cycle_s"]))
        check("p2 counted 1", p2["actual_qty"] == 1)

        # ---- stations change product at different times
        srv.call("POST", "/api/v1/positions/p1/stop")
        tick(20)
        sig("ch2")  # p2 keeps counting during p1's changeover (its cycle is only ~20 s: rejected as too short or counted)
        s = srv.call("GET", "/api/v1/state")[1]
        check("p1 in changeover while p2 keeps running", s["positions"][0]["state"] == "idle" and s["positions"][1]["state"] == "running")
        srv.call("POST", "/api/v1/positions/p1/start", {"product_code": "SP-C"})
        check("p1 runs another product", pos("p1")["product_code"] == "SP-C" and pos("p2")["product_code"] == "SP-B")

        # ---- hold needs a cause
        srv.call("POST", "/api/v1/positions/p1/hold/start")
        tick(20)
        st, body = srv.call("POST", "/api/v1/positions/p1/hold/end", {"reason": "", "note": ""})
        check("hold end refused without a cause", st == 422 and body["error"] == "hold_reason_required")
        st, _ = srv.call("POST", "/api/v1/positions/p1/hold/end", {"reason": "equipment_failure", "note": ""})
        check("hold ends with a cause", st == 200 and pos("p1")["downtime_s"] > 10, f"downtime {pos('p1')['downtime_s']:.0f}s")

        # ---- leader corrections
        before = pos("p1")["actual_qty"]
        srv.call("POST", "/api/v1/admin/positions/p1/manual-add", {}, tok)
        srv.call("POST", "/api/v1/admin/positions/p1/undo", {}, tok)
        check("manual add + undo", pos("p1")["actual_qty"] == before)

        # ---- power cut + recovery
        seq_before = srv.call("GET", "/api/v1/events?after_seq=0")[1]["next_after_seq"]
        time.sleep(6)  # let a heartbeat checkpoint land (5 s period)
        qty_before = pos("p1")["actual_qty"]
        srv.kill()
        srv.up()
        s = srv.call("GET", "/api/v1/state")[1]
        check("power cut: recovery dialog data present", s["recovery"] is not None and s["recovery"]["profile_name"])
        sig("ch1")  # while the question is open nothing is counted
        check("signals not counted while waiting for the decision", srv.call("GET", "/api/v1/events?after_seq=%d" % seq_before)[1]["events"] == [])
        srv.call("POST", "/api/v1/recovery/resume")
        check("resume keeps the counts", pos("p1")["actual_qty"] == qty_before, f"{qty_before}")
        check("resume keeps the worker", pos("p1")["worker_code"] == "PI01")

        # ---- end of shift, summary, CSV
        st, ended = srv.call("POST", "/api/v1/shift/end")
        check("shift ends and CSV is written", st == 200 and len(ended["files"]) == 2 and all(Path(f).exists() for f in ended["files"]))
        st, summ = srv.call("GET", f"/api/v1/shifts/{ended['shift_id']}/summary")
        check("summary has line/station/worker", summ["line_name"] == "Chuyền kiểm thử Pi" and summ["positions"][0]["worker_code"] == "PI01")
        check("encouragement line picked", bool(summ["message"]["text"]))
        cyc = Path(next(f for f in ended["files"] if f.endswith("_cycles.csv"))).read_text(encoding="utf-8-sig")
        check("CSV rows carry worker + product + station", "PI01" in cyc and "Công nhân Pi một" in cyc and "SP-A" in cyc and "Trạm Pi 400" in cyc and "Chuyền kiểm thử Pi" in cyc)
        feed = srv.call("GET", "/api/v1/events?after_seq=0")[1]["events"]
        check("event feed is denormalised", all(e.get("worker_code") and e.get("line_name") for e in feed), f"{len(feed)} events")

        # ---- random worker for a few seconds
        srv.call("POST", "/api/v1/shift/start", {"workers": {"p1": "PI01", "p2": "PI02"}})
        srv.call("POST", "/api/dev/sim", {"action": "start"})
        time.sleep(12)
        stt = srv.call("GET", "/api/dev/sim")[1]["stats"]
        snap = srv.call("GET", "/api/v1/state")[1]
        check("random simulator ran (signals, noise rejected)", stt["signals"] >= 10 and sum(p["noise_count"] for p in snap["positions"]) >= 1, str(stt))
        srv.call("POST", "/api/dev/sim", {"action": "stop"})
        proc_rss = _rss_mb(srv.proc.pid) if srv.proc else None
        check("server memory < 200 MB", proc_rss is None or proc_rss < 200, f"{proc_rss} MB")
        srv.call("POST", "/api/v1/shift/end")
    finally:
        srv.kill()
        log = srv.log.read_text(errors="ignore")
        check("no exception in the server log", "Traceback" not in log, "" if "Traceback" not in log else log[-400:])
        shutil.rmtree(tmp, ignore_errors=True)


def _rss_mb(pid: int) -> int | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():  # portable: ok (OSError -> None on Windows)
            if line.startswith("VmRSS"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


# --------------------------------------------------------------------------- perf
def part_perf(args) -> None:
    print("== perf (controller + SQLite on this machine's storage)")
    from datetime import datetime, timezone

    from tactmon.config import Settings
    from tactmon.core.clock import FakeClock
    from tactmon.core.limits import CycleLimits
    from tactmon.core.models import PositionConfig, ProductSpec, ShiftProfile
    from tactmon.service.controller import StationController
    from tactmon.signals import SimulatedSource
    from tactmon.storage.repository import Repository

    tmp = Path(tempfile.mkdtemp(prefix="takt_perf_"))
    s = Settings()
    s.db_path, s.exports_dir, s.require_worker = str(tmp / "p.db"), str(tmp / "x"), False
    s.positions = [PositionConfig("p1", "P1"), PositionConfig("p2", "P2")]
    s.signals.channel_map = {"ch1": "p1", "ch2": "p2"}
    s.limits = CycleLimits(floor_pct=0)
    clock = FakeClock(datetime(2026, 3, 2, 6, 0, tzinfo=timezone.utc))
    repo = Repository(s.db_path)
    ctrl = StationController(s, repo, clock)
    src = SimulatedSource(clock)
    src.start(ctrl.handle_signal)
    repo.upsert_product(ProductSpec("A", "A", 30), clock.now().utc)
    ctrl.start_shift(ShiftProfile("perf"))
    ctrl.start_position("p1", "A")
    ctrl.start_position("p2", "A")
    n = 3000
    t0 = time.perf_counter()
    for _ in range(n):
        clock.advance(30)
        src.trigger("ch1")
    dt = time.perf_counter() - t0
    rate = n / dt
    check("signal -> engine -> SQLite commit", rate > 50, f"{rate:.0f} signals/s ({dt / n * 1000:.2f} ms each)")
    t0 = time.perf_counter()
    for _ in range(300):
        ctrl.snapshot()
    snap_ms = (time.perf_counter() - t0) / 300 * 1000
    check("snapshot() with 3000 cycles < 20 ms", snap_ms < 20, f"{snap_ms:.2f} ms")
    t0 = time.perf_counter()
    for _ in range(50):
        ctrl.chart("p1", 1000)
    ch_ms = (time.perf_counter() - t0) / 50 * 1000
    check("chart(1000 points) < 30 ms", ch_ms < 30, f"{ch_ms:.2f} ms")
    ctrl.end_shift()
    repo.close()
    shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- line
def part_line(args) -> None:
    print("== line (hub + 3 stations as separate processes, over real HTTP)")
    sys.path.insert(0, str(ROOT / "tools"))
    from line_demo import HUB_PW, ST_PW, LineDemo, call

    base = 18800
    while any(_port_busy(base + i) for i in range(3)):
        base += 10
    tmp = Path(tempfile.mkdtemp(prefix="takt_line_"))
    demo = LineDemo(tmp, 3, base_port=base, speed=30)
    try:
        t0 = time.time()
        demo.up()
        check("hub + 2 stations start as separate processes", True, f"ports {base}..{base + 2}, {time.time() - t0:.1f} s")
        demo.setup()
        infos = [call(u, "GET", "/api/v1/line/status")[1] for u in demo.station_urls]
        check("all 3 stations paired with the one-time code", all(i["paired"] for i in infos), str([i["line_id"] for i in infos]))
        st, again = call(demo.hub, "POST", "/api/v1/hub/login", {"username": "admin", "password": "wrong"})
        check("hub rejects a wrong password", st == 401, f"HTTP {st}")

        prods = [call(u, "GET", "/api/v1/products")[1] for u in demo.station_urls]
        flat = [[p for p in (x if isinstance(x, list) else x.get("products", []))] for x in prods]
        check("line product catalogue reached every station (source=line)",
              all(any(p["code"] == "SP-A" and p.get("source") == "line" for p in f) for f in flat))
        _, lr = call(demo.station_urls[1], "POST", "/api/v1/admin/login", {"password": ST_PW})
        st, _r = call(demo.station_urls[1], "PUT", "/api/v1/admin/settings", {"line_name": "tự ý đổi"}, {"X-Admin-Token": lr["token"]})
        check("line-managed setting is locked at a paired station", st == 409, f"HTTP {st}")

        demo.start_shifts()
        demo.run_sims()
        deadline = time.time() + 150
        rep = None
        while time.time() < deadline:
            st, rep = demo.hub_call("GET", "/lines/lap_a/report")
            if st == 200 and rep["output"] >= 25 and rep["wip"] and rep["bottleneck"]:
                break
            time.sleep(2)
        check("hub collects every station's counts while the shift is open", bool(rep) and rep["output"] >= 25,
              f"output {rep['output'] if rep else None}")
        check("flow bottleneck is the deliberately slow station 2", bool(rep and rep["bottleneck"]) and rep["bottleneck"]["station_id"] == "st2",
              str(rep and rep["bottleneck"] and rep["bottleneck"]["station_name"]))
        ops = [s["operating_s"] for s in rep["stages"]]
        check("hub operating time is live for the open shift (not 0)", all(o > 60 for o in ops), str([round(o) for o in ops]))

        st, _r = call(demo.station_urls[2], "POST", "/api/v1/positions/p1/worker", {"worker_code": "NV004"})
        check("worker hand-over on station 3 (no password)", st == 200, f"HTTP {st}")

        # store and forward: kill the hub process, the other stations keep counting, then restart it
        before = call(demo.station_urls[2], "GET", "/api/v1/state")[1]["positions"][0]["actual_qty"]
        demo.kill_hub()
        time.sleep(12)
        mid = call(demo.station_urls[2], "GET", "/api/v1/state")[1]["positions"][0]["actual_qty"]
        outbox = call(demo.station_urls[2], "GET", "/api/v1/line/status")[1]["outbox"]
        check("station 3 keeps counting while the hub is down", mid > before and outbox > 0, f"{before} -> {mid}, outbox {outbox}")
        demo.restart_hub()
        demo.stop_sims()
        own = {f"st{i + 1}": call(u, "GET", "/api/v1/state")[1]["positions"][0]["actual_qty"] for i, u in enumerate(demo.station_urls) if i > 0}
        ok, got = False, {}
        for _ in range(60):
            time.sleep(1)
            st, rep = demo.hub_call("GET", "/lines/lap_a/report")
            if st == 200:
                got = {x["station_id"]: x["actual_qty"] for x in rep["stages"]}
                if all(got.get(k) == v for k, v in own.items()):
                    ok = True
                    break
        check("after the hub is back every queued row arrives (hub == station counts)", ok, f"hub {got} / stations {own}")
        left = call(demo.station_urls[2], "GET", "/api/v1/line/status")[1]["outbox"]
        check("station outbox is drained once the hub acknowledged", left == 0, f"outbox {left}")

        check("hand-over is in the hub report", rep["handovers"] >= 1 and any(w["worker_code"] == "NV004" for w in rep["workers"]),
              f"handovers {rep['handovers']}")
        t0 = time.time()
        rq = urllib.request.Request(demo.hub + "/api/v1/hub/lines/lap_a/report.csv", headers={"X-Hub-Token": demo.hub_token})
        csv_text = urllib.request.urlopen(rq, timeout=10).read().decode("utf-8-sig")
        check("line CSV report downloads fast and lists the three stations", time.time() - t0 < 2.0 and all(f"Trạm {i}" in csv_text for i in (1, 2, 3)),
              f"{(time.time() - t0) * 1000:.0f} ms")
        logs = "".join((tmp / f"st{i}.log").read_text(errors="ignore") for i in (1, 2, 3))
        check("no exception in any station log", "Traceback" not in logs, "" if "Traceback" not in logs else logs[logs.index("Traceback"):][:400])
    finally:
        demo.down()
        shutil.rmtree(tmp, ignore_errors=True)


def _port_busy(port: int) -> bool:
    with socket.socket() as sk:
        return sk.connect_ex(("127.0.0.1", port)) == 0


# --------------------------------------------------------------------------- main
PARTS = {"env": part_env, "gpio": part_gpio, "evdev": part_evdev, "e2e": part_e2e, "perf": part_perf, "line": part_line}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("part", nargs="?", default="all", choices=[*PARTS, "all"])
    ap.add_argument("--pin", type=int, default=26, help="BCM pin for the gpio test (must be unused; it is driven briefly)")
    ap.add_argument("--report", help="write a markdown report into this folder")
    args = ap.parse_args()
    t0 = time.time()
    for name, fn in PARTS.items():
        if args.part in ("all", name):
            try:
                fn(args)
            except Exception as exc:  # a crashed part is a failed part, not a silent one
                import traceback

                traceback.print_exc()
                check(f"{name} part crashed", False, repr(exc))
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed in {time.time() - t0:.0f} s")
    if args.report:
        out = Path(args.report)
        out.mkdir(parents=True, exist_ok=True)
        lines = [f"# Pi verification ({time.strftime('%Y-%m-%d %H:%M:%S')})", "",
                 f"Machine: {platform.platform()} / Python {platform.python_version()}", "",
                 "| result | check | detail |", "|---|---|---|"]
        lines += [f"| {'PASS' if ok else '**FAIL**'} | {n} | {d} |" for n, ok, d in RESULTS]
        (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (out / "results.json").write_text(json.dumps([{"check": n, "ok": ok, "detail": d} for n, ok, d in RESULTS], ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
