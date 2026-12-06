"""Turn Sensor Bio exports into small per-minute and per-day tables.

Inputs
  --processed  folder with activity/, biometrics/, sleep/, daily_scores/ (one CSV per day)
  --raw        folder with one sub-folder per day holding imu.csv, ppg.csv, bbi.csv,
               skin_temperature.csv (optional; without it the worn flag and activity
               class fall back to steps-only logic)

Outputs (in --out)
  minutes.csv  one row per local minute: worn, activity, intensity (ENMO), cadence,
               steps, heart rate, respiratory rate, HRV, skin temperature, asleep
  daily.csv    one row per day: sleep, recovery, activity and wear summaries
  sleep.csv    one row per sleep session (main sleep and naps)

The raw accelerometer is ~200 MB/day, so this runs once offline; the app only reads
the outputs.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd

TZ = "America/Chicago"
FS = 50  # accelerometer sample rate, Hz


# ---------------------------------------------------------------- processed export
def _read_days(folder: Path) -> pd.DataFrame:
    files = sorted(folder.glob("*.csv"))
    if not files:
        return pd.DataFrame()
    return pd.concat((pd.read_csv(f) for f in files), ignore_index=True)


def _split_sleep_line(line: str) -> list[str]:
    # List columns like [REM,LIGHT_SLEEP] contain commas but are not quoted.
    return re.findall(r"\[[^\]]*\]|[^,]+|(?<=,)(?=,)|^(?=,)", line.strip())


def read_sleep(folder: Path) -> pd.DataFrame:
    rows, header = [], None
    for f in sorted(folder.glob("*.csv")):
        lines = f.read_text().splitlines()
        if not lines:
            continue
        header = lines[0].split(",")
        for line in lines[1:]:
            parts = _split_sleep_line(line)
            if len(parts) >= len(header):
                rows.append(dict(zip(header, parts[: len(header)])))
    if not rows:
        return pd.DataFrame()
    s = pd.DataFrame(rows).replace("--", np.nan)
    keep = {
        "date": "date",
        "start_time": "start",
        "end_time": "end",
        "total_time_in_bed_minutes": "in_bed_min",
        "awake_minutes": "awake_min",
        "light_sleep_minutes": "light_min",
        "deep_sleep_minutes": "deep_min",
        "rem_sleep_minutes": "rem_min",
        "sleep_score": "sleep_score",
        "recovery_score": "recovery_score",
        "sleep_efficiency(%)": "efficiency",
        "sleep_resting_heart_rate(bpm)": "resting_hr",
        "sleep_resting_hrv(rmssd_ms)": "resting_hrv",
    }
    s = s[[c for c in keep if c in s.columns]].rename(columns=keep)
    s["start"] = pd.to_datetime(s["start"], utc=True).dt.tz_convert(TZ)
    s["end"] = pd.to_datetime(s["end"], utc=True).dt.tz_convert(TZ)
    for c in s.columns:
        if c not in ("start", "end"):
            s[c] = pd.to_numeric(s[c], errors="coerce")
    s["duration_min"] = (s["end"] - s["start"]).dt.total_seconds() / 60
    s["asleep_min"] = s[["light_min", "deep_min", "rem_min"]].sum(axis=1, min_count=1)
    s["is_nap"] = s["duration_min"] < 180
    return s.sort_values("start").reset_index(drop=True)


# ---------------------------------------------------------------- raw signals
def _ns_to_local_minute(ts_ns: pd.Series) -> pd.Series:
    return pd.to_datetime(ts_ns, unit="ns", utc=True).dt.tz_convert(TZ).dt.floor("min")


def imu_minute_features(path: Path) -> pd.DataFrame:
    """Intensity, stillness, wrist tilt and dominant rhythm for every minute."""
    parts = []
    for chunk in pd.read_csv(path, chunksize=1_500_000):
        chunk.columns = ["ts", "x", "y", "z"]
        parts.append(chunk)
    d = pd.concat(parts, ignore_index=True)
    mag = np.sqrt(d.x.values**2 + d.y.values**2 + d.z.values**2)
    d["minute"] = _ns_to_local_minute(d.ts)
    d["mag"] = mag
    d["enmo"] = np.clip(mag - 1.0, 0, None)
    d["pitch"] = np.degrees(np.arctan2(-d.x, np.sqrt(d.y**2 + d.z**2)))

    g = d.groupby("minute")
    out = pd.DataFrame(
        {
            "imu_samples": g.size(),
            "enmo": g.enmo.mean(),
            "mag_sd": g.mag.std(),
            "pitch": g.pitch.mean(),
        }
    )

    # Dominant rhythm (0.3–4 Hz) per minute, via FFT on the magnitude.
    freq, power_ratio = [], []
    for _, grp in g.mag:
        s = grp.values
        if len(s) < FS * 20:
            freq.append(np.nan)
            power_ratio.append(np.nan)
            continue
        s = s - s.mean()
        spec = np.abs(np.fft.rfft(s * np.hanning(len(s)))) ** 2
        f = np.fft.rfftfreq(len(s), 1 / FS)
        band = (f >= 0.3) & (f <= 4.0)
        total = spec[(f > 0.1) & (f < 10)].sum()
        if total <= 0 or not band.any():
            freq.append(np.nan)
            power_ratio.append(np.nan)
            continue
        i = spec[band].argmax()
        # share of power near the peak = how rhythmic the minute was
        peak_f = f[band][i]
        near = band & (np.abs(f - peak_f) <= 0.15)
        freq.append(peak_f)
        power_ratio.append(spec[near].sum() / total)
    out["rhythm_hz"] = freq
    out["rhythmicity"] = power_ratio
    return out


def skin_temp_minutes(path: Path) -> pd.Series:
    t = pd.read_csv(path)
    t.columns = ["ts", "temp"]
    t["minute"] = _ns_to_local_minute(t.ts)
    return t.groupby("minute").temp.mean().rename("skin_temp")


def bbi_minutes(path: Path) -> pd.DataFrame:
    """Beat-to-beat intervals → per-minute HR and RMSSD where enough clean beats exist."""
    b = pd.read_csv(path)
    b.columns = ["ts", "bbi"]
    b = b[(b.bbi > 300) & (b.bbi < 2000)]
    b["minute"] = _ns_to_local_minute(b.ts)
    rows = {}
    for m, grp in b.groupby("minute"):
        v = grp.bbi.values.astype(float)
        if len(v) < 20:
            continue
        diffs = np.diff(v)
        diffs = diffs[np.abs(diffs) < 200]  # drop artifact jumps
        rows[m] = {
            "bbi_hr": 60000 / np.median(v),
            "bbi_rmssd": float(np.sqrt(np.mean(diffs**2))) if len(diffs) > 10 else np.nan,
        }
    return pd.DataFrame.from_dict(rows, orient="index")


# ---------------------------------------------------------------- classification
def classify(m: pd.DataFrame) -> pd.DataFrame:
    """Label each minute. Order matters: earlier rules win."""
    has_imu = m.imu_samples.fillna(0) >= FS * 10
    very_still = m.mag_sd < 0.004
    cold = m.skin_temp < 28.5
    m["worn"] = has_imu & ~(very_still & cold)
    # A device lying on a table is perfectly still AND cools toward room temperature.

    steps = m.steps.fillna(0)
    enmo = m.enmo.fillna(0)
    rhythmic = m.rhythmicity.fillna(0) > 0.15
    hz = m.rhythm_hz

    act = np.full(len(m), "light", dtype=object)
    # ENMO carries a small calibration offset (~0.01 g), so also use variability.
    still = (enmo < 0.012) | (m.mag_sd.fillna(0) < 0.01)
    act[((enmo >= 0.012) & (enmo < 0.04)).values] = "light"
    act[still.values] = "still"
    act[((steps >= 40) | ((enmo >= 0.04) & rhythmic & hz.between(1.3, 2.4))).values] = "walking"
    act[((steps >= 140) | ((enmo >= 0.35) & rhythmic & hz.between(2.4, 3.8))).values] = "running"
    arm_reps = (steps < 20) & (enmo >= 0.06) & rhythmic & hz.between(0.3, 1.3)
    act[arm_reps.values] = "strength"
    act[((enmo >= 0.04) & (act == "light") & (steps < 40)).values] = "moving"
    act[m.asleep.values] = "asleep"
    act[(~m.worn).values] = "not_worn"
    m["activity"] = act
    # cadence only means something while walking or running
    m["cadence_spm"] = np.where(np.isin(act, ["walking", "running"]), steps, np.nan)
    return m


# ---------------------------------------------------------------- assembly
def build(processed: Path, raw: Path | None, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)

    activity = _read_days(processed / "activity")
    activity["minute"] = (
        pd.to_datetime(activity.date.astype(str), format="%Y%m%d").dt.tz_localize(TZ)
        + pd.to_timedelta(activity.minute_of_day, unit="min")
    )
    activity = activity.set_index("minute")[["steps", "active_seconds"]]

    bio = _read_days(processed / "biometrics")
    bio["minute"] = _ns_to_local_minute(bio.timestamp_ms * 1_000_000)
    bio = (
        bio.rename(columns={"heart_rate(bpm)": "hr", "respiratory_rate(brpm)": "rr", "hrv(rmssd_ms)": "hrv"})
    )
    bio[["hr", "rr", "hrv"]] = bio[["hr", "rr", "hrv"]].apply(pd.to_numeric, errors="coerce")
    bio = bio.groupby("minute")[["hr", "rr", "hrv"]].mean()

    sleep = read_sleep(processed / "sleep")
    scores = _read_days(processed / "daily_scores").replace("--", np.nan)

    start = min(activity.index.min(), bio.index.min()).floor("D")
    end = max(activity.index.max(), bio.index.max()).ceil("D")
    idx = pd.date_range(start, end, freq="min", inclusive="left", tz=TZ)
    m = pd.DataFrame(index=idx)
    m.index.name = "minute"
    m = m.join(activity).join(bio)
    # biometrics arrive every ~2 min; carry forward at most 3 minutes
    m[["hr", "rr", "hrv"]] = m[["hr", "rr", "hrv"]].ffill(limit=3)

    m["asleep"] = False
    for s in sleep.itertuples():
        m.loc[(m.index >= s.start) & (m.index < s.end), "asleep"] = True

    raw_days = sorted(p for p in raw.iterdir() if p.is_dir()) if raw else []
    imu_parts, temp_parts, bbi_parts = [], [], []
    for day in raw_days:
        print(f"  raw {day.name}: imu", end="", flush=True)
        if (day / "imu.csv").exists():
            imu_parts.append(imu_minute_features(day / "imu.csv"))
        print(" temp", end="", flush=True)
        if (day / "skin_temperature.csv").exists():
            temp_parts.append(skin_temp_minutes(day / "skin_temperature.csv"))
        print(" bbi", flush=True)
        if (day / "bbi.csv").exists():
            bbi_parts.append(bbi_minutes(day / "bbi.csv"))
    if imu_parts:
        imu = pd.concat(imu_parts)
        m = m.join(imu[~imu.index.duplicated()])
    if temp_parts:
        t = pd.concat(temp_parts)
        m = m.join(t[~t.index.duplicated()])
    if bbi_parts:
        b = pd.concat(bbi_parts)
        m = m.join(b[~b.index.duplicated()])
    for c in ["imu_samples", "enmo", "mag_sd", "pitch", "rhythm_hz", "rhythmicity", "skin_temp", "bbi_hr", "bbi_rmssd"]:
        if c not in m:
            m[c] = np.nan

    m["has_raw"] = m.index.normalize().isin(
        [pd.Timestamp(d.name, tz=TZ) for d in raw_days]
    )
    # Days with no raw data: infer wear from steps/biometrics only.
    no_raw = ~m.has_raw
    m.loc[no_raw, "imu_samples"] = np.where(
        m.loc[no_raw, "hr"].notna() | (m.loc[no_raw, "steps"].fillna(0) > 0), FS * 60, 0
    )
    m = classify(m)

    m.reset_index().to_csv(out / "minutes.csv", index=False)
    sleep.to_csv(out / "sleep.csv", index=False)
    daily = daily_summary(m, sleep, scores)
    daily.to_csv(out / "daily.csv", index=False)
    print(f"wrote {len(m):,} minutes, {len(daily)} days, {len(sleep)} sleep sessions → {out}")


def daily_summary(m: pd.DataFrame, sleep: pd.DataFrame, scores: pd.DataFrame) -> pd.DataFrame:
    m = m.copy()
    m["date"] = m.index.date
    day = m.groupby("date")
    awake_worn = m[m.worn & ~m.asleep]
    d = pd.DataFrame(
        {
            "steps": day.steps.sum(min_count=1),
            "worn_min": day.worn.sum(),
            "active_min": day.activity.agg(lambda a: int(np.isin(a, ["walking", "running", "strength", "moving"]).sum())),
            "vigorous_min": day.activity.agg(lambda a: int(np.isin(a, ["running"]).sum())),
            "still_awake_min": awake_worn.groupby("date").activity.agg(lambda a: int((a == "still").sum())),
            "longest_sedentary_min": awake_worn.groupby("date").activity.agg(_longest_run_still),
            "day_hr": awake_worn.groupby("date").hr.median(),
            "skin_temp_night": m[m.asleep].groupby("date").skin_temp.median(),
        }
    )
    d.index = pd.to_datetime(d.index)

    main = sleep[~sleep.is_nap].copy()
    main["day"] = main.end.dt.tz_localize(None).dt.normalize()
    main = main.groupby("day").agg(
        sleep_min=("asleep_min", "sum"),
        bedtime=("start", "first"),
        wake_time=("end", "last"),
        resting_hr=("resting_hr", "mean"),
        resting_hrv=("resting_hrv", "mean"),
        sleep_score=("sleep_score", "mean"),
        recovery_score=("recovery_score", "mean"),
    )
    naps = sleep[sleep.is_nap].copy()
    naps["day"] = naps.start.dt.tz_localize(None).dt.normalize()
    nap = naps.groupby("day").asleep_min.sum().rename("nap_min")
    d = d.join(main).join(nap)
    d["nap_min"] = d.nap_min.fillna(0)
    d["bed_hour"] = d.bedtime.apply(lambda t: np.nan if pd.isna(t) else (t.hour + t.minute / 60 + (24 if t.hour < 12 else 0)))

    if not scores.empty:
        sc = scores.copy()
        sc["day"] = pd.to_datetime(sc.date.astype(str), format="%Y%m%d")
        sc = sc.set_index("day")[["activity_score"]].apply(pd.to_numeric, errors="coerce")
        d = d.join(sc)
    d.index.name = "date"
    d = d.drop(columns=["bedtime", "wake_time"])
    # drop days with almost no data (partial edges)
    d = d[d.worn_min > 60]
    return d.reset_index()


def _longest_run_still(a: pd.Series) -> int:
    best = cur = 0
    for v in a.values:
        cur = cur + 1 if v in ("still", "light") else 0
        best = max(best, cur)
    return best


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", type=Path, required=True)
    ap.add_argument("--raw", type=Path)
    ap.add_argument("--out", type=Path, default=Path("data/derived"))
    a = ap.parse_args()
    build(a.processed, a.raw, a.out)
