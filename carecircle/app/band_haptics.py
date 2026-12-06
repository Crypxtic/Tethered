"""Buzz the band: the website asks, a phone app with the Sensor Bio SDK does it.

Neither the website nor this server can reach the band. Sensor Bio's REST API has no
device commands; only the native SDK can talk to the band (including its haptic
motor), and only from a phone app connected to it over Bluetooth. So:

  website  POST /api/band/buzz {"pattern": "hold_done"}      queue a buzz
  app      GET  /api/band/commands                           take the waiting buzzes (poll ~1 s
                                                             while a check is running), then
                                                             call the SDK's haptic command

A buzz is only worth anything right away, so one that's still waiting after a few
seconds is dropped. The website also vibrates the phone itself (or beeps where it
can't vibrate), so a check still works without the app.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from . import db
from .auth import current_user, iso, utcnow

router = APIRouter(prefix="/api/band", tags=["band"])

# what each buzz means, and a suggested pattern for the app: (on ms, off ms, on ms, ...)
PATTERNS = {
    "zeroed": [150],                       # start position saved
    "hold_done": [300],                    # held still long enough: come back to the start
    "complete": [400, 150, 400, 150, 400],  # the whole routine is done
}
EXPIRE_S = 8
APP_SEEN_S = 60


class BuzzIn(BaseModel):
    pattern: Literal["zeroed", "hold_done", "complete"]


def app_connected(user_id: int, now: datetime | None = None) -> bool:
    """Has a phone app asked for buzzes recently (so the band will actually buzz)?"""
    seen = db.setting(user_id, "band_app_seen")
    now = now or utcnow()
    return bool(seen) and now - datetime.fromisoformat(seen) < timedelta(seconds=APP_SEEN_S)


def queue(user_id: int, pattern: str, now: datetime | None = None) -> dict:
    now = now or utcnow()
    db.ex("DELETE FROM band_commands WHERE user_id=? AND (delivered_at IS NOT NULL OR expires_at<?)",
          user_id, iso(now))
    cid = db.ex("INSERT INTO band_commands (user_id, created_at, expires_at, kind, pattern) VALUES (?,?,?,?,?)",
                user_id, iso(now), iso(now + timedelta(seconds=EXPIRE_S)), "haptic", pattern)
    return {"id": cid, "pattern": pattern, "band": app_connected(user_id, now)}


def take(user_id: int, now: datetime | None = None) -> list[dict]:
    now = now or utcnow()
    db.set_setting(user_id, "band_app_seen", iso(now))
    rows = db.q("""SELECT * FROM band_commands WHERE user_id=? AND delivered_at IS NULL AND expires_at>=?
                   ORDER BY id""", user_id, iso(now))
    if rows:
        db.ex(f"UPDATE band_commands SET delivered_at=? WHERE id IN ({','.join('?' * len(rows))})",
              iso(now), *[r["id"] for r in rows])
    return [{"id": r["id"], "kind": r["kind"], "pattern": r["pattern"], "vibrate_ms": PATTERNS[r["pattern"]],
             "created_at": r["created_at"]} for r in rows]


@router.post("/buzz")
def buzz(body: BuzzIn, user=Depends(current_user)):
    """Ask for a buzz on the band. `band` says whether a phone app is around to pass it on."""
    return queue(user["id"], body.pattern)


@router.get("/commands")
def commands(user=Depends(current_user)):
    """For the phone app: buzzes waiting to go to the band. Each is handed out once."""
    return {"commands": take(user["id"]), "poll_ms": 1000}

