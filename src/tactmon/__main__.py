"""Entry point:  python -m tactmon [--config config/config.yaml] [--dev] [--sim-speed 30] [--window]

Normal run (Pi):   python -m tactmon --config config/config.yaml        (+ --window for the desktop window)
Dev on a PC:       python -m tactmon --dev                               (simulated source, demo data, / keys 1,2)
Demo / screenshots python -m tactmon --dev --sim-speed 40 --sim-start 11:40 --random-sim
"""

from __future__ import annotations

import argparse
import logging
import random
import sys
from datetime import datetime, time
from pathlib import Path

from .config import Settings, load_settings
from .core.clock import ScaledClock, SystemClock
from .service.auth import AdminAuth
from .service.controller import StationController
from .signals import SimulatedSource, build_source
from .storage.repository import Repository

log = logging.getLogger("tactmon")


def build_app(settings: Settings, clock=None, random_sim: bool = False, seed: int | None = None):
    """Wire everything together. Returns (app, controller, source, simulator|None)."""
    import uvicorn  # noqa: F401  (fail early with a clear message if the web extra is missing)

    from .devsim import RandomSignalSimulator, seed_demo_data
    from .web.app import create_app

    clock = clock or SystemClock()
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock, rng=random.Random(seed))
    auth = AdminAuth(repo, clock, settings)
    source = build_source(settings, clock)
    sim = None
    if settings.dev_mode:
        seed_demo_data(ctrl)
        if isinstance(source, SimulatedSource):
            sim = RandomSignalSimulator(ctrl, source, clock, random.Random(seed))
    app = create_app(settings, ctrl, auth, source=source, sim=sim, autostart_sim=random_sim)
    return app, ctrl, source, sim


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tactmon", description="Tact time monitor")
    ap.add_argument("--config", help="YAML config (default: config/config.yaml if it exists)")
    ap.add_argument("--dev", action="store_true", help="dev mode: simulated signals, demo products/shifts, /api/dev/*")
    ap.add_argument("--db", help="override the SQLite path")
    ap.add_argument("--port", type=int)
    ap.add_argument("--sim-speed", type=float, default=1.0, help="dev only: run the clock N times faster")
    ap.add_argument("--sim-start", help="dev only: start the fake wall clock at HH:MM local (e.g. 11:40 to reach the 12:00 break)")
    ap.add_argument("--random-sim", action="store_true", help="dev only: start the random worker simulator at boot")
    ap.add_argument("--seed", type=int, help="random seed for the simulator")
    ap.add_argument("--window", action="store_true", help="open the desktop window (pywebview) instead of a browser")
    ap.add_argument("--log", default="INFO")
    args = ap.parse_args(argv)
    logging.basicConfig(level=args.log.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg_path = args.config or ("config/config.yaml" if Path("config/config.yaml").exists() else None)
    settings = load_settings(cfg_path)
    if args.dev:
        settings.dev_mode = True
    if args.db:
        settings.db_path = args.db
    if args.port:
        settings.port = args.port

    clock = SystemClock()
    if settings.dev_mode and (args.sim_speed != 1.0 or args.sim_start):
        start = None
        if args.sim_start:
            h, m = map(int, args.sim_start.split(":"))
            now_local = datetime.now(settings.tzinfo())
            start = datetime.combine(now_local.date(), time(h, m), tzinfo=settings.tzinfo())
        clock = ScaledClock(args.sim_speed, start)

    if args.window:
        from .launcher import run_window

        return run_window(settings, args, clock)

    import uvicorn

    app, ctrl, source, sim = build_app(settings, clock, args.random_sim, args.seed)
    log.info("serving on http://%s:%d (dev_mode=%s)", settings.host, settings.port, settings.dev_mode)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
