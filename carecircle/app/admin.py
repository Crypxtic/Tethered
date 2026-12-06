"""Admin tools for linking bands through our Sensor Bio organization's API key.

Only accounts whose email is in CARECIRCLE_ADMIN_EMAILS can use these. The admin
matches a person here to an org member there, because we can't verify that the
email someone signed up with is really theirs.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import activity, db, events, sensorbio
from .api import _prefill_profile, is_admin
from .auth import current_user, iso, utcnow

router = APIRouter(prefix="/api/admin", tags=["admin"])


def admin_user(user=Depends(current_user)) -> dict:
    if not is_admin(user):
        raise HTTPException(403, "Admins only.")
    return user


def _sb_error(e: sensorbio.SensorBioError):
    raise HTTPException(503 if e.status is None else 502, str(e))


@router.get("/org-users")
def org_users(q: str | None = None, page: int = 1, admin=Depends(admin_user)):
    try:
        body = sensorbio.org_users(q, max(page, 1))
    except sensorbio.SensorBioError as e:
        _sb_error(e)
    linked = {r["external_id"]: r for r in db.q("""SELECT b.external_id, u.id, u.name FROM band_links b
                                                    JOIN users u ON u.id=b.user_id
                                                    WHERE b.auth_mode='org' AND b.external_id IS NOT NULL""")}
    users = [{"id": u.get("id"), "email": u.get("email"), "name": u.get("name") or
              " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or None,
              "linked_to": ({"user_id": linked[u["id"]]["id"], "name": linked[u["id"]]["name"]}
                            if u.get("id") in linked else None)}
             for u in body.get("users") or body.get("data") or []]
    return {"users": users, "pagination": body.get("pagination") or {}}


@router.get("/link-requests")
def link_requests(admin=Depends(admin_user)):
    rows = db.q("""SELECT r.user_id, r.email, r.requested_at, u.name, b.provider, b.auth_mode, b.external_id
                   FROM org_link_requests r JOIN users u ON u.id=r.user_id
                   LEFT JOIN band_links b ON b.user_id=r.user_id ORDER BY r.requested_at""")
    org = db.q("""SELECT b.user_id, u.name, a.email, b.external_id, b.linked_at, b.status FROM band_links b
                  JOIN users u ON u.id=b.user_id LEFT JOIN accounts a ON a.user_id=b.user_id
                  WHERE b.auth_mode='org' ORDER BY b.linked_at DESC""")
    return {"requests": rows, "linked": org}


class LinkIn(BaseModel):
    user_id: int
    external_id: str = Field(..., min_length=1, max_length=128)


@router.post("/links", status_code=201)
def link(body: LinkIn, admin=Depends(admin_user)):
    if not db.q1("SELECT 1 FROM users WHERE id=?", body.user_id):
        raise HTTPException(404, "No such person.")
    taken = db.q1("SELECT user_id FROM band_links WHERE auth_mode='org' AND external_id=? AND user_id!=?",
                  body.external_id, body.user_id)
    if taken:
        raise HTTPException(409, "That band is already linked to someone else.")
    from .health import drop_history_if_new_source
    drop_history_if_new_source(body.user_id, "sensorbio", body.external_id)
    db.ex("""INSERT INTO band_links (user_id, provider, linked_at, external_id, auth_mode, status)
             VALUES (?, 'sensorbio', ?, ?, 'org', 'ok')
             ON CONFLICT(user_id) DO UPDATE SET provider='sensorbio', linked_at=excluded.linked_at,
             external_id=excluded.external_id, auth_mode='org', access_token=NULL, refresh_token=NULL,
             token_expires=NULL, last_synced_at=NULL, status='ok'""", body.user_id, iso(utcnow()), body.external_id)
    for t in ("api_cache", "status_cache", "org_link_requests", "battery_snapshots", "charge_sessions"):
        db.ex(f"DELETE FROM {t} WHERE user_id=?", body.user_id)
    db.ex("UPDATE users SET data_source=NULL WHERE id=?", body.user_id)
    try:   # check the key really can read this person, and fill in their profile
        me = sensorbio.get(body.user_id, "/v1/user", cache=False) or {}
        _prefill_profile(body.user_id, me.get("data") or {})
    except sensorbio.SensorBioError as e:
        db.ex("DELETE FROM band_links WHERE user_id=?", body.user_id)
        raise HTTPException(502, f"Sensor Bio wouldn't share that member's data: {e}")
    activity.log(body.user_id, "band_linked", "Your band was linked through your organization",
                 actor=admin["id"], subject=body.user_id, detail={"mode": "org"})
    activity.notify(body.user_id, "band_linked", "Your band is linked",
                    "Your organization connected your Sensor Bio band. Your dashboard is ready.", "/dashboard")
    events.emit("band.linked", user_id=body.user_id, provider="sensorbio", mode="org")
    return {"ok": True}


@router.delete("/links/{user_id}")
def unlink(user_id: int, admin=Depends(admin_user)):
    db.ex("DELETE FROM band_links WHERE user_id=? AND auth_mode='org'", user_id)
    db.ex("DELETE FROM api_cache WHERE user_id=?", user_id)
    db.ex("DELETE FROM status_cache WHERE user_id=?", user_id)
    for t in ("battery_snapshots", "charge_sessions"):
        db.ex(f"DELETE FROM {t} WHERE user_id=?", user_id)
    events.emit("band.unlinked", user_id=user_id)
    return {"ok": True}


@router.get("/accounts")
def accounts(q: str = "", admin=Depends(admin_user)):
    """Find a person here to link (by name or email)."""
    like = f"%{q.strip()}%"
    return db.q("""SELECT u.id, u.name, a.email, b.provider, b.auth_mode FROM accounts a JOIN users u ON u.id=a.user_id
                   LEFT JOIN band_links b ON b.user_id=u.id WHERE u.name LIKE ? OR a.email LIKE ?
                   ORDER BY u.name LIMIT 25""", like, like)
