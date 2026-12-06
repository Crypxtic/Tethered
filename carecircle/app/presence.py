"""What someone is doing right now (asleep, working out, around, band not syncing)
and where they are relative to their usual bedtime.

Sensor Bio switched off its live-state stream (/v1/timeseries/biometrics/cm) on
30 Sep 2026, so for real bands this is pieced together from what still exists:
  * /v1/activities  workout sessions with start/end times and a name ("Run")
  * /v1/steps       recent step records → moving or not
  * /v1/biometrics  recent heart-rate readings → band is on and syncing
  * /v1/device-info last upload time
  * the person's usual bedtime and sleep length (baseline.py)
Data only arrives after the phone app syncs, so "asleep" during someone's usual
sleep hours is an inference and is labelled as one.

Demo bands replay the recorded week: the same clock time on the latest recorded day.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd

from . import db, sensorbio
from . import signals as S
from .config import TZ
from .data import demo_band_source, recorded

BUCKET_MS = 5 * 60_000            # API windows are rounded so responses cache for a few minutes
ACTIVE_WITHIN_MIN = 15            # a workout that ended this recently still counts as "now"
RECENT_WORKOUT_MIN = 90
MOVING_WITHIN_MIN = 30
OFFLINE_AFTER_H = 3
DEFAULT_BED_HOUR = 23.0           # 11 pm, until we've seen a few of their nights
BEDTIME_WINDOW = (-30, 180)       # minutes around usual bedtime when a bedtime nudge makes sense


def demo_source(user_id: int):
    link = db.q1("""SELECT b.external_id, u.data_source FROM band_links b JOIN users u ON u.id=b.user_id
                    WHERE b.user_id=? AND b.provider='demo'""", user_id)
    if not link:
        return recorded(None)
    return demo_band_source(link["external_id"], db.jload(link["data_source"]) if link["data_source"] else None)


def user_tz(user_id: int) -> ZoneInfo:
    try:
        return ZoneInfo(db.setting(user_id, "tz", TZ))
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(TZ)


def _baseline(user_id: int) -> dict:
    row = db.q1("SELECT payload FROM status_cache WHERE user_id=?", user_id)
    return (db.jload(row["payload"]) or {}).get("baseline", {}) if row else {}


# ------------------------------------------------------------------ bedtime
def bedtime(user_id: int, now: datetime | None = None) -> dict:
    """Usual bedtime and how far `now` (their local time) is from it, in minutes."""
    tz = user_tz(user_id)
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    b = _baseline(user_id).get("bed_hour") or {}
    personal = b.get("value") is not None and b.get("source") == "personal"
    bed = float(b["value"]) if personal else DEFAULT_BED_HOUR
    bed_min = round((bed % 24) * 60)
    now_min = local.hour * 60 + local.minute
    diff = (now_min - bed_min + 720) % 1440 - 720   # in [-720, 720)
    sleep_min = (_baseline(user_id).get("sleep_min") or {}).get("value") or 480
    return {
        "usual_hour": round(bed % 24, 2),
        "usual_time": f"{bed_min // 60:02d}:{bed_min % 60:02d}",
        "source": "personal" if personal else "default",
        "minutes_from_bedtime": diff,
        "in_window": BEDTIME_WINDOW[0] <= diff <= BEDTIME_WINDOW[1],
        "in_sleep_hours": 0 <= diff <= sleep_min + 30,
        "sleep_min": int(sleep_min),
        "local_time": local.strftime("%H:%M"),
    }


# ------------------------------------------------------------------ Sensor Bio
def _recent(user_id: int, path: str, since_ms: int, max_pages: int = 4) -> list[dict]:
    """Records after `since_ms`. These endpoints page oldest-first."""
    out, cursor = [], since_ms
    for _ in range(max_pages):
        body = sensorbio.get(user_id, path, {"last-timestamp": cursor, "limit": 500}) or {}
        rows = body.get("data") or []
        out += rows
        nxt = (body.get("links") or {}).get("next")
        if not rows or not nxt:
            break
        cursor = max(r.get("timestamp") or 0 for r in rows)
    return out


def _window_start(now_ms: int, hours: float) -> int:
    return (now_ms // BUCKET_MS) * BUCKET_MS - int(hours * 3600_000)


def recent_heart_rate(user_id: int) -> dict | None:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    rows = [r for r in _recent(user_id, "/v1/biometrics", _window_start(now_ms, 3)) if r.get("bpm")]
    if not rows:
        return None
    last = max(rows, key=lambda r: r["timestamp"])
    return {"bpm": last["bpm"], "at": datetime.fromtimestamp(last["timestamp"] / 1000, timezone.utc).isoformat()}


def _workout_label(name: str) -> tuple[str, str]:
    n = (name or "").lower()
    if "run" in n or "jog" in n:
        return "Out for a run", "🏃"
    if "walk" in n or "hike" in n:
        return "Out for a walk", "🚶"
    if "cycl" in n or "bike" in n:
        return "Out on a ride", "🚴"
    if "swim" in n:
        return "Swimming", "🏊"
    return "Working out", "💪"


def _finished(name: str) -> str:
    n = (name or "").lower()
    for keys, text in ((("run", "jog"), "Finished a run"), (("walk", "hike"), "Back from a walk"),
                       (("cycl", "bike"), "Finished a ride"), (("swim",), "Finished a swim")):
        if any(k in n for k in keys):
            return text
    return "Finished a workout"


def _live(user_id: int, now: datetime) -> dict:
    now_ms = int(now.timestamp() * 1000)
    bt = bedtime(user_id, now)

    # 1) a workout session that's going on or just ended
    sessions = _recent(user_id, "/v1/activities", _window_start(now_ms, 6), max_pages=2)
    latest = None
    for s in sessions:
        ends = [a.get("end_time") for a in s.get("activities") or [] if a.get("end_time")]
        starts = [a.get("start_time") for a in s.get("activities") or [] if a.get("start_time")]
        end = max(ends) if ends else s.get("timestamp")
        if end and (latest is None or end > latest["end"]):
            latest = {"name": s.get("name") or (s.get("activities") or [{}])[0].get("likely_name") or "",
                      "end": end, "start": min(starts) if starts else end}
    if latest:
        ago = (now_ms - latest["end"]) / 60_000
        detail, emoji = _workout_label(latest["name"])
        if ago <= ACTIVE_WITHIN_MIN:
            return {"status": "active", "label": "Working out", "detail": detail, "emoji": emoji,
                    "workout": latest["name"] or "Workout",
                    "since": datetime.fromtimestamp(latest["start"] / 1000, timezone.utc).isoformat()}
        recent_workout = (latest["name"] or "a workout", ago) if ago <= RECENT_WORKOUT_MIN else None
    else:
        recent_workout = None

    # 2) moving / band on recently?
    since = _window_start(now_ms, 2)
    steps = [r for r in _recent(user_id, "/v1/steps", since) if (r.get("steps") or 0) > 0]
    beats = [r for r in _recent(user_id, "/v1/biometrics", _window_start(now_ms, 3)) if r.get("bpm")]
    last_move = max((r["timestamp"] for r in steps), default=0)
    last_beat = max((r["timestamp"] for r in beats), default=0)
    moving_recently = now_ms - last_move <= MOVING_WITHIN_MIN * 60_000

    dev = ((sensorbio.get(user_id, "/v1/device-info") or {}).get("devices") or [{}])[0]
    upload = dev.get("last_data_uploaded_at_ts") or max(last_move, last_beat) or None

    # 3) usual sleep hours and not moving → probably asleep
    if bt["in_sleep_hours"] and not moving_recently and not (latest and (now_ms - latest["end"]) < 60 * 60_000):
        return {"status": "asleep", "label": "Likely asleep", "detail": "Usual sleep hours and not moving",
                "emoji": "💤", "inferred": True}
    if upload and now_ms - upload > OFFLINE_AFTER_H * 3600_000:
        hours = int((now_ms - upload) / 3600_000)
        return {"status": "offline", "label": "Band not syncing", "detail": f"No new data for {hours} h", "emoji": "🔌"}
    detail = None
    if recent_workout:
        name, ago = recent_workout
        detail = f"{_finished(name)} {int(ago)} min ago"
    return {"status": "around", "label": "Around", "detail": detail, "emoji": "🟢"}


# ------------------------------------------------------------------ demo
def _demo(user_id: int, now: datetime) -> dict:
    m = demo_source(user_id).minutes()
    last = m.index.max()
    local = now.astimezone(user_tz(user_id))
    t = pd.Timestamp(f"{last.date()} {local.strftime('%H:%M')}", tz=TZ)
    if t > last:
        t -= pd.Timedelta(days=1)
    p = S.presence(m, t)
    p["replayed_at"] = t.isoformat()
    if p["status"] == "active":
        p["label"] = "Working out"
    return p


# ------------------------------------------------------------------ public
def current(user_id: int, now: datetime | None = None) -> dict | None:
    """Live status for someone with a band, or None. Never raises for API trouble."""
    link = db.q1("SELECT provider FROM band_links WHERE user_id=?", user_id)
    if not link:
        return None
    now = now or datetime.now(timezone.utc)
    from .charging import state as battery
    b = battery(user_id)
    if b and b["charging"]:
        # on the charger: nothing the band says now is about the person. (The level stays
        # out of `detail`, which groups can see: they get no numbers.)
        return {"status": "charging", "label": "Charging band", "detail": None, "emoji": "🔌",
                "checked_at": now.isoformat(timespec="seconds")}
    try:
        p = _demo(user_id, now) if link["provider"] == "demo" else _live(user_id, now)
    except Exception:
        return {"status": "unknown", "label": "Status unavailable", "detail": None, "emoji": "❔"}
    p["checked_at"] = now.isoformat(timespec="seconds")
    return p
