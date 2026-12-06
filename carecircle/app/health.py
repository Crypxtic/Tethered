"""One health view per person, whatever their band is connected through.

Providers turn their source into the same two things:
  * `days`: a per-day table (steps, sleep, resting HR/HRV, scores, bedtime).
    status.py stores these in daily_metrics and judges them against the
    person's baseline (baseline.py).
  * `snapshot`: last night's sleep, latest vitals, device status.

`dashboard(user_id)` is what the website shows the wearer. Anything shown to
other people (groups, later) must go through `privacy.py`, never through this.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from . import baseline, db, sensorbio
from .config import DERIVED_DIR, TZ
from .data import RealSource, dataset_dir, demo_band_source, recorded

DAYS = 14
DAY_COLS = ["steps", "sleep_min", "resting_hr", "resting_hrv", "sleep_score", "recovery_score",
            "activity_score", "bed_hour", "worn_min"]


def _num(x):
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else (int(f) if f.is_integer() else round(f, 1))


# ------------------------------------------------------------------ demo band
def _demo(dataset: str | None = None, spec: dict | None = None) -> dict:
    """A recorded Sensor Bio dataset (data/derived, or an imported one under
    data/private), for trying the site without Sensor Bio credentials. With a synthetic
    `spec` (demo accounts), a different person built from that recording."""
    folder = dataset_dir(dataset)
    src = demo_band_source(dataset, spec)
    synthetic = bool(spec and spec.get("kind") == "synthetic")
    daily = src.daily()
    as_of = min(daily.index.max(), date.today())
    frame = daily[daily.index <= as_of].tail(DAYS)
    days = frame.reindex(columns=DAY_COLS)

    snapshot: dict = {"sleep": None, "vitals": {}, "device": {"type": "Sensor Bio band (recorded demo)",
                                                              "battery": None, "last_upload": None}}
    try:
        sl = pd.read_csv(folder / "sleep.csv")
        sl = sl[~sl.is_nap.astype(bool)]
        sl["end"] = pd.to_datetime(sl["end"], utc=True).dt.tz_convert(TZ)
        night = sl[sl["end"].dt.date <= as_of].sort_values("end").iloc[-1]
        snapshot["sleep"] = {
            "date": str(night["end"].date()), "score": _num(night.sleep_score),
            "start": pd.Timestamp(night.start).isoformat(), "end": night["end"].isoformat(),
            "asleep_min": _num(night.asleep_min), "deep_min": _num(night.deep_min),
            "light_min": _num(night.light_min), "rem_min": _num(night.rem_min),
            "awake_min": _num(night.awake_min), "efficiency": _num(night.efficiency),
        }
        if synthetic:
            # a synthetic person's night: their own length and score, the recording's stage mix
            row = daily.loc[as_of] if as_of in daily.index else None
            if row is not None and pd.notna(row.sleep_min) and night.asleep_min:
                k = float(row.sleep_min) / float(night.asleep_min)
                s = snapshot["sleep"]
                for key in ("asleep_min", "deep_min", "light_min", "rem_min"):
                    s[key] = _num(round(float(night[key]) * k)) if pd.notna(night[key]) else None
                s["score"] = _num(row.sleep_score)
    except (FileNotFoundError, IndexError):
        pass
    last = frame.iloc[-1]
    m = src.minutes()
    hr = m[m.index.date <= as_of].hr.dropna()
    snapshot["vitals"] = {"resting_hr": _num(last.resting_hr), "hrv": _num(last.resting_hrv),
                          "heart_rate": _num(hr.iloc[-1]) if len(hr) else None,
                          "heart_rate_at": hr.index[-1].isoformat() if len(hr) else None,
                          "spo2": None, "resp_rate": None}
    snapshot["device"]["last_upload"] = m.index.max().isoformat()
    return {"as_of": as_of, "days": days, "snapshot": snapshot,
            "note": "Showing a recorded Sensor Bio week (demo band). Connect your own band for live data."}


# ------------------------------------------------------------------ Sensor Bio
def _score(x):
    if isinstance(x, dict):
        for k in ("value", "score"):
            if k in x:
                return _num(x[k])
        return None
    return _num(x)


def _main_sleep(body: dict | None) -> dict | None:
    rows = (body or {}).get("data") or []
    if isinstance(rows, dict):
        rows = [rows]
    rows = [r for r in rows if r.get("start_timestamp") and r.get("end_timestamp")]
    return max(rows, key=lambda r: r["end_timestamp"] - r["start_timestamp"]) if rows else None


def _offset_min(r: dict) -> int:
    bio = r.get("biometrics") or {}
    if bio.get("tz_offset_mins") is not None:
        return int(bio["tz_offset_mins"])
    off = int(r.get("tz_offset") or 0)
    return off // 60 if abs(off) > 14 * 60 else off  # seconds vs minutes


def _local(ms: int, off_min: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone(timedelta(minutes=off_min)))


def _sleep_row(r: dict, day: date) -> dict:
    bio = r.get("biometrics") or {}
    off = _offset_min(r)
    start = _local(r["start_timestamp"], off)
    stages = [r.get(k) for k in ("deep_sleep_mins", "light_sleep_mins", "rem_sleep_mins")]
    asleep = sum(s for s in stages if s) or None
    prev_midnight = datetime.combine(day - timedelta(days=1), datetime.min.time(), start.tzinfo)
    return {
        "sleep_min": asleep, "sleep_score_raw": _score(r.get("score")),
        "resting_hr": _num(bio.get("resting_bpm")), "resting_hrv": _num(bio.get("resting_hrv")),
        "spo2": _num(bio.get("spo2")), "resp_rate": _num(bio.get("brpm")),
        "bed_hour": (start - prev_midnight).total_seconds() / 3600,
        "detail": {
            "date": str(day), "score": _score(r.get("score")), "start": start.isoformat(),
            "end": _local(r["end_timestamp"], off).isoformat(), "asleep_min": asleep,
            "deep_min": r.get("deep_sleep_mins"), "light_min": r.get("light_sleep_mins"),
            "rem_min": r.get("rem_sleep_mins"), "awake_min": r.get("awake_time_mins"), "efficiency": None,
        },
    }


def _steps_by_day(user_id: int, today: date) -> tuple[dict, int | None]:
    out, goal = {}, None
    for anchor in (today, today - timedelta(days=7)):
        body = sensorbio.get(user_id, "/v1/step/details", {"date": str(anchor), "granularity": "week"}) or {}
        goal = goal or _num(body.get("daily_steps_goal"))
        for m in body.get("metrics") or []:
            if "step" not in (m.get("name") or "").lower() and "step" not in (m.get("type") or "").lower():
                continue
            for p in m.get("timeseries") or []:
                if p.get("date") and p.get("value") is not None:
                    out[p["date"][:10]] = p["value"]  # the two windows can overlap: assign, don't add
            break
    return out, goal


def _optional(fn, *args, **kw):
    """Extras (device, live HR, steps) shouldn't take the dashboard down with them,
    but a dead connection should still surface."""
    try:
        return fn(*args, **kw)
    except sensorbio.SensorBioError as e:
        if e.relink:
            raise
        return None


def _recent_hr(user_id: int):
    from .presence import recent_heart_rate
    return recent_heart_rate(user_id)


def _sensorbio(user_id: int) -> dict:
    get = sensorbio.get
    today = date.today()
    dates = [today - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]

    def one_day(d: date):
        return d, get(user_id, "/v1/scores", {"date": str(d)}), get(user_id, "/v1/sleep", {"date": str(d)})

    with ThreadPoolExecutor(max_workers=6) as pool:
        per_day = list(pool.map(one_day, dates))
        steps_f = pool.submit(_optional, _steps_by_day, user_id, today)
        dev_f = pool.submit(_optional, get, user_id, "/v1/device-info")
        # the continuous-mode stream was switched off on 30 Sep 2026; recent readings instead
        hr_f = pool.submit(_optional, _recent_hr, user_id)
    steps, steps_goal = steps_f.result() or ({}, None)

    rows, last_sleep = [], None
    for d, scores, sleep in per_day:
        sc = (scores or {}).get("data") or {}
        row = {"date": d, "steps": steps.get(str(d)),
               "sleep_score": _score(sc.get("sleep")), "recovery_score": _score(sc.get("recovery")),
               "activity_score": _score(sc.get("activity"))}
        main = _main_sleep(sleep)
        if main:
            sr = _sleep_row(main, d)
            row.update({k: sr[k] for k in ("sleep_min", "resting_hr", "resting_hrv", "bed_hour")})
            row["sleep_score"] = row["sleep_score"] or sr["sleep_score_raw"]
            last_sleep = sr
        rows.append(row)
    days = pd.DataFrame(rows).set_index("date").reindex(columns=DAY_COLS)

    dev = ((dev_f.result() or {}).get("devices") or [{}])[0]
    latest = hr_f.result()
    snapshot = {
        "sleep": last_sleep["detail"] if last_sleep else None,
        "vitals": {
            "resting_hr": last_sleep and last_sleep["resting_hr"], "hrv": last_sleep and last_sleep["resting_hrv"],
            "spo2": last_sleep and last_sleep["spo2"], "resp_rate": last_sleep and last_sleep["resp_rate"],
            "heart_rate": _num(latest["bpm"]) if latest else None,
            "heart_rate_at": latest["at"] if latest else None,
        },
        "device": {"type": dev.get("type") or "Sensor Bio band", "battery": dev.get("battery_percentage"),
                   "last_upload": datetime.fromtimestamp(dev["last_data_uploaded_at_ts"] / 1000, timezone.utc).isoformat()
                   if dev.get("last_data_uploaded_at_ts") else None},
        "steps_goal": steps_goal,
    }
    return {"as_of": today, "days": days, "snapshot": snapshot, "note": None}


# ------------------------------------------------------------------ public
def drop_history_if_new_source(user_id: int, provider: str, external_id: str | None = None,
                                check_id: bool = True) -> None:
    """Forget stored daily history when a person moves to a different data source (another
    recorded dataset, or from the demo band to a real one): mixing them would skew the baseline."""
    old = db.q1("SELECT provider, external_id FROM band_links WHERE user_id=?", user_id)
    if old and (old["provider"] != provider or (check_id and old["external_id"] != external_id)):
        db.ex("DELETE FROM daily_metrics WHERE user_id=?", user_id)


def link_for(user_id: int) -> dict | None:
    return db.q1("SELECT provider, auth_mode, external_id, linked_at, last_synced_at, status FROM band_links WHERE user_id=?",
                 user_id)


def load(user_id: int) -> dict | None:
    """Raw provider output for a user, or None if no band is linked."""
    link = link_for(user_id)
    if not link:
        return None
    if link["provider"] != "demo":
        return _sensorbio(user_id)
    u = db.q1("SELECT data_source FROM users WHERE id=?", user_id)
    return _demo(link.get("external_id"), db.jload(u["data_source"]) if u and u["data_source"] else None)


def dashboard(user_id: int) -> dict:
    from . import status as status_mod  # status builds on this module

    link = link_for(user_id)
    if not link:
        return {"linked": False}
    r = status_mod.refresh(user_id)
    data, frame, as_of = r["data"], r["frame"], r["data"]["as_of"]
    profile = db.q1("SELECT * FROM health_profiles WHERE user_id=?", user_id) or {}
    if profile:
        profile["medications"] = db.jload(profile.get("medications")) or []
    expect = baseline.profile_expectations(profile, as_of)
    # charts come from the stored history, so days the band API no longer returns still show
    days = frame[frame.index <= as_of].tail(DAYS)
    today = days.loc[as_of] if as_of in days.index else pd.Series(dtype=float)
    records = [{"date": str(d), **{c: _num(row.get(c)) for c in DAY_COLS if c != "worn_min"}}
               for d, row in days.iterrows()]
    return {
        "linked": True,
        "source": link["provider"],
        "status": link["status"],
        "as_of": str(as_of),
        "note": data["note"],
        "goals": {"steps": profile.get("goal_steps") or data["snapshot"].get("steps_goal") or 8000,
                  "sleep_min": profile.get("goal_sleep_min") or expect["sleep_min"]["value"]},
        "bio": {"bmi": baseline.bmi_of(profile), "max_hr": baseline.max_hr(profile, as_of),
                "sleep_need": expect["sleep_min"], "resting_hr": expect["resting_hr"]},
        "scores": {k: _num(today.get(f"{k}_score")) for k in ("sleep", "recovery", "activity")},
        "today": {"steps": _num(today.get("steps"))},
        "sleep": data["snapshot"]["sleep"],
        "vitals": data["snapshot"]["vitals"],
        "device": data["snapshot"]["device"],
        "days": records,
        "history_days": int(db.q1("SELECT COUNT(*) n FROM daily_metrics WHERE user_id=?", user_id)["n"]),
        "baseline": r["baseline"],
        "overall": r["overall"],
        "signals": [{"kind": s.kind, "category": s.category, "severity": s.severity, "text": s.self_text}
                    for s in r["signals"]],
    }
