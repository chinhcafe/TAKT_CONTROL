"""Desktop window client (Raspberry Pi).

Two ways to run:
  * production:  the backend runs as a systemd service (counts products even with no window);
                 the window is a separate client started at login:  python -m tactmon.window_client
  * simple/dev:  python -m tactmon --window   (backend + window in one process)

Window strategy, in order (decision record in ARCHITECTURE.md section 8):
  1. pywebview (GTK/WebKit): normal window with a title bar (move / minimise / resize) and a
     togglable always-on-top (`window.on_top`).
  2. Fallback: Chromium in --app mode + `wmctrl` for always-on-top.
  3. Last resort: the default web browser (no pin button).
Always-on-top only works on X11. Under Wayland (labwc, the Bookworm default) a client cannot pin
its own window: it reports `supported: false` and the UI explains why. To use the pin button,
switch the Pi to X11:  sudo raspi-config -> Advanced Options -> Wayland -> X11.

Pin protocol: every second the client POSTs {supported, on_top} to /api/v1/window/client and
applies the `desired` value from the reply (the UI's pin button sets it via /api/v1/window/pin).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)
WINDOW_TITLE = "Giám sát Tact Time"


def is_x11() -> bool:
    return os.environ.get("XDG_SESSION_TYPE", "").lower() == "x11" or (
        bool(os.environ.get("DISPLAY")) and not os.environ.get("WAYLAND_DISPLAY")
    )


def window_size(mode: str, positions: int) -> tuple[int, int]:
    """Window size for a UI density. Compact: a slim strip per position, so the screen stays free for other work."""
    if mode == "compact":
        return 820, min(900, 64 + 232 * max(1, positions))
    return 1280, 800


class PinApplier(Protocol):
    supported: bool
    on_top: bool

    def apply(self, on_top: bool) -> None: ...

    def resize(self, width: int, height: int) -> None: ...


class WmctrlApplier:
    """Always-on-top through wmctrl (X11 only)."""

    def __init__(self, title: str = WINDOW_TITLE, runner: Callable[[list[str]], int] | None = None) -> None:
        self.title = title
        self.on_top = False
        self._run = runner or (lambda cmd: subprocess.run(cmd, check=False, capture_output=True).returncode)
        self.supported = runner is not None or (is_x11() and shutil.which("wmctrl") is not None)

    def apply(self, on_top: bool) -> None:
        if not self.supported:
            return
        rc = self._run(["wmctrl", "-r", self.title, "-b", ("add" if on_top else "remove") + ",above"])
        if rc == 0:
            self.on_top = on_top

    def resize(self, width: int, height: int) -> None:
        if self.supported:
            self._run(["wmctrl", "-r", self.title, "-e", f"0,-1,-1,{width},{height}"])


class PywebviewApplier:
    """Always-on-top through pywebview's `window.on_top` (needs a WM that honours it: X11)."""

    def __init__(self, window: Any = None, supported: bool | None = None) -> None:
        self.window = window
        self.supported = is_x11() if supported is None else supported
        self.on_top = False

    def apply(self, on_top: bool) -> None:
        if self.window is None or not self.supported:
            return
        self.window.on_top = on_top
        self.on_top = on_top

    def resize(self, width: int, height: int) -> None:
        if self.window is not None:
            self.window.resize(width, height)  # works on Wayland too (a client may resize itself)


def sync_once(post: Callable[[str, dict], dict], applier: PinApplier, last_size: list | None = None) -> None:
    """One heartbeat: report capability/state, apply the desired pin state and window size.

    `last_size` (a one-element list kept by the caller) remembers the (mode, positions) already applied,
    so the window is resized only when the user toggles compact/full.
    """
    reply = post("/api/v1/window/client", {"supported": applier.supported, "on_top": applier.on_top})
    desired = bool(reply.get("desired"))
    if applier.supported and desired != applier.on_top:
        applier.apply(desired)
    if last_size is not None and "mode" in reply:
        want = (reply["mode"], int(reply.get("positions", 1)))
        if want != (last_size[0] if last_size else None):
            applier.resize(*window_size(*want))  # also on the first heartbeat: the window opens with a placeholder size
            last_size[:] = [want]


def _make_post(base_url: str) -> Callable[[str, dict], dict]:
    def post(path: str, body: dict) -> dict:
        req = urllib.request.Request(base_url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=2) as r:
            return json.loads(r.read())

    return post


def _sync_loop(base_url: str, applier: PinApplier, stop: threading.Event) -> None:
    post = _make_post(base_url)
    last_size: list = []
    while not stop.wait(1.0):
        try:
            sync_once(post, applier, last_size)
        except OSError:
            pass  # server restarting: keep trying


def _wait_until_up(url: str, timeout: float = 30.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url + "/api/v1/config", timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def run_window_client(url: str) -> int:
    """Open the app window on `url` and keep the pin state in sync. Blocks until the window closes."""
    if not _wait_until_up(url):
        log.error("server %s is not reachable", url)
        return 1
    stop = threading.Event()
    try:
        import webview  # pywebview (python3-gi + WebKitGTK on the Pi)
    except ImportError:
        webview = None

    if webview is not None:
        applier: Any = PywebviewApplier()
        win = webview.create_window(WINDOW_TITLE, url, width=820, height=300, min_size=(600, 200), resizable=True)
        applier.window = win
        threading.Thread(target=_sync_loop, args=(url, applier, stop), daemon=True).start()
        try:
            webview.start()  # blocks until the window is closed
        finally:
            stop.set()
        return 0

    exe = shutil.which("chromium-browser") or shutil.which("chromium") or shutil.which("google-chrome")
    if exe is None:
        log.warning("neither pywebview nor Chromium found; opening the default browser (no pin button)")
        webbrowser.open(url)
        return 0
    applier = WmctrlApplier(title=WINDOW_TITLE)
    threading.Thread(target=_sync_loop, args=(url, applier, stop), daemon=True).start()
    try:
        subprocess.run([exe, f"--app={url}", "--autoplay-policy=no-user-gesture-required", "--noerrdialogs",
                        "--disable-session-crashed-bubble", "--disable-features=Translate,TranslateUI", "--user-data-dir=" + os.path.expanduser("~/.cache/tactmon-chromium")],
                       check=False)
    finally:
        stop.set()
    return 0


# ------------------------------------------------------------ an older copy is still running --
def probe_instance(host: str, port: int, timeout: float = 1.5) -> dict | None:
    """The program already answering on this port: {"shift_open": bool}, or None when the port is free / not ours."""
    base = f"http://{host}:{port}"
    try:
        with urllib.request.urlopen(base + "/api/v1/config", timeout=timeout) as r:
            json.loads(r.read())  # only this program answers with its own JSON here
        with urllib.request.urlopen(base + "/api/v1/state", timeout=timeout) as r:
            state = json.loads(r.read())
    except (OSError, ValueError):
        return None
    return {"shift_open": bool(state.get("shift") or state.get("recovery"))}


def ask_replace(info: dict) -> bool:
    """Ask whether the running copy should be closed so this one can open. Anything unclear means: keep it."""
    text = ("TACK_CONTROL đang chạy.\n\n"
            "Ở bản này cửa sổ và chương trình đếm là MỘT tiến trình: đóng bản cũ là đóng cả hai.\n"
            + ("ĐANG CÓ CA làm việc: ca sẽ dừng đếm và chờ 'Tiếp tục ca' ở lần mở sau.\n" if info["shift_open"] else "")
            + "\nĐóng bản đang chạy và mở bản mới?")
    title = "TACK_CONTROL đang chạy"
    if os.name == "nt":  # portable: ok (guarded by os.name)
        import ctypes

        MB_YESNO, MB_ICONQUESTION, MB_TOPMOST, MB_DEFBUTTON2 = 0x4, 0x20, 0x40000, 0x100
        answer = ctypes.windll.user32.MessageBoxW(0, text, title, MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_DEFBUTTON2)  # portable: ok
        return answer == 6  # IDYES
    if shutil.which("zenity") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        env = {**os.environ, "LC_ALL": "C.UTF-8"}
        return subprocess.run(["zenity", "--question", "--title", title, "--text", text, "--ok-label", "Đóng và mở lại",
                               "--cancel-label", "Giữ nguyên"], env=env, capture_output=True).returncode == 0
    if sys.stdin and sys.stdin.isatty():
        return input(text + " [y/N] ").strip().lower() == "y"
    return False


def listening_pid(port: int) -> int | None:
    """The process that listens on a local TCP port."""
    try:
        if os.name == "nt":  # portable: ok (guarded by os.name)
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10).stdout
            for line in out.splitlines():
                cols = line.split()
                if len(cols) >= 5 and cols[3] == "LISTENING" and cols[1].rsplit(":", 1)[-1] == str(port):
                    return int(cols[4])
        else:
            out = subprocess.run(["ss", "-ltnp", f"sport = :{port}"], capture_output=True, text=True, timeout=10).stdout
            import re

            m = re.search(r"pid=(\d+)", out)
            return int(m.group(1)) if m else None
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def stop_instance(port: int) -> bool:
    """Close the running copy (and its window) and wait until the port is free."""
    pid = listening_pid(port)
    if pid is None or pid == os.getpid():
        return False
    if os.name == "nt":  # portable: ok (guarded by os.name)
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15)
    else:
        import signal

        os.kill(pid, signal.SIGTERM)  # portable: ok (guarded by os.name)
    for _ in range(40):
        if listening_pid(port) is None:
            return True
        time.sleep(0.25)
    return False


def may_start(host: str, port: int, probe=probe_instance, ask=ask_replace, stop=stop_instance) -> bool:
    """False when an older copy runs and the user wants it kept (this copy must then not start)."""
    info = probe(host, port)
    if info is None:
        return True
    if not ask(info):
        log.info("an older copy is running on port %s: kept", port)
        return False
    if not stop(port):
        log.error("could not close the older copy on port %s", port)
        return False
    return True


def run_window(settings: Any, args: Any, clock: Any) -> int:
    """`python -m tactmon --window`: backend and window in one process."""
    import uvicorn

    from .__main__ import build_app

    if not may_start(settings.host, settings.port):
        return 0

    app, _ctrl, _source, _sim = build_app(settings, clock, getattr(args, "random_sim", False), getattr(args, "seed", None),
                                          getattr(args, "sim_mean_pct", None))
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning"))
    thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    thread.start()
    try:
        return run_window_client(f"http://{settings.host}:{settings.port}")
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def main(argv: list[str] | None = None) -> int:
    """`python -m tactmon.window_client [--url http://127.0.0.1:8000]`"""
    ap = argparse.ArgumentParser(prog="tactmon-window", description="Desktop window for the tact monitor")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    args = ap.parse_args(argv)
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return run_window_client(args.url)


if __name__ == "__main__":
    sys.exit(main())
