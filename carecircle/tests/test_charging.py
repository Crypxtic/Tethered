"""Band battery and charging: detection, the 20% and fully-charged notes, and charging time not counting."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from app import charging, db, movement, presence, privacy, reminders
from app.config import TZ
from app.data import _drop_charging

from .test_presence import live, ms, notes, stepper  # noqa: F401  (fixtures)
from .test_groups import mk  # noqa: F401

T0 = datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)    # 2 pm UTC: awake hours for a UTC person


# ------------------------------------------------------------------ detection from the wrist sensors
def minutes(spec):
    """spec: list of (n_minutes, kind) with kind worn | sleep | desk | gap | warm_gap."""
    rows = []
    for n, kind in spec:
        for _ in range(n):
            rows.append({
                "worn": {"mag_sd": 0.06, "skin_temp": 33.0, "imu_samples": 3000},
                "sleep": {"mag_sd": 0.002, "skin_temp": 34.0, "imu_samples": 3000},     # still but warm
                "desk": {"mag_sd": 0.002, "skin_temp": 24.0, "imu_samples": 3000},      # still and cold
                "gap": {"mag_sd": np.nan, "skin_temp": np.nan, "imu_samples": np.nan},
            }[kind])
    m = pd.DataFrame(rows, index=pd.date_range("2026-12-01 08:00", periods=len(rows), freq="min", tz=TZ))
    m["hr"] = np.where(m.imu_samples.notna(), 70.0, np.nan)
    m["steps"], m["worn"], m["activity"] = 0.0, m.imu_samples.notna(), "light"
    return m


def runs(m):
    return [(m.index[a].strftime("%H:%M"), b - a) for a, b in charging._runs(charging.detect(m))]


def test_still_and_cold_is_charging_still_and_warm_is_sleep():
    m = minutes([(90, "worn"), (40, "desk"), (60, "worn"), (180, "sleep"), (30, "worn")])
    assert runs(m) == [("09:30", 40)]


def test_short_desk_moments_dont_count():
    assert runs(minutes([(90, "worn"), (8, "desk"), (90, "worn")])) == []


def test_a_gap_that_comes_back_cold_was_charging():
    cold_restart = minutes([(90, "worn"), (60, "gap"), (6, "desk"), (60, "worn")])
    assert runs(cold_restart)[0] == ("09:30", 60)
    # a gap that comes back at skin temperature is just missing data
    assert runs(minutes([(90, "worn"), (60, "gap"), (60, "worn")])) == []


def test_charging_minutes_dont_count_as_data():
    m = minutes([(90, "worn"), (40, "desk"), (60, "worn")])
    daily = pd.DataFrame({"worn_min": [190]}, index=[m.index[0].date()])
    m, daily = _drop_charging(m, daily)
    on = m.charging
    assert on.sum() == 40 and not m.worn[on].any() and m.hr[on].isna().all()
    assert (m.activity[on] == "not_worn").all()
    assert daily.charging_min.iloc[0] == 40 and daily.worn_min.iloc[0] == 150


def test_estimated_battery_drains_and_fills():
    c = pd.Series([False] * 600 + [True] * 120 + [False] * 60)
    level = charging.estimate_battery(c)
    assert level.iloc[599] == 94 and level.iloc[719] == 100 and level.iloc[-1] == 99


# ------------------------------------------------------------------ live band: battery from syncs
@pytest.fixture
def band(stepper):
    """`stepper` plus a battery level the test sets per sync."""
    db.set_setting(stepper.uid, "move_reminder", "off")

    def at(t, level, add_steps=0, **flags):
        stepper.sync(t, add=add_steps)
        dev = stepper.api["/v1/device-info"]["devices"][0]
        dev.update({"battery_percentage": level, "last_battery_info_updated_at_ts": ms(t), **flags})
        return reminders.send_due(t)
    stepper.at = at
    return stepper


def test_low_battery_reminder_once_per_discharge(band):
    assert band.at(T0, 40) == 0
    assert band.at(T0 + timedelta(minutes=30), 25) == 0
    assert band.at(T0 + timedelta(minutes=60), 20) == 1
    low = notes(band, "battery_low")
    assert low[0]["title"] == "Your band is at 20% 🔋"
    assert band.at(T0 + timedelta(minutes=90), 17) == 0                  # not again for the same discharge
    # charged, worn, and run down again: a new reminder
    band.at(T0 + timedelta(minutes=120), 40)
    band.at(T0 + timedelta(minutes=150), 39, add_steps=200)
    assert band.at(T0 + timedelta(hours=8), 19) == 1


def test_charging_from_the_level_rising_and_fully_charged_note(band):
    band.at(T0, 18)
    band.at(T0 + timedelta(minutes=10), 18)
    assert band.at(T0 + timedelta(minutes=20), 35) == 0                  # rising: on the charger
    st = charging.state(band.uid)
    assert st["charging"] and st["how"] == "battery" and st["since"] == (T0 + timedelta(minutes=10)).isoformat()
    assert presence.current(band.uid, T0 + timedelta(minutes=21))["label"] == "Charging band"
    band.at(T0 + timedelta(minutes=60), 80)
    assert band.at(T0 + timedelta(minutes=90), 100) == 1
    full = notes(band, "battery_full")
    assert full[0]["title"] == "Your band is fully charged ⚡" and "ready to wear" in full[0]["body"]
    assert band.at(T0 + timedelta(minutes=120), 100) == 0                # once per charge
    assert charging.state(band.uid)["charging"]                          # still on the charger at 100%
    # new steps: it's back on a wrist
    band.at(T0 + timedelta(minutes=150), 100, add_steps=50)
    assert not charging.state(band.uid)["charging"]
    assert presence.current(band.uid, T0 + timedelta(minutes=151))["label"] != "Charging band"


def test_charging_time_is_not_sitting(band):
    db.set_setting(band.uid, "move_reminder", "on")
    band.at(T0, 30, add_steps=500)
    band.at(T0 + timedelta(minutes=10), 45)                              # on the charger, no steps
    for i in range(2, 9):
        band.at(T0 + timedelta(minutes=10 * i), min(100, 45 + 10 * i))
        assert movement.state(band.uid, T0 + timedelta(minutes=10 * i))["sitting"] is False
    assert not notes(band, "move_reminder")
    band.at(T0 + timedelta(minutes=100), 99)                             # off the charger at 1:40
    band.at(T0 + timedelta(minutes=125), 99)
    st = movement.state(band.uid, T0 + timedelta(minutes=125))
    assert st["still_min"] == 25 and not st["sitting"]                   # counted from when it came off
    assert band.at(T0 + timedelta(minutes=131), 98) == 1                 # 31 min after: now it's sitting
    assert notes(band, "move_reminder")


def test_band_flag_wins(band):
    band.at(T0, 60, is_charging=True)
    st = charging.state(band.uid)
    assert st["charging"] and st["how"] == "band"
    band.at(T0 + timedelta(minutes=10), 61, is_charging=False)
    assert not charging.state(band.uid)["charging"]


def test_phone_app_reports_the_band_charging(band):
    band.at(T0, 50)
    r = band.post("/api/band/device-state", json={"battery": 50, "charging": True})
    assert r.status_code == 200 and r.json()["battery"]["charging"] and r.json()["battery"]["how"] == "band"
    assert band.post("/api/band/device-state", json={}).status_code == 422
    p = presence.current(band.uid)
    assert p["status"] == "charging"
    # groups see "Charging band", never the level
    assert privacy.render_presence(p, "trend") == {"status": "charging", "label": "Charging band", "emoji": "🔌"}


def test_battery_notes_wait_for_waking_hours(band):
    night = datetime(2026, 12, 5, 2, 0, tzinfo=timezone.utc)            # default bedtime 11 pm
    band.at(night - timedelta(minutes=30), 30)
    assert band.at(night, 15) == 0
    assert band.at(datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc), 12) == 1


def test_battery_reminders_can_be_turned_off(band):
    band.put("/api/me/settings", json={"battery_reminder": False})
    assert band.get("/api/me").json()["settings"]["battery_reminder"] is False
    band.at(T0, 30)
    assert band.at(T0 + timedelta(minutes=30), 10) == 0
    assert charging.state(band.uid)["low"]                               # still tracked, just no note


def test_now_endpoint_and_unlink(band):
    band.at(T0, 64)
    assert band.get("/api/me/now").json()["battery"]["level"] == 64
    band.delete("/api/band")
    assert charging.state(band.uid) is None


# ------------------------------------------------------------------ demo band: estimated from the recording
def test_demo_band_charging_from_the_recording(mk):  # noqa: F811
    c = mk("Dee")
    c.post("/api/band/demo")
    db.set_setting(c.uid, "tz", "America/Chicago")
    # replayed at 1 pm: in the recording the band came back cold after a midday gap (charging)
    at_1pm = datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc)
    st = charging.update(c.uid, at_1pm)
    assert st["charging"] and st["estimated"] and st["how"] == "sensors"
    assert presence.current(c.uid, at_1pm)["status"] == "charging"
    st = charging.update(c.uid, at_1pm + timedelta(hours=3))
    assert not st["charging"] and 50 <= st["level"] <= 100
