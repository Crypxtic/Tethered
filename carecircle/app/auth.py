"""Accounts and sessions for the website.

Passwords: scrypt (stdlib) with a per-user salt. Sessions: a random token in an
HttpOnly cookie; only its sha256 is stored, so a leaked database can't be used to
log in. `current_user` is the one dependency every authenticated route uses,
including the circle endpoints in main.py.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response

from . import db
from .config import SECURE_COOKIES, SESSION_COOKIE, SESSION_DAYS, demo_mode

_N, _R, _P = 2**14, 8, 1


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ passwords
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, dk = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(base64.b64decode(dk)))
        return hmac.compare_digest(got, base64.b64decode(dk))
    except Exception:
        return False


# A real hash to compare against when the email doesn't exist, so login timing
# doesn't reveal which emails have accounts.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


# ------------------------------------------------------------------ accounts
def create_account(name: str, email: str, password: str) -> int:
    email = email.strip().lower()
    if db.q1("SELECT 1 FROM accounts WHERE email=?", email):
        raise HTTPException(409, "An account with that email already exists.")
    with db.tx() as c:
        uid = c.execute("INSERT INTO users (name) VALUES (?)", (name.strip(),)).lastrowid
        c.execute("INSERT INTO accounts (user_id, email, password_hash, created_at) VALUES (?,?,?,?)",
                  (uid, email, hash_password(password), iso(utcnow())))
    return uid


def authenticate(email: str, password: str) -> int | None:
    a = db.q1("SELECT user_id, password_hash FROM accounts WHERE email=?", email.strip().lower())
    if not a:
        verify_password(password, _DUMMY_HASH)
        return None
    return a["user_id"] if verify_password(password, a["password_hash"]) else None


# ------------------------------------------------------------------ sessions
def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(response: Response, user_id: int) -> None:
    token = secrets.token_urlsafe(32)
    now = utcnow()
    db.ex("INSERT INTO sessions VALUES (?,?,?,?)", _h(token), user_id, iso(now),
          iso(now + timedelta(days=SESSION_DAYS)))
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=SECURE_COOKIES, path="/")


def end_session(request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.ex("DELETE FROM sessions WHERE token_hash=?", _h(token))
    response.delete_cookie(SESSION_COOKIE, path="/")


def user_from_request(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        s = db.q1("SELECT user_id, expires_at FROM sessions WHERE token_hash=?", _h(token))
        if s and s["expires_at"] > iso(utcnow()):
            return db.q1("SELECT * FROM users WHERE id=?", s["user_id"])
    if demo_mode():
        uid = request.headers.get("x-user-id")
        if uid and uid.isdigit():
            return db.q1("SELECT * FROM users WHERE id=?", int(uid))
    return None


def current_user(request: Request) -> dict:
    """FastAPI dependency: the signed-in person, or 401."""
    u = user_from_request(request)
    if not u:
        raise HTTPException(401, "Not signed in.")
    return u

