"""Entry point of the Windows exe (built by build_exe.bat). Also runs from source: python deploy\\windows\\tact_exe.py

The exe is the demo / training station: demo configuration, simulated signals and the desktop window.
Everything it reads or writes is relative to the folder that holds the exe (config\\, data\\, history\\).
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
BASE = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[2]
log = logging.getLogger("tact_exe")


def _keep_console_output() -> None:
    # a windowed exe has no stdout/stderr; keep whatever is printed (tracebacks included) in history\console.log
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(BASE / "history" / "console.log", "a", encoding="utf-8", buffering=1)


def _setup_logging() -> None:
    handler = RotatingFileHandler(BASE / "history" / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def _close_splash_when_ready(url: str, started: float) -> None:
    try:
        import pyi_splash  # present only inside the PyInstaller bootloader
    except ImportError:
        return

    def wait_then_close() -> None:
        deadline = started + 60
        while time.time() < deadline:
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        log.info("backend answering after %.1f s", time.time() - started)
        pyi_splash.close()

    threading.Thread(target=wait_then_close, daemon=True).start()


def main() -> int:
    started = time.time()
    os.chdir(BASE)
    (BASE / "history").mkdir(exist_ok=True)
    _keep_console_output()
    _setup_logging()
    log.info("start %s (frozen=%s)", BASE, FROZEN)

    from tactmon.__main__ import main as tactmon_main
    from tactmon.config import Settings

    _close_splash_when_ready(f"http://127.0.0.1:{Settings().port}/api/v1/config", started)
    return tactmon_main(["--config", "config/demo.yaml", "--dev", "--window"])


if __name__ == "__main__":
    sys.exit(main())
