"""Station side of the line link: pairing, store-and-forward data push, config pull.

Design (docs/DE_XUAT_DAY_CHUYEN.md):
  * Pairing once with a code made on the hub; afterwards every request carries the station id and a secret token.
  * Every changed row is queued in the station's SQLite (`sync_log`, the outbox). A batch is sent every
    `sync_interval_s`; the hub acknowledges the highest `seq` and the station deletes up to it. Hub down or
    network cut: rows simply stay queued and go out later (the hub upserts by key, so no loss and no duplicates).
  * The ingest reply carries the hub's `config_version`; when it differs the station pulls the line config and
    installs it. If the hub is unreachable the station keeps running on the last installed config.
No third-party HTTP library: urllib only (one less dependency on the Pi).
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
from typing import Callable

from ..core.clock import iso_utc
from ..core.models import TactError
from .controller import StationController

log = logging.getLogger(__name__)

Transport = Callable[[str, str, str, dict | None, dict], "tuple[int, dict | None]"]


class SyncError(TactError):
    code = "sync_error"


def urllib_transport(method: str, base: str, path: str, body: dict | None, headers: dict) -> tuple[int, dict | None]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, None


class LineSync:
    def __init__(self, ctrl: StationController, transport: Transport | None = None) -> None:
        self.ctrl = ctrl
        self.transport = transport or urllib_transport
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._fails = 0

    # --------------------------------------------------------------- pairing --
    def pair(self, hub_url: str, code: str) -> dict:
        """Exchange the pairing code for a token, then install the line config. Raises SyncError."""
        hub_url = hub_url.strip().rstrip("/")
        if not hub_url.startswith(("http://", "https://")):
            raise SyncError("the hub address must start with http:// or https://")
        s = self.ctrl.settings
        try:
            status, body = self.transport("POST", hub_url, "/api/v1/hub/pair",
                                          {"code": code, "station_id": s.station_id, "station_name": s.station_name}, {})
        except OSError as exc:
            raise SyncError(f"hub not reachable: {exc}") from exc
        if status != 200 or not body:
            raise SyncError((body or {}).get("message") or f"pairing refused (HTTP {status})")
        self.ctrl.bind_line(hub_url, body["line_id"], body["token"])
        self.ctrl.apply_line_config(body["config"])
        self.ensure_running()
        return body

    def unpair(self) -> None:
        self.stop()
        self.ctrl.unbind_line()

    # ----------------------------------------------------------------- loop ---
    def run_once(self) -> bool:
        """One push + pull round. Returns True when the hub answered."""
        creds = self.ctrl.line_credentials()
        if creds is None:
            return False
        hub_url, _line_id, station_id, token = creds
        headers = {"X-Station-Id": station_id, "X-Station-Token": token}
        batch = self.ctrl.outbox_batch(500)
        body = {"rows": batch, "status": self.ctrl.status_for_hub(), "sent_utc": iso_utc(self.ctrl.clock.now().utc),
                "station_name": self.ctrl.settings.station_name}
        try:
            status, reply = self.transport("POST", hub_url, "/api/v1/hub/ingest", body, headers)
            if status == 401:
                raise SyncError("the hub no longer accepts this station (unpaired?)")
            if status != 200 or reply is None:
                raise SyncError(f"hub answered HTTP {status}")
            if batch:
                self.ctrl.outbox_ack(int(reply["ack_seq"]))
            if int(reply["config_version"]) != self.ctrl.line_info()["version"]:
                st, cfg = self.transport("GET", hub_url, "/api/v1/hub/config", None, headers)
                if st == 200 and cfg:
                    self.ctrl.apply_line_config(cfg)
            self.ctrl.record_sync(True)
            self._fails = 0
            return True
        except (OSError, SyncError, KeyError, ValueError) as exc:
            self._fails += 1
            self.ctrl.record_sync(False, str(exc))
            log.warning("line sync failed (%s); %d row(s) stay queued", exc, self.ctrl.line_info()["outbox"])
            return False

    def _loop(self) -> None:
        interval = max(0.2, float(self.ctrl.settings.hub.sync_interval_s))
        while not self._stop.wait(min(interval * (2 ** min(self._fails, 4)), 60.0) if self._fails else interval):
            try:
                self.run_once()
            except Exception:
                log.exception("unexpected error in the line sync loop")

    def ensure_running(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="line-sync", daemon=True)
        self._thread.start()

    def start_if_paired(self) -> None:
        if self.ctrl.line_credentials() is not None:
            self.ensure_running()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
