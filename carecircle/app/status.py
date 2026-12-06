"""Turns a person's band data into a status, and tells the right people when it changes.

    refresh(user_id)
      1. load the latest days from their band (health.load)
      2. store them in daily_metrics (the long-term history)
      3. compute their baseline from that history + their health profile
      4. compare recent days with it → gentle notes (Signals) → steady / off / rough
      5. if that changed: a status_history row, a line in their own activity log,
         a private notification, and, through privacy.py only, a log line (and,
         when it gets worse, a "maybe nudge them" notification) for group members.

Group views read `current()`, which reuses a recent result instead of hitting
the band API for every member on every page load.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from . import activity, baseline, db, engine, health, privacy
from . import signals as S
from .auth import iso, utcnow

FRESH_MINUTES = 15
RANK = {"steady": 0, "off": 1, "rough": 2}
STORE_COLS = ("steps", "sleep_min", "resting_hr", "resting_hrv", "sleep_score", "recovery_score",
              "activity_score", "bed_hour")


def store_days(user_id: int, days: pd.DataFrame, source: str) -> None:
    now = iso(utcnow())
    cols = ", ".join(STORE_COLS)
    keep = ", ".join(f"{c}=COALESCE(excluded.{c}, {c})" for c in STORE_COLS)  # never erase a known value
    with db.tx() as c:
        for d, r in days.iterrows():
            vals = [None if pd.isna(r.get(k)) else float(r.get(k)) for k in STORE_COLS]
            if all(v is None for v in vals):
                continue
            c.execute(f"""INSERT INTO daily_metrics (user_id, date, {cols}, source, updated_at)
                          VALUES (?, ?, {', '.join('?' * len(STORE_COLS))}, ?, ?)
                          ON CONFLICT(user_id, date) DO UPDATE SET {keep}, source=excluded.source,
                          updated_at=excluded.updated_at""",
                      (user_id, str(d), *vals, source, now))


def refresh(user_id: int) -> dict | None:
    link = health.link_for(user_id)
    data = health.load(user_id)
    if data is None:
        db.ex("DELETE FROM status_cache WHERE user_id=?", user_id)
        return None
    as_of = data["as_of"]
    store_days(user_id, data["days"], link["provider"])
    frame = baseline.history(user_id, as_of)
    base = baseline.compute(user_id, as_of, frame)
    sigs = baseline.evaluate(frame, as_of, base)
    overall = S.overall_state(sigs)
    status = {
        "as_of": str(as_of), "state": overall["state"], "text": overall["text"],
        "signals": [s.to_dict() for s in sigs], "baseline": base,
        "checked_at": iso(utcnow()), "last_upload": data["snapshot"]["device"].get("last_upload"),
    }
    db.ex("""INSERT INTO status_cache VALUES (?,?,?) ON CONFLICT(user_id)
             DO UPDATE SET checked_at=excluded.checked_at, payload=excluded.payload""",
          user_id, status["checked_at"], db.jdump(status))
    _record_change(user_id, status)
    return {"data": data, "frame": frame, "baseline": base, "signals": sigs, "overall": overall, "status": status}


def current(user_id: int, max_age_minutes: int = FRESH_MINUTES) -> dict | None:
    """Latest status, refreshed if older than `max_age_minutes`. Never raises for
    band API trouble: a stale status is better than a broken group page."""
    row = db.q1("SELECT * FROM status_cache WHERE user_id=?", user_id)
    if row and datetime.fromisoformat(row["checked_at"]) > utcnow() - timedelta(minutes=max_age_minutes):
        return db.jload(row["payload"])
    if not health.link_for(user_id):
        return None
    try:
        r = refresh(user_id)
        return r and r["status"]
    except Exception:
        return {**db.jload(row["payload"]), "stale": True} if row else None


# ------------------------------------------------------------------ what others may see
def shared_view(subject: int, circle_id: int, status: dict | None, live: dict | None = None,
                bed: dict | None = None) -> dict:
    """The part of `status` (and live presence / bedtime) that `circle_id` may see. No numbers, ever."""
    now = engine.now()
    if privacy.is_paused(subject, now):
        return {"paused": True}
    lvl = lambda cat: privacy.share_level(subject, circle_id, cat, now)  # noqa: E731
    out: dict = {"paused": False}
    if live and lvl("presence") != "off":
        shown = privacy.render_presence(live, lvl("presence"))
        if shown:
            if live.get("inferred"):
                shown["inferred"] = True
            out["presence"] = shown
    from .mobility_progress import shared as mobility_shared   # late import: mobility needs status-free db only
    mob = mobility_shared(subject, lvl("mobility"))
    if mob:
        out["mobility"] = mob
    if bed and lvl("sleep") != "off":
        out["bedtime"] = {"usual_time": bed["usual_time"], "source": bed["source"],
                          "in_window": bed["in_window"], "past": bed["minutes_from_bedtime"] > 0 and bed["in_window"]}
    if not status:
        return out
    if lvl("overall") != "off":
        out["overall"] = {"state": status["state"], "text": status["text"]}
    seen, shown_sigs = set(), []
    for s in status["signals"]:
        r = privacy.render_signal(s, lvl(s["category"]))
        if r and (r["category"], r["text"]) not in seen:
            seen.add((r["category"], r["text"]))
            shown_sigs.append(r)
    out["signals"] = shown_sigs
    if lvl("presence") != "off" and status.get("last_upload"):
        out["last_synced"] = status["last_upload"]
    return out


BEDTIME_IDEAS = [
    "It's getting late. Sleep well! 🌙",
    "Time to wind down? Talk tomorrow.",
    "Phone down, lights out 😴 Goodnight!",
]


def describe(name: str, view: dict) -> str | None:
    parts = []
    if view.get("overall"):
        parts.append(view["overall"]["text"])
    parts += [s["text"] for s in view.get("signals", [])]
    return f"{name}: " + " · ".join(parts) if parts else None


def nudge_ideas(view: dict) -> list[str]:
    cats = [s["category"] for s in view.get("signals", [])]
    ideas = [i for c in cats for i in S.CHECKIN_IDEAS.get(c, [])]
    return list(dict.fromkeys(ideas + S.CHECKIN_IDEAS["overall"]))[:4]


# ------------------------------------------------------------------ change tracking
def _key(state: str, signals: list[dict]) -> tuple:
    return state, tuple(sorted((s["kind"], s["severity"]) for s in signals))


def _record_change(user_id: int, status: dict) -> None:
    last = db.q1("SELECT * FROM status_history WHERE user_id=? ORDER BY id DESC LIMIT 1", user_id)
    if last and _key(last["state"], db.jload(last["signals"])) == _key(status["state"], status["signals"]):
        return
    prev_state = last["state"] if last else None
    at = status["checked_at"]
    sid = db.ex("INSERT INTO status_history (user_id, at, day, state, text, signals, baseline) VALUES (?,?,?,?,?,?,?)",
                user_id, at, status["as_of"], status["state"], status["text"],
                db.jdump(status["signals"]), db.jdump(status["baseline"]))

    notes = [s["self_text"] for s in status["signals"]]
    activity.log(user_id, "status", status["text"], actor=user_id, subject=user_id, at=at,
                 detail={"status_id": sid, "state": status["state"], "previous": prev_state, "day": status["as_of"],
                         "notes": notes, "baseline": status["baseline"]})
    worse = RANK[status["state"]] > RANK.get(prev_state or "steady", 0)
    if status["signals"] and (worse or prev_state is None or status["state"] != "steady"):
        activity.notify(user_id, "status", status["text"], notes[0] if notes else None, "/dashboard")

    name = db.q1("SELECT name FROM users WHERE id=?", user_id)["name"]
    for c in db.q("SELECT circle_id FROM memberships WHERE user_id=?", user_id):
        cid = c["circle_id"]
        if user_id not in privacy.visible_subjects(cid):
            continue
        view = shared_view(user_id, cid, status)
        line = describe(name, view)
        if not line:
            continue
        others = db.q("SELECT user_id FROM memberships WHERE circle_id=? AND user_id!=?", cid, user_id)
        for m in others:
            activity.log(m["user_id"], "member_status", line, actor=user_id, subject=user_id, circle_id=cid, at=at,
                         detail={"view": view})
            if worse and view.get("overall") and status["state"] != "steady":
                link = f"/groups/{cid}"
                if not activity.recently_notified(m["user_id"], f"member_status:{user_id}", link, 24):
                    activity.notify(m["user_id"], f"member_status:{user_id}",
                                    f"{name} seems {'to be having a rough stretch' if status['state'] == 'rough' else 'a bit off lately'}",
                                    "Maybe send a nudge?", link)
