"""Turn a person's data into gentle, trend-level signals.

Every signal compares a person with *their own* usual, never with other people.
Each signal carries three renderings:
  self_text     for the wearer; may include numbers
  circle_trend  for circles where the wearer shares at "trend" level; no numbers
  circle_summary for circles at "summary" level; a few words, no numbers
Raw numbers (evidence) never leave the wearer's own view.

These are wellness patterns, not diagnoses; wording stays observational.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .config import BASELINE_DAYS, MIN_BASELINE_DAYS

ACTIVE = {"walking", "running", "strength", "moving"}


@dataclass
class Signal:
    kind: str
    category: str  # sleep | recovery | activity | stress | presence
    severity: int  # 1 = worth noticing, 2 = worth a check-in
    day: str
    self_text: str
    circle_trend: str
    circle_summary: str
    evidence: dict = field(default_factory=dict)
    suggested_checkins: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


# Check-in suggestions deliberately do not mention the data. "I saw your HRV dropped"
# feels like surveillance; "want to grab coffee?" feels like a friend.
CHECKIN_IDEAS = {
    "sleep": ["Hey, thinking of you. How's your week going?", "Want to get a slow coffee this weekend?"],
    "recovery": ["How are you holding up? Anything I can take off your plate?", "Thinking of you. Want me to bring dinner by?"],
    "activity": ["Want to go for a walk together this week?", "Been a minute! Free for a call?"],
    "stress": ["Hey, got 5 minutes to talk?", "Sending a hug. Here if you want to vent."],
    "presence": ["Hey, just checking in. All good?"],
    "overall": ["Thinking of you. Want to catch up?", "How are you really doing?"],
}


def baseline(daily: pd.DataFrame, day, col: str) -> tuple[float, float] | None:
    """Median and spread of `col` over the days before `day`."""
    prior = daily[daily.index < day][col].dropna().tail(BASELINE_DAYS)
    if len(prior) < MIN_BASELINE_DAYS:
        return None
    med = float(prior.median())
    mad = float((prior - med).abs().median()) * 1.4826
    return med, max(mad, abs(med) * 0.05, 1e-6)


def _recent(daily: pd.DataFrame, day, col: str, n: int) -> pd.Series:
    return daily[daily.index <= day][col].tail(n)


def daily_signals(daily: pd.DataFrame, day) -> list[Signal]:
    """Signals about the night before and the stretch ending on `day`."""
    if day not in daily.index:
        return []
    out: list[Signal] = []
    today = daily.loc[day]
    d = str(day)

    # --- sleep: shorter than usual, last night or 2 of the last 3 nights
    b = baseline(daily, day, "sleep_min")
    if b and pd.notna(today.sleep_min):
        med, _ = b
        last3 = _recent(daily, day, "sleep_min", 3)
        short_nights = int((last3 < med * 0.85).sum())
        ratio = today.sleep_min / med
        if ratio < 0.7 or short_nights >= 2:
            sev = 2 if (ratio < 0.7 and short_nights >= 2) or short_nights >= 3 else 1
            out.append(Signal(
                "sleep_low", "sleep", sev, d,
                self_text=f"You slept {today.sleep_min/60:.1f} h last night, vs about {med/60:.1f} h usually."
                + (f" That's {short_nights} short nights in the last 3." if short_nights >= 2 else ""),
                circle_trend="Sleeping less than usual" + (" for a few nights" if short_nights >= 2 else " last night"),
                circle_summary="Sleep's been rough",
                evidence={"sleep_min": round(today.sleep_min), "usual_sleep_min": round(med), "short_nights_3d": short_nights},
                suggested_checkins=CHECKIN_IDEAS["sleep"],
            ))

    # --- late nights: bedtime drifting later than usual
    b = baseline(daily, day, "bed_hour")
    if b and pd.notna(today.bed_hour):
        med, _ = b
        late = _recent(daily, day, "bed_hour", 3)
        n_late = int((late > med + 1.0).sum())
        if n_late >= 2:
            out.append(Signal(
                "late_nights", "sleep", 1, d,
                self_text=f"Bedtime has been over an hour later than usual on {n_late} of the last 3 nights.",
                circle_trend="Later nights than usual",
                circle_summary="Off their usual rhythm",
                evidence={"late_nights_3d": n_late},
                suggested_checkins=CHECKIN_IDEAS["sleep"],
            ))

    # --- recovery: overnight HRV down and/or resting HR up vs own usual
    hrv_b = baseline(daily, day, "resting_hrv")
    rhr_b = baseline(daily, day, "resting_hr")
    hrv_drop = rhr_rise = None
    if hrv_b and pd.notna(today.resting_hrv):
        hrv_drop = 1 - today.resting_hrv / hrv_b[0]
    if rhr_b and pd.notna(today.resting_hr):
        rhr_rise = today.resting_hr - rhr_b[0]
    flags = int((hrv_drop or 0) > 0.25) + int((rhr_rise or 0) >= 4)
    if flags:
        sev = 2 if flags == 2 or (hrv_drop or 0) > 0.45 else 1
        parts = []
        if (hrv_drop or 0) > 0.25:
            parts.append(f"overnight HRV was {hrv_drop:.0%} below your usual")
        if (rhr_rise or 0) >= 4:
            parts.append(f"resting heart rate was {rhr_rise:.0f} bpm above your usual")
        out.append(Signal(
            "recovery_low", "recovery", sev, d,
            self_text="Your body may be run-down: " + " and ".join(parts) + ". Rest, fluids and an easier day can help.",
            circle_trend="Body seems more run-down than usual",
            circle_summary="Running low",
            evidence={"hrv_drop_pct": None if hrv_drop is None else round(hrv_drop * 100),
                      "resting_hr_rise_bpm": None if rhr_rise is None else round(rhr_rise, 1)},
            suggested_checkins=CHECKIN_IDEAS["recovery"],
        ))

    # --- activity: moving much less than usual for 2+ of the last 3 days
    b = baseline(daily, day, "steps")
    if b and pd.notna(today.steps):
        med, _ = b
        last3 = _recent(daily, day, "steps", 3)
        low_days = int((last3 < med * 0.6).sum())
        if low_days >= 2:
            out.append(Signal(
                "activity_low", "activity", 2 if low_days >= 3 else 1, d,
                self_text=f"You've been moving less than usual: {low_days} of the last 3 days were under 60% of your typical steps.",
                circle_trend="Moving less than usual for a few days",
                circle_summary="Quieter than usual",
                evidence={"steps": int(today.steps), "usual_steps": int(med), "low_days_3d": low_days},
                suggested_checkins=CHECKIN_IDEAS["activity"],
            ))

    # --- not wearing / not syncing: presence, never alarming
    if pd.notna(today.worn_min) and today.worn_min < 6 * 60:
        out.append(Signal(
            "low_wear", "presence", 1, d,
            self_text=f"Your band was only on for about {today.worn_min/60:.0f} h. Signals are less reliable on days like this.",
            circle_trend="Hasn't been wearing their band much",
            circle_summary="Off the grid a bit",
            evidence={"worn_min": int(today.worn_min)},
            suggested_checkins=CHECKIN_IDEAS["presence"],
        ))
    return out


def overall_state(signals: list[Signal]) -> dict:
    """Roll recent signals into one gentle word. Used for 'summary' sharing."""
    cats = {s.category for s in signals if s.category != "presence"}
    weight = sum(s.severity for s in signals if s.category != "presence")
    if len(cats) >= 3 or weight >= 5:
        state, text = "rough", "Having a rough stretch"
    elif weight >= 2:
        state, text = "off", "A bit off lately"
    else:
        state, text = "steady", "Doing steady"
    return {"state": state, "text": text, "categories": sorted(cats)}


# ------------------------------------------------------------------ intraday
def usual_calm_hr(minutes: pd.DataFrame, before: pd.Timestamp) -> float | None:
    """Median heart rate while awake, worn and still, over prior days."""
    prior = minutes[(minutes.index < before.normalize()) & (minutes.index >= before.normalize() - pd.Timedelta(days=BASELINE_DAYS))]
    calm = prior[(prior.activity == "still") & prior.hr.notna()]
    if len(calm) < 120:
        return None
    return float(calm.hr.median())


def stress_stretches(minutes: pd.DataFrame, start, end, calm_hr: float, margin: float = 15,
                     window: int = 30, need: int = 20) -> list[dict]:
    """Windows where HR stays well above calm baseline while the body is still.

    Heart rate up without movement is a common, imperfect proxy for stress (it can
    also be caffeine, illness, heat). We call it a "tense stretch", nothing more.
    """
    m = minutes[(minutes.index >= start) & (minutes.index < end)]
    if m.empty:
        return []
    still = m.activity.isin(["still", "light"]) & m.hr.notna()
    elevated = still & (m.hr >= calm_hr + margin)
    hits = elevated.astype(int).rolling(window, min_periods=window).sum()
    out, last_end = [], None
    for t, n in hits.items():
        if n >= need and (last_end is None or t - last_end > pd.Timedelta(minutes=window)):
            w = m[(m.index > t - pd.Timedelta(minutes=window)) & (m.index <= t)]
            out.append({
                "start": str(t - pd.Timedelta(minutes=window)), "end": str(t),
                "median_hr": float(w.hr.median()), "calm_hr": round(calm_hr),
            })
            last_end = t
    return out


def stress_signal(stretch: dict, day: str) -> Signal:
    t = pd.Timestamp(stretch["start"])
    part = "morning" if t.hour < 12 else "afternoon" if t.hour < 17 else "evening"
    return Signal(
        "stress_stretch", "stress", 1, day,
        self_text=f"Your heart rate stayed around {stretch['median_hr']:.0f} bpm while you were sitting still this {part} "
                  f"(calm for you is about {stretch['calm_hr']}). Could be stress, caffeine or just a busy day. Want to take a breather or reach out to someone?",
        circle_trend=f"Had a tense {part} ({t.strftime('%a')})",
        circle_summary="Tense day",
        evidence=stretch,
        suggested_checkins=CHECKIN_IDEAS["stress"],
    )


def sedentary_minutes(minutes: pd.DataFrame, now: pd.Timestamp) -> int:
    """How long the wearer has been awake, worn and not moving, up to `now`."""
    m = minutes[(minutes.index <= now) & (minutes.index > now - pd.Timedelta(hours=6))]
    n = 0
    for act in reversed(m.activity.values):
        if act in ("still", "light"):
            n += 1
        else:
            break
    return n


def presence(minutes: pd.DataFrame, now: pd.Timestamp) -> dict:
    """Live status from the last few minutes. 'detail' is only shown at trend level."""
    m = minutes[(minutes.index <= now) & (minutes.index > now - pd.Timedelta(minutes=10))]
    if m.empty or (m.activity == "not_worn").all():
        return {"status": "offline", "label": "Not wearing band", "detail": None, "emoji": "🔌"}
    acts = m.activity[m.activity != "not_worn"]
    last = acts.iloc[-1]
    if last == "asleep":
        return {"status": "asleep", "label": "Asleep", "detail": None, "emoji": "💤"}
    recent_active = acts.tail(5).isin(ACTIVE).sum() >= 3
    if recent_active:
        top = acts.tail(5).value_counts().index[0]
        detail = {"walking": "Out for a walk", "running": "Running", "strength": "Working out", "moving": "On the move"}.get(top, "Active")
        emoji = {"walking": "🚶", "running": "🏃", "strength": "💪"}.get(top, "⚡")
        return {"status": "active", "label": "Active", "detail": detail, "emoji": emoji}
    return {"status": "around", "label": "Around", "detail": None, "emoji": "🟢"}
