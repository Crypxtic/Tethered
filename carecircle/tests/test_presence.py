"""Live status (working out / asleep / offline), bedtime nudges, wind-down reminders, time zone."""
from datetime import datetime, timedelta, timezone

import pytest

from app import db, presence, privacy, reminders, sensorbio

from .test_groups import fake_band, fake_days, group_with, mk  # noqa: F401  (fixtures)

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
ms = lambda dt: int(dt.timestamp() * 1000)  # noqa: E731


@pytest.fixture
def live(mk, monkeypatch):
    """A Sensor Bio-linked person in UTC whose API answers come from `api` (path -> data rows)."""
    c = mk("Ana")
    db.ex("INSERT INTO band_links (user_id, provider, linked_at, auth_mode) VALUES (?, 'sensorbio', '2026-12-01', 'oauth')", c.uid)
    db.set_setting(c.uid, "tz", "UTC")
    api = {"/v1/device-info": {"devices": [{"last_data_uploaded_at_ts": ms(NOW - timedelta(minutes=10))}]}}

    def get(uid, path, params=None, cache=True):
        v = api.get(path)
        return v if isinstance(v, dict) or v is None else {"data": v}
    monkeypatch.setattr(sensorbio, "get", get)
    c.api = api
    return c


def run(start, end, name="Run"):
    return {"name": name, "timestamp": ms(start), "activities": [{"start_time": ms(start), "end_time": ms(end)}]}


def test_running_now(live):
    live.api["/v1/activities"] = [run(NOW - timedelta(minutes=35), NOW - timedelta(minutes=3))]
    p = presence.current(live.uid, NOW)
    assert p["status"] == "active" and p["detail"] == "Out for a run" and p["emoji"] == "🏃"
    # summary sharing says "Working out" without naming the workout
    assert privacy.render_presence(p, "summary") == {"status": "active", "label": "Working out", "emoji": "⚡"}
    assert privacy.render_presence(p, "trend")["detail"] == "Out for a run"


def test_just_finished_a_run(live):
    live.api["/v1/activities"] = [run(NOW - timedelta(minutes=80), NOW - timedelta(minutes=40))]
    live.api["/v1/steps"] = [{"steps": 30, "timestamp": ms(NOW - timedelta(minutes=5))}]
    p = presence.current(live.uid, NOW)
    assert p["status"] == "around" and p["detail"] == "Finished a run 40 min ago"


def test_likely_asleep_in_usual_sleep_hours(live):
    night = datetime(2026, 12, 5, 2, 0, tzinfo=timezone.utc)   # 2 am, default bedtime 11 pm
    live.api["/v1/device-info"] = {"devices": [{"last_data_uploaded_at_ts": ms(night - timedelta(hours=4))}]}
    p = presence.current(live.uid, night)
    assert p["status"] == "asleep" and p["inferred"] and p["label"] == "Likely asleep"
    # ...but moving at 2 am means awake
    live.api["/v1/steps"] = [{"steps": 120, "timestamp": ms(night - timedelta(minutes=4))}]
    assert presence.current(live.uid, night)["status"] != "asleep"


def test_band_not_syncing(live):
    live.api["/v1/device-info"] = {"devices": [{"last_data_uploaded_at_ts": ms(NOW - timedelta(hours=5))}]}
    assert presence.current(live.uid, NOW)["status"] == "offline"


def test_api_trouble_is_not_an_error(live, monkeypatch):
    def boom(*a, **k):
        raise sensorbio.SensorBioError("down", 502)
    monkeypatch.setattr(sensorbio, "get", boom)
    assert presence.current(live.uid, NOW)["status"] == "unknown"


def test_bedtime_from_personal_baseline(mk, fake_band):  # noqa: F811
    ana = mk("Ana")
    fake_band(ana.uid, fake_days())           # bed_hour 23.5 every night
    ana.get("/api/dashboard")                 # computes the baseline
    db.set_setting(ana.uid, "tz", "UTC")
    b = presence.bedtime(ana.uid, datetime(2026, 12, 4, 23, 0, tzinfo=timezone.utc))
    assert b["usual_time"] == "23:30" and b["source"] == "personal"
    assert b["minutes_from_bedtime"] == -30 and b["in_window"]
    assert not presence.bedtime(ana.uid, datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc))["in_window"]


# ------------------------------------------------------------------ bedtime nudges
@pytest.fixture
def evening(mk, fake_band, monkeypatch):  # noqa: F811
    """Ana (band, usual bedtime 23:30 UTC) and Ben in a group; the clock reads `state['now']`."""
    ana, ben = mk("Ana"), mk("Ben")
    fake_band(ana.uid, fake_days())
    gid, _ = group_with(ana, ben)
    ana.get("/api/dashboard")
    db.set_setting(ana.uid, "tz", "UTC")
    state = {"now": datetime(2026, 12, 4, 23, 40, tzinfo=timezone.utc),
             "live": {"status": "around", "label": "Around", "detail": None, "emoji": "🟢"}}
    real_bed = presence.bedtime
    monkeypatch.setattr(presence, "bedtime", lambda uid, now=None: real_bed(uid, state["now"]))
    monkeypatch.setattr(presence, "current", lambda uid, now=None: dict(state["live"]))
    return ana, ben, gid, state


def card(c, gid, uid):
    return next(m for m in c.get(f"/api/groups/{gid}").json()["members"] if m["user_id"] == uid)


def test_bedtime_nudge_needs_sleep_sharing(evening):
    ana, ben, gid, _ = evening
    m = card(ben, gid, ana.uid)
    assert m["presence"]["label"] == "Around"       # presence is shared by default
    assert "bedtime" not in m and m["bedtime_nudge"] is None
    r = ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "Bed!", "kind": "bedtime"})
    assert r.status_code == 409


def test_bedtime_nudge_flow(evening):
    ana, ben, gid, state = evening
    ana.put(f"/api/groups/{gid}/sharing", json={"levels": {"sleep": "summary"}})
    m = card(ben, gid, ana.uid)
    assert m["bedtime"]["usual_time"] == "23:30" and m["bedtime_nudge"]["available"]

    r = ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "Sleep well 🌙", "kind": "bedtime"})
    assert r.status_code == 201
    note = ana.get("/api/notifications").json()["items"][0]
    assert "goodnight" in note["title"]
    msgs = ana.get(f"/api/groups/{gid}/messages").json()
    assert msgs[-1]["nudge_type"] == "bedtime"

    # once an evening
    assert card(ben, gid, ana.uid)["bedtime_nudge"]["reason"] == "sent"
    again = ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "Bed!", "kind": "bedtime"})
    assert again.status_code == 409
    # a regular nudge has its own cooldown
    assert ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "Hi"}).status_code == 201


def test_bedtime_nudge_only_near_bedtime_and_while_awake(evening):
    ana, ben, gid, state = evening
    ana.put(f"/api/groups/{gid}/sharing", json={"levels": {"sleep": "summary"}})
    state["now"] = datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc)
    assert card(ben, gid, ana.uid)["bedtime_nudge"]["reason"] == "not_yet"
    r = ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "Bed!", "kind": "bedtime"})
    assert r.status_code == 409 and "23:30" in r.json()["detail"]

    state["now"] = datetime(2026, 12, 5, 0, 30, tzinfo=timezone.utc)
    state["live"] = {"status": "asleep", "label": "Likely asleep", "detail": None, "emoji": "💤", "inferred": True}
    m = card(ben, gid, ana.uid)
    assert m["presence"]["status"] == "asleep" and m["presence"]["inferred"]
    assert m["bedtime_nudge"]["reason"] == "asleep"


# ------------------------------------------------------------------ private reminder + time zone
def test_wind_down_reminder(mk, fake_band):  # noqa: F811
    ana = mk("Ana")
    fake_band(ana.uid, fake_days())
    ana.get("/api/dashboard")
    db.set_setting(ana.uid, "tz", "UTC")
    ana.put("/api/me/settings", json={"move_reminder": False, "water_reminder": False})
    assert reminders.send_due(datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)) == 0   # too early
    at = datetime(2026, 12, 4, 23, 0, tzinfo=timezone.utc)                                # 30 min before 23:30
    assert reminders.send_due(at) == 1
    assert reminders.send_due(at + timedelta(minutes=5)) == 0                             # once an evening
    assert ana.get("/api/notifications").json()["items"][0]["title"].startswith("Time to start winding down")

    ana.put("/api/me/settings", json={"bedtime_reminder": False})
    assert ana.get("/api/me").json()["settings"]["bedtime_reminder"] is False
    db.ex("DELETE FROM notifications")
    assert reminders.send_due(at) == 0


def test_timezone(mk):
    ana = mk("Ana")
    assert ana.post("/api/me/timezone", json={"tz": "Asia/Tokyo"}).status_code == 200
    assert str(presence.user_tz(ana.uid)) == "Asia/Tokyo"
    assert ana.get("/api/me").json()["settings"]["tz"] == "Asia/Tokyo"
    assert ana.post("/api/me/timezone", json={"tz": "Mars/Olympus"}).status_code == 400


# ------------------------------------------------------------------ sitting, move and water reminders
@pytest.fixture
def stepper(live):
    """`live`, plus a band whose step records and sync time the test sets."""
    live.steps = []

    def sync(at, add=0):
        if add:
            live.steps.append({"steps": add, "timestamp": ms(at - timedelta(minutes=1))})
        live.api["/v1/steps"] = list(live.steps)
        live.api["/v1/device-info"] = {"devices": [{"last_data_uploaded_at_ts": ms(at)}]}
    live.sync = sync
    for k in ("bedtime_reminder", "water_reminder"):
        db.set_setting(live.uid, k, "off")
    return live


def notes(c, kind):
    return [n for n in c.get("/api/notifications").json()["items"] if n["kind"] == kind]


def test_sitting_needs_a_sync_30_min_later_with_no_new_steps(stepper):
    from app import movement
    t0 = datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)
    stepper.sync(t0, add=500)
    assert movement.check(stepper.uid, t0)["sitting"] is False
    # no new sync for an hour: no evidence either way, so not "sitting"
    st = movement.check(stepper.uid, t0 + timedelta(minutes=60))
    assert st["sitting"] is False and st["sync_age_min"] == 60
    # a sync 35 min after the last change, same total → sitting
    stepper.sync(t0 + timedelta(minutes=35))
    st = movement.check(stepper.uid, t0 + timedelta(minutes=36))
    assert st["sitting"] and st["still_min"] == 35 and st["steps_today"] == 500
    # steps go up → not sitting any more
    stepper.sync(t0 + timedelta(minutes=40), add=80)
    st = movement.check(stepper.uid, t0 + timedelta(minutes=41))
    assert not st["sitting"] and st["steps_today"] == 580


def test_move_reminder(stepper):
    t0 = datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)
    stepper.sync(t0, add=500)
    reminders.send_due(t0)
    stepper.sync(t0 + timedelta(minutes=20))
    assert reminders.send_due(t0 + timedelta(minutes=20)) == 0          # only 20 min
    stepper.sync(t0 + timedelta(minutes=31))
    assert reminders.send_due(t0 + timedelta(minutes=32)) == 1
    assert notes(stepper, "move_reminder")[0]["title"].startswith("Time to get up and move")
    stepper.sync(t0 + timedelta(minutes=50))
    assert reminders.send_due(t0 + timedelta(minutes=50)) == 0          # not again straight away
    stepper.sync(t0 + timedelta(minutes=95))
    assert reminders.send_due(t0 + timedelta(minutes=95)) == 1          # still sitting an hour later
    # moved, then sat again: a fresh 30 minutes
    stepper.sync(t0 + timedelta(minutes=100), add=300)
    reminders.send_due(t0 + timedelta(minutes=100))
    stepper.sync(t0 + timedelta(minutes=120))
    assert reminders.send_due(t0 + timedelta(minutes=120)) == 0
    stepper.sync(t0 + timedelta(minutes=131))
    assert reminders.send_due(t0 + timedelta(minutes=131)) == 1
    # switched off
    stepper.put("/api/me/settings", json={"move_reminder": False})
    stepper.sync(t0 + timedelta(minutes=240))
    assert reminders.send_due(t0 + timedelta(minutes=240)) == 0


def test_no_move_reminder_during_sleep_hours(stepper):
    night = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)     # default bedtime 11 pm
    stepper.sync(night - timedelta(minutes=40), add=10)
    reminders.send_due(night - timedelta(minutes=40))
    stepper.sync(night)
    assert reminders.send_due(night) == 0


def test_water_reminder_hourly_while_awake(stepper):
    db.set_setting(stepper.uid, "water_reminder", "on")
    db.set_setting(stepper.uid, "move_reminder", "off")
    t = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    sent = sum(reminders.send_due(t + timedelta(minutes=5 * i)) for i in range(36))   # 10:00 → 12:55
    assert sent == 3 and len(notes(stepper, "water_reminder")) == 3
    # asleep hours (11 pm + 8 h, + wake-up grace): none
    db.ex("DELETE FROM notifications")
    night = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)
    assert sum(reminders.send_due(night + timedelta(minutes=10 * i)) for i in range(48)) == 0
    # off
    stepper.put("/api/me/settings", json={"water_reminder": False})
    assert reminders.send_due(t + timedelta(hours=5)) == 0
    assert stepper.get("/api/me").json()["settings"]["water_reminder"] is False
