"""Private reminders, checked every few minutes by a background loop (main.py).

  bedtime  "start winding down", ~30 min before usual bedtime, once a day      (setting bedtime_reminder)
  move     "get up and move", after 30+ min with no new steps across syncs,
           then every 60 min while that lasts                                  (setting move_reminder)
  water    "drink some water", every hour they're awake                        (setting water_reminder)
  battery  "charge your band" once it's down to 20% (once per charge), and
           "fully charged, ready to wear" when it reaches 100% on the charger  (setting battery_reminder)

All on by default, all only for people with a band, never during their usual sleep hours
(a battery note that comes due then waits until they're up).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import activity, charging, db, movement, presence
from .auth import iso

LEAD_MIN = 30            # bedtime: remind this long before usual bedtime
SLACK_MIN = 20           # ...give or take, since the loop runs every few minutes
BEDTIME_COOLDOWN_H = 12
MOVE_REPEAT_MIN = 60     # while still sitting, remind again after this long
WATER_EVERY_MIN = 60
WATER_AFTER_WAKE_MIN = 30

FULL_STILL_RELEVANT_H = 2   # "ready to wear" is pointless once it's been back on for a while

KINDS = {"bedtime": "bedtime_reminder", "move": "move_reminder", "water": "water_reminder",
         "battery": "battery_reminder"}


def enabled(user_id: int, kind: str = "bedtime") -> bool:
    return db.setting(user_id, KINDS[kind], "on") != "off"


def settings(user_id: int) -> dict:
    return {KINDS[k]: enabled(user_id, k) for k in KINDS}


def due(user_id: int, now: datetime | None = None) -> dict | None:
    bt = presence.bedtime(user_id, now)
    if -(LEAD_MIN + SLACK_MIN) <= bt["minutes_from_bedtime"] <= -(LEAD_MIN - SLACK_MIN):
        return bt
    return None


def awake_hours(bt: dict) -> bool:
    """Not in their usual sleep hours, and not in the first half hour after usually waking."""
    if bt["in_sleep_hours"]:
        return False
    since_wake = bt["minutes_from_bedtime"] - bt["sleep_min"] - 30
    return not (0 <= since_wake < WATER_AFTER_WAKE_MIN)


def _last(user_id: int, kind: str) -> datetime | None:
    v = db.setting(user_id, f"last_{kind}")
    return datetime.fromisoformat(v) if v else None


def _send(user_id: int, kind: str, title: str, body: str, log: str, detail: dict, now: datetime) -> None:
    db.set_setting(user_id, f"last_{kind}", iso(now))
    activity.notify(user_id, kind, title, body, "/dashboard")
    activity.log(user_id, kind, log, actor=user_id, subject=user_id, detail=detail, at=iso(now))


def _bedtime(uid: int, now: datetime, bt: dict) -> bool:
    if not due(uid, now):
        return False
    last = _last(uid, "bedtime_reminder")
    if last and now - last < timedelta(hours=BEDTIME_COOLDOWN_H):
        return False
    _send(uid, "bedtime_reminder", "Time to start winding down 🌙",
          f"You usually fall asleep around {bt['usual_time']}.",
          f"Wind-down reminder (usual bedtime {bt['usual_time']})",
          {"usual_time": bt["usual_time"], "source": bt["source"]}, now)
    return True


def _move(uid: int, now: datetime, bt: dict, st: dict | None) -> bool:
    if not st or not st["sitting"] or not awake_hours(bt):
        return False
    last = _last(uid, "move_reminder")
    if last and last >= datetime.fromisoformat(st["still_since"]) and now - last < timedelta(minutes=MOVE_REPEAT_MIN):
        return False
    mins = st["still_min"]
    when = f"{mins} minutes" if mins < 90 else f"about {round(mins / 60)} hours"
    _send(uid, "move_reminder", "Time to get up and move 🚶",
          f"No new steps in your last {when} of band data. A short walk or stretch helps.",
          f"Move reminder: no new steps for {mins} min", {"still_min": mins, "steps_today": st["steps_today"]}, now)
    return True


def _water(uid: int, now: datetime, bt: dict) -> bool:
    if not awake_hours(bt):
        return False
    last = _last(uid, "water_reminder")
    if last and now - last < timedelta(minutes=WATER_EVERY_MIN - 3):   # loop jitter
        return False
    _send(uid, "water_reminder", "Time for some water 💧", "A glass of water now keeps you going.",
          "Water reminder", {}, now)
    return True


def _battery(uid: int, now: datetime, bt: dict, b: dict | None) -> int:
    if not b or bt["in_sleep_hours"]:
        return 0
    sent = 0
    how = " (estimated)" if b["estimated"] else ""
    # low: once per discharge, i.e. not again until it has been on the charger
    if b["low"]:
        last = _last(uid, "battery_low")
        charged = charging.last_session(uid)
        if not last or (charged and _utc(charged["started_at"]) > _utc(last)):
            _send(uid, "battery_low", f"Your band is at {b['level']}%{how} 🔋",
                  "Time to charge it, so it keeps tracking your sleep and activity.",
                  f"Battery reminder: band at {b['level']}%", {"level": b["level"], "how": b["how"]}, now)
            sent += 1
    # full: once per charge, while it's still on the charger or only just came off
    s = charging.last_session(uid)
    if s and not s["full_notified"] and b["full"]:
        ended = s["ended_at"] and _utc(s["ended_at"])
        if (s["start_level"] is None or s["start_level"] < charging.FULL_PCT) and (
                not ended or now - ended < timedelta(hours=FULL_STILL_RELEVANT_H)):
            db.ex("UPDATE charge_sessions SET full_notified=? WHERE id=?", iso(now), s["id"])
            _send(uid, "battery_full", f"Your band is fully charged{how} ⚡",
                  "It's at 100% and ready to wear. Put it back on so your data keeps coming in.",
                  "Band fully charged", {"level": b["level"], "how": b["how"]}, now)
            sent += 1
    return sent


def _utc(v: str | datetime) -> datetime:
    dt = datetime.fromisoformat(v) if isinstance(v, str) else v
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def send_due(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    sent = 0
    for row in db.q("SELECT user_id FROM band_links"):
        uid = row["user_id"]
        bt = presence.bedtime(uid, now)
        movement.record(uid, now)              # always record, so the dashboard can show sitting time
        b = charging.update(uid, now)          # new steps end a charge; sitting time and status depend on it
        st = movement.state(uid, now)
        if enabled(uid, "battery"):
            sent += _battery(uid, now, bt, b)
        if enabled(uid, "bedtime"):
            sent += _bedtime(uid, now, bt)
        if enabled(uid, "move"):
            sent += _move(uid, now, bt, st)
        if enabled(uid, "water"):
            sent += _water(uid, now, bt)
    return sent
