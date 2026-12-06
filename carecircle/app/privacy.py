"""The single gate between a person's data and anyone else.

Rules enforced here (and only here):
  * Nothing is shared unless the wearer turned it on for that circle and category.
  * Circles see words, never numbers: `evidence` is stripped from everything. The one
    exception is "mobility" at "trend": a recovery score the person chose to share.
  * 'summary' shows a few gentle words; 'trend' adds direction and live activity type.
  * Pausing hides everything from every circle immediately.
  * In a care circle only the focus person is visible; supporters are not tracked.
  * Every view of someone else's data is written to their audit log.
"""
from __future__ import annotations

import pandas as pd

from . import db

CATEGORIES = ("overall", "sleep", "recovery", "activity", "stress", "presence", "mobility")
LEVELS = ("off", "summary", "trend")

# Sensible starting point when someone joins: share the gentle overall word and
# whether they're around. Everything else stays off until they choose.
DEFAULT_SHARING = {"overall": "summary", "presence": "summary"}


def is_member(user_id: int, circle_id: int) -> dict | None:
    return db.q1("SELECT * FROM memberships WHERE circle_id=? AND user_id=?", circle_id, user_id)


def is_paused(user_id: int, now: pd.Timestamp) -> bool:
    u = db.q1("SELECT paused_until FROM users WHERE id=?", user_id)
    return bool(u and u["paused_until"] and pd.Timestamp(u["paused_until"]) > now)


def share_level(user_id: int, circle_id: int, category: str, now: pd.Timestamp) -> str:
    if is_paused(user_id, now):
        return "off"
    row = db.q1(
        "SELECT level FROM share_settings WHERE user_id=? AND circle_id=? AND category=?",
        user_id, circle_id, category,
    )
    return row["level"] if row else "off"


def sharing_for(user_id: int, circle_id: int) -> dict[str, str]:
    rows = db.q("SELECT category, level FROM share_settings WHERE user_id=? AND circle_id=?", user_id, circle_id)
    current = {r["category"]: r["level"] for r in rows}
    return {c: current.get(c, "off") for c in CATEGORIES}


def visible_subjects(circle_id: int) -> list[int]:
    """Whose data this circle is about."""
    c = db.q1("SELECT * FROM circles WHERE id=?", circle_id)
    if c["kind"] == "care":
        return [c["focus_user"]]
    return [r["user_id"] for r in db.q("SELECT user_id FROM memberships WHERE circle_id=?", circle_id)]


def render_signal(payload: dict, level: str) -> dict | None:
    """What a circle may see of one signal. Never includes evidence."""
    if level == "off":
        return None
    text = payload["circle_trend"] if level == "trend" else payload["circle_summary"]
    return {"category": payload["category"], "day": payload["day"], "text": text,
            "severity": payload["severity"] if level == "trend" else None}


def render_presence(p: dict, level: str) -> dict | None:
    if level == "off":
        return None
    if level == "trend":
        out = {"status": p["status"], "label": p["label"], "emoji": p["emoji"]}
        if p.get("detail"):
            out["detail"] = p["detail"]
        return out
    # summary: generic emoji so the activity type doesn't leak through the icon
    # and "Working out" rather than "Out for a run"
    generic = {"active": "⚡", "around": "🟢", "asleep": "💤", "offline": "🔌", "charging": "🔌", "unknown": "❔"}
    label = "Working out" if p["status"] == "active" else p["label"]
    return {"status": p["status"], "label": label, "emoji": generic.get(p["status"], "🟢")}


def audit(viewer: int, subject: int, circle_id: int | None, what: str, now: pd.Timestamp) -> None:
    if viewer != subject:
        db.ex("INSERT INTO audit_log (at, viewer, subject, circle_id, what) VALUES (?,?,?,?,?)",
              str(now), viewer, subject, circle_id, what)
