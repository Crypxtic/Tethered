"""A person's "usual": built from their own stored history, plus what they told us.

For each metric we take the median of up to BASELINE_WINDOW stored days before
today. With little history we lean on an expectation from the health profile
(age, sex, goals, some medications) and blend the two until there are enough
days of their own. HRV and bedtime have no population default: they vary too
much between people and devices, so they wait for personal history.

`evaluate()` compares recent days against that baseline and returns the same
`signals.Signal` objects the rest of the app (privacy, circles) already uses.
These are wellness patterns, not diagnoses, and the wording stays observational.

This is the only baseline in the app: the website (`status.py`, from stored
`daily_metrics`) and the demo engine (`engine.py`, from a recorded or simulated
source) both call `compute_from()` + `evaluate()`.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from . import db
from . import signals as S
from .config import BASELINE_DAYS, MIN_BASELINE_DAYS

BASELINE_WINDOW = BASELINE_DAYS  # days of history that count toward "usual"
FULLY_PERSONAL = 7               # with this many days, the profile expectation drops out
PRIOR_WEIGHT = 3                 # the profile expectation counts like this many days
MIN_DAYS = MIN_BASELINE_DAYS     # personal-only metrics need this many days
LOW_WEAR_MIN = 6 * 60            # band on less than this → "signals are less reliable"
# Resting HR differs too much between people (an athlete's 48 vs a typical 66) to blend with the
# profile: blending would hide a real rise for anyone far from average. Their own median takes over
# at MIN_DAYS, and a rise is only ever judged against it.
OWN_FIRST = {"resting_hr"}
# A change only counts if it is also bigger than this many times the person's own day-to-day spread
# (robust: 1.4826 x median absolute deviation). The fixed percentages below stay as the minimum change
# worth mentioning; the spread stops people who naturally vary a lot from being flagged for a normal
# swing. It applies once there are MIN_DAYS of their own data to measure the spread from.
SPREAD_K = 2.0
# Smallest spread we assume, so a run of identical days doesn't make every wobble look unusual.
# 5% of the usual value, except bedtime, which is a clock time (5% of 23:00 would be over an hour).
SPREAD_FLOOR = {"bed_hour": 0.25}

METRICS = ("sleep_min", "resting_hr", "resting_hrv", "steps", "bed_hour")
LABELS = {"sleep_min": "Sleep", "resting_hr": "Resting heart rate", "resting_hrv": "HRV",
          "steps": "Steps", "bed_hour": "Bedtime"}

# Heart-rate-lowering medications: their resting HR runs lower, so we expect it.
BETA_BLOCKERS = ("metoprolol", "atenolol", "propranolol", "bisoprolol", "carvedilol", "nebivolol",
                 "labetalol", "nadolol", "beta blocker", "beta-blocker")


def age_on(birth: str | None, today: date) -> int | None:
    if not birth:
        return None
    b = date.fromisoformat(birth[:10])
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


# Medicines that nudge resting heart rate up (stimulants, bronchodilators, thyroid replacement).
HR_RAISING = ("adderall", "amphetamine", "methylphenidate", "ritalin", "concerta", "vyvanse", "lisdexamfetamine",
              "albuterol", "salbutamol", "levothyroxine", "synthroid", "pseudoephedrine")


def bmi_of(profile: dict | None) -> float | None:
    p = profile or {}
    h, w = p.get("height_cm"), p.get("weight_kg")
    return round(w / (h / 100) ** 2, 1) if h and w else None


def sleep_need_min(age: int | None) -> tuple[float, str]:
    """Midpoint of the recommended nightly sleep range (AASM / CDC / National Sleep Foundation)."""
    if age is None:
        return 480.0, "recommended 7-9 h for adults"
    if age < 6:
        return 660.0, "recommended 10-13 h for your age"
    if age < 13:
        return 600.0, "recommended 9-12 h for your age"
    if age < 18:
        return 540.0, "recommended 8-10 h for your age"
    if age < 65:
        return 480.0, "recommended 7-9 h for your age"
    return 450.0, "recommended 7-8 h for your age"


def resting_hr_expect(profile: dict | None, today: date) -> tuple[float, str]:
    """Expected resting heart rate from age, sex, body size (BMI) and medication."""
    p = profile or {}
    age = age_on(p.get("birth_date"), today)
    sex = p.get("sex")
    notes = []
    if age is not None and age < 6:
        v = 100.0
    elif age is not None and age < 13:
        v = 82.0
    elif age is not None and age < 18:
        v = 72.0
    else:
        v = {"female": 68.0, "male": 64.0}.get(sex or "", 66.0)
        if age is not None and age >= 65:
            v += 1  # resting HR stays flat or creeps up slightly with age
    if age is not None:
        notes.append("age")
    if sex in ("female", "male"):
        notes.append("sex")
    bmi = bmi_of(p)
    if bmi:
        if bmi >= 30:
            v += 5
        elif bmi >= 25:
            v += 2
        elif bmi < 18.5:
            v -= 2
        notes.append(f"BMI {bmi:g}")
    meds = " ".join(p.get("medications") or []).lower()
    if any(b in meds for b in BETA_BLOCKERS):
        v -= 8
        notes.append("heart-rate-lowering medication")
    elif any(m in meds for m in HR_RAISING):
        v += 4
        notes.append("medication that can raise heart rate")
    why = "typical for adults" if not notes else "typical for your " + ", ".join(notes[:-1]) + (" and " if len(notes) > 1 else "") + notes[-1]
    return round(v, 1), why


def max_hr(profile: dict | None, today: date) -> int | None:
    """Tanaka estimate (208 - 0.7 x age): a ceiling for what's normal in exercise, not a target."""
    age = age_on((profile or {}).get("birth_date"), today)
    return round(208 - 0.7 * age) if age is not None else None


def profile_expectations(profile: dict | None, today: date) -> dict[str, dict]:
    """What we'd expect before knowing the person's own data."""
    p = profile or {}
    age = age_on(p.get("birth_date"), today)
    out: dict[str, dict] = {}

    if p.get("goal_sleep_min"):
        out["sleep_min"] = {"value": float(p["goal_sleep_min"]), "why": "your sleep goal"}
    else:
        need, why = sleep_need_min(age)
        out["sleep_min"] = {"value": need, "why": why}

    if p.get("goal_steps"):
        out["steps"] = {"value": float(p["goal_steps"]), "why": "your step goal"}
    else:
        out["steps"] = {"value": 6000.0 if age is not None and age >= 65 else 8000.0,
                        "why": "typical for your age" if age is not None else "typical for adults"}

    rhr, why = resting_hr_expect(p, today)
    out["resting_hr"] = {"value": rhr, "why": why}
    return out


def profile_for(user_id: int) -> dict | None:
    p = db.q1("SELECT * FROM health_profiles WHERE user_id=?", user_id)
    if p:
        p["medications"] = db.jload(p["medications"]) or []
    return p


def history(user_id: int, upto: date, days: int = BASELINE_WINDOW + 7) -> pd.DataFrame:
    rows = db.q("""SELECT * FROM daily_metrics WHERE user_id=? AND date<=? AND date>=?
                   ORDER BY date""", user_id, str(upto), str(upto - timedelta(days=days)))
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=list(METRICS))
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df.set_index("date").drop(columns=["user_id", "source", "updated_at"])


def compute(user_id: int, as_of: date, frame: pd.DataFrame | None = None) -> dict[str, dict]:
    """Baseline per metric for a stored user: {value, spread, days, source, why}."""
    frame = history(user_id, as_of) if frame is None else frame
    return compute_from(frame, as_of, profile_for(user_id))


def compute_from(frame: pd.DataFrame, as_of: date, profile: dict | None) -> dict[str, dict]:
    """Baseline per metric from any daily frame (index: date) and a health profile (or None)."""
    prior = frame[(frame.index < as_of) & (frame.index >= as_of - timedelta(days=BASELINE_WINDOW))]
    expect = profile_expectations(profile, as_of)
    out = {}
    for m in METRICS:
        vals = prior[m].dropna().astype(float) if m in prior else pd.Series(dtype=float)
        n = len(vals)
        med = float(vals.median()) if n else None
        mad = float((vals - med).abs().median()) * 1.4826 if n >= MIN_DAYS else None
        e = expect.get(m)
        if n >= FULLY_PERSONAL or (n >= MIN_DAYS and (not e or m in OWN_FIRST)):
            value, source, why = med, "personal", f"your last {n} days"
        elif e and n:
            value = (n * med + PRIOR_WEIGHT * e["value"]) / (n + PRIOR_WEIGHT)
            source, why = "blended", f"your last {n} days, blended with {e['why']}"
        elif e:
            value, source, why = e["value"], "profile", e["why"]
        else:
            out[m] = {"value": None, "spread": None, "days": n, "source": "learning",
                      "why": f"needs {MIN_DAYS} days of data ({n} so far)"}
            continue
        floor = SPREAD_FLOOR.get(m, abs(value) * 0.05)
        spread = max(mad or 0, floor, 1e-6) if mad is not None else abs(value) * 0.1
        out[m] = {"value": round(value, 1), "spread": round(spread, 2), "days": n, "source": source, "why": why}
    return out


def _usual(b: dict) -> str:
    return "your usual" if b["source"] == "personal" else "what we'd expect for you"


def beyond_spread(change: float, b: dict) -> bool:
    """Is a change (in the metric's units, in the worrying direction) outside the person's normal
    day-to-day variation? Before their spread can be measured, only the fixed thresholds apply."""
    if b.get("days", 0) < MIN_DAYS or not b.get("spread"):
        return True
    return change > SPREAD_K * b["spread"]


def evaluate(frame: pd.DataFrame, as_of: date, base: dict[str, dict]) -> list[S.Signal]:
    """Gentle notes about the last few days compared with the baseline.
    Today's steps are still being counted, so activity looks at finished days."""
    if as_of not in frame.index:
        return []
    out: list[S.Signal] = []
    d = str(as_of)
    today = frame.loc[as_of]
    recent = frame[frame.index <= as_of].tail(3)

    b = base.get("sleep_min", {})
    if b.get("value") and pd.notna(today.get("sleep_min")):
        ratio = today["sleep_min"] / b["value"]
        very_short = ratio < 0.7 and beyond_spread(b["value"] - today["sleep_min"], b)
        short = sum(1 for v in recent["sleep_min"].dropna()
                    if v < b["value"] * 0.85 and beyond_spread(b["value"] - v, b))
        if very_short or short >= 2:
            sev = 2 if (very_short and short >= 2) or short >= 3 else 1
            out.append(S.Signal(
                "sleep_low", "sleep", sev, d,
                self_text=f"You slept {today['sleep_min'] / 60:.1f} h last night, {(1 - ratio):.0%} under {_usual(b)} "
                          f"({b['value'] / 60:.1f} h)." + (f" That's {short} short nights in the last 3." if short >= 2 else ""),
                circle_trend="Sleeping less than usual" + (" for a few nights" if short >= 2 else ""),
                circle_summary="Sleep's been rough",
                evidence={"sleep_min": round(today["sleep_min"]), "baseline_min": b["value"],
                          "spread_min": b["spread"], "short_nights_3d": short},
                suggested_checkins=S.CHECKIN_IDEAS["sleep"]))

    b = base.get("bed_hour", {})
    if b.get("value") and b["source"] == "personal" and recent["bed_hour"].notna().sum() >= 2:
        late = sum(1 for v in recent["bed_hour"].dropna()
                   if v > b["value"] + 1 and beyond_spread(v - b["value"], b))
        if late >= 2:
            out.append(S.Signal(
                "late_nights", "sleep", 1, d,
                self_text=f"You've gone to bed more than an hour later than usual on {late} of the last 3 nights.",
                circle_trend="Later nights than usual", circle_summary="Off their usual rhythm",
                evidence={"late_nights_3d": late}, suggested_checkins=S.CHECKIN_IDEAS["sleep"]))

    hrv, rhr = base.get("resting_hrv", {}), base.get("resting_hr", {})
    drop = rise = None
    if hrv.get("value") and pd.notna(today.get("resting_hrv")):
        drop = 1 - today["resting_hrv"] / hrv["value"]
    if rhr.get("value") and rhr["source"] == "personal" and pd.notna(today.get("resting_hr")):
        rise = today["resting_hr"] - rhr["value"]  # only against their own median (see OWN_FIRST)
    hrv_low = drop is not None and drop > 0.25 and beyond_spread(drop * hrv["value"], hrv)
    rhr_high = rise is not None and rise >= 4 and beyond_spread(rise, rhr)
    flags = int(hrv_low) + int(rhr_high)
    if flags:
        parts = []
        if hrv_low:
            parts.append(f"overnight HRV was {drop:.0%} below {_usual(hrv)}")
        if rhr_high:
            parts.append(f"resting heart rate was {rise:.0f} bpm above {_usual(rhr)}")
        out.append(S.Signal(
            "recovery_low", "recovery", 2 if flags == 2 or (hrv_low and drop > 0.45) else 1, d,
            self_text="Your body may be run-down: " + " and ".join(parts) + ". Rest, fluids and an easier day can help.",
            circle_trend="Body seems more run-down than usual", circle_summary="Running low",
            evidence={"hrv_drop_pct": None if drop is None else round(drop * 100),
                      "resting_hr_rise_bpm": None if rise is None else round(rise, 1)},
            suggested_checkins=S.CHECKIN_IDEAS["recovery"]))

    b = base.get("steps", {})
    done = frame[frame.index < as_of].tail(3)["steps"].dropna()
    if b.get("value") and len(done) >= 2:
        low = sum(1 for v in done if v < b["value"] * 0.6 and beyond_spread(b["value"] - v, b))
        if low >= 2:
            out.append(S.Signal(
                "activity_low", "activity", 2 if low >= 3 else 1, d,
                self_text=f"You've been moving less than usual: {low} of the last {len(done)} days were under 60% "
                          f"of {_usual(b)} ({int(b['value']):,} steps).",
                circle_trend="Moving less than usual for a few days", circle_summary="Quieter than usual",
                evidence={"low_days": low, "baseline_steps": b["value"]},
                suggested_checkins=S.CHECKIN_IDEAS["activity"]))

    # Not wearing / not syncing: presence, never alarming. Only sources that know wear time have it.
    worn = today.get("worn_min")
    if worn is not None and pd.notna(worn) and worn < LOW_WEAR_MIN:
        out.append(S.Signal(
            "low_wear", "presence", 1, d,
            self_text=f"Your band was only on for about {worn / 60:.0f} h. Signals are less reliable on days like this.",
            circle_trend="Hasn't been wearing their band much", circle_summary="Off the grid a bit",
            evidence={"worn_min": int(worn)}, suggested_checkins=S.CHECKIN_IDEAS["presence"]))
    return out
