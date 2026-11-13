"""Schema + forward-only migrations. Bump SCHEMA_VERSION and append to MIGRATIONS."""

SCHEMA_VERSION = 4

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE meta (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE products (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        code          TEXT NOT NULL UNIQUE,
        name          TEXT NOT NULL,
        target_tact_s REAL NOT NULL CHECK (target_tact_s > 0),
        active        INTEGER NOT NULL DEFAULT 1,
        updated_utc   TEXT NOT NULL
    );

    CREATE TABLE shift_profiles (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL UNIQUE,
        start_time  TEXT,                       -- 'HH:MM' local, only to suggest a profile
        end_time    TEXT,
        breaks_json TEXT NOT NULL DEFAULT '[]', -- [["12:00","12:30"], ...] max 3
        active      INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE shifts (
        id           TEXT PRIMARY KEY,
        station_id   TEXT NOT NULL,
        profile_id   INTEGER,
        profile_json TEXT NOT NULL,             -- snapshot: later profile edits never change history
        started_utc  TEXT NOT NULL,
        ended_utc    TEXT,
        status       TEXT NOT NULL CHECK (status IN ('open', 'closed')),
        end_reason   TEXT                       -- manual | recovered_discard
    );
    CREATE INDEX shifts_status ON shifts(status);

    -- One run = one product on one position, from Start to Stop/end of shift.
    -- Product fields are copied: catalogue edits never rewrite history.
    CREATE TABLE runs (
        id                TEXT PRIMARY KEY,
        shift_id          TEXT NOT NULL,
        position_id       TEXT NOT NULL,
        run_no            INTEGER NOT NULL,
        product_code      TEXT NOT NULL,
        product_name      TEXT NOT NULL,
        target_tact_s     REAL NOT NULL,
        started_utc       TEXT NOT NULL,
        ended_utc         TEXT,
        effective_s       REAL,
        break_s           REAL,
        abandoned_cycle_s REAL
    );
    CREATE INDEX runs_shift ON runs(shift_id, position_id);

    -- Time not running: changeover (Stop -> Start) or idle (before first Start / after last Stop).
    CREATE TABLE gaps (
        id          TEXT PRIMARY KEY,
        shift_id    TEXT NOT NULL,
        position_id TEXT NOT NULL,
        kind        TEXT NOT NULL CHECK (kind IN ('changeover', 'idle')),
        started_utc TEXT NOT NULL,
        ended_utc   TEXT NOT NULL,
        effective_s REAL NOT NULL
    );
    CREATE INDEX gaps_shift ON gaps(shift_id, position_id);

    -- Append-only event log. seq is a station-wide monotonically increasing cursor
    -- (future central collector: GET /api/v1/events?after_seq=N).
    CREATE TABLE events (
        seq           INTEGER PRIMARY KEY AUTOINCREMENT,
        uuid          TEXT NOT NULL UNIQUE,
        station_id    TEXT NOT NULL,
        shift_id      TEXT,
        run_id        TEXT,
        position_id   TEXT NOT NULL,
        kind          TEXT NOT NULL CHECK (kind IN ('normal', 'manual', 'ignored', 'undo')),
        ts_utc        TEXT NOT NULL,
        tact_s        REAL,                     -- effective seconds, NULL for manual/ignored/undo
        target_tact_s REAL,                     -- target at that moment
        reason        TEXT,                     -- ignored: not_started | on_break | debounce | ...
        ref_uuid      TEXT                      -- undo: the event being cancelled
    );
    CREATE INDEX events_shift ON events(shift_id, position_id, seq);

    -- Latest accumulators of the open shift, for power-loss recovery.
    CREATE TABLE checkpoints (
        shift_id   TEXT PRIMARY KEY,
        state_json TEXT NOT NULL,
        saved_utc  TEXT NOT NULL                -- = "last seen alive"
    );
    """,
    2: """
    -- plausibility flag of an abnormal cycle: 'short' | 'long' (NULL = normal)
    ALTER TABLE events ADD COLUMN flag TEXT;

    -- run effective_s excludes holds, hold_s is the paused time inside the run
    -- NOTE: statements are split on the semicolon character, so never put one in a comment.
    ALTER TABLE runs ADD COLUMN hold_s REAL;

    -- Unplanned stops ("chế độ chờ"). A cause is mandatory when a hold ends.
    CREATE TABLE holds (
        id          TEXT PRIMARY KEY,
        shift_id    TEXT NOT NULL,
        position_id TEXT NOT NULL,
        run_id      TEXT,
        started_utc TEXT NOT NULL,
        ended_utc   TEXT,
        effective_s REAL,                       -- excludes planned breaks
        reason      TEXT,                       -- reason code (see settings.hold_reasons) or 'shift_end'
        note        TEXT
    );
    CREATE INDEX holds_shift ON holds(shift_id, position_id);

    -- Manager-edited settings (JSON per key); they override the YAML file.
    CREATE TABLE settings (
        key         TEXT PRIMARY KEY,
        value_json  TEXT NOT NULL,
        updated_utc TEXT NOT NULL
    );
    """,
    3: """
    -- Production traceability: every record carries line, station, position, worker and product.
    -- NOTE: statements are split on the semicolon character, so never put one in a comment.

    -- Worker roster per position (code + full name), maintained by the leader.
    CREATE TABLE workers (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        position_id TEXT NOT NULL,
        code        TEXT NOT NULL,
        name        TEXT NOT NULL,
        active      INTEGER NOT NULL DEFAULT 1,
        updated_utc TEXT NOT NULL,
        UNIQUE (position_id, code)
    );

    -- Who worked where during a shift (snapshot: later roster edits never rewrite history).
    CREATE TABLE shift_workers (
        shift_id      TEXT NOT NULL,
        position_id   TEXT NOT NULL,
        position_name TEXT NOT NULL,
        worker_code   TEXT NOT NULL,
        worker_name   TEXT NOT NULL,
        PRIMARY KEY (shift_id, position_id)
    );

    ALTER TABLE shifts ADD COLUMN line_name TEXT;
    ALTER TABLE shifts ADD COLUMN station_name TEXT;

    ALTER TABLE runs ADD COLUMN position_name TEXT;
    ALTER TABLE runs ADD COLUMN worker_code TEXT;
    ALTER TABLE runs ADD COLUMN worker_name TEXT;

    ALTER TABLE holds ADD COLUMN position_name TEXT;
    ALTER TABLE holds ADD COLUMN worker_code TEXT;
    ALTER TABLE holds ADD COLUMN worker_name TEXT;

    -- Events are denormalised on purpose: the central collector reads them by seq and needs no joins.
    ALTER TABLE events ADD COLUMN line_name TEXT;
    ALTER TABLE events ADD COLUMN station_name TEXT;
    ALTER TABLE events ADD COLUMN position_name TEXT;
    ALTER TABLE events ADD COLUMN worker_code TEXT;
    ALTER TABLE events ADD COLUMN worker_name TEXT;
    ALTER TABLE events ADD COLUMN product_code TEXT;
    ALTER TABLE events ADD COLUMN product_name TEXT;
    """,
    4: """
    -- Line level (hub) and shift hand-over. NOTE: statements are split on the semicolon character, so never put one in a comment.

    -- Where a catalogue / roster entry comes from: local (edited on this station) or line (pushed by the line hub).
    ALTER TABLE products ADD COLUMN source TEXT NOT NULL DEFAULT 'local';
    ALTER TABLE shift_profiles ADD COLUMN source TEXT NOT NULL DEFAULT 'local';
    ALTER TABLE workers ADD COLUMN source TEXT NOT NULL DEFAULT 'local';

    -- A worker takes over a position in the middle of a shift (events carry the worker at the time).
    CREATE TABLE worker_changes (
        id               TEXT PRIMARY KEY,
        shift_id         TEXT NOT NULL,
        position_id      TEXT NOT NULL,
        position_name    TEXT,
        worker_code      TEXT NOT NULL,
        worker_name      TEXT NOT NULL,
        prev_worker_code TEXT,
        at_utc           TEXT NOT NULL,
        line_name        TEXT,
        station_name     TEXT
    );
    CREATE INDEX worker_changes_shift ON worker_changes(shift_id, position_id);

    -- Station outbox: every changed row (full snapshot as JSON) waits here until the hub acknowledges it.
    CREATE TABLE sync_log (
        seq          INTEGER PRIMARY KEY AUTOINCREMENT,
        tbl          TEXT NOT NULL,
        key          TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    -- ---- hub side (used only when this station is the line hub) ----
    CREATE TABLE hub_lines (
        id              TEXT PRIMARY KEY,
        name            TEXT NOT NULL,
        mode            TEXT NOT NULL CHECK (mode IN ('flow', 'independent')),
        current_product TEXT,
        config_version  INTEGER NOT NULL DEFAULT 1,
        config_json     TEXT NOT NULL DEFAULT '{}',
        updated_utc     TEXT NOT NULL,
        active          INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE hub_stations (
        station_id     TEXT PRIMARY KEY,
        line_id        TEXT NOT NULL,
        station_name   TEXT,
        station_order  INTEGER NOT NULL DEFAULT 1,
        token_hash     TEXT NOT NULL,
        paired_utc     TEXT NOT NULL,
        last_seen_utc  TEXT,
        clock_offset_s REAL,
        status_json    TEXT
    );
    CREATE INDEX hub_stations_line ON hub_stations(line_id);

    CREATE TABLE hub_pairing (
        code_hash     TEXT PRIMARY KEY,
        line_id       TEXT NOT NULL,
        station_order INTEGER NOT NULL DEFAULT 1,
        expires_utc   TEXT NOT NULL
    );

    -- Latest snapshot of every row a station ever sent (upsert by station + table + key = idempotent).
    CREATE TABLE hub_rows (
        station_id   TEXT NOT NULL,
        tbl          TEXT NOT NULL,
        key          TEXT NOT NULL,
        shift_id     TEXT,
        payload_json TEXT NOT NULL,
        PRIMARY KEY (station_id, tbl, key)
    );
    CREATE INDEX hub_rows_shift ON hub_rows(station_id, shift_id);

    CREATE TABLE hub_users (
        username      TEXT PRIMARY KEY,
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL CHECK (role IN ('admin', 'leader')),
        display_name  TEXT,
        must_change   INTEGER NOT NULL DEFAULT 1,
        active        INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE hub_user_lines (
        username TEXT NOT NULL,
        line_id  TEXT NOT NULL,
        PRIMARY KEY (username, line_id)
    );
    """,
}
