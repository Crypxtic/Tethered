"""Runs the clock forward and turns new data into signals, prompts and nudges.

In the demo the clock is simulated (replaying the recorded week); in production
`advance` would be called by a scheduler as new data arrives from the Sensor Bio API.

Flow for each wearer:
  every morning (09:00)   → daily signals about last night / last few days
  every elapsed afternoon → tense stretches (HR up while still)
  at the current minute   → long sedentary stretch (private nudge only)
  new signal              → private nudge to the wearer (always)
                          → shared view in each circle where that category is on
                          → a check-in prompt to supporters, if it's worth one,
                            rate-limited so the wearer isn't swarmed
"""
from __future__ import annotations

import pandas as pd

from . import baseline, db, privacy
from . import signals as S
from .config import CHECKIN_QUIET_HOURS, PROMPT_COOLDOWN_HOURS, TZ
from .data import source_from_spec

MORNING_HOUR = 9


# ------------------------------------------------------------------ clock
def now() -> pd.Timestamp:
    row = db.q1("SELECT value FROM sim_state WHERE key='now'")
    if row:
        return pd.Timestamp(row["value"]).tz_convert(TZ)
    return pd.Timestamp.now(tz=TZ).floor("min")


def _set_now(t: pd.Timestamp) -> None:
    db.ex("INSERT INTO sim_state (key, value) VALUES ('now', ?) "
          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", str(t))


def wearers() -> list[dict]:
    return [u for u in db.q("SELECT * FROM users WHERE data_source IS NOT NULL")]


def source_for(user_id: int):
    u = db.q1("SELECT data_source FROM users WHERE id=?", user_id)
    return source_from_spec(db.jload(u["data_source"])) if u else None


# ------------------------------------------------------------------ advance
def advance_to(target: pd.Timestamp) -> dict:
    """Move the clock to `target`, processing everything in between."""
    start = now()
    target = target.tz_convert(TZ).floor("min")
    if target <= start:
        _set_now(target)
        return {"from": str(start), "to": str(target), "new_signals": 0, "new_prompts": 0, "new_nudges": 0}
    before = _counts()
    for u in wearers():
        _process_user(u, start, target)
    _set_now(target)
    after = _counts()
    return {"from": str(start), "to": str(target),
            **{f"new_{k}": after[k] - before[k] for k in after}}


def _counts():
    return {k: db.q1(f"SELECT COUNT(*) n FROM {k}")["n"] for k in ("signals", "prompts", "nudges")}


def _process_user(u: dict, start: pd.Timestamp, end: pd.Timestamp) -> None:
    src = source_from_spec(db.jload(u["data_source"]))
    minutes, daily = src.minutes(), src.daily()

    # mornings crossed → daily signals, against the same baseline the website uses
    profile = baseline.profile_for(u["id"])
    day = start.normalize()
    while day <= end:
        morning = day + pd.Timedelta(hours=MORNING_HOUR)
        if start < morning <= end:
            d = day.date()
            for sig in baseline.evaluate(daily, d, baseline.compute_from(daily, d, profile)):
                _emit(u, sig, morning)
        day += pd.Timedelta(days=1)

    # tense stretches in the elapsed window (daytime only)
    calm = S.usual_calm_hr(minutes, end)
    if calm:
        for st in S.stress_stretches(minutes, start, end, calm):
            t = pd.Timestamp(st["end"])
            if 8 <= t.hour < 22:
                _emit(u, S.stress_signal(st, str(t.date())), t)

    # long sedentary stretch right now → private nudge
    if 9 <= end.hour < 21:
        sed = S.sedentary_minutes(minutes, end)
        if sed >= 90 and not _recent_nudge(u["id"], "move", end, hours=3):
            buddy = _closest_person(u["id"])
            text = f"You've been still for about {sed // 60} h {sed % 60} min. A 5-minute walk resets a lot."
            action = None
            if buddy:
                text += f" Want to ask {buddy['name']} to join?"
                action = {"type": "invite_walk", "user_id": buddy["id"]}
            _nudge(u["id"], "move", text, action, end)


def _emit(u: dict, sig: S.Signal, t: pd.Timestamp) -> None:
    try:
        sid = db.ex(
            "INSERT INTO signals (user_id, created_at, day, kind, category, severity, payload) VALUES (?,?,?,?,?,?,?)",
            u["id"], str(t), sig.day, sig.kind, sig.category, sig.severity, db.jdump(sig.to_dict()),
        )
    except Exception:  # UNIQUE(user, day, kind): already emitted
        return

    # 1) the wearer always hears about it first, privately
    _nudge(u["id"], f"signal:{sig.kind}", sig.self_text, None, t)
    if sig.category in ("stress", "activity"):
        buddy = _closest_person(u["id"])
        if buddy and not _recent_nudge(u["id"], "reach_out", t, hours=12):
            _nudge(u["id"], "reach_out",
                   f"Days like this go easier with company. Send {buddy['name']} a quick hello?",
                   {"type": "reach_out", "user_id": buddy["id"]}, t)

    # 2) supporters, only through circles where this is shared
    recent = _recent_signals(u["id"], t, days=3)
    state = S.overall_state(recent)
    for c in db.q("SELECT c.* FROM circles c JOIN memberships m ON m.circle_id=c.id WHERE m.user_id=?", u["id"]):
        if u["id"] not in privacy.visible_subjects(c["id"]):
            continue
        cat_level = privacy.share_level(u["id"], c["id"], sig.category, t)
        overall_level = privacy.share_level(u["id"], c["id"], "overall", t)
        if cat_level != "off" and sig.severity >= 2:
            text = f"{u['name']}: {privacy.render_signal(sig.to_dict(), cat_level)['text'].lower()}. Maybe check in?"
            ideas = sig.suggested_checkins
        elif overall_level != "off" and state["state"] in ("off", "rough"):
            text = f"{u['name']} seems {'to be having a rough stretch' if state['state']=='rough' else 'a bit off lately'}. Maybe check in?"
            ideas = S.CHECKIN_IDEAS["overall"]
        else:
            continue
        _prompt_supporters(c["id"], u["id"], sid, text, ideas, t)


def _prompt_supporters(circle_id, about, signal_id, text, ideas, t, force=False):
    # Someone already reached out recently → let it breathe, don't pile on.
    if not force:
        quiet_since = t - pd.Timedelta(hours=CHECKIN_QUIET_HOURS)
        if db.q1("SELECT 1 FROM messages WHERE circle_id=? AND to_user=? AND kind='checkin' AND created_at>?",
                 circle_id, about, str(quiet_since)):
            return
    for m in db.q("SELECT user_id FROM memberships WHERE circle_id=? AND user_id!=?", circle_id, about):
        if not force:
            cool = t - pd.Timedelta(hours=PROMPT_COOLDOWN_HOURS)
            if db.q1("SELECT 1 FROM prompts WHERE to_user=? AND about_user=? AND created_at>?",
                     m["user_id"], about, str(cool)):
                continue
        db.ex("INSERT INTO prompts (circle_id, to_user, about_user, signal_id, created_at, text, suggestions) "
              "VALUES (?,?,?,?,?,?,?)", circle_id, m["user_id"], about, signal_id, str(t), text, db.jdump(ideas))


def ask_for_support(user_id: int, circle_id: int, kind: str, note: str | None, t: pd.Timestamp) -> int:
    """The wearer raises their hand. Always reaches the circle, even if sharing is off."""
    u = db.q1("SELECT name FROM users WHERE id=?", user_id)
    text = {
        "call": f"{u['name']} could use a call",
        "company": f"{u['name']} would love some company",
        "thinking_of_me": f"{u['name']} could use a 'thinking of you'",
    }[kind]
    body = text + (f": “{note}”" if note else "")
    mid = db.ex("INSERT INTO messages (circle_id, from_user, to_user, kind, body, created_at) VALUES (?,?,?,?,?,?)",
                circle_id, user_id, None, "ask", body, str(t))
    _prompt_supporters(circle_id, user_id, None, body, S.CHECKIN_IDEAS["overall"], t, force=True)
    return mid


# ------------------------------------------------------------------ helpers
def _nudge(user_id, kind, text, action, t):
    db.ex("INSERT INTO nudges (user_id, created_at, kind, text, action) VALUES (?,?,?,?,?)",
          user_id, str(t), kind, text, db.jdump(action) if action else None)


def _recent_nudge(user_id, kind, t, hours):
    return db.q1("SELECT 1 FROM nudges WHERE user_id=? AND kind=? AND created_at>?",
                 user_id, kind, str(t - pd.Timedelta(hours=hours)))


def _recent_signals(user_id, t, days) -> list[S.Signal]:
    rows = db.q("SELECT payload FROM signals WHERE user_id=? AND created_at>? AND created_at<=?",
                user_id, str(t - pd.Timedelta(days=days)), str(t))
    return [S.Signal(**db.jload(r["payload"])) for r in rows]


def recent_signals(user_id, t, days=3):
    return _recent_signals(user_id, t, days)


def _closest_person(user_id: int) -> dict | None:
    """Who this person talks to most; falls back to anyone in their circles."""
    row = db.q1(
        """SELECT u.id, u.name, COUNT(*) n FROM messages m
           JOIN users u ON u.id = CASE WHEN m.from_user=? THEN m.to_user ELSE m.from_user END
           WHERE (m.from_user=? OR m.to_user=?) AND u.id != ?
           GROUP BY u.id ORDER BY n DESC LIMIT 1""",
        user_id, user_id, user_id, user_id,
    )
    if row:
        return row
    return db.q1(
        """SELECT u.id, u.name FROM memberships a JOIN memberships b ON a.circle_id=b.circle_id
           JOIN users u ON u.id=b.user_id WHERE a.user_id=? AND b.user_id!=? ORDER BY u.id LIMIT 1""",
        user_id, user_id,
    )
