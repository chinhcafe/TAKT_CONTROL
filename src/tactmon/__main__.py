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
from .signals.host import SignalHost
from .storage.repository import Repository

log = logging.getLogger("tactmon")


def build_app(settings: Settings, clock=None, random_sim: bool = False, seed: int | None = None, sim_mean_pct: float | None = None):
    """Wire everything together. Returns (app, controller, source, simulator|None)."""
    import uvicorn  # noqa: F401  (fail early with a clear message if the web extra is missing)

    from .devsim import RandomSignalSimulator, seed_demo_data
    from .web.app import create_app

    clock = clock or SystemClock()
    repo = Repository(settings.db_path)
    ctrl = StationController(settings, repo, clock, rng=random.Random(seed))
    auth = AdminAuth(repo, clock, settings)
    host = SignalHost(clock, ctrl.handle_signal, cfg=settings.signals)
    sim = None
    if settings.dev_mode:
        seed_demo_data(ctrl)
        if settings.signals.source == "simulated":
            from .devsim import SimProfile

            profile = SimProfile(mean_pct=sim_mean_pct) if sim_mean_pct else None
            sim = RandomSignalSimulator(ctrl, _HostTrigger(host), clock, random.Random(seed), profile)
    from .hub.auth import HubAuth
    from .hub.service import HubService
    from .hub.store import HubStore
    from .service.sync import LineSync

    hub = None
    if settings.hub.enabled:  # this station is also the line hub
        store = HubStore(repo, clock)
        hub = (store, HubAuth(store, clock, settings), HubService(store, settings, clock))
    app = create_app(settings, ctrl, auth, signals=host, sim=sim, autostart_sim=random_sim,
                     line_hub=hub, sync=LineSync(ctrl))
    return app, ctrl, host, sim


class _HostTrigger:
    """The random simulator fires simulated signals through whatever source the host runs now."""

    def __init__(self, host: SignalHost) -> None:
        self._host = host

    def trigger(self, channel: str) -> None:
        source = self._host.source
        if source is not None and hasattr(source, "trigger"):
            source.trigger(channel)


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
    ap.add_argument("--hub", action="store_true", help="this station is also the line hub (line settings, pairing, reports)")
    ap.add_argument("--host", help="listen address (a hub must be reachable from the other stations, e.g. 0.0.0.0)")
    ap.add_argument("--station-id", help="override station_id (several stations on one machine, demos)")
    ap.add_argument("--station-name", help="override the station name")
    ap.add_argument("--sim-mean-pct", type=float, help="dev only: average cycle of the random worker as a fraction of the tact")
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
    if args.hub:
        settings.hub.enabled = True
    if args.host:
        settings.host = args.host
    if args.station_id:
        settings.station_id = args.station_id
    if args.station_name:
        settings.station_name = args.station_name
    args.sim_mean_pct = args.sim_mean_pct or None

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

    app, ctrl, source, sim = build_app(settings, clock, args.random_sim, args.seed, args.sim_mean_pct)
    log.info("serving on http://%s:%d (dev_mode=%s)", settings.host, settings.port, settings.dev_mode)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
