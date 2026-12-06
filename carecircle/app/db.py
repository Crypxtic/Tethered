"""SQLite storage. Plain sqlite3 keeps the hackathon setup dependency-free;
the schema maps 1:1 onto Postgres if this grows up."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    data_source  TEXT,                 -- JSON spec, NULL = supporter without a band
    paused_until TEXT                  -- ISO time; while set, nothing is shared
);
CREATE TABLE IF NOT EXISTS circles (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('care','peer','buddy')),
    focus_user INTEGER REFERENCES users(id),   -- care circles form around one person
    created_by INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS memberships (
    circle_id INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    user_id   INTEGER NOT NULL REFERENCES users(id),
    role      TEXT NOT NULL CHECK (role IN ('focus','supporter','peer')),
    PRIMARY KEY (circle_id, user_id)
);
-- What a person shares with a circle, per category. Default (no row) = off.
CREATE TABLE IF NOT EXISTS share_settings (
    user_id   INTEGER NOT NULL REFERENCES users(id),
    circle_id INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    category  TEXT NOT NULL CHECK (category IN ('overall','sleep','recovery','activity','stress','presence','mobility')),
    level     TEXT NOT NULL CHECK (level IN ('off','summary','trend')),
    PRIMARY KEY (user_id, circle_id, category)
);
CREATE TABLE IF NOT EXISTS signals (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    day        TEXT NOT NULL,
    kind       TEXT NOT NULL,
    category   TEXT NOT NULL,
    severity   INTEGER NOT NULL,
    payload    TEXT NOT NULL,      -- full Signal JSON incl. evidence (owner-only)
    UNIQUE (user_id, day, kind)
);
CREATE TABLE IF NOT EXISTS prompts (     -- "maybe check in on X" for a supporter
    id          INTEGER PRIMARY KEY,
    circle_id   INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    to_user     INTEGER NOT NULL REFERENCES users(id),
    about_user  INTEGER NOT NULL REFERENCES users(id),
    signal_id   INTEGER REFERENCES signals(id),
    created_at  TEXT NOT NULL,
    text        TEXT NOT NULL,
    suggestions TEXT NOT NULL,       -- JSON list of message ideas
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','acted','dismissed'))
);
CREATE TABLE IF NOT EXISTS messages (    -- check-ins, replies and asks for support
    id         INTEGER PRIMARY KEY,
    circle_id  INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    from_user  INTEGER NOT NULL REFERENCES users(id),
    to_user    INTEGER REFERENCES users(id),   -- NULL = whole circle
    kind       TEXT NOT NULL CHECK (kind IN ('checkin','reply','ask','note')),
    body       TEXT NOT NULL,
    reply_to   INTEGER REFERENCES messages(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS nudges (      -- private suggestions to the wearer
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    kind       TEXT NOT NULL,
    text       TEXT NOT NULL,
    action     TEXT,                   -- JSON, e.g. {"type":"reach_out","user_id":3}
    status     TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS audit_log (   -- who looked at whose data
    id        INTEGER PRIMARY KEY,
    at        TEXT NOT NULL,
    viewer    INTEGER NOT NULL REFERENCES users(id),
    subject   INTEGER NOT NULL REFERENCES users(id),
    circle_id INTEGER REFERENCES circles(id),
    what      TEXT NOT NULL
);
-- ---------------------------------------------------------------- website accounts
-- A login for a person in `users`. Kept separate so circles/signals code never
-- touches credentials.
CREATE TABLE IF NOT EXISTS accounts (
    user_id       INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    onboarded_at  TEXT                    -- set once setup (band + profile) is finished
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,          -- sha256 of the cookie value; raw token never stored
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
-- How a person's band is connected. One active link per user.
CREATE TABLE IF NOT EXISTS band_links (
    user_id        INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    provider       TEXT NOT NULL CHECK (provider IN ('sensorbio','demo')),
    external_id    TEXT,                  -- Sensor Bio user id
    access_token   TEXT,
    refresh_token  TEXT,
    token_expires  TEXT,
    linked_at      TEXT NOT NULL,
    last_synced_at TEXT,
    status         TEXT NOT NULL DEFAULT 'ok'   -- ok | needs_relink
);
CREATE TABLE IF NOT EXISTS oauth_states (   -- CSRF state for the Sensor Bio redirect
    state      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS health_profiles (
    user_id            INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    birth_date         TEXT,
    sex                TEXT,
    height_cm          REAL,
    weight_kg          REAL,
    units              TEXT NOT NULL DEFAULT 'metric',
    conditions         TEXT,              -- JSON list of strings
    medications        TEXT,              -- JSON list of strings
    allergies          TEXT,              -- JSON list of strings
    emergency_name     TEXT,
    emergency_phone    TEXT,
    goal_steps         INTEGER,
    goal_sleep_min     INTEGER,
    updated_at         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_cache (      -- short-lived Sensor Bio responses
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key        TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    body       TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
-- ---------------------------------------------------------------- history + baseline
-- Every day we've ever seen for a person, kept so the baseline can grow past
-- what the band API returns in one call.
CREATE TABLE IF NOT EXISTS daily_metrics (
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    date           TEXT NOT NULL,
    steps          REAL, sleep_min REAL, resting_hr REAL, resting_hrv REAL,
    sleep_score    REAL, recovery_score REAL, activity_score REAL, bed_hour REAL,
    source         TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    PRIMARY KEY (user_id, date)
);
-- A row each time someone's status changes (state or the set of notes).
CREATE TABLE IF NOT EXISTS status_history (
    id        INTEGER PRIMARY KEY,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    at        TEXT NOT NULL,
    day       TEXT NOT NULL,
    state     TEXT NOT NULL,             -- steady | off | rough
    text      TEXT NOT NULL,
    signals   TEXT NOT NULL,             -- JSON list of full Signal dicts (owner-only detail)
    baseline  TEXT NOT NULL              -- JSON baseline used for the comparison
);
CREATE TABLE IF NOT EXISTS status_cache (    -- latest evaluated status, for group views
    user_id    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    checked_at TEXT NOT NULL,
    payload    TEXT NOT NULL
);
-- ---------------------------------------------------------------- groups
CREATE TABLE IF NOT EXISTS circle_invites (
    code       TEXT PRIMARY KEY,
    circle_id  INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    max_uses   INTEGER NOT NULL,
    uses       INTEGER NOT NULL DEFAULT 0,
    revoked    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS group_messages (  -- the group's chat timeline
    id         INTEGER PRIMARY KEY,
    circle_id  INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    from_user  INTEGER REFERENCES users(id),     -- NULL for system lines
    to_user    INTEGER REFERENCES users(id),     -- nudges: who it's for
    kind       TEXT NOT NULL CHECK (kind IN ('text','nudge','system')),
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS group_messages_circle ON group_messages (circle_id, id);
CREATE TABLE IF NOT EXISTS group_reads (
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    circle_id    INTEGER NOT NULL REFERENCES circles(id) ON DELETE CASCADE,
    last_read_id INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, circle_id)
);
CREATE TABLE IF NOT EXISTS circle_meta (     -- extra group fields, kept off the core table
    circle_id  INTEGER PRIMARY KEY REFERENCES circles(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
-- ---------------------------------------------------------------- activity + notifications
-- Each person's own log: their status changes, nudges sent/received, group events,
-- and status updates others shared with them (stored already privacy-filtered).
CREATE TABLE IF NOT EXISTS activity_log (
    id        INTEGER PRIMARY KEY,
    owner     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    at        TEXT NOT NULL,
    kind      TEXT NOT NULL,
    actor     INTEGER REFERENCES users(id),
    subject   INTEGER REFERENCES users(id),
    circle_id INTEGER REFERENCES circles(id) ON DELETE SET NULL,
    summary   TEXT NOT NULL,
    detail    TEXT                         -- JSON
);
CREATE INDEX IF NOT EXISTS activity_owner ON activity_log (owner, at);
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL,
    body       TEXT,
    link       TEXT,
    created_at TEXT NOT NULL,
    read_at    TEXT
);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications (user_id, id);
CREATE TABLE IF NOT EXISTS user_settings (     -- small per-person preferences (timezone, reminders)
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS step_snapshots (     -- today's step total as of each band sync we've seen
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    synced_at TEXT NOT NULL,                     -- when the band's data was uploaded (UTC)
    day       TEXT NOT NULL,                     -- the person's local date
    steps     INTEGER NOT NULL,
    PRIMARY KEY (user_id, synced_at)
);
CREATE TABLE IF NOT EXISTS battery_snapshots (  -- band battery level as of each reading (charging.py)
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    at        TEXT NOT NULL,                     -- when the band reported it (UTC)
    level     INTEGER NOT NULL,                  -- percent
    charging  INTEGER,                           -- 1/0 when the band says; NULL when we have to work it out
    source    TEXT NOT NULL,                     -- band | app | battery | sensors (estimated from wrist sensors)
    PRIMARY KEY (user_id, at)
);
CREATE TABLE IF NOT EXISTS charge_sessions (    -- each time the band was on its charger
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    started_at    TEXT NOT NULL,
    ended_at      TEXT,                          -- NULL while charging
    start_level   INTEGER,
    end_level     INTEGER,
    source        TEXT NOT NULL,                 -- how we knew: band | battery | sensors
    full_notified TEXT                           -- when we said "fully charged"
);
CREATE INDEX IF NOT EXISTS charge_sessions_user ON charge_sessions(user_id, id);
CREATE TABLE IF NOT EXISTS band_commands (     -- buzzes waiting for the phone app to pass to the band
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    kind         TEXT NOT NULL,                -- haptic
    pattern      TEXT NOT NULL,                -- zeroed | hold_done | complete
    delivered_at TEXT
);
CREATE TABLE IF NOT EXISTS mobility_sessions (  -- shoulder mobility checks
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    side         TEXT NOT NULL,                  -- left | right
    source       TEXT NOT NULL,                  -- phone | band | practice
    status       TEXT NOT NULL DEFAULT 'started',-- started | zeroed | done | failed
    zeroed_at    TEXT,
    calibration  TEXT,                           -- JSON: the stored "zero" readings and reference
    completed_at TEXT,
    results      TEXT,                           -- JSON: per-movement angles, positions, verdicts
    summary      TEXT                            -- JSON: overall verdict
);
CREATE INDEX IF NOT EXISTS mobility_user ON mobility_sessions (user_id, id);
CREATE TABLE IF NOT EXISTS mobility_readings (  -- raw accelerometer readings, gzip JSON
    session_id INTEGER NOT NULL REFERENCES mobility_sessions(id) ON DELETE CASCADE,
    phase      TEXT NOT NULL,                    -- zero | exercise
    steps      TEXT,                             -- JSON: [{movement, start, end}] (ms, same clock as t)
    data       BLOB NOT NULL,
    PRIMARY KEY (session_id, phase)
);
CREATE TABLE IF NOT EXISTS org_link_requests ( -- "please link my band through the organization"
    user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    requested_at TEXT NOT NULL,
    email        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sim_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Columns added after a table first shipped. SQLite can't add CHECKs later, so
# new values live in new columns. Each runs once; "duplicate column" is ignored.
MIGRATIONS = [
    "ALTER TABLE band_links ADD COLUMN auth_mode TEXT NOT NULL DEFAULT 'oauth'",  # oauth | org
    "ALTER TABLE group_messages ADD COLUMN meta TEXT",                            # JSON, e.g. {"type": "bedtime"}
    "ALTER TABLE mobility_sessions ADD COLUMN upload_token TEXT",                 # band: the phone app's upload key
    "ALTER TABLE mobility_sessions ADD COLUMN markers TEXT",                      # band: zero + step times (epoch ms)
]

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_path: Path | None = None


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    global _conn, _path
    with _lock:
        path = Path(path or DB_PATH)
        if _conn is None or _path != path:
            path.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA foreign_keys = ON")
            _conn.executescript(SCHEMA)
            for m in MIGRATIONS:
                try:
                    _conn.execute(m)
                except sqlite3.OperationalError as e:
                    if "duplicate column" not in str(e):
                        raise
            _widen_share_categories(_conn)
            _path = path
        return _conn


def reset(path: Path | str | None = None) -> sqlite3.Connection:
    global _conn
    with _lock:
        p = Path(path or DB_PATH)
        if _conn is not None:
            _conn.close()
            _conn = None
        if p.exists():
            p.unlink()
        return connect(p)


@contextmanager
def tx():
    c = connect()
    with _lock:
        c.execute("BEGIN")
        try:
            yield c
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise


def q(sql: str, *args) -> list[dict]:
    with _lock:
        return [dict(r) for r in connect().execute(sql, args).fetchall()]


def q1(sql: str, *args) -> dict | None:
    rows = q(sql, *args)
    return rows[0] if rows else None


def ex(sql: str, *args) -> int:
    with _lock:
        cur = connect().execute(sql, args)
        return cur.lastrowid


def jdump(x) -> str:
    return json.dumps(x, default=str)


def jload(s):
    return None if s is None else json.loads(s)


def _widen_share_categories(conn: sqlite3.Connection) -> None:
    """Older databases only allow the original share categories (a CHECK constraint
    SQLite can't alter), so rebuild share_settings once to allow 'mobility'."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='share_settings'").fetchone()
    if not row or "'mobility'" in row[0]:
        return
    new = row[0].replace("'presence')", "'presence','mobility')")
    with conn:
        conn.execute("ALTER TABLE share_settings RENAME TO share_settings_old")
        conn.execute(new)
        conn.execute("INSERT INTO share_settings SELECT * FROM share_settings_old")
        conn.execute("DROP TABLE share_settings_old")


def setting(user_id: int, key: str, default: str | None = None) -> str | None:
    row = q1("SELECT value FROM user_settings WHERE user_id=? AND key=?", user_id, key)
    return row["value"] if row else default


def set_setting(user_id: int, key: str, value: str) -> None:
    ex("""INSERT INTO user_settings VALUES (?,?,?) ON CONFLICT(user_id, key)
          DO UPDATE SET value=excluded.value""", user_id, key, value)
