"""Website API: accounts, band linking, health profile, personal dashboard.

Mounted under /api by main.py. Every route here acts only on the signed-in
person's own data.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from urllib.parse import urlencode

from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field, field_validator

from . import auth, charging, db, events, health, movement, presence, reminders, sensorbio
from .auth import current_user, iso, utcnow
from . import config as cfg
from .config import sensorbio_configured, sensorbio_org_configured, sensorbio_sdk_configured

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------ models
class SignupIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(..., max_length=200)


def _clean_list(v):
    if v is None:
        return []
    return [s.strip()[:120] for s in v if s and s.strip()][:30]


class ProfileIn(BaseModel):
    birth_date: date | None = None
    sex: Literal["female", "male", "intersex", "prefer_not"] | None = None
    height_cm: float | None = Field(None, ge=50, le=260)
    weight_kg: float | None = Field(None, ge=20, le=400)
    units: Literal["metric", "imperial"] = "metric"
    conditions: list[str] = []
    medications: list[str] = []
    allergies: list[str] = []
    emergency_name: str | None = Field(None, max_length=80)
    emergency_phone: str | None = Field(None, max_length=30)
    goal_steps: int | None = Field(None, ge=1000, le=50000)
    goal_sleep_min: int | None = Field(None, ge=240, le=720)

    _lists = field_validator("conditions", "medications", "allergies", mode="before")(_clean_list)

    @field_validator("birth_date")
    @classmethod
    def _past(cls, v):
        if v and not (date(1900, 1, 1) <= v <= date.today()):
            raise ValueError("Birth date must be in the past.")
        return v


# ------------------------------------------------------------------ account
REQUIRED_PROFILE = {"birth_date": "date of birth", "sex": "sex", "height_cm": "height", "weight_kg": "weight"}


def missing_profile_fields(user_id: int) -> list[str]:
    p = db.q1("SELECT * FROM health_profiles WHERE user_id=?", user_id) or {}
    return [label for k, label in REQUIRED_PROFILE.items() if not p.get(k)]


def _me(user: dict) -> dict:
    acct = db.q1("SELECT email, created_at, onboarded_at FROM accounts WHERE user_id=?", user["id"]) or {}
    return {
        "id": user["id"], "name": user["name"], "email": acct.get("email"),
        "onboarded": bool(acct.get("onboarded_at")),
        "band": health.link_for(user["id"]),
        "has_profile": bool(db.q1("SELECT 1 FROM health_profiles WHERE user_id=?", user["id"])),
        "profile_missing": missing_profile_fields(user["id"]),
        "sensorbio_available": sensorbio_configured(),
        "org_available": sensorbio_org_configured(),
        "sdk_available": sensorbio_sdk_configured(),
        "org_request": bool(db.q1("SELECT 1 FROM org_link_requests WHERE user_id=?", user["id"])),
        "is_admin": is_admin(user),
        "settings": {**reminders.settings(user["id"]), "tz": str(presence.user_tz(user["id"])),
                     "tz_manual": db.setting(user["id"], "tz_manual") == "1"},
    }


def is_admin(user: dict) -> bool:
    acct = db.q1("SELECT email FROM accounts WHERE user_id=?", user["id"])
    return bool(acct and acct["email"].lower() in cfg.ADMIN_EMAILS)


class ConnectIn(BaseModel):
    app: bool = False          # started from the Android app: hand the code back to the app


class CompleteIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=2048)
    state: str = Field(..., min_length=1, max_length=256)


class SettingsIn(BaseModel):
    bedtime_reminder: bool | None = None
    move_reminder: bool | None = None
    water_reminder: bool | None = None
    battery_reminder: bool | None = None


class DeviceStateIn(BaseModel):
    """What the band itself reports through the phone app (Sensor Bio SDK: batteryLevel, charging)."""
    battery: int | None = Field(None, ge=0, le=100)
    charging: bool | None = None
    at: int | None = Field(None, description="epoch ms when the band reported it; default now")


class TimezoneIn(BaseModel):
    tz: str = Field(..., max_length=64)
    manual: bool = False  # True when the person chose it; browser auto-detect then stops overriding it


@router.put("/me/settings")
def put_settings(body: SettingsIn, user=Depends(current_user)):
    for key, val in body.model_dump(exclude_none=True).items():
        db.set_setting(user["id"], key, "on" if val else "off")
    return _me(user)


@router.post("/me/timezone")
def set_timezone(body: TimezoneIn, user=Depends(current_user)):
    """The browser tells us its time zone, so "bedtime" means the person's own evening."""
    from zoneinfo import ZoneInfo
    try:
        ZoneInfo(body.tz)
    except Exception:
        raise HTTPException(400, "Unknown time zone.")
    if not body.manual and db.setting(user["id"], "tz_manual") == "1":
        return {"tz": db.setting(user["id"], "tz", body.tz), "manual": True}  # keep their own choice
    db.set_setting(user["id"], "tz", body.tz)
    if body.manual:
        db.set_setting(user["id"], "tz_manual", "1")
    return {"tz": body.tz, "manual": body.manual}


@router.get("/me/now")
def right_now(user=Depends(current_user)):
    """What your group sees as your live status, plus your usual bedtime."""
    if not health.link_for(user["id"]):
        return {"presence": None, "bedtime": None}
    movement.record(user["id"])
    battery = charging.update(user["id"])       # before status and sitting time, which depend on it
    return {"presence": presence.current(user["id"]), "bedtime": presence.bedtime(user["id"]),
            "movement": movement.state(user["id"]), "battery": battery, "reminders": reminders.settings(user["id"]),
            "reminder": reminders.enabled(user["id"])}


@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, response: Response):
    uid = auth.create_account(body.name, body.email, body.password)
    auth.start_session(response, uid)
    events.emit("user.signed_up", user_id=uid)
    return _me(db.q1("SELECT * FROM users WHERE id=?", uid))


@router.post("/auth/login")
def login(body: LoginIn, response: Response):
    uid = auth.authenticate(body.email, body.password)
    if not uid:
        raise HTTPException(401, "That email and password don't match.")
    auth.start_session(response, uid)
    return _me(db.q1("SELECT * FROM users WHERE id=?", uid))


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    auth.end_session(request, response)
    return {"ok": True}


@router.get("/me")
def me(user=Depends(current_user)):
    return _me(user)


@router.post("/onboarding/complete")
def onboarding_complete(user=Depends(current_user)):
    # a band is optional (family and friends can join groups to support someone), health information is not
    missing = missing_profile_fields(user["id"])
    if missing:
        raise HTTPException(400, "Please fill in your " + ", ".join(missing) + ".")
    db.ex("UPDATE accounts SET onboarded_at=COALESCE(onboarded_at, ?) WHERE user_id=?", iso(utcnow()), user["id"])
    events.emit("user.onboarded", user_id=user["id"])
    return _me(user)


# ------------------------------------------------------------------ band
def _set_link(user_id: int, provider: str) -> None:
    db.ex("""INSERT INTO band_links (user_id, provider, linked_at) VALUES (?,?,?)
             ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider, linked_at=excluded.linked_at,
             external_id=NULL, access_token=NULL, refresh_token=NULL, token_expires=NULL,
             last_synced_at=NULL, status='ok'""", user_id, provider, iso(utcnow()))
    db.ex("DELETE FROM status_cache WHERE user_id=?", user_id)
    db.ex("DELETE FROM api_cache WHERE user_id=?", user_id)
    charging.forget(user_id)
    # the circles engine reads `users.data_source` for demo data
    db.ex("UPDATE users SET data_source=? WHERE id=?",
          db.jdump({"kind": "real"}) if provider == "demo" else None, user_id)


@router.post("/band/device-state")
def band_device_state(body: DeviceStateIn, user=Depends(current_user)):
    """For a companion phone app: pass on the band's own battery level and charging flag,
    which Sensor Bio's REST API doesn't have (only its phone SDK does)."""
    if not health.link_for(user["id"]):
        raise HTTPException(409, "No band linked.")
    if body.battery is None and body.charging is None:
        raise HTTPException(422, "Send battery, charging or both.")
    at = datetime.fromtimestamp(body.at / 1000, timezone.utc) if body.at else None
    charging.report(user["id"], body.battery, body.charging, at)
    return {"battery": charging.update(user["id"])}


@router.get("/band")
def band_status(user=Depends(current_user)):
    return {"link": health.link_for(user["id"]), "sensorbio_available": sensorbio_configured()}


@router.post("/band/demo")
def link_demo(user=Depends(current_user)):
    _set_link(user["id"], "demo")
    events.emit("band.linked", user_id=user["id"], provider="demo")
    return {"link": health.link_for(user["id"])}


@router.post("/band/connect")
def connect_sensorbio(body: ConnectIn | None = None, user=Depends(current_user)):
    """Start the Sensor Bio OAuth flow; the browser navigates to the returned URL.
    With `{"app": true}` the callback hands the code back to the Android app
    (`{APP_SCHEME}://band/callback`), which finishes with POST /api/band/complete."""
    if not sensorbio_configured():
        raise HTTPException(503, "Sensor Bio isn't set up on this server yet (missing client id/secret).")
    return {"url": sensorbio.authorize_url(user["id"], app=bool(body and body.app)),
            "callback_scheme": cfg.APP_SCHEME}


@router.get("/band/callback", include_in_schema=False)
def sensorbio_callback(request: Request, code: str | None = None, state: str | None = None,
                       error: str | None = None):
    if state and state.startswith(sensorbio.APP_STATE_PREFIX):
        # The app's sign-in sheet has no session cookie: pass the code back to the app, which
        # finishes the link with its own session (POST /api/band/complete checks the state is theirs).
        q = {"error": error} if error else {"code": code or "", "state": state}
        return RedirectResponse(f"{cfg.APP_SCHEME}://band/callback?{urlencode(q)}")
    user = auth.user_from_request(request)
    if not user:
        return RedirectResponse("/#/signin")
    onboarded = db.q1("SELECT onboarded_at FROM accounts WHERE user_id=?", user["id"])
    back = "/#/profile" if onboarded and onboarded["onboarded_at"] else "/#/setup/band"
    if error or not code or not state or not sensorbio.consume_state(state, user["id"]):
        return RedirectResponse(back + "?error=" + ("denied" if error else "state"))
    try:
        sb_user = sensorbio.link_with_code(user["id"], code)
    except sensorbio.SensorBioError:
        return RedirectResponse(back + "?error=exchange")
    db.ex("UPDATE users SET data_source=NULL WHERE id=?", user["id"])
    _prefill_profile(user["id"], sb_user)
    events.emit("band.linked", user_id=user["id"], provider="sensorbio")
    return RedirectResponse(back + "?linked=1")


@router.post("/band/sdk-token")
def band_sdk_token(response: Response, user=Depends(current_user)):
    """For our mobile apps: a fresh single-use Sensor Bio SDK token for the signed-in person, plus the
    Sensor Bio user id the app registers as (chosen here, so a phone can't claim someone else's account).
    Returns only the token and organization id, never the SDK Key. One token per sign-in, no caching."""
    if not sensorbio_sdk_configured():
        raise HTTPException(503, "The Sensor Bio SDK isn't set up on this server (missing SDK key).")
    response.headers["Cache-Control"] = "no-store"
    try:
        minted = sensorbio.sdk_token()
    except sensorbio.SensorBioError as e:
        raise HTTPException(502 if e.status else 503, "Couldn't get a Sensor Bio sign-in token right now.")
    return {**minted, "user_id": sensorbio.sdk_user_id(user["id"])}


@router.post("/band/complete")
def complete_sensorbio(body: CompleteIn, user=Depends(current_user)):
    """Finish a Sensor Bio sign-in started from the app. The state must be one this person
    started in the last 15 minutes, so a code can't be attached to someone else's account."""
    if not body.state.startswith(sensorbio.APP_STATE_PREFIX) or not sensorbio.consume_state(body.state, user["id"]):
        raise HTTPException(400, "That sign-in attempt expired. Please try again.")
    try:
        sb_user = sensorbio.link_with_code(user["id"], body.code)
    except sensorbio.SensorBioError:
        raise HTTPException(502, "Sensor Bio didn't accept the sign-in. Please try again.")
    db.ex("UPDATE users SET data_source=NULL WHERE id=?", user["id"])
    _prefill_profile(user["id"], sb_user)
    events.emit("band.linked", user_id=user["id"], provider="sensorbio")
    return _me(user)


@router.post("/band/org-request", status_code=201)
def request_org_link(user=Depends(current_user)):
    """Ask an admin to link your band through our Sensor Bio organization (API key).
    An admin confirms which org member you are: we can't verify emails ourselves."""
    if not sensorbio_org_configured():
        raise HTTPException(503, "Organization linking isn't set up on this server.")
    email = db.q1("SELECT email FROM accounts WHERE user_id=?", user["id"])["email"]
    db.ex("""INSERT INTO org_link_requests (user_id, requested_at, email) VALUES (?,?,?)
             ON CONFLICT(user_id) DO UPDATE SET requested_at=excluded.requested_at""", user["id"], iso(utcnow()), email)
    events.emit("band.org_requested", user_id=user["id"])
    return {"requested": True}


@router.delete("/band/org-request")
def cancel_org_link(user=Depends(current_user)):
    db.ex("DELETE FROM org_link_requests WHERE user_id=?", user["id"])
    return {"requested": False}


@router.delete("/band")
def unlink(user=Depends(current_user)):
    db.ex("DELETE FROM band_links WHERE user_id=?", user["id"])
    charging.forget(user["id"])
    db.ex("DELETE FROM api_cache WHERE user_id=?", user["id"])
    db.ex("DELETE FROM status_cache WHERE user_id=?", user["id"])
    db.ex("UPDATE users SET data_source=NULL WHERE id=?", user["id"])
    events.emit("band.unlinked", user_id=user["id"])
    return {"link": None}


def _prefill_profile(user_id: int, sb: dict) -> None:
    """Copy what Sensor Bio already knows into an empty profile (never overwrite)."""
    if not sb or db.q1("SELECT 1 FROM health_profiles WHERE user_id=?", user_id):
        return
    goals = sb.get("goals") or {}
    sex = (sb.get("gender") or "").lower()
    db.ex("""INSERT INTO health_profiles (user_id, birth_date, sex, height_cm, weight_kg, goal_steps,
             goal_sleep_min, updated_at) VALUES (?,?,?,?,?,?,?,?)""",
          user_id, (sb.get("birthday") or "")[:10] or None, sex if sex in ("female", "male") else None,
          sb.get("height"), sb.get("weight"), goals.get("steps"), goals.get("sleep"), iso(utcnow()))


# ------------------------------------------------------------------ profile
@router.get("/profile")
def get_profile(user=Depends(current_user)):
    p = db.q1("SELECT * FROM health_profiles WHERE user_id=?", user["id"])
    if not p:
        return ProfileIn().model_dump(mode="json")
    for k in ("conditions", "medications", "allergies"):
        p[k] = db.jload(p[k]) or []
    p.pop("user_id", None)
    return p


@router.put("/profile")
def put_profile(body: ProfileIn, user=Depends(current_user)):
    d = body.model_dump(mode="json")
    for k in ("conditions", "medications", "allergies"):
        d[k] = db.jdump(d[k])
    d["updated_at"] = iso(utcnow())
    cols = list(d)
    db.ex(f"""INSERT INTO health_profiles (user_id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})
              ON CONFLICT(user_id) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in cols)}""",
          user["id"], *d.values())
    events.emit("profile.updated", user_id=user["id"])
    return get_profile(user)


# ------------------------------------------------------------------ dashboard
@router.get("/dashboard")
def dashboard(user=Depends(current_user)):
    try:
        return health.dashboard(user["id"])
    except sensorbio.SensorBioError as e:
        if e.relink:
            raise HTTPException(409, "Your Sensor Bio connection needs to be renewed.")
        raise HTTPException(502, "Couldn't reach Sensor Bio right now. Try again in a minute.")
