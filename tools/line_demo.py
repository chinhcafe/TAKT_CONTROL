"""Bring up a whole demo line as separate processes: one hub station + N stations, all paired, all producing.

    python tools/line_demo.py [--stations 3] [--speed 30] [--seconds 60] [--base-port 8800] [--workdir DIR]

* every station is its own `python -m tactmon` process with its own SQLite file (like separate Pis)
* the hub is station 1 (`--hub`); the others pair to it over real HTTP with a one-time code
* the leader flow is driven through the real API (forced password change, line, catalogue, shifts, roster)
* random workers produce signals on a fast clock; station 2 is deliberately slower (the bottleneck)
Used by the screenshots script and by `pi_verify.py line` (on the Raspberry Pi).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LINE_CONFIG = {
    "products": [{"code": "SP-A", "name": "Bộ van điều áp A", "target_tact_s": 30}],
    "profiles": [{"name": "Ca sáng", "start_time": "06:00", "end_time": "14:00", "breaks": [["09:00", "09:15"], ["11:30", "12:00"]]},
                 {"name": "Ca chiều", "start_time": "14:00", "end_time": "22:00", "breaks": [["17:30", "18:00"]]}],
    "workers": [{"code": "NV001", "name": "Nguyễn Văn An"}, {"code": "NV002", "name": "Trần Thị Bình"},
                {"code": "NV003", "name": "Lê Quốc Cường"}, {"code": "NV004", "name": "Phạm Thị Dung"}],
    "limits": {"floor_pct": 30, "ceiling_pct": 200, "short_policy": "reject"},
}
HUB_PW = "hub-admin-demo-1"
ST_PW = "station-demo-1"


def call(base: str, method: str, path: str, body=None, headers=None, timeout: float = 15):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, None


class LineDemo:
    def __init__(self, workdir: Path, n_stations: int = 3, base_port: int = 8800, speed: float = 30.0,
                 start: str = "10:00", mean_pcts: tuple[float, ...] = (0.97, 1.35, 0.9, 1.0)) -> None:
        self.workdir, self.n, self.base_port, self.speed, self.start = workdir, n_stations, base_port, speed, start
        self.mean_pcts = mean_pcts
        self.procs: list[subprocess.Popen] = []
        self.hub = f"http://127.0.0.1:{base_port}"
        self.hub_token = ""
        self.station_urls = [f"http://127.0.0.1:{base_port + i}" for i in range(n_stations)]

    # -------------------------------------------------------------- processes --
    def _spawn(self, i: int) -> subprocess.Popen:
        cmd = [sys.executable, "-m", "tactmon", "--config", str(ROOT / "config" / "demo_line.yaml"),
               "--db", str(self.workdir / f"st{i + 1}.db"), "--port", str(self.base_port + i),
               "--station-id", f"st{i + 1}", "--station-name", f"Trạm {i + 1}",
               "--sim-speed", str(self.speed), "--sim-start", self.start, "--seed", str(10 + i),
               "--sim-mean-pct", str(self.mean_pcts[i % len(self.mean_pcts)])]
        if i == 0:
            cmd.append("--hub")
        log = open(self.workdir / f"st{i + 1}.log", "ab")
        return subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONSAFEPATH": "1"})

    def _wait(self, base: str) -> None:
        for _ in range(120):
            try:
                urllib.request.urlopen(base + "/api/v1/config", timeout=1).read()
                return
            except OSError:
                time.sleep(0.25)
        raise RuntimeError(f"{base} did not start; see {self.workdir}")

    def up(self) -> None:
        self.workdir.mkdir(parents=True, exist_ok=True)
        for i in range(self.n):
            self.procs.append(self._spawn(i))
        for base in self.station_urls:
            self._wait(base)

    def restart_hub(self) -> None:
        self.procs[0].kill()
        self.procs[0].wait()
        self.procs[0] = self._spawn(0)
        self._wait(self.hub)

    def kill_hub(self) -> None:
        self.procs[0].kill()
        self.procs[0].wait()

    def down(self) -> None:
        for p in self.procs:
            p.kill()
        for p in self.procs:
            p.wait()

    # ------------------------------------------------------------------ setup --
    def hub_call(self, method, path, body=None):
        st, r = call(self.hub, method, "/api/v1/hub" + path, body, {"X-Hub-Token": self.hub_token})
        if st == 401 and self.hub_token:  # session idled out (the demo clock is fast): log in again, retry once
            _, lr = call(self.hub, "POST", "/api/v1/hub/login", {"username": "admin", "password": HUB_PW})
            self.hub_token = lr["token"]
            st, r = call(self.hub, method, "/api/v1/hub" + path, body, {"X-Hub-Token": self.hub_token})
        return st, r

    def setup(self, line_id: str = "lap_a", mode: str = "flow") -> None:
        st, r = call(self.hub, "POST", "/api/v1/hub/login", {"username": "admin", "password": "admin"})
        assert st == 200 and r["must_change"], (st, r)
        self.hub_token = r["token"]
        assert self.hub_call("POST", "/password", {"old": "admin", "new": HUB_PW})[0] == 200
        assert self.hub_call("POST", "/lines", {"id": line_id, "name": "Dây chuyền lắp ráp A", "mode": mode})[0] == 200
        st, r = self.hub_call("PUT", f"/lines/{line_id}/config", LINE_CONFIG)
        assert st == 200, r
        assert self.hub_call("PUT", f"/lines/{line_id}", {"current_product": "SP-A"})[0] == 200
        for i, base in enumerate(self.station_urls):
            st, code = self.hub_call("POST", f"/lines/{line_id}/pairing", {"station_order": i + 1})
            assert st == 200, code
            st, r = call(base, "POST", "/api/v1/admin/login", {"password": "admin"})
            tok = r["token"]
            call(base, "POST", "/api/v1/admin/password", {"old": "admin", "new": ST_PW}, {"X-Admin-Token": tok})
            st, r = call(base, "POST", "/api/v1/admin/line/pair", {"hub_url": self.hub, "code": code["code"]}, {"X-Admin-Token": tok})
            assert st == 200, r

    def start_shifts(self) -> None:
        """Every station: the worker picks their name, shift on, product started (as people would)."""
        for i, base in enumerate(self.station_urls):
            call(base, "POST", "/api/v1/shift/start", {"workers": {"p1": f"NV00{i + 1}"}})
            call(base, "POST", "/api/v1/positions/p1/start", {"product_code": "SP-A"})

    def run_sims(self) -> None:
        for base in self.station_urls:
            call(base, "POST", "/api/dev/sim", {"action": "start"})

    def stop_sims(self) -> None:
        for base in self.station_urls:
            call(base, "POST", "/api/dev/sim", {"action": "stop"})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stations", type=int, default=3)
    ap.add_argument("--speed", type=float, default=30)
    ap.add_argument("--seconds", type=float, default=60, help="real seconds to let the line produce")
    ap.add_argument("--base-port", type=int, default=8800)
    ap.add_argument("--workdir")
    ap.add_argument("--keep", action="store_true", help="leave the processes running (Ctrl+C to stop)")
    args = ap.parse_args()
    work = Path(args.workdir) if args.workdir else Path(tempfile.mkdtemp(prefix="takt_line_"))
    demo = LineDemo(work, args.stations, args.base_port, args.speed)
    try:
        demo.up()
        demo.setup()
        demo.start_shifts()
        demo.run_sims()
        print(f"hub http://127.0.0.1:{args.base_port}  (admin / {HUB_PW}); producing for {args.seconds:.0f} s ...")
        time.sleep(args.seconds)
        st, rep = demo.hub_call("GET", "/lines/lap_a/report")
        print(json.dumps({k: rep[k] for k in ("output", "target", "takt_s", "bottleneck", "availability", "oee")}, ensure_ascii=False, indent=1))
        if args.keep:
            print("running; press Enter or Ctrl+C to stop", flush=True)
            try:
                input()
            except (EOFError, KeyboardInterrupt):
                pass
    finally:
        demo.down()
    return 0


if __name__ == "__main__":
    sys.exit(main())
