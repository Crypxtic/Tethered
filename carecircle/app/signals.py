"""Signal objects, check-in ideas, the overall word, and the intraday checks.

The daily signals (sleep, late nights, recovery, activity, wear) and the baseline
they compare against live in `baseline.py`, the one place a person's "usual" is
worked out.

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

import pandas as pd

from .config import BASELINE_DAYS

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
