"""Band battery and charging.

How we tell the band is charging, best evidence first:
  1. The band says so. Sensor Bio's phone SDK reports `batteryLevel` and `charging`;
     a companion app can pass them on (POST /api/band/device-state). A `charging`
     field in /v1/device-info would be used the same way if Sensor Bio adds one.
  2. The battery level between syncs. /v1/device-info has `battery_percentage` but no
     charging flag, so a level that goes up means charging and one that goes down
     means it's off the charger. At 100% the level stops moving, so the charge
     counts as over once the level drops or new steps arrive (band back on the wrist).
  3. No battery level at all (the recorded demo band): the wrist sensors. A band on
     the charger lies perfectly still and cools to room temperature, far below skin
     temperature. Sensor Bio bands also stop recording while they charge, so the
     other giveaway is a gap in the data that ends with the band several degrees
     colder than skin. The battery level is then estimated from those charges.

Charging time doesn't count as data: those minutes are "not worn" with no heart rate
or steps (data.py), no "sitting" builds up (movement.py), and live status shows
"Charging band" (presence.py). Notifications are in reminders.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import db

# ---- minute-level detection (no battery data)
STILL_SD = 0.005        # g: std of acceleration magnitude within the minute (a wrist is never this still awake)
COLD_C = 28.5           # skin under a band is ~31–35 °C; a band on a desk heads to room temperature
COLD_DROP_C = 4.0       # ...or this far below the person's own usual worn temperature
OFF_MIN = 15            # still and cold for at least this long
GAP_MIN = 15            # a recording gap at least this long...
RESTART_DROP_C = 2.5    # ...that ends this much colder than before it
RESTART_LOOK_MIN = 10   # (looking at the first readings after the gap)

# ---- estimated battery for recorded data
DRAIN_PER_H = 0.6       # ~7 days per charge
CHARGE_PER_MIN = 1.2    # empty to full in about 1.5 h

# ---- live
LOW_PCT = 20
FULL_PCT = 100
KEEP_DAYS = 3


def _runs(mask: pd.Series) -> list[tuple[int, int]]:
    """(start, end) positions of each run of True."""
    v = np.r_[False, mask.to_numpy(dtype=bool), False]
    edges = np.flatnonzero(v[1:] != v[:-1])
    return list(zip(edges[::2], edges[1::2]))


def detect(m: pd.DataFrame) -> pd.Series:
    """Per minute: was the band (probably) on its charger? Needs mag_sd, skin_temp, imu_samples."""
    out = pd.Series(False, index=m.index)
    if m.empty or "skin_temp" not in m or "mag_sd" not in m:
        return out
    temp = m.skin_temp.interpolate(limit=5, limit_area="inside")
    moving = m.mag_sd >= 0.02
    usual = float(temp[moving].median()) if temp[moving].notna().sum() >= 60 else 32.5
    cold = (temp <= COLD_C) | (temp <= usual - COLD_DROP_C)

    # 1) lying still and cold
    off = (m.mag_sd < STILL_SD) & cold
    for a, b in _runs(off):
        if b - a >= OFF_MIN:
            out.iloc[a:b] = True

    # 2) nothing recorded, and it came back cold
    gap = m.imu_samples.fillna(0) < 500 if "imu_samples" in m else m.mag_sd.isna()
    raw_t = m.skin_temp.to_numpy()
    for a, b in _runs(gap):
        if b - a < GAP_MIN:
            continue
        before = raw_t[max(0, a - 30):a]
        after = raw_t[b:b + RESTART_LOOK_MIN]
        before = before[~np.isnan(before)]
        after = after[~np.isnan(after)]
        if not len(after):
            continue
        came_back = after.min()
        if came_back <= COLD_C or (len(before) and before[-5:].mean() - came_back >= RESTART_DROP_C):
            out.iloc[a:b] = True
    return out


def estimate_battery(charging: pd.Series) -> pd.Series:
    """Battery % per minute for recorded data: drains while off the charger, fills on it."""
    level, out = 100.0, np.empty(len(charging))
    drain = DRAIN_PER_H / 60
    for i, c in enumerate(charging.to_numpy(dtype=bool)):
        level = min(100.0, level + CHARGE_PER_MIN) if c else max(0.0, level - drain)
        out[i] = level
    return pd.Series(np.floor(out + 1e-9), index=charging.index)


# ------------------------------------------------------------------ readings
def _bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.lower() in ("charging", "true", "yes", "full"):
        return True
    if isinstance(v, str) and v.lower() in ("discharging", "not_charging", "false", "no"):
        return False
    return None


def _reading_live(user_id: int) -> dict | None:
    from . import sensorbio
    dev = ((sensorbio.get(user_id, "/v1/device-info", cache=False) or {}).get("devices") or [{}])[0]
    level = dev.get("battery_percentage")
    if level is None:
        return None
    ts = dev.get("last_battery_info_updated_at_ts") or dev.get("last_data_uploaded_at_ts")
    at = datetime.fromtimestamp(ts / 1000, timezone.utc) if ts else datetime.now(timezone.utc)
    flag = next((_bool(dev[k]) for k in ("charging", "is_charging", "charging_state", "battery_state")
                 if k in dev and _bool(dev[k]) is not None), None)
    return {"at": at, "level": int(round(float(level))), "charging": flag, "source": "band" if flag is not None else "battery"}


def _demo_series(derived: str) -> tuple[pd.Series, pd.Series]:
    from .data import _load
    m = _load(derived)[0]
    charging = m["charging"] if "charging" in m else detect(m)
    return charging, estimate_battery(charging)


def _reading_demo(user_id: int, now: datetime) -> dict:
    from .config import TZ
    from .data import RealSource
    from .presence import user_tz
    src = RealSource()
    charging, level = _demo_series(src.derived)
    last = charging.index.max()
    local = now.astimezone(user_tz(user_id))
    t = pd.Timestamp(f"{last.date()} {local.strftime('%H:%M')}", tz=TZ)
    if t > last:
        t -= pd.Timedelta(days=1)
    i = charging.index.get_indexer([t], method="ffill")[0]
    return {"at": now.replace(second=0, microsecond=0), "level": int(level.iloc[i]),
            "charging": bool(charging.iloc[i]), "source": "sensors"}


def report(user_id: int, level: int | None, charging: bool | None, at: datetime | None = None) -> None:
    """The phone app passing on what the band itself says (Sensor Bio SDK)."""
    at = at or datetime.now(timezone.utc)
    if level is None:
        prev = db.q1("SELECT level FROM battery_snapshots WHERE user_id=? ORDER BY at DESC LIMIT 1", user_id)
        level = prev["level"] if prev else None
    if level is None:
        return
    _store(user_id, {"at": at, "level": level, "charging": charging, "source": "app"})


def _store(user_id: int, r: dict) -> None:
    db.ex("INSERT OR IGNORE INTO battery_snapshots (user_id, at, level, charging, source) VALUES (?,?,?,?,?)",
          user_id, _iso(r["at"]), int(r["level"]), None if r["charging"] is None else int(r["charging"]), r["source"])
    db.ex("DELETE FROM battery_snapshots WHERE user_id=? AND at<?",
          user_id, _iso(r["at"] - timedelta(days=KEEP_DAYS)))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ state
def open_session(user_id: int) -> dict | None:
    return db.q1("SELECT * FROM charge_sessions WHERE user_id=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1", user_id)


def last_session(user_id: int) -> dict | None:
    return db.q1("SELECT * FROM charge_sessions WHERE user_id=? ORDER BY id DESC LIMIT 1", user_id)


def _steps_since(user_id: int, since: str) -> bool:
    """New steps synced after `since` (from movement.py's snapshots): the band is back on a wrist."""
    rows = db.q("SELECT day, steps FROM step_snapshots WHERE user_id=? AND synced_at>=? ORDER BY synced_at",
                user_id, since)
    return any(r["day"] == rows[0]["day"] and r["steps"] > rows[0]["steps"] for r in rows[1:]) if rows else False


def _judge(user_id: int) -> tuple[bool, str] | None:
    snaps = db.q("SELECT * FROM battery_snapshots WHERE user_id=? ORDER BY at DESC LIMIT 2", user_id)
    if not snaps:
        return None
    latest = snaps[0]
    if latest["charging"] is not None:
        return bool(latest["charging"]), "band" if latest["source"] in ("band", "app") else "sensors"
    session = open_session(user_id)
    prev = snaps[1] if len(snaps) > 1 else None
    if prev and latest["level"] > prev["level"]:
        return True, "battery"
    if prev and latest["level"] < prev["level"]:
        return False, "battery"
    if session and _steps_since(user_id, session["started_at"]):
        return False, "steps"
    return bool(session), "battery"


def update(user_id: int, now: datetime | None = None) -> dict | None:
    """Take a reading, open or close a charge, and return the state. Never raises."""
    now = now or datetime.now(timezone.utc)
    link = db.q1("SELECT provider FROM band_links WHERE user_id=?", user_id)
    if not link:
        return None
    try:
        r = _reading_demo(user_id, now) if link["provider"] == "demo" else _reading_live(user_id)
    except Exception:
        r = None
    if r:
        _store(user_id, r)
    verdict = _judge(user_id)
    if verdict is None:
        return None
    charging, how = verdict
    latest = db.q1("SELECT * FROM battery_snapshots WHERE user_id=? ORDER BY at DESC LIMIT 1", user_id)
    session = open_session(user_id)
    if charging and not session:
        # a rising level means it went on the charger at (or before) the previous reading
        prev = db.q1("SELECT * FROM battery_snapshots WHERE user_id=? AND at<? ORDER BY at DESC LIMIT 1",
                     user_id, latest["at"])
        start = prev["at"] if how == "battery" and prev else latest["at"]
        db.ex("INSERT INTO charge_sessions (user_id, started_at, start_level, source) VALUES (?,?,?,?)",
              user_id, start, prev["level"] if how == "battery" and prev else latest["level"], how)
    elif not charging and session:
        db.ex("UPDATE charge_sessions SET ended_at=?, end_level=? WHERE id=?", latest["at"], latest["level"], session["id"])
    return state(user_id)


def state(user_id: int) -> dict | None:
    """From what's stored: level, charging or not, since when, and how we know."""
    latest = db.q1("SELECT * FROM battery_snapshots WHERE user_id=? ORDER BY at DESC LIMIT 1", user_id)
    if not latest:
        return None
    session = open_session(user_id)
    last = last_session(user_id)
    return {
        "level": latest["level"], "at": latest["at"], "charging": bool(session),
        "since": session["started_at"] if session else None,
        "how": (session or {}).get("source") or ("band" if latest["source"] in ("band", "app") else latest["source"]),
        "estimated": latest["source"] == "sensors",
        "low": latest["level"] <= LOW_PCT and not session,
        "full": latest["level"] >= FULL_PCT,
        "last_charge_ended": last["ended_at"] if last and last["ended_at"] else None,
    }


def is_charging(user_id: int) -> bool:
    return open_session(user_id) is not None


def forget(user_id: int) -> None:
    """A different band (or none): its battery history no longer applies."""
    db.ex("DELETE FROM battery_snapshots WHERE user_id=?", user_id)
    db.ex("DELETE FROM charge_sessions WHERE user_id=?", user_id)
