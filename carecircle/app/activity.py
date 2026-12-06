"""Each person's activity log and in-app notifications.

The log is append-only: one row per owner, so what someone saw (already
privacy-filtered at the time) stays as it was even if sharing changes later.
Notifications are the "tap to see" layer on top; push/email delivery can hook
in through the `notification.created` event.
"""
from __future__ import annotations

from datetime import timedelta

from . import db, events
from .auth import iso, utcnow


def log(owner: int, kind: str, summary: str, *, actor: int | None = None, subject: int | None = None,
        circle_id: int | None = None, detail: dict | None = None, at: str | None = None) -> int:
    return db.ex("""INSERT INTO activity_log (owner, at, kind, actor, subject, circle_id, summary, detail)
                    VALUES (?,?,?,?,?,?,?,?)""",
                 owner, at or iso(utcnow()), kind, actor, subject, circle_id, summary,
                 db.jdump(detail) if detail is not None else None)


def notify(user_id: int, kind: str, title: str, body: str | None = None, link: str | None = None) -> int:
    nid = db.ex("INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
                user_id, kind, title, body, link, iso(utcnow()))
    events.emit("notification.created", user_id=user_id, notification_id=nid)
    return nid


def recently_notified(user_id: int, kind: str, link: str | None, hours: float) -> bool:
    since = iso(utcnow() - timedelta(hours=hours))
    return bool(db.q1("SELECT 1 FROM notifications WHERE user_id=? AND kind=? AND IFNULL(link,'')=IFNULL(?,'') "
                      "AND created_at>?", user_id, kind, link, since))
