"""Groups on the website: create, invite by link/code, see each other's status
(through privacy.py), nudge, chat. Plus the personal activity log and notifications.

Groups are the existing `circles`:
  * peer ("friends & family"): everyone can see what each person chose to share
  * care ("looking out for me"): the group is about its creator; others support
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from . import activity, db, engine, events, presence, privacy, status
from .auth import current_user, iso, user_from_request, utcnow
from .config import APP_SCHEME, PUBLIC_URL
from .realtime import hub

router = APIRouter(prefix="/api")

INVITE_DAYS = 7
INVITE_USES = 25
NUDGE_COOLDOWN_HOURS = 4
BEDTIME_COOLDOWN_HOURS = 12   # one goodnight nudge per person per evening
VIEW_AUDIT_MINUTES = 60
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
Category = Literal["overall", "sleep", "recovery", "activity", "stress", "presence"]
Level = Literal["off", "summary", "trend"]


class GroupIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    kind: Literal["peer", "care"] = "peer"


class MessageIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)


class NudgeIn(BaseModel):
    to_user: int
    body: str = Field(..., min_length=1, max_length=280)
    kind: Literal["general", "bedtime"] = "general"


class SharingIn(BaseModel):
    levels: dict[Category, Level]


class ReadIn(BaseModel):
    ids: list[int] | None = None  # None = all


# ------------------------------------------------------------------ helpers
def _now() -> str:
    return iso(utcnow())


def _name(uid: int) -> str:
    return db.q1("SELECT name FROM users WHERE id=?", uid)["name"]


def _member(user: dict, gid: int) -> dict:
    m = privacy.is_member(user["id"], gid)
    if not m:
        raise HTTPException(404, "Group not found.")  # don't reveal groups you're not in
    return m


def _group(gid: int) -> dict:
    return db.q1("SELECT c.*, cm.created_at FROM circles c LEFT JOIN circle_meta cm ON cm.circle_id=c.id "
                 "WHERE c.id=?", gid)


def _members(gid: int) -> list[dict]:
    return db.q("""SELECT u.id, u.name, m.role, EXISTS(SELECT 1 FROM band_links b WHERE b.user_id=u.id) AS has_band
                   FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.circle_id=?
                   ORDER BY m.role='focus' DESC, u.name""", gid)


def _system(gid: int, body: str) -> None:
    db.ex("INSERT INTO group_messages (circle_id, kind, body, created_at) VALUES (?,?,?,?)", gid, "system", body, _now())
    hub.publish(gid)


def _default_sharing(uid: int, gid: int) -> None:
    for cat, lvl in privacy.DEFAULT_SHARING.items():
        db.ex("INSERT OR IGNORE INTO share_settings VALUES (?,?,?,?)", uid, gid, cat, lvl)


def _join(uid: int, gid: int) -> str:
    g = _group(gid)
    role = "supporter" if g["kind"] == "care" else "peer"
    db.ex("INSERT INTO memberships VALUES (?,?,?)", gid, uid, role)
    if role == "peer":
        _default_sharing(uid, gid)
    return role


def _can_invite(user: dict, g: dict, m: dict) -> bool:
    return g["kind"] != "care" or m["role"] == "focus"


def _audit_view(viewer: int, subject: int, gid: int) -> None:
    """Record that `viewer` saw `subject`'s status, at most once an hour per group."""
    if viewer == subject:
        return
    t = engine.now()
    since = str(t - timedelta(minutes=VIEW_AUDIT_MINUTES))
    if not db.q1("SELECT 1 FROM audit_log WHERE viewer=? AND subject=? AND circle_id=? AND at>?",
                 viewer, subject, gid, since):
        privacy.audit(viewer, subject, gid, "group status", t)


# ------------------------------------------------------------------ groups
@router.get("/groups")
def list_groups(user=Depends(current_user)):
    rows = db.q("""SELECT c.id, c.name, c.kind, c.focus_user, m.role,
                     (SELECT COUNT(*) FROM memberships x WHERE x.circle_id=c.id) AS member_count,
                     (SELECT COUNT(*) FROM group_messages g WHERE g.circle_id=c.id AND g.kind!='system'
                        AND IFNULL(g.from_user,0)!=? AND g.id > IFNULL((SELECT last_read_id FROM group_reads r
                        WHERE r.user_id=? AND r.circle_id=c.id), 0)) AS unread
                   FROM circles c JOIN memberships m ON m.circle_id=c.id WHERE m.user_id=? ORDER BY c.id""",
                user["id"], user["id"], user["id"])
    for r in rows:
        r["members"] = [{"id": m["id"], "name": m["name"]} for m in _members(r["id"])]
        # anyone visibly not steady? (cache only: the list page shouldn't hit the band API)
        r["attention"] = []
        for sid in privacy.visible_subjects(r["id"]):
            if sid == user["id"]:
                continue
            row = db.q1("SELECT payload FROM status_cache WHERE user_id=?", sid)
            view = status.shared_view(sid, r["id"], db.jload(row["payload"]) if row else None)
            if view.get("overall") and view["overall"]["state"] != "steady":
                r["attention"].append(_name(sid))
    return rows


@router.post("/groups", status_code=201)
def create_group(body: GroupIn, user=Depends(current_user)):
    gid = db.ex("INSERT INTO circles (name, kind, focus_user, created_by) VALUES (?,?,?,?)",
                body.name.strip(), body.kind, user["id"] if body.kind == "care" else None, user["id"])
    db.ex("INSERT INTO circle_meta VALUES (?,?)", gid, _now())
    db.ex("INSERT INTO memberships VALUES (?,?,?)", gid, user["id"], "focus" if body.kind == "care" else "peer")
    _default_sharing(user["id"], gid)
    _system(gid, f"{user['name']} created the group")
    activity.log(user["id"], "group_created", f"Created {body.name.strip()}", actor=user["id"], circle_id=gid)
    events.emit("group.created", user_id=user["id"], group_id=gid)
    return {"id": gid}


@router.get("/groups/{gid}")
def group_view(gid: int, user=Depends(current_user)):
    m = _member(user, gid)
    g = _group(gid)
    subjects = set(privacy.visible_subjects(gid))
    cards = []
    for mem in _members(gid):
        card = {"user_id": mem["id"], "name": mem["name"], "role": mem["role"], "is_self": mem["id"] == user["id"],
                "has_band": bool(mem["has_band"]), "tracked": mem["id"] in subjects,
                "tz": str(presence.user_tz(mem["id"]))}
        if card["tracked"]:
            st = status.current(mem["id"])
            live = presence.current(mem["id"]) if card["has_band"] else None
            bed = presence.bedtime(mem["id"]) if card["has_band"] else None
            card.update(status.shared_view(mem["id"], gid, st, live, bed))
            card["stale"] = bool(st and st.get("stale"))
            if not card["is_self"]:
                _audit_view(user["id"], mem["id"], gid)
        if not card["is_self"]:
            last = db.q1("""SELECT created_at FROM group_messages WHERE circle_id=? AND kind='nudge'
                            AND from_user=? AND to_user=? ORDER BY id DESC LIMIT 1""", gid, user["id"], mem["id"])
            card["last_nudge_at"] = last["created_at"] if last else None
            card["nudge_ideas"] = status.nudge_ideas(card)
            card["bedtime_nudge"] = _bedtime_nudge_state(user["id"], mem["id"], gid, card)
        cards.append(card)
    return {"group": {"id": g["id"], "name": g["name"], "kind": g["kind"], "created_at": g["created_at"]},
            "me": {"role": m["role"], "can_invite": _can_invite(user, g, m)},
            "members": cards}


@router.delete("/groups/{gid}/members/me")
def leave_group(gid: int, user=Depends(current_user)):
    _member(user, gid)
    g = _group(gid)
    db.ex("DELETE FROM memberships WHERE circle_id=? AND user_id=?", gid, user["id"])
    db.ex("DELETE FROM share_settings WHERE circle_id=? AND user_id=?", gid, user["id"])
    if not db.q1("SELECT 1 FROM memberships WHERE circle_id=?", gid):
        db.ex("DELETE FROM circles WHERE id=?", gid)  # last one out: remove the group
    else:
        _system(gid, f"{user['name']} left the group")
    activity.log(user["id"], "group_left", f"Left {g['name']}", actor=user["id"])
    return {"ok": True}


# ------------------------------------------------------------------ sharing
@router.get("/groups/{gid}/sharing")
def get_sharing(gid: int, user=Depends(current_user)):
    _member(user, gid)
    return {"levels": privacy.sharing_for(user["id"], gid),
            "tracked": user["id"] in privacy.visible_subjects(gid),
            "paused_until": user["paused_until"] if privacy.is_paused(user["id"], engine.now()) else None}


@router.put("/groups/{gid}/sharing")
def set_sharing(gid: int, body: SharingIn, user=Depends(current_user)):
    _member(user, gid)
    with db.tx() as c:
        for cat, lvl in body.levels.items():
            c.execute("""INSERT INTO share_settings VALUES (?,?,?,?) ON CONFLICT(user_id, circle_id, category)
                         DO UPDATE SET level=excluded.level""", (user["id"], gid, cat, lvl))
    levels = privacy.sharing_for(user["id"], gid)
    activity.log(user["id"], "sharing_changed", f"Changed what you share with {_group(gid)['name']}",
                 actor=user["id"], circle_id=gid, detail={"levels": levels})
    return {"levels": levels}


# ------------------------------------------------------------------ invites
def _new_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def _norm(code: str) -> str:
    c = "".join(ch for ch in code.upper() if ch.isalnum())
    return f"{c[:4]}-{c[4:]}" if len(c) == 8 else code.upper()


def _valid_invite(code: str) -> dict:
    inv = db.q1("SELECT * FROM circle_invites WHERE code=?", _norm(code))
    if not inv or inv["revoked"] or inv["uses"] >= inv["max_uses"] or inv["expires_at"] < _now():
        raise HTTPException(404, "That invite code isn't valid anymore. Ask for a new one.")
    return inv


def invite_links(code: str) -> dict:
    """`url` is what people share: it opens the app (universal link, or the /join page that
    hands off to the app). `app_url` opens the app directly."""
    return {"url": f"{PUBLIC_URL}/join/{code}", "app_url": f"{APP_SCHEME}://join/{code}"}


@router.post("/groups/{gid}/invites", status_code=201)
def create_invite(gid: int, user=Depends(current_user)):
    m = _member(user, gid)
    g = _group(gid)
    if not _can_invite(user, g, m):
        raise HTTPException(403, "Only the person this group is about can invite people.")
    code = _new_code()
    while db.q1("SELECT 1 FROM circle_invites WHERE code=?", code):
        code = _new_code()
    expires = iso(utcnow() + timedelta(days=INVITE_DAYS))
    db.ex("INSERT INTO circle_invites (code, circle_id, created_by, created_at, expires_at, max_uses) VALUES (?,?,?,?,?,?)",
          code, gid, user["id"], _now(), expires, INVITE_USES)
    activity.log(user["id"], "invite_created", f"Created an invite to {g['name']}", actor=user["id"], circle_id=gid,
                 detail={"code": code})
    return {"code": code, **invite_links(code), "expires_at": expires, "uses": 0, "max_uses": INVITE_USES}


@router.get("/groups/{gid}/invites")
def list_invites(gid: int, user=Depends(current_user)):
    _member(user, gid)
    rows = db.q("""SELECT code, created_at, expires_at, uses, max_uses FROM circle_invites
                   WHERE circle_id=? AND created_by=? AND revoked=0 AND expires_at>? AND uses<max_uses
                   ORDER BY created_at DESC""", gid, user["id"], _now())
    return [{**r, **invite_links(r["code"])} for r in rows]


@router.delete("/groups/{gid}/invites/{code}")
def revoke_invite(gid: int, code: str, user=Depends(current_user)):
    _member(user, gid)
    db.ex("UPDATE circle_invites SET revoked=1 WHERE code=? AND circle_id=? AND created_by=?", _norm(code), gid, user["id"])
    return {"ok": True}


@router.get("/invites/{code}")
def invite_preview(code: str, user=Depends(current_user)):
    inv = _valid_invite(code)
    g = _group(inv["circle_id"])
    return {"code": inv["code"], "group": {"id": g["id"], "name": g["name"], "kind": g["kind"],
                                           "member_count": len(_members(g["id"]))},
            "invited_by": _name(inv["created_by"]),
            "already_member": bool(privacy.is_member(user["id"], g["id"]))}


@router.post("/invites/{code}/accept")
def accept_invite(code: str, user=Depends(current_user)):
    inv = _valid_invite(code)
    gid = inv["circle_id"]
    if privacy.is_member(user["id"], gid):
        return {"group_id": gid, "already_member": True}
    g = _group(gid)
    _join(user["id"], gid)
    db.ex("UPDATE circle_invites SET uses=uses+1 WHERE code=?", inv["code"])
    _system(gid, f"{user['name']} joined")
    activity.log(user["id"], "group_joined", f"Joined {g['name']} (invited by {_name(inv['created_by'])})",
                 actor=user["id"], circle_id=gid)
    for mem in db.q("SELECT user_id FROM memberships WHERE circle_id=? AND user_id!=?", gid, user["id"]):
        activity.log(mem["user_id"], "member_joined", f"{user['name']} joined {g['name']}", actor=user["id"], circle_id=gid)
        activity.notify(mem["user_id"], "member_joined", f"{user['name']} joined {g['name']}", None, f"/groups/{gid}")
    events.emit("group.joined", user_id=user["id"], group_id=gid)
    return {"group_id": gid, "already_member": False}


# ------------------------------------------------------------------ chat + nudges
def health_link(uid: int) -> bool:
    return bool(db.q1("SELECT 1 FROM band_links WHERE user_id=?", uid))


def _render_message(m: dict, viewer: int) -> dict:
    out = {"id": m["id"], "kind": m["kind"], "at": m["created_at"], "from_user": m["from_user"],
           "from_name": m["from_name"], "to_user": m["to_user"], "to_name": m["to_name"], "body": m["body"],
           "nudge_type": (db.jload(m.get("meta")) or {}).get("type") if m["kind"] == "nudge" else None}
    if m["kind"] == "nudge" and viewer not in (m["from_user"], m["to_user"]):
        out["body"] = None  # others see that a nudge happened, not what it said
    return out


def _new_messages(gid: int, user_id: int, after: int, limit: int = 100) -> list[dict]:
    rows = db.q("""SELECT g.*, f.name AS from_name, t.name AS to_name FROM group_messages g
                   LEFT JOIN users f ON f.id=g.from_user LEFT JOIN users t ON t.id=g.to_user
                   WHERE g.circle_id=? AND g.id>? ORDER BY g.id DESC LIMIT ?""", gid, after, limit)
    rows.reverse()
    if rows:
        db.ex("""INSERT INTO group_reads VALUES (?,?,?) ON CONFLICT(user_id, circle_id)
                 DO UPDATE SET last_read_id=MAX(last_read_id, excluded.last_read_id)""", user_id, gid, rows[-1]["id"])
    return [_render_message(r, user_id) for r in rows]


@router.get("/groups/{gid}/messages")
def messages(gid: int, user=Depends(current_user), after: int = 0, limit: int = Query(100, le=200)):
    _member(user, gid)
    return _new_messages(gid, user["id"], after, limit)


hub.fetch = lambda gid, uid, after: _new_messages(gid, uid, after) if privacy.is_member(uid, gid) else None


@router.websocket("/groups/{gid}/ws")
async def group_socket(ws: WebSocket, gid: int, after: int = 0):
    """Live chat: the server pushes new messages as they're saved. Sending stays a plain
    POST /messages (validation, rate limits and notifications live there)."""
    # same-origin only: a cookie-authenticated socket must not be openable from another site
    origin = ws.headers.get("origin")
    if origin and origin.split("://", 1)[-1] != ws.headers.get("host"):
        return await ws.close(code=4403)
    user = user_from_request(ws)
    if not user or not privacy.is_member(user["id"], gid):
        return await ws.close(code=4401)
    await ws.accept()
    await hub.join(gid, ws, user["id"], after)
    try:
        while True:
            await ws.receive_text()      # clients only listen; this detects the disconnect
    except WebSocketDisconnect:
        pass
    finally:
        hub.leave(gid, ws)


@router.post("/groups/{gid}/messages", status_code=201)
def send_message(gid: int, body: MessageIn, user=Depends(current_user)):
    _member(user, gid)
    mid = db.ex("INSERT INTO group_messages (circle_id, from_user, kind, body, created_at) VALUES (?,?,?,?,?)",
                gid, user["id"], "text", body.body.strip(), _now())
    hub.publish(gid)
    g = _group(gid)
    for mem in db.q("SELECT user_id FROM memberships WHERE circle_id=? AND user_id!=?", gid, user["id"]):
        link = f"/groups/{gid}"
        if not activity.recently_notified(mem["user_id"], "message", link, 0.25):  # one ping per burst
            activity.notify(mem["user_id"], "message", f"New message in {g['name']}", f"{user['name']}: {body.body[:80]}", link)
    events.emit("group.message", user_id=user["id"], group_id=gid, message_id=mid)
    return {"id": mid}


def _bedtime_nudge_state(sender: int, to: int, gid: int, card: dict) -> dict | None:
    """Whether a "time for bed" nudge fits right now. Only offered to people who
    share sleep with this group, near their usual bedtime, and not already asleep."""
    bed = card.get("bedtime")
    if not bed:
        return None
    asleep = (card.get("presence") or {}).get("status") == "asleep"
    since = iso(utcnow() - timedelta(hours=BEDTIME_COOLDOWN_HOURS))
    sent = db.q1("""SELECT created_at FROM group_messages WHERE circle_id=? AND kind='nudge' AND from_user=?
                    AND to_user=? AND meta LIKE '%bedtime%' AND created_at>?""", gid, sender, to, since)
    if sent:
        reason = "sent"
    elif asleep:
        reason = "asleep"
    elif not bed["in_window"]:
        reason = "not_yet"
    else:
        reason = None
    return {"available": reason is None, "reason": reason, "usual_time": bed["usual_time"],
            "sent_at": sent["created_at"] if sent else None, "ideas": status.BEDTIME_IDEAS}


@router.post("/groups/{gid}/nudges", status_code=201)
def nudge(gid: int, body: NudgeIn, user=Depends(current_user)):
    _member(user, gid)
    if body.to_user == user["id"] or not privacy.is_member(body.to_user, gid):
        raise HTTPException(400, "You can only nudge someone else in this group.")
    if body.kind == "bedtime":
        card = status.shared_view(body.to_user, gid, None, presence.current(body.to_user),
                                  presence.bedtime(body.to_user)) if health_link(body.to_user) else {}
        state = _bedtime_nudge_state(user["id"], body.to_user, gid, card)
        if not state or not state["available"]:
            reason = (state or {}).get("reason")
            raise HTTPException(409, {
                "sent": "You already sent them a goodnight nudge tonight.",
                "asleep": "They seem to be asleep already.",
                "not_yet": f"It's not their bedtime yet (usually around {state['usual_time']})." if state else "",
            }.get(reason, "A bedtime nudge isn't available for them."))
    else:
        since = iso(utcnow() - timedelta(hours=NUDGE_COOLDOWN_HOURS))
        if db.q1("""SELECT 1 FROM group_messages WHERE circle_id=? AND kind='nudge' AND from_user=? AND to_user=?
                    AND IFNULL(meta,'') NOT LIKE '%bedtime%' AND created_at>?""", gid, user["id"], body.to_user, since):
            raise HTTPException(429, "You nudged them recently. Give it a few hours, or send a message instead.")
    g, to_name = _group(gid), _name(body.to_user)
    # what the sender could see when they nudged, kept with the nudge for the log
    seen = status.shared_view(body.to_user, gid, db.jload((db.q1(
        "SELECT payload FROM status_cache WHERE user_id=?", body.to_user) or {"payload": "null"})["payload"]))
    meta = {"type": body.kind}
    mid = db.ex("""INSERT INTO group_messages (circle_id, from_user, to_user, kind, body, created_at, meta)
                   VALUES (?,?,?,?,?,?,?)""", gid, user["id"], body.to_user, "nudge", body.body.strip(), _now(), db.jdump(meta))
    word = "goodnight nudge" if body.kind == "bedtime" else "nudge"
    activity.log(user["id"], "nudge_sent", f"You sent {to_name} a {word}: “{body.body.strip()}”", actor=user["id"],
                 subject=body.to_user, circle_id=gid, detail={"message_id": mid, "type": body.kind, "their_status": seen})
    activity.log(body.to_user, "nudge_received", f"{user['name']} sent you a {word}: “{body.body.strip()}”",
                 actor=user["id"], subject=body.to_user, circle_id=gid, detail={"message_id": mid, "type": body.kind})
    activity.notify(body.to_user, "nudge", f"{user['name']} sent you a {word}{' 🌙' if body.kind == 'bedtime' else ''}",
                    body.body.strip(), f"/groups/{gid}")
    events.emit("group.nudge", from_user=user["id"], to_user=body.to_user, group_id=gid, message_id=mid)
    return {"id": mid}


# ------------------------------------------------------------------ activity log
KIND_FILTERS = {
    "status": ("status", "member_status"),
    "nudges": ("nudge_sent", "nudge_received"),
    "groups": ("group_created", "group_joined", "group_left", "member_joined", "invite_created", "sharing_changed"),
}


@router.get("/activity")
def activity_log(user=Depends(current_user), kind: Literal["all", "status", "nudges", "groups", "views"] = "all",
                 before: str | None = None, limit: int = Query(100, le=300)):
    items = []
    if kind != "views":
        kinds = KIND_FILTERS.get(kind)
        sql = """SELECT a.*, c.name AS group_name, u.name AS actor_name FROM activity_log a
                 LEFT JOIN circles c ON c.id=a.circle_id LEFT JOIN users u ON u.id=a.actor WHERE a.owner=?"""
        args: list = [user["id"]]
        if kinds:
            sql += f" AND a.kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        if before:
            sql += " AND a.at<?"
            args.append(before)
        rows = db.q(sql + " ORDER BY a.at DESC, a.id DESC LIMIT ?", *args, limit)
        for r in rows:
            items.append({"id": f"a{r['id']}", "at": r["at"], "kind": r["kind"], "summary": r["summary"],
                          "group": r["group_name"], "group_id": r["circle_id"], "actor": r["actor_name"],
                          "detail": db.jload(r["detail"])})
    if kind in ("all", "views"):
        sql = """SELECT a.*, u.name AS viewer_name, c.name AS group_name FROM audit_log a JOIN users u ON u.id=a.viewer
                 LEFT JOIN circles c ON c.id=a.circle_id WHERE a.subject=?"""
        args = [user["id"]]
        if before:
            sql += " AND a.at<?"
            args.append(before)
        for r in db.q(sql + " ORDER BY a.at DESC LIMIT ?", *args, limit):
            at = _ts(r["at"])
            items.append({"id": f"v{r['id']}", "at": at, "kind": "viewed",
                          "summary": f"{r['viewer_name']} looked at your status", "group": r["group_name"],
                          "group_id": r["circle_id"], "actor": r["viewer_name"], "detail": None})
    items.sort(key=lambda x: x["at"], reverse=True)
    return items[:limit]


def _ts(s: str) -> str:
    """audit_log uses pandas' str() format; normalise to ISO for sorting."""
    try:
        return datetime.fromisoformat(s).astimezone(timezone.utc).isoformat(timespec="seconds")
    except ValueError:
        return s


@router.get("/status/history")
def my_status_history(user=Depends(current_user), limit: int = Query(60, le=365)):
    rows = db.q("SELECT * FROM status_history WHERE user_id=? ORDER BY id DESC LIMIT ?", user["id"], limit)
    return [{"id": r["id"], "at": r["at"], "day": r["day"], "state": r["state"], "text": r["text"],
             "notes": [s["self_text"] for s in db.jload(r["signals"])], "baseline": db.jload(r["baseline"])}
            for r in rows]


@router.get("/baseline")
def my_baseline(user=Depends(current_user)):
    st = status.current(user["id"])
    return {"baseline": st and st["baseline"],
            "history_days": db.q1("SELECT COUNT(*) n FROM daily_metrics WHERE user_id=?", user["id"])["n"]}


# ------------------------------------------------------------------ notifications
@router.get("/notifications")
def notifications(user=Depends(current_user), limit: int = Query(30, le=100)):
    rows = db.q("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?", user["id"], limit)
    unread = db.q1("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read_at IS NULL", user["id"])["n"]
    return {"unread": unread, "items": rows}


@router.post("/notifications/read")
def mark_read(body: ReadIn, user=Depends(current_user)):
    if body.ids is None:
        db.ex("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", _now(), user["id"])
    else:
        for i in body.ids:
            db.ex("UPDATE notifications SET read_at=? WHERE id=? AND user_id=? AND read_at IS NULL", _now(), i, user["id"])
    return {"ok": True}


# ------------------------------------------------------------------ background
def refresh_all() -> int:
    """Re-evaluate everyone with a band, so status changes (and member nudges)
    happen even when nobody has the site open."""
    n = 0
    for r in db.q("SELECT user_id FROM band_links WHERE status='ok'"):
        try:
            status.refresh(r["user_id"])
            n += 1
        except Exception:
            continue
    return n
