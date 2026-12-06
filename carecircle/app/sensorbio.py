"""Sensor Bio API client.

Two ways a person's band can be read:
  * OAuth2 (auth_mode 'oauth'): the person signed in to Sensor Bio and approved us;
    we hold their per-user token.
  * Organization API key (auth_mode 'org'): they're a member of our Sensor Bio
    organization; the server's key reads their data by `user_id`. The key is an
    org-wide secret and never leaves this server.

Notes from the API reference that shape this file:
  * The API only speaks HTTP/2 (HTTP/1.x gets a 464), so httpx runs with http2=True.
  * Access tokens really last 6 h (JWT `exp`), whatever `expires_in` says.
  * Refresh tokens don't expire until the user revokes access.
  * "No data" can be 204 or 200-with-empty-body; both mean zero rows.
  * The client_secret never leaves this server.
"""
from __future__ import annotations

import base64
import json
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from . import config as cfg
from . import db
from .auth import iso, utcnow
from .config import (PUBLIC_URL, SENSORBIO_API, SENSORBIO_AUTH, SENSORBIO_CACHE_MINUTES,
                     SENSORBIO_CLIENT_ID, SENSORBIO_CLIENT_SECRET)

REDIRECT_PATH = "/api/band/callback"
TIMEOUT = httpx.Timeout(15.0)


class SensorBioError(Exception):
    def __init__(self, msg: str, status: int | None = None, relink: bool = False):
        super().__init__(msg)
        self.status, self.relink = status, relink


def redirect_uri() -> str:
    return PUBLIC_URL + REDIRECT_PATH


# ------------------------------------------------------------------ OAuth
APP_STATE_PREFIX = "app."   # sign-ins started from the Android app hand the code back to the app


def authorize_url(user_id: int, app: bool = False) -> str:
    state = (APP_STATE_PREFIX if app else "") + secrets.token_urlsafe(24)
    db.ex("DELETE FROM oauth_states WHERE user_id=?", user_id)
    db.ex("INSERT INTO oauth_states VALUES (?,?,?)", state, user_id, iso(utcnow()))
    return f"{SENSORBIO_AUTH}/authorize?" + urlencode({
        "response_type": "code", "client_id": SENSORBIO_CLIENT_ID,
        "redirect_uri": redirect_uri(), "state": state})


def consume_state(state: str, user_id: int) -> bool:
    row = db.q1("SELECT * FROM oauth_states WHERE state=? AND user_id=?", state, user_id)
    # only the person who started it can use it up, so a leaked state can't be burned by someone else
    db.ex("DELETE FROM oauth_states WHERE state=? AND user_id=?", state, user_id)
    if not row:
        return False
    return datetime.fromisoformat(row["created_at"]) > utcnow() - timedelta(minutes=15)


def _jwt_exp(token: str) -> datetime | None:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(payload))["exp"], timezone.utc)
    except Exception:
        return None


def _token_request(data: dict) -> dict:
    data = {**data, "client_id": SENSORBIO_CLIENT_ID, "client_secret": SENSORBIO_CLIENT_SECRET}
    with httpx.Client(http2=True, timeout=TIMEOUT) as c:
        r = c.post(f"{SENSORBIO_AUTH}/token", data=data)
    if r.status_code >= 400:
        raise SensorBioError(f"Sensor Bio token exchange failed ({r.status_code})", r.status_code,
                             relink=r.status_code in (400, 401))
    return r.json()


def _save_tokens(user_id: int, tok: dict) -> None:
    exp = _jwt_exp(tok["access_token"]) or (utcnow() + timedelta(seconds=int(tok.get("expires_in", 3600))))
    db.ex("""UPDATE band_links SET access_token=?, refresh_token=COALESCE(?, refresh_token),
             token_expires=?, status='ok' WHERE user_id=?""",
          tok["access_token"], tok.get("refresh_token"), iso(exp), user_id)


def link_with_code(user_id: int, code: str) -> dict:
    tok = _token_request({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri()})
    db.ex("""INSERT INTO band_links (user_id, provider, linked_at) VALUES (?, 'sensorbio', ?)
             ON CONFLICT(user_id) DO UPDATE SET provider='sensorbio', linked_at=excluded.linked_at,
             external_id=NULL, last_synced_at=NULL""", user_id, iso(utcnow()))
    _save_tokens(user_id, tok)
    db.ex("DELETE FROM api_cache WHERE user_id=?", user_id)
    for t in ("battery_snapshots", "charge_sessions"):   # a new band: the old battery history doesn't apply
        db.ex(f"DELETE FROM {t} WHERE user_id=?", user_id)
    me = get(user_id, "/v1/user", cache=False) or {}
    ext = (me.get("data") or {}).get("id")
    db.ex("UPDATE band_links SET external_id=? WHERE user_id=?", ext, user_id)
    return me.get("data") or {}


def _access_token(user_id: int) -> str:
    link = db.q1("SELECT * FROM band_links WHERE user_id=? AND provider='sensorbio'", user_id)
    if not link or not link["access_token"]:
        raise SensorBioError("Band not linked", relink=True)
    exp = datetime.fromisoformat(link["token_expires"]) if link["token_expires"] else utcnow()
    if exp - timedelta(minutes=5) > utcnow():
        return link["access_token"]
    if not link["refresh_token"]:
        _mark_relink(user_id)
        raise SensorBioError("Sensor Bio session expired", relink=True)
    try:
        _save_tokens(user_id, _token_request({"grant_type": "refresh_token",
                                               "refresh_token": link["refresh_token"]}))
    except SensorBioError as e:
        if e.relink:
            _mark_relink(user_id)
        raise
    return db.q1("SELECT access_token FROM band_links WHERE user_id=?", user_id)["access_token"]


def _mark_relink(user_id: int) -> None:
    db.ex("UPDATE band_links SET status='needs_relink' WHERE user_id=?", user_id)


# ------------------------------------------------------------------ data
def _auth(user_id: int) -> tuple[dict, dict]:
    """Headers and extra query params for reading this person's data."""
    link = db.q1("SELECT * FROM band_links WHERE user_id=? AND provider='sensorbio'", user_id)
    if not link:
        raise SensorBioError("Band not linked", relink=True)
    if link["auth_mode"] == "org":
        if not cfg.SENSORBIO_API_KEY or not link["external_id"]:
            raise SensorBioError("Organization access isn't configured on this server", relink=True)
        return {"Authorization": f"APIKey {cfg.SENSORBIO_API_KEY}"}, {"user_id": link["external_id"]}
    return {"Authorization": f"Bearer {_access_token(user_id)}"}, {}


def _request(path: str, params: dict | None, headers: dict) -> httpx.Response:
    with httpx.Client(http2=True, timeout=TIMEOUT) as c:
        return c.get(SENSORBIO_API + path, params=params, headers=headers)


def get(user_id: int, path: str, params: dict | None = None, cache: bool = True) -> dict | None:
    """GET an API path for this person. Returns parsed JSON, or None for "no data"."""
    key = path + "?" + urlencode(sorted((params or {}).items()))
    if cache:
        hit = db.q1("SELECT * FROM api_cache WHERE user_id=? AND key=?", user_id, key)
        if hit and datetime.fromisoformat(hit["fetched_at"]) > utcnow() - timedelta(minutes=SENSORBIO_CACHE_MINUTES):
            return db.jload(hit["body"])
    headers, extra = _auth(user_id)
    r = _request(path, {**(params or {}), **extra}, headers)
    if r.status_code in (401, 403):
        _mark_relink(user_id)
        raise SensorBioError("Sensor Bio refused access to this person's data", r.status_code, relink=True)
    if r.status_code in (204, 404) or not r.content:
        body = None
    elif r.status_code >= 400:
        raise SensorBioError(f"Sensor Bio API error {r.status_code} on {path}", r.status_code)
    else:
        body = r.json()
    db.ex("""INSERT INTO api_cache VALUES (?,?,?,?) ON CONFLICT(user_id, key)
             DO UPDATE SET fetched_at=excluded.fetched_at, body=excluded.body""",
          user_id, key, iso(utcnow()), db.jdump(body))
    db.ex("UPDATE band_links SET last_synced_at=? WHERE user_id=?", iso(utcnow()), user_id)
    return body


# ------------------------------------------------------------------ organization (admin)
def org_users(q: str | None = None, page: int = 1, per_page: int = 25) -> dict:
    """Members of our Sensor Bio organization (API key only)."""
    if not cfg.SENSORBIO_API_KEY:
        raise SensorBioError("SENSORBIO_API_KEY isn't set on this server")
    params = {"page": page, "items_per_page": per_page, **({"q": q} if q else {})}
    r = _request("/v1/organizations/users", params, {"Authorization": f"APIKey {cfg.SENSORBIO_API_KEY}"})
    if r.status_code in (401, 403):
        raise SensorBioError("Sensor Bio rejected the organization API key", r.status_code)
    if r.status_code >= 400:
        raise SensorBioError(f"Sensor Bio API error {r.status_code}", r.status_code)
    return r.json() if r.content else {"users": [], "pagination": {}}


# ------------------------------------------------------------------ mobile SDK
def sdk_user_id(user_id: int) -> str:
    """The id the Android app registers with the Sensor Bio SDK. Chosen by the server, so a
    phone can't claim someone else's Sensor Bio account."""
    return f"tethered-{user_id}"


def sdk_token() -> dict:
    """Swap our SDK Key for a single-use `sdk_token` (+ organization id) for the Sensor Bio mobile SDK.

    The caller must already have authenticated *its own* user: Sensor Bio can't check that, and the
    token is enough to create or sign in an account in our organization. Never cache or reuse the
    result, and never return the SDK Key itself.
    """
    if not cfg.SENSORBIO_SDK_KEY:
        raise SensorBioError("SENSORBIO_SDK_KEY isn't set on this server")
    with httpx.Client(http2=True, timeout=TIMEOUT) as c:
        r = c.post(SENSORBIO_API + "/sdk/v1/token", json={},
                   headers={"Authorization": f"SDKKey {cfg.SENSORBIO_SDK_KEY}"})
    if r.status_code in (401, 403):
        raise SensorBioError("Sensor Bio rejected the SDK key (unknown, revoked or expired)", r.status_code)
    if r.status_code >= 400:
        raise SensorBioError(f"Sensor Bio SDK token error {r.status_code}", r.status_code)
    body = r.json()
    return {"sdk_token": body["sdk_token"], "organization_id": body["organization_id"],
            "expires_in_seconds": body.get("expires_in_seconds")}
