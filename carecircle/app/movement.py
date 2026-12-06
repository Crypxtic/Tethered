"""Sitting detection from successive band syncs.

Every few minutes we note today's step total as of the band's latest sync
(`step_snapshots`). If a sync at least 30 minutes after the total last changed
still shows the same number, the person has probably been sitting since then.
"No new data" is not "no steps": we only judge from syncs that actually happened.
Time on the charger never counts as sitting: while charging there's no judgement,
and afterwards the count starts again when the charge ended (charging.py).

Live bands: /v1/steps since local midnight + /v1/device-info for the sync time.
Demo bands: the recording, replayed at the same clock time (like presence.py).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from . import charging, db, presence, sensorbio
from .config import TZ
from .data import RealSource

SITTING_AFTER_MIN = 30
KEEP_DAYS = 2


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _reading_demo(user_id: int, now: datetime) -> dict:
    m = RealSource().minutes()
    last = m.index.max()
    local = now.astimezone(presence.user_tz(user_id))
    t = pd.Timestamp(f"{last.date()} {local.strftime('%H:%M')}", tz=TZ)
    if t > last:
        t -= pd.Timedelta(days=1)
    day = m[(m.index >= t.normalize()) & (m.index <= t)]
    # the replay "syncs" every minute; date it by the real clock so snapshots line up with now
    return {"steps": int(day.steps.fillna(0).sum()), "synced_at": now.replace(second=0, microsecond=0),
            "day": local.date().isoformat()}


def _reading_live(user_id: int, now: datetime) -> dict | None:
    tz = presence.user_tz(user_id)
    local = now.astimezone(tz)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    since = int(midnight.timestamp() * 1000)
    dev = ((sensorbio.get(user_id, "/v1/device-info", cache=False) or {}).get("devices") or [{}])[0]
    up = dev.get("last_data_uploaded_at_ts")
    if not up:
        return None
    synced = datetime.fromtimestamp(up / 1000, timezone.utc)
    if synced < midnight:                      # nothing synced yet today
        return {"steps": 0, "synced_at": synced, "day": local.date().isoformat()}
    rows, cursor = [], since
    for _ in range(20):
        body = sensorbio.get(user_id, "/v1/steps", {"last-timestamp": cursor, "limit": 500}, cache=False) or {}
        page = body.get("data") or []
        rows += page
        if not page or not (body.get("links") or {}).get("next"):
            break
        cursor = max(r.get("timestamp") or 0 for r in page)
    total = sum(int(r.get("steps") or 0) for r in rows if (r.get("timestamp") or 0) >= since)
    return {"steps": total, "synced_at": synced, "day": local.date().isoformat()}


def record(user_id: int, now: datetime | None = None) -> dict | None:
    """Take a reading and store it if it's from a sync we haven't seen. Never raises."""
    now = now or datetime.now(timezone.utc)
    link = db.q1("SELECT provider FROM band_links WHERE user_id=?", user_id)
    if not link:
        return None
    try:
        r = _reading_demo(user_id, now) if link["provider"] == "demo" else _reading_live(user_id, now)
    except Exception:
        return None
    if r:
        db.ex("INSERT OR IGNORE INTO step_snapshots VALUES (?,?,?,?)",
              user_id, _iso(r["synced_at"]), r["day"], r["steps"])
        db.ex("DELETE FROM step_snapshots WHERE user_id=? AND synced_at<?",
              user_id, _iso(now - timedelta(days=KEEP_DAYS)))
    return r


def state(user_id: int, now: datetime | None = None) -> dict | None:
    """From stored snapshots: how long today's step total has stayed the same."""
    now = now or datetime.now(timezone.utc)
    snaps = db.q("SELECT * FROM step_snapshots WHERE user_id=? ORDER BY synced_at DESC LIMIT 400", user_id)
    if not snaps:
        return None
    latest = snaps[0]
    since = latest["synced_at"]          # earliest sync showing the current total
    for s in snaps[1:]:
        if s["day"] != latest["day"] or s["steps"] != latest["steps"]:
            break
        since = s["synced_at"]
    last_sync = datetime.fromisoformat(latest["synced_at"])
    on_charger = charging.is_charging(user_id)
    last = charging.last_session(user_id)
    if last and last["ended_at"] and datetime.fromisoformat(last["ended_at"]) > datetime.fromisoformat(since):
        since = min(last["ended_at"], latest["synced_at"])   # sitting can only start once it's back on
    still_min = 0 if on_charger else max(0, int((last_sync - datetime.fromisoformat(since)).total_seconds() // 60))
    return {
        "steps_today": latest["steps"], "last_sync": latest["synced_at"], "still_since": since,
        "still_min": still_min, "sitting": still_min >= SITTING_AFTER_MIN, "charging": on_charger,
        "sync_age_min": int((now - last_sync).total_seconds() // 60),
    }


def check(user_id: int, now: datetime | None = None) -> dict | None:
    record(user_id, now)
    return state(user_id, now)
