"""Import someone's raw Sensor Bio export (no processed files) as a test dataset.

    python -m pipeline.import_raw --zip export.zip --alias person-a

What it reads, straight from the zip (nothing is extracted):
  <id>/<YYYYMMDD>/imu.csv               ts(ns), accX, accY, accZ (g, 50 Hz)
  <id>/<YYYYMMDD>/bbi.csv               ts(ns), bbiVal (ms between beats)
  <id>/<YYYYMMDD>/skin_temperature.csv  ts(ns), temperature_degC
ppg.csv (the raw optical waveform) is never opened.

What it removes:
  * the Sensor Bio user id (the zip's top folder) and the export job id (in the zip's
    file name). Neither is read into the output; the dataset is known only by --alias.
  * exact dates: every timestamp moves by whole days so the last full day is
    yesterday. Time of day, weekly rhythm and all the patterns stay as they were.
  * the PPG waveform (not needed).

What it writes (data/private/<alias>/derived/, git-ignored), in the format the app reads:
  minutes.csv  per minute: worn, activity, heart rate and HRV (from beat intervals),
               intensity, wrist angle, skin temperature, estimated steps, asleep
  sleep.csv    one main sleep per night, found from the accelerometer
  daily.csv    per day: steps, sleep, bedtime, resting HR and HRV, activity minutes
  meta.json    alias, number of days, how far dates moved, what's estimated

Without Sensor Bio's processed export some things are worked out here instead:
  * Steps: from the walking rhythm in the accelerometer (cadence × minutes walking).
  * Sleep: the longest stretch of a still wrist each night (in the spirit of van
    Hees et al. 2018), at least 3 h, starting between 6 pm and 6 am.
  * Resting HR: average of the lowest 30 minutes of heart rate during that sleep;
    resting HRV: median RMSSD during that sleep.
  * Sleep stages and Sensor Bio's sleep/recovery scores can't be recreated and stay blank.
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .preprocess import FS, TZ, bbi_minutes, classify, daily_summary, imu_minute_features, skin_temp_minutes

ROOT = Path(__file__).resolve().parents[1]
ALIAS = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
KEEP = ("imu.csv", "bbi.csv", "skin_temperature.csv")

SLEEP_MIN_H = 3.0
SLEEP_START_WINDOW = (18, 6)     # main sleep must start between 6 pm and 6 am
MERGE_GAP_MIN = 45               # stillness blocks this close count as one sleep
SLEEP_ANGLE_DEG = 5.0           # van Hees et al. 2018: wrist angle changes < 5° count as still


def _day_members(z: zipfile.ZipFile) -> dict[str, dict[str, zipfile.ZipInfo]]:
    days: dict[str, dict[str, zipfile.ZipInfo]] = {}
    for info in z.infolist():
        parts = info.filename.replace("\\", "/").split("/")
        if len(parts) == 3 and re.fullmatch(r"\d{8}", parts[1]) and parts[2] in KEEP:
            days.setdefault(parts[1], {})[parts[2]] = info
    return dict(sorted(days.items()))


def read_raw(zip_paths: list[Path]) -> pd.DataFrame:
    imu, temp, bbi = [], [], []
    for zp in zip_paths:
        with zipfile.ZipFile(zp) as z:
            for day, files in _day_members(z).items():
                print(f"  {day}:", end="", flush=True)
                if "imu.csv" in files:
                    print(" accelerometer", end="", flush=True)
                    with z.open(files["imu.csv"]) as f:
                        imu.append(imu_minute_features(f))
                if "skin_temperature.csv" in files:
                    with z.open(files["skin_temperature.csv"]) as f:
                        temp.append(skin_temp_minutes(f))
                if "bbi.csv" in files:
                    print(" heartbeats", end="", flush=True)
                    with z.open(files["bbi.csv"]) as f:
                        bbi.append(bbi_minutes(f))
                print(flush=True)
    if not imu:
        raise SystemExit("No imu.csv found in the export.")
    parts = [pd.concat(imu)]
    if temp:
        parts.append(pd.concat(temp).to_frame())
    if bbi:
        parts.append(pd.concat(bbi))
    start = parts[0].index.min().floor("D")
    end = parts[0].index.max().ceil("D")
    m = pd.DataFrame(index=pd.date_range(start, end, freq="min", inclusive="left", tz=TZ))
    m.index.name = "minute"
    for p in parts:
        m = m.join(p[~p.index.duplicated()])
    for c in ("imu_samples", "enmo", "mag_sd", "pitch", "rhythm_hz", "rhythmicity", "skin_temp", "bbi_hr", "bbi_rmssd"):
        if c not in m:
            m[c] = np.nan
    return m


SLEEP_COLS = ["date", "start", "end", "in_bed_min", "awake_min", "light_min", "deep_min", "rem_min",
              "sleep_score", "recovery_score", "efficiency", "resting_hr", "resting_hrv",
              "duration_min", "asleep_min", "is_nap"]


def find_sleep(m: pd.DataFrame) -> pd.DataFrame:
    """Main sleep per night from wrist stillness."""
    worn = (m.imu_samples.fillna(0) >= FS * 10) & ~((m.mag_sd < 0.004) & (m.skin_temp < 28.5))
    angle_change = m.pitch.diff().abs()
    roll = angle_change.rolling(5, center=True, min_periods=3).median()
    still = worn & (roll < SLEEP_ANGLE_DEG) & (m.mag_sd.fillna(1) < 0.03)
    # a minute is "sleep-like" when most of the half hour around it is still; this
    # rides over the turns and twitches of a normal night instead of breaking on them
    likely = still.astype(float).rolling(31, center=True, min_periods=10).mean().fillna(0) >= 0.6
    likely &= worn

    blocks: list[list[int]] = []
    vals = likely.values
    i, n = 0, len(vals)
    while i < n:
        if not vals[i]:
            i += 1
            continue
        j = i
        while j < n and vals[j]:
            j += 1
        if blocks and i - blocks[-1][1] <= MERGE_GAP_MIN:
            blocks[-1][1] = j
        else:
            blocks.append([i, j])
        i = j
    # trim each block to its first and last truly still minute
    sv = still.values
    trimmed = []
    for a, b in blocks:
        idx_still = np.flatnonzero(sv[a:b])
        if len(idx_still):
            trimmed.append([a + int(idx_still[0]), a + int(idx_still[-1]) + 1])
    blocks = trimmed
    idx = m.index
    rows = []
    for a, b in blocks:
        st, en = idx[a], idx[b - 1] + pd.Timedelta(minutes=1)
        dur = (en - st).total_seconds() / 60
        h0 = st.hour
        if dur < SLEEP_MIN_H * 60 or not (h0 >= SLEEP_START_WINDOW[0] or h0 < SLEEP_START_WINDOW[1]):
            continue
        seg = m.iloc[a:b]
        moving = (~still.iloc[a:b]).sum()
        hr = seg.bbi_hr.dropna().sort_values()
        rows.append({
            "date": int(en.strftime("%Y%m%d")), "start": st, "end": en,
            "in_bed_min": round(dur), "awake_min": int(moving),
            "light_min": np.nan, "deep_min": np.nan, "rem_min": np.nan,
            "sleep_score": np.nan, "recovery_score": np.nan,
            "efficiency": round(100 * (dur - moving) / dur),
            "resting_hr": round(float(hr.head(30).mean()), 1) if len(hr) >= 30 else np.nan,
            "resting_hrv": round(float(seg.bbi_rmssd.median()), 1) if seg.bbi_rmssd.notna().sum() >= 30 else np.nan,
            "duration_min": dur, "asleep_min": int(dur - moving), "is_nap": False,
        })
    s = pd.DataFrame(rows, columns=SLEEP_COLS)
    if s.empty:
        return s.astype({"start": f"datetime64[ns, {TZ}]", "end": f"datetime64[ns, {TZ}]", "is_nap": bool})
    # one main sleep per night: the longest ending on each date
    s = s.sort_values("duration_min").groupby("date").tail(1).sort_values("start").reset_index(drop=True)
    return s


def estimate_steps(m: pd.DataFrame) -> pd.Series:
    """Walking/running minutes: steps ≈ cadence = dominant rhythm (Hz) × 60."""
    enmo, rhythmic, hz = m.enmo.fillna(0), m.rhythmicity.fillna(0) > 0.15, m.rhythm_hz
    walking = (enmo >= 0.04) & rhythmic & hz.between(1.3, 2.4)
    running = (enmo >= 0.35) & rhythmic & hz.between(2.4, 3.8)
    return pd.Series(np.where(walking | running, (hz * 60).round(), 0.0), index=m.index)


def shift_days(m: pd.DataFrame, end_on: date) -> int:
    """Whole days to add so the last full day of data lands on `end_on`."""
    per_day = m.imu_samples.fillna(0).groupby(m.index.date).sum()
    full = [d for d, n in per_day.items() if n >= FS * 60 * 60 * 20]   # ≥ 20 h of accelerometer
    last = max(full) if full else max(per_day.index)
    return (end_on - last).days


def build(zip_paths: list[Path], alias: str, out_root: Path, end_on: date | None = None) -> Path:
    if not ALIAS.fullmatch(alias):
        raise SystemExit("--alias: lower-case letters, digits and dashes (e.g. person-a)")
    end_on = end_on or (date.today() - timedelta(days=1))
    m = read_raw(zip_paths)
    k = shift_days(m, end_on)
    return finish(move_days(m, k), alias, out_root, k)


def move_days(m: pd.DataFrame, k: int) -> pd.DataFrame:
    """Move every minute k calendar days, keeping the local clock time (so a daylight-saving
    change between the two dates doesn't shift bedtimes by an hour). The minutes that don't
    exist, or happen twice, on the new date's clock are dropped."""
    local = m.index.tz_localize(None) + pd.Timedelta(days=k)
    m = m.copy()
    m.index = local.tz_localize(TZ, ambiguous="NaT", nonexistent="NaT").rename("minute")
    m = m[m.index.notna()]
    return m[~m.index.duplicated()]


def finish(m: pd.DataFrame, alias: str, out_root: Path, k: int) -> Path:
    """Sleep, steps, activity and the daily summary from per-minute features (dates already moved)."""
    m["hr"] = m.bbi_hr
    m["hrv"] = m.bbi_rmssd
    m["rr"] = np.nan
    m["active_seconds"] = np.nan
    sleep = find_sleep(m)
    m["asleep"] = False
    for s in sleep.itertuples():
        m.loc[(m.index >= s.start) & (m.index < s.end), "asleep"] = True
    m["steps"] = estimate_steps(m)
    m.loc[m.asleep, "steps"] = 0.0
    m["has_raw"] = True
    m = classify(m)

    out = out_root / alias / "derived"
    out.mkdir(parents=True, exist_ok=True)
    cols = ["minute", "steps", "active_seconds", "hr", "rr", "hrv", "asleep", "imu_samples", "enmo", "mag_sd",
            "pitch", "rhythm_hz", "rhythmicity", "skin_temp", "bbi_hr", "bbi_rmssd", "has_raw", "worn", "activity",
            "cadence_spm"]
    m.reset_index()[cols].to_csv(out / "minutes.csv", index=False)
    sleep.to_csv(out / "sleep.csv", index=False)
    daily = daily_summary(m, sleep, pd.DataFrame())
    if "activity_score" not in daily:
        daily["activity_score"] = np.nan
    daily.to_csv(out / "daily.csv", index=False)
    meta = {"alias": alias, "days": len(daily), "first_day": str(daily.date.min().date()),
            "last_day": str(daily.date.max().date()), "dates_shifted_by_days": k,
            "source": "raw export (no processed files)",
            "estimated": ["steps (from walking rhythm)", "sleep (from wrist stillness)",
                          "resting HR and HRV (from sleep)", "heart rate (from beat intervals)"],
            "missing": ["sleep stages", "sleep score", "recovery score", "activity score", "respiratory rate"]}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {len(m):,} minutes, {len(daily)} days, {len(sleep)} nights -> {out}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--zip", type=Path, action="append", required=True, help="raw export zip (repeatable)")
    ap.add_argument("--alias", required=True, help="name for this dataset, e.g. person-a (no real names)")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "private")
    ap.add_argument("--end-on", type=date.fromisoformat, help="last full day lands here (default: yesterday)")
    a = ap.parse_args()
    build(a.zip, a.alias, a.out, a.end_on)
