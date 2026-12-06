"""Care Circles API.

Auth: the website's session cookie (see auth.py). With CARECIRCLE_DEMO=1 the
`X-User-Id: <id>` header and the /sim clock endpoints also work, for the demo
script and tests.

Run:  uvicorn app.main:app --reload
Site: http://localhost:8000      Docs: http://localhost:8000/docs
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException
import html
import json
import re

from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, engine, privacy
from . import signals as S
from .api import router as web_api
from .groups import refresh_all
from .reminders import send_due as send_reminders
from .admin import router as admin_api
from .mobility import router as mobility_api
from .band_haptics import router as band_haptics_api
from .groups import router as groups_api
from .auth import current_user
from .config import (ANDROID_CERT_SHA256, ANDROID_PACKAGE, APP_SCHEME, IOS_APP_ID, REFRESH_MINUTES, TZ, WEB_DIR,
                     demo_mode)

@asynccontextmanager
async def lifespan(_app):
    """Re-check everyone's status in the background so changes reach their groups
    even when nobody has the site open. CARECIRCLE_REFRESH_MINUTES=0 turns it off."""
    tasks = []
    if REFRESH_MINUTES > 0:
        async def loop():
            while True:
                await asyncio.sleep(REFRESH_MINUTES * 60)
                try:
                    await asyncio.to_thread(refresh_all)
                except Exception:
                    logging.getLogger(__name__).exception("background status refresh failed")
        async def reminders():
            while True:
                await asyncio.sleep(5 * 60)
                try:
                    await asyncio.to_thread(send_reminders)
                except Exception:
                    logging.getLogger(__name__).exception("bedtime reminders failed")
        tasks = [asyncio.create_task(loop()), asyncio.create_task(reminders())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Care Circles", version="0.2.0", lifespan=lifespan,
              description="Private, consent-based circles on top of Sensor Bio wearable data.")
app.include_router(web_api)
app.include_router(groups_api)
app.include_router(admin_api)
app.include_router(mobility_api)
app.include_router(band_haptics_api)


@app.middleware("http")
async def revalidate_static(request, call_next):
    """The site's JS modules change with each update; make browsers check (cheap: ETag
    → 304) instead of running an old cached copy next to a new server."""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def same_origin_writes(request, call_next):
    """CSRF guard: auth is a cookie, so refuse writes that come from another site."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Cross-site request blocked."}, status_code=403)
    return await call_next(request)

Category = Literal["overall", "sleep", "recovery", "activity", "stress", "presence", "mobility"]
Level = Literal["off", "summary", "trend"]


# ------------------------------------------------------------------ auth
def require_demo():
    if not demo_mode():
        raise HTTPException(404, "Not found")


def require_member(user: dict, circle_id: int) -> dict:
    m = privacy.is_member(user["id"], circle_id)
    if not m:
        raise HTTPException(404, "circle not found")  # don't reveal circles you're not in
    return m


# ------------------------------------------------------------------ models
class CircleIn(BaseModel):
    name: str
    kind: Literal["care", "peer", "buddy"]
    focus_user: int | None = Field(None, description="Care circles only: who the circle is around (default: you)")


class MemberIn(BaseModel):
    user_id: int
    role: Literal["supporter", "peer"] = "supporter"


class SharingIn(BaseModel):
    levels: dict[Category, Level]


class PauseIn(BaseModel):
    hours: float = Field(24, ge=0, le=24 * 14, description="0 = resume sharing now")


class CheckinIn(BaseModel):
    circle_id: int
    to_user: int
    body: str = Field(..., min_length=1, max_length=1000)
    prompt_id: int | None = None


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=1000)


class AskIn(BaseModel):
    circle_id: int
    kind: Literal["call", "company", "thinking_of_me"]
    note: str | None = Field(None, max_length=280)


class ClockIn(BaseModel):
    to: str | None = Field(None, description="ISO time to jump to")
    minutes: int | None = Field(None, ge=1, le=60 * 24 * 7, description="…or advance by this many minutes")


# ------------------------------------------------------------------ me
@app.get("/me")
def me(user=Depends(current_user)):
    t = engine.now()
    return {"id": user["id"], "name": user["name"], "has_band": user["data_source"] is not None,
            "sharing_paused": privacy.is_paused(user["id"], t), "paused_until": user["paused_until"]}


@app.get("/me/dashboard")
def my_dashboard(user=Depends(current_user)):
    """The wearer's own view: full detail, numbers included. Only ever shown to them."""
    src = engine.source_for(user["id"])
    if not src:
        return {"has_band": False}
    t = engine.now()
    minutes, daily = src.minutes(), src.daily()
    today = daily[daily.index <= t.date()].tail(7)
    recent = engine.recent_signals(user["id"], t, days=3)
    m = minutes[(minutes.index <= t) & (minutes.index >= t.normalize())]
    return {
        "now": str(t),
        "presence": S.presence(minutes, t),
        "overall": S.overall_state(recent),
        "today": {
            "steps": int(m.steps.fillna(0).sum()),
            "active_min": int(m.activity.isin(list(S.ACTIVE)).sum()),
            "worn_min": int(m.worn.sum()) if "worn" in m else None,
            "still_for_min": S.sedentary_minutes(minutes, t),
            "heart_rate": None if m.hr.dropna().empty else round(float(m.hr.dropna().iloc[-1])),
        },
        "last_7_days": _clean(today.reset_index().to_dict("records")),
        "signals": [s.to_dict() for s in recent],
    }


@app.get("/me/nudges")
def my_nudges(user=Depends(current_user), status: str = "open"):
    rows = db.q("SELECT * FROM nudges WHERE user_id=? AND status=? AND created_at<=? ORDER BY created_at DESC LIMIT 50",
                user["id"], status, str(engine.now()))
    for r in rows:
        r["action"] = db.jload(r["action"])
    return rows


@app.post("/me/nudges/{nudge_id}/dismiss")
def dismiss_nudge(nudge_id: int, user=Depends(current_user)):
    db.ex("UPDATE nudges SET status='dismissed' WHERE id=? AND user_id=?", nudge_id, user["id"])
    return {"ok": True}


@app.post("/me/pause")
def pause(body: PauseIn, user=Depends(current_user)):
    """Quiet mode: stop sharing anything with every circle, instantly."""
    t = engine.now()
    until = None if body.hours == 0 else str(t + pd.Timedelta(hours=body.hours))
    db.ex("UPDATE users SET paused_until=? WHERE id=?", until, user["id"])
    return {"paused_until": until}


@app.get("/me/audit")
def my_audit(user=Depends(current_user)):
    """Who has looked at my shared data, and when."""
    return db.q("""SELECT a.at, u.name AS viewer, c.name AS circle, a.what FROM audit_log a
                   JOIN users u ON u.id=a.viewer LEFT JOIN circles c ON c.id=a.circle_id
                   WHERE a.subject=? ORDER BY a.at DESC LIMIT 100""", user["id"])


@app.get("/me/prompts")
def my_prompts(user=Depends(current_user)):
    """'Maybe check in on X' suggestions for me as a supporter."""
    rows = db.q("""SELECT p.*, u.name AS about_name, c.name AS circle_name FROM prompts p
                   JOIN users u ON u.id=p.about_user JOIN circles c ON c.id=p.circle_id
                   WHERE p.to_user=? AND p.status='open' AND p.created_at<=? ORDER BY p.created_at DESC""",
                user["id"], str(engine.now()))
    for r in rows:
        r["suggestions"] = db.jload(r["suggestions"])
        # someone else in the circle may have already reached out
        other = db.q1("""SELECT u.name, m.created_at FROM messages m JOIN users u ON u.id=m.from_user
                         WHERE m.circle_id=? AND m.to_user=? AND m.kind='checkin' AND m.from_user!=?
                         AND m.created_at>=? ORDER BY m.created_at DESC LIMIT 1""",
                      r["circle_id"], r["about_user"], user["id"], r["created_at"])
        r["already_checked_in"] = other
    return rows


@app.post("/me/prompts/{prompt_id}/dismiss")
def dismiss_prompt(prompt_id: int, user=Depends(current_user)):
    db.ex("UPDATE prompts SET status='dismissed' WHERE id=? AND to_user=?", prompt_id, user["id"])
    return {"ok": True}


@app.get("/me/inbox")
def inbox(user=Depends(current_user)):
    return db.q("""SELECT m.*, u.name AS from_name, c.name AS circle_name FROM messages m
                   JOIN users u ON u.id=m.from_user JOIN circles c ON c.id=m.circle_id
                   WHERE (m.to_user=? OR (m.to_user IS NULL AND m.circle_id IN
                         (SELECT circle_id FROM memberships WHERE user_id=?)))
                     AND m.from_user!=? AND m.created_at<=?
                   ORDER BY m.created_at DESC LIMIT 100""",
                user["id"], user["id"], user["id"], str(engine.now()))


# ------------------------------------------------------------------ circles
@app.get("/users")
def list_users(user=Depends(current_user)):
    return db.q("SELECT id, name, data_source IS NOT NULL AS has_band FROM users ORDER BY id")


@app.get("/circles")
def my_circles(user=Depends(current_user)):
    return db.q("""SELECT c.*, m.role FROM circles c JOIN memberships m ON m.circle_id=c.id
                   WHERE m.user_id=? ORDER BY c.id""", user["id"])


@app.post("/circles", status_code=201)
def create_circle(body: CircleIn, user=Depends(current_user)):
    focus = body.focus_user or user["id"] if body.kind == "care" else None
    if body.kind == "care" and focus != user["id"]:
        raise HTTPException(400, "A care circle can only be started by the person it's around.")
    cid = db.ex("INSERT INTO circles (name, kind, focus_user, created_by) VALUES (?,?,?,?)",
                body.name, body.kind, focus, user["id"])
    db.ex("INSERT INTO memberships VALUES (?,?,?)", cid, user["id"], "focus" if body.kind == "care" else "peer")
    _default_sharing(user["id"], cid)
    return {"id": cid}


@app.post("/circles/{circle_id}/members", status_code=201)
def add_member(circle_id: int, body: MemberIn, user=Depends(current_user)):
    m = require_member(user, circle_id)
    c = db.q1("SELECT * FROM circles WHERE id=?", circle_id)
    if c["kind"] == "care" and m["role"] != "focus":
        raise HTTPException(403, "Only the person at the center of a care circle can invite people.")
    if c["kind"] == "buddy" and db.q1("SELECT COUNT(*) n FROM memberships WHERE circle_id=?", circle_id)["n"] >= 4:
        raise HTTPException(400, "Buddy circles are kept tiny (max 4).")
    if not db.q1("SELECT 1 FROM users WHERE id=?", body.user_id):
        raise HTTPException(404, "user not found")
    role = "supporter" if c["kind"] == "care" else "peer"
    db.ex("INSERT OR IGNORE INTO memberships VALUES (?,?,?)", circle_id, body.user_id, role)
    if role == "peer":
        _default_sharing(body.user_id, circle_id)
    return {"ok": True, "role": role}


@app.delete("/circles/{circle_id}/members/me")
def leave(circle_id: int, user=Depends(current_user)):
    require_member(user, circle_id)
    db.ex("DELETE FROM memberships WHERE circle_id=? AND user_id=?", circle_id, user["id"])
    db.ex("DELETE FROM share_settings WHERE circle_id=? AND user_id=?", circle_id, user["id"])
    return {"ok": True}


@app.get("/circles/{circle_id}/sharing")
def get_sharing(circle_id: int, user=Depends(current_user)):
    require_member(user, circle_id)
    return {"levels": privacy.sharing_for(user["id"], circle_id),
            "paused": privacy.is_paused(user["id"], engine.now())}


@app.put("/circles/{circle_id}/sharing")
def set_sharing(circle_id: int, body: SharingIn, user=Depends(current_user)):
    require_member(user, circle_id)
    with db.tx() as c:
        for cat, lvl in body.levels.items():
            c.execute("""INSERT INTO share_settings VALUES (?,?,?,?)
                         ON CONFLICT(user_id, circle_id, category) DO UPDATE SET level=excluded.level""",
                      (user["id"], circle_id, cat, lvl))
    return {"levels": privacy.sharing_for(user["id"], circle_id)}


@app.get("/circles/{circle_id}")
def circle_view(circle_id: int, user=Depends(current_user)):
    """What this circle can see right now. Everything passes through privacy rules."""
    require_member(user, circle_id)
    t = engine.now()
    c = db.q1("SELECT * FROM circles WHERE id=?", circle_id)
    members = db.q("""SELECT u.id, u.name, m.role FROM memberships m JOIN users u ON u.id=m.user_id
                      WHERE m.circle_id=? ORDER BY m.role, u.id""", circle_id)
    people = []
    for sid in privacy.visible_subjects(circle_id):
        people.append(_person_card(viewer=user["id"], subject=sid, circle_id=circle_id, t=t))
    return {"circle": c, "now": str(t), "members": members, "people": people}


@app.get("/circles/{circle_id}/feed")
def circle_feed(circle_id: int, user=Depends(current_user), days: int = 7):
    require_member(user, circle_id)
    t = engine.now()
    since = str(t - pd.Timedelta(days=days))
    items = []
    for sid in privacy.visible_subjects(circle_id):
        name = db.q1("SELECT name FROM users WHERE id=?", sid)["name"]
        for r in db.q("SELECT * FROM signals WHERE user_id=? AND created_at>? AND created_at<=?", sid, since, str(t)):
            payload = db.jload(r["payload"])
            lvl = privacy.share_level(sid, circle_id, payload["category"], t)
            shown = privacy.render_signal(payload, lvl)
            if shown:
                items.append({"type": "signal", "at": r["created_at"], "about": name, **shown})
        if sid != user["id"]:
            privacy.audit(user["id"], sid, circle_id, "feed", t)
    for m in db.q("""SELECT m.*, u.name AS from_name FROM messages m JOIN users u ON u.id=m.from_user
                     WHERE m.circle_id=? AND m.created_at>? AND m.created_at<=?""", circle_id, since, str(t)):
        if m["kind"] == "ask" or user["id"] in (m["from_user"], m["to_user"]):
            items.append({"type": m["kind"], "at": m["created_at"], "from": m["from_name"], "id": m["id"],
                          "to_user": m["to_user"], "body": m["body"]})
        elif m["kind"] == "checkin":
            # others see that someone reached out, not what they said
            to = db.q1("SELECT name FROM users WHERE id=?", m["to_user"])["name"]
            items.append({"type": "checked_in", "at": m["created_at"], "text": f"{m['from_name']} checked in with {to}"})
    return sorted(items, key=lambda x: x["at"], reverse=True)


def _person_card(viewer: int, subject: int, circle_id: int, t: pd.Timestamp) -> dict:
    u = db.q1("SELECT id, name FROM users WHERE id=?", subject)
    card = {"user_id": u["id"], "name": u["name"]}
    if viewer != subject and privacy.is_paused(subject, t):
        card["paused"] = True
        card["note"] = f"{u['name']} has paused sharing for now."
        return card
    src = engine.source_for(subject)
    is_self = viewer == subject
    # Your own card shows exactly what the circle sees (a live preview of your sharing).
    lvl = lambda cat: privacy.share_level(subject, circle_id, cat, t)  # noqa: E731
    if is_self:
        card["preview_of_what_others_see"] = True
        if privacy.is_paused(subject, t):
            card["paused"] = True
            return card

    if src is not None:
        p = privacy.render_presence(S.presence(src.minutes(), t), lvl("presence"))
        if p:
            card["presence"] = p
    recent = engine.recent_signals(subject, t, days=3)
    if lvl("overall") != "off":
        o = S.overall_state(recent)
        card["overall"] = {"state": o["state"], "text": o["text"]}
    shown = {}
    for s in sorted(recent, key=lambda s: s.day, reverse=True):
        r = privacy.render_signal(s.to_dict(), lvl(s.category))
        if r and (r["category"], r["text"]) not in shown:  # latest of each, no repeats
            shown[(r["category"], r["text"])] = r
    card["signals"] = list(shown.values())
    last = db.q1("""SELECT u.name, m.created_at FROM messages m JOIN users u ON u.id=m.from_user
                    WHERE m.circle_id=? AND m.to_user=? AND m.kind='checkin' ORDER BY m.created_at DESC LIMIT 1""",
                 circle_id, subject)
    if last:
        card["last_check_in"] = last
    if not is_self:
        privacy.audit(viewer, subject, circle_id, "circle view", t)
    return card


def _default_sharing(user_id: int, circle_id: int):
    for cat, lvl in privacy.DEFAULT_SHARING.items():
        db.ex("INSERT OR IGNORE INTO share_settings VALUES (?,?,?,?)", user_id, circle_id, cat, lvl)


# ------------------------------------------------------------------ messages
@app.post("/checkins", status_code=201)
def send_checkin(body: CheckinIn, user=Depends(current_user)):
    require_member(user, body.circle_id)
    if not privacy.is_member(body.to_user, body.circle_id) or body.to_user == user["id"]:
        raise HTTPException(400, "They're not in this circle.")
    t = engine.now()
    mid = db.ex("INSERT INTO messages (circle_id, from_user, to_user, kind, body, created_at) VALUES (?,?,?,?,?,?)",
                body.circle_id, user["id"], body.to_user, "checkin", body.body, str(t))
    if body.prompt_id:
        db.ex("UPDATE prompts SET status='acted' WHERE id=? AND to_user=?", body.prompt_id, user["id"])
    return {"id": mid}


@app.post("/messages/{message_id}/reply", status_code=201)
def reply(message_id: int, body: ReplyIn, user=Depends(current_user)):
    m = db.q1("SELECT * FROM messages WHERE id=?", message_id)
    if not m or not privacy.is_member(user["id"], m["circle_id"]) or \
            (m["to_user"] is not None and user["id"] not in (m["to_user"], m["from_user"])):
        raise HTTPException(404, "message not found")
    mid = db.ex("INSERT INTO messages (circle_id, from_user, to_user, kind, body, reply_to, created_at) "
                "VALUES (?,?,?,?,?,?,?)", m["circle_id"], user["id"], m["from_user"], "reply", body.body,
                message_id, str(engine.now()))
    return {"id": mid}


@app.post("/asks", status_code=201)
def ask(body: AskIn, user=Depends(current_user)):
    """'I could use a call.' Goes to the circle even if all sharing is off."""
    require_member(user, body.circle_id)
    return {"id": engine.ask_for_support(user["id"], body.circle_id, body.kind, body.note, engine.now())}


# ------------------------------------------------------------------ simulation
@app.get("/sim", dependencies=[Depends(require_demo)])
def sim_state():
    t = engine.now()
    spans = {}
    for u in engine.wearers():
        a, b = engine.source_for(u["id"]).span()
        spans[u["name"]] = {"from": str(a), "to": str(b)}
    return {"now": str(t), "data": spans}


@app.post("/sim/advance", dependencies=[Depends(require_demo)])
def sim_advance(body: ClockIn):
    """Move the demo clock forward; signals, prompts and nudges fire along the way."""
    if body.to:
        target = pd.Timestamp(body.to)
        target = target.tz_localize(TZ) if target.tzinfo is None else target
    elif body.minutes:
        target = engine.now() + pd.Timedelta(minutes=body.minutes)
    else:
        raise HTTPException(400, "give `to` or `minutes`")
    return engine.advance_to(target)


@app.post("/sim/reset", dependencies=[Depends(require_demo)])
def sim_reset():
    from scripts.seed_demo import seed
    return seed()


# ------------------------------------------------------------------ Android app links
@app.get("/.well-known/assetlinks.json", include_in_schema=False)
def android_asset_links():
    """Lets https invite links (/join/CODE) open the Android app. Needs CARECIRCLE_ANDROID_CERT_SHA256."""
    if not ANDROID_CERT_SHA256:
        raise HTTPException(404)
    return JSONResponse([{"relation": ["delegate_permission/common.handle_all_urls"],
                          "target": {"namespace": "android_app", "package_name": ANDROID_PACKAGE,
                                     "sha256_cert_fingerprints": ANDROID_CERT_SHA256}}])


@app.get("/.well-known/apple-app-site-association", include_in_schema=False)
def apple_app_site_association():
    """Lets https invite links (/join/CODE) open the iOS app. Needs CARECIRCLE_IOS_APP_ID."""
    if not IOS_APP_ID:
        raise HTTPException(404)
    return JSONResponse({"applinks": {"details": [{"appIDs": [IOS_APP_ID],
                                                    "components": [{"/": "/join/*"}]}]}})


@app.get("/join/{code}", include_in_schema=False)
def join_link(code: str):
    """An invite link opened on a phone without the app taking it: hand off to the app."""
    clean = re.sub(r"[^A-Za-z0-9-]", "", code)[:16]
    app_url = html.escape(f"{APP_SCHEME}://join/{clean}", quote=True)
    shown = html.escape(clean)
    js_url = json.dumps(f"{APP_SCHEME}://join/{clean}")
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Join on Tethered</title>
<style>body{{font:17px -apple-system,system-ui,sans-serif;max-width:28rem;margin:15vh auto;padding:0 1.5rem;text-align:center}}
a.b{{display:inline-block;margin:1rem 0;padding:.8rem 1.4rem;border-radius:.8rem;background:#3a887a;color:#fff;text-decoration:none}}
code{{font-size:1.6rem;letter-spacing:.1em}}</style></head><body>
<h1>You're invited</h1><p>Open this invite in the Tethered app.</p>
<a class="b" href="{app_url}">Open in Tethered</a>
<p>Or enter this code in the app under Groups → Join with a code:</p><p><code>{shown}</code></p>
<script>location.href={js_url};</script></body></html>""", headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ website
# Registered last so API routes win. The site is a static single-page app.
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/", include_in_schema=False)
def site():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})


def _clean(records):
    out = []
    for r in records:
        out.append({k: (None if (isinstance(v, float) and pd.isna(v)) else (round(v, 1) if isinstance(v, float) else v))
                    for k, v in r.items()})
    return out
