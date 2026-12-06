"""Shoulder recovery over time, and what friends may see of it.

Mobility score: the average, over the two rotations (toward the legs and toward
the head), of how far each one got as a share of the typical healthy range (capped
at 100%). 100 = full healthy range. Older checks also had three arm raises; only
their rotations count, so scores stay comparable across the change.

Progress compares a check with earlier checks of the same shoulder, kept apart
for practice runs (made-up readings) and real ones. A change only counts when
it's bigger than what the sensor can tell apart: 5° for one move, 3 points
for the score.

Sharing (category "mobility", chosen per group like everything else):
  summary  "Working on their right shoulder · improving"
  trend    adds the score and how it has moved, e.g. "Mobility 78% of a healthy
           range, up from 61% at their first check". This is the one category where
           a group can see numbers, and only if the person picks "More detail".
"""
from __future__ import annotations

from . import activity, db, engine, privacy
from . import mobility_algo as algo

MOVE_DEG = 5.0
SCORE_PTS = 3.0
NOTIFY_HOURS = 12


SCORED = ("internal_rotation", "external_rotation")


def score(results: list[dict]) -> float | None:
    got = [min(r["angle"] / algo.NORMS[r["movement"]]["typical"], 1.0) for r in results or []
           if "angle" in r and r["movement"] in SCORED]
    return round(100 * sum(got) / len(got), 1) if got else None


def _kind(source: str) -> str:
    return "practice" if source == "practice" else "real"


def history(user_id: int, side: str, practice: bool = False, upto_id: int | None = None) -> list[dict]:
    rows = db.q("""SELECT * FROM mobility_sessions WHERE user_id=? AND side=? AND status='done'
                   AND (? IS NULL OR id<=?) ORDER BY id""", user_id, side, upto_id, upto_id)
    out = []
    for r in rows:
        if (_kind(r["source"]) == "practice") != practice:
            continue
        res = db.jload(r["results"]) or []
        out.append({"id": r["id"], "at": r["completed_at"], "score": score(res),
                    "status": (db.jload(r["summary"]) or {}).get("status"),
                    "angles": {x["movement"]: x["angle"] for x in res if "angle" in x}})
    return out


def _verdict(delta: float | None, tol: float) -> str | None:
    if delta is None:
        return None
    return "improving" if delta >= tol else "worse" if delta <= -tol else "steady"


WORDS = {"improving": "improving", "steady": "about the same", "worse": "a bit lower"}


def compare(user_id: int, session: dict) -> dict:
    """How this check compares with the previous one and the first one (same shoulder)."""
    series = history(user_id, session["side"], session["source"] == "practice", session["id"])
    cur = series[-1] if series and series[-1]["id"] == session["id"] else None
    if not cur:
        return {"checks": len(series)}
    prev, first = (series[-2] if len(series) > 1 else None), (series[0] if len(series) > 1 else None)

    def diff(other):
        if not other or cur["score"] is None or other["score"] is None:
            return None
        moves = {m: round(a - other["angles"][m], 1) for m, a in cur["angles"].items() if m in other["angles"]}
        return {"at": other["at"], "score_change": round(cur["score"] - other["score"], 1),
                "verdict": _verdict(cur["score"] - other["score"], SCORE_PTS),
                "moves": {m: {"change": d, "verdict": _verdict(d, MOVE_DEG)} for m, d in moves.items()}}

    since_prev, since_first = diff(prev), diff(first)
    if since_prev:
        text = f"Compared with your last check: {WORDS[since_prev['verdict']]}"
        if since_first and len(series) > 2:
            text += f". Since your first: {WORDS[since_first['verdict']]}"
            if since_first["score_change"]:
                text += f" ({since_first['score_change']:+.0f} points)"
    else:
        text = "Your first check of this shoulder. Later checks will show your progress"
    return {"checks": len(series), "score": cur["score"], "since_previous": since_prev,
            "since_first": since_first, "text": text + "."}


def tracker(user_id: int, side: str, practice: bool = False) -> dict:
    series = history(user_id, side, practice)
    out = {"side": side, "practice": practice, "series": series, "latest": None}
    if series:
        last = db.q1("SELECT * FROM mobility_sessions WHERE id=?", series[-1]["id"])
        out["latest"] = {**compare(user_id, last), "status": series[-1]["status"], "at": series[-1]["at"]}
    return out


# ------------------------------------------------------------------ what groups see
def shared(subject: int, level: str) -> dict | None:
    """The person's recovery, at the level they share with a group. Real checks only."""
    if level == "off":
        return None
    sides = [r["side"] for r in db.q("""SELECT side, MAX(id) i FROM mobility_sessions WHERE user_id=? AND status='done'
                                        AND source!='practice' GROUP BY side ORDER BY i DESC""", subject)]
    if not sides:
        return None
    out = []
    for side in sides:
        t = tracker(subject, side)
        lt = t["latest"]
        first = lt.get("since_first")
        prev = lt.get("since_previous")
        trend = (prev or {}).get("verdict")
        status = algo.SUMMARY.get(lt["status"], "").lower()
        item = {"side": side, "checks": lt["checks"], "last_check": lt["at"],
                "verdict": trend,
                "text": f"Working on their {side} shoulder" + (f" · {WORDS[trend]}" if trend else "")}
        if level == "trend":
            item["score"] = lt["score"]
            detail = f"Mobility {lt['score']:.0f}% of a healthy range"
            if first:
                start = lt["score"] - first["score_change"]
                detail += f", {'up' if first['score_change'] >= 0 else 'down'} from {start:.0f}% at their first check"
            item["detail"] = detail + (f" ({status})" if status else "")
            item["series"] = [{"at": p["at"], "score": p["score"]} for p in t["series"]][-12:]
        out.append(item)
    return {"sides": out}


def tell_groups(user_id: int, session: dict, progress: dict) -> int:
    """After a real check: a line in each sharing group's activity, and a notification
    (at most every 12 h per person) for the people in it. Returns notifications sent."""
    if session["source"] == "practice":
        return 0
    name = db.q1("SELECT name FROM users WHERE id=?", user_id)["name"]
    now = engine.now()
    sent = 0
    verdict = (progress.get("since_previous") or {}).get("verdict")
    for c in db.q("SELECT circle_id FROM memberships WHERE user_id=?", user_id):
        cid = c["circle_id"]
        level = privacy.share_level(user_id, cid, "mobility", now)
        if level == "off" or user_id not in privacy.visible_subjects(cid):
            continue
        view = shared(user_id, level)
        side = next((s for s in view["sides"] if s["side"] == session["side"]), None) if view else None
        if not side:
            continue
        line = f"{name} did a {session['side']} shoulder check" + (f": {WORDS[verdict]}" if verdict else "")
        body = side.get("detail") or "Send them some encouragement?"
        link = f"/groups/{cid}"
        for m in db.q("SELECT user_id FROM memberships WHERE circle_id=? AND user_id!=?", cid, user_id):
            activity.log(m["user_id"], "member_mobility", line, actor=user_id, subject=user_id, circle_id=cid,
                         detail={"view": side})
            kind = f"member_mobility:{user_id}"
            if not activity.recently_notified(m["user_id"], kind, link, NOTIFY_HOURS):
                activity.notify(m["user_id"], kind, line + (" 💪" if verdict == "improving" else ""), body, link)
                sent += 1
    return sent
