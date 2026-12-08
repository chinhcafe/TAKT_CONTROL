# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Tact-time monitor for production stations, running on a Raspberry Pi 400 (Pi OS Bookworm 64-bit), developed and tested on a Windows PC first. One Pi manages 1..N "positions"; each completion signal (GPIO / USB button / simulated) is counted against a target tact. UI text is **Vietnamese**; code, identifiers and comments are **English**. Design, decisions and the assumptions made on the owner's behalf: `ARCHITECTURE.md` (Vietnamese; section 5b = line/hub) — read it before changing behaviour. Pi deployment: `docs/DEPLOY_PI.md`. Latest result report: `docs/REPORT.md`.

## Commands

Windows dev machine; bare `python` is the Microsoft Store shim, use the venv (Python 3.14 on PC, code must stay valid for 3.11 on the Pi).

```
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -e .[web,dev]
.venv\Scripts\python -m pytest -q                                   # whole suite (~25 s; test_simulator.py is the slow part)
.venv\Scripts\python -m pytest tests/test_hold_noise.py::test_short_signal_is_rejected_and_does_not_reset_the_timer -q   # one test
.venv\Scripts\python -m tactmon --config config/demo.yaml --db data/demo.db --sim-speed 30 --sim-start 11:44 --random-sim   # live demo on :8000 (dev mode, random worker, fast clock)
.venv\Scripts\python scripts\simulate_shift.py --seed 7             # virtual 8 h shift through the whole stack, prints a report
.venv\Scripts\python scripts\screenshots.py                         # re-shoot docs/screenshots (Edge via Playwright, temp DB)
.venv\Scripts\python tools\line_demo.py --keep                   # hub + 3 stations as separate processes on :8800.. (admin / hub-admin-demo-1)
.venv\Scripts\python tools\pi_verify.py line                      # the same line as a pass/fail check (also runs on a PC)
deploy\windows\run_dev.bat                       # the app from source on this PC, with its window (run_dev.bat test = pytest, run_dev.bat web = browser)
deploy\windows\build_exe.bat                     # dist\TACK_CONTROL\TACK_CONTROL.exe (onedir, no console) + dist\TACK_CONTROL-win64.zip
deploy\windows\deploy_to_pi.bat setup | test | verify all | verify line | verify ui   # real Raspberry Pi over SSH (target in deploy/windows/pi_target.ini, not committed)
deploy\windows\deploy_to_pi.bat deploy [ADDR] | check | reboot   # field install: config/config.yaml, start at boot, station window (takt.sh deploy; double-click deploy_field.bat)
bash deploy/pi/bootstrap_pi.sh                   # on the Pi, with Internet: clone/pull the public repo over HTTPS, then takt.sh deploy
tools\pack_pi.bat pack [FILE.xlsx] [--force] | check | list   # offline Pi package dist\TACK_CONTROL-pi-v*.tar.gz: code + line file + aarch64 wheels + cai_dat.sh
deploy\windows\deploy_to_pi.bat line-import FILE.xlsx [STATION] | line-export   # line configuration file into / out of the Pi
.venv\Scripts\python -m tactmon.linefile template|check|guide|import|export FILE.xlsx   # the same from source
```

## Architecture (the part that needs several files to see)

Dependency direction is one-way: `core` ← `storage`, `signals` ← `service`, `hub` ← `web`. `src/tactmon/core/` is pure (no I/O, no threads, no DB, no UI) and must stay that way.

* **Time model** (`core/clock.py`, `core/breaks.py`): everything is an `Instant(mono, utc)`. Durations come from the monotonic clock; wall-clock UTC only locates a span on the day timeline (which break windows apply) and is stamped on records. `BreakSchedule.effective_seconds` = monotonic span minus overlap with break windows (local time-of-day, may cross midnight, adjacent windows merge). Tests inject `FakeClock`; never call `time`/`datetime.now` inside `core`. `ScaledClock` is dev-only (demo).
* **Engine** (`core/position.py`, `core/shift.py`): `PositionEngine` state machine IDLE / RUNNING / HOLD. Every public call first runs `_accrue(now)`, adding *effective* seconds in small increments to exactly one bucket (running, hold, or the changeover/idle gap), so results do not depend on tick frequency. Only running time raises the cumulative target `floor(Σ run_effective / run_target_tact)`. Mutating methods do not touch the DB: they **return records** (`CycleRecord`, `RunOpened/Closed`, `HoldOpened/Closed`, `GapClosed`) that the service layer persists.
* **Noise / plausibility** (`core/limits.py`, `PositionEngine.signal`): filter order = not started → on hold → on break → hard debounce → cycle floor. A signal below `floor_pct` of the target tact is rejected as noise WITHOUT resetting the cycle timer (so the real signal still measures from the true boundary); the first cycle after Start is only flagged, never rejected. Cycles above `ceiling_pct` are counted but flagged. Flagged cycles are excluded from the "worker cycle" mean.
* **Persistence** (`storage/`): stdlib sqlite3, forward-only migrations in `schema.py` (comments are stripped before splitting on `;`). `events` is an append-only log with a station-wide `seq` cursor; an undo is a new `undo` row pointing at `ref_uuid`, never an update. Runs copy the product fields. `core/summary.py` rebuilds every end-of-shift number from stored rows (a test checks it equals the live engine numbers).
* **Controller** (`service/controller.py`): the only entry point for UI/API/signal threads. One RLock; every mutation = engine call + persist + checkpoint in one transaction. Crash recovery: an open shift found at start-up waits for resume/discard (signals not counted meanwhile); outage time is never counted; discard closes the shift at `last_seen_utc`. Also owns manager-editable "tunables": YAML defaults overridden by the `settings` table (`config.apply_tunables` validates on a copy, then commits).
* **Web** (`web/app.py` + `web/static/`): FastAPI REST `/api/v1`, WebSocket snapshots, vanilla-JS UI (no CDN). Admin endpoints verify `X-Admin-Token` on the server (`service/auth.py`: scrypt, forced first-run password change, 5 failures → 30 s lock, 120 s idle expiry). The browser extrapolates clocks between pushes using the snapshot `rate`. Always-on-top is a handshake: the desktop window client (`launcher.py`) heartbeats `/api/v1/window/client` and applies the desired state.
* **Signals** (`signals/`): `SignalSource` emits `SignalEvent(channel_id, Instant)` stamped at the hardware edge; channel→position map comes from config. `GpioSource` (gpiozero+lgpio, active-low, falling edge) and `EvdevSource` (grabbed USB device) import their libraries lazily and are tested with fake devices. `SignalHost` (`signals/host.py`) runs the one source and re-wires it at runtime (`PUT /api/v1/admin/signals`; failed switch keeps the old source); the hardware check counts events there and never forwards them to the controller. The settings are the `signals` tunable (validated in `config.validate_signals`). `devsim.py` is the random worker used by tests, demo and report.

* **Traceability** (schema v3): the controller keeps a per-shift context (line, station, worker per position) and `Repository.apply(records, ctx)` copies it onto every `events`/`runs`/`holds` row, so the central collector needs no joins and roster/name edits never rewrite history. Shifts cannot start without a worker per position (`require_worker`, default true; tests set it false).
* **UI modes**: `body[data-ui="compact"|"full"]` (default compact, only on the operating screen; dialogs are always full). The browser reports the mode to `/api/v1/window/mode` and the window client resizes the window. Tile labels have a full and a short variant (`labelShort`).
* **Line / hub** (schema v4; design in ARCHITECTURE.md 5b): the hub is just a station with `hub.enabled` (`--hub`): same process and SQLite file, extra `hub_*` tables, `src/tactmon/hub/` (`store` data, `auth` leader accounts, `service` report assembly, `api` routes under `/api/v1/hub`). A paired station (`service/sync.py` `LineSync`) queues a JSON snapshot of every row it writes into `sync_log` **inside the same transaction** (`Repository.apply` → `_log`), pushes batches to `/hub/ingest`, and deletes up to the hub's `ack_seq`; the reply carries `config_version` and the station pulls line config (`apply_line_config`). Keys the line manages (`LINE_MANAGED`, rows with `source='line'`) are locked at a paired station (`ManagedByLine` → 409); a station always keeps working offline on its cached config. Each push also carries live accumulators (`status_for_hub`) because an open run has no `effective_s` in the log yet: the hub uses them for the open shift and `build_shift_summary` for closed ones. `core/line_report.py` is pure. The hub uses its **own SQLite connection + lock** (`_HubDb`); never route hub code through `repo._db` (shared-connection races corrupted reads). Worker hand-over = `worker_changes` + the worker stamped on each later row. Not built on purpose: andon, NG/rework, production orders.
* **Line file** (`linefile/`, ARCHITECTURE.md 5c): `xlsx.py` reads/checks/writes, `plan.py` (pure) computes what an import changes; preview and apply share it and the apply carries the preview's digest. The DB stays the running truth. Writes: `StationController.apply_line_file` (one transaction, `source='local'` only, refused during a shift) and `hub/linefile.py` (through `HubStore`). Vietnamese sheet/column names live in `linefile/text_vi.py`, the per-column rules in `linefile/guide_vi.py` (change them together with the checks in `xlsx.py`); errors are codes (web sentences: `strings.vi.js` `linefile.issues`, CLI: `text_vi.MESSAGES` — keep both). The web component `static/linefile.js` is shared by station and hub. `openpyxl` is imported lazily on purpose. The whole file is kept in `meta.linefile_doc` so a Pi can change its station on its own screen (`line_stations`, `apply_station_change`; `linefile_station_pending` blocks `start_shift` until one is chosen). Never commit a `.xlsx` (worker names).
* **Pi testing** (`deploy/windows/deploy_to_pi.bat`, `deploy/pi/takt.sh`, `tools/pi_verify.py`): the Pi is SHARED with S-DESK (own folder, venv, port 8100). Always `cd` into the project before running python on the Pi (`~/socket.py` shadows the stdlib from the home folder); venv uses `--system-site-packages` (apt's lgpio/evdev) so `websockets>=13` must be a declared dependency.

## Conventions

* Every UI string lives in `web/static/strings.vi.js`; the backend returns stable codes (`not_started`, `hold_reason_required`, ...), never Vietnamese sentences (hold-reason labels and encouragement lines are *data*: config / `messages.json`).
* Engine logic changes need a pytest case with `FakeClock`. Required scenarios: breaks across midnight, product change mid-shift, signals while on break / not started, late signals, debounce, restart recovery (also while on hold).
* UI work follows the owner's `ui-design-direction` skill: one hero per screen, role-based type scale (floor 12 px), one colour = one meaning, nothing clipped, then screenshot at 1000×640 / 1366×768 / 1920×1080 and read the images.
* Hardware note: GPIO tolerates 3.3 V only; 12/24 V factory signals need an optocoupler/relay.
* `graphify-out/` (knowledge graph) is generated; query it with `/graphify query "..."` and refresh with `/graphify . --update`.
