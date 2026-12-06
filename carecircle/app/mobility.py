"""Shoulder mobility check: API.

Flow (the Android app drives it: android/.../ui/MobilityScreen.kt):
  POST /api/mobility/sessions                 start: pick arm + sensor; get the protocol
  POST /api/mobility/sessions/{id}/zero       arm relaxed at the side, still: store those readings
                                              as the reference ("zeroing")
  POST /api/mobility/sessions/{id}/readings   the whole workout's readings + when each movement
                                              started/ended → angles, positions, verdicts
  GET  /api/mobility/sessions[/{id}]          history

The band can't be told to zero itself over the REST API (there's no device command
endpoint), so zeroing is done here, in software: the readings at rest become the
reference every later reading is measured against. Raw readings are kept (gzip)
so results can be recomputed if the algorithm improves.
"""
from __future__ import annotations

import gzip
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from . import activity, db, events
from . import mobility_algo as algo
from .auth import current_user, iso, utcnow

router = APIRouter(prefix="/api/mobility", tags=["mobility"])
MAX_SAMPLES = 60_000          # 20 min at 50 Hz

PROTOCOL = [
    {"movement": "flexion", "title": "Forward raise",
     "setup": "Arm straight down at your side, thumb pointing forward.",
     "do": "Keeping your arm straight, raise it forward and up as high as is comfortable.",
     "hold": "Hold at the top", "pose": "side"},
    {"movement": "extension", "title": "Backward reach",
     "setup": "Arm straight down at your side, thumb pointing forward.",
     "do": "Keeping your arm straight, reach it back behind you as far as is comfortable. Stand tall.",
     "hold": "Hold at the back", "pose": "side"},
    {"movement": "abduction", "title": "Side raise",
     "setup": "Arm straight down at your side, palm facing your leg.",
     "do": "Raise your straight arm out to the side and up, in line with your body.",
     "hold": "Hold at the top", "pose": "side"},
    {"movement": "external_rotation", "title": "Outward rotation",
     "setup": "Lift your upper arm out to the side to shoulder height, elbow bent 90°, forearm pointing forward and level.",
     "do": "Keeping your elbow where it is, rotate your forearm up toward the ceiling.",
     "hold": "Hold at the top", "pose": "ninety"},
    {"movement": "internal_rotation", "title": "Inward rotation",
     "setup": "Upper arm out to the side at shoulder height, elbow bent 90°, forearm pointing forward and level.",
     "do": "Keeping your elbow where it is, rotate your forearm down toward the floor.",
     "hold": "Hold at the bottom", "pose": "ninety"},
]
TIMING = {"setup_s": 3, "move_s": 4, "hold_s": 3, "return_s": 3}


class Readings(BaseModel):
    t: list[float] = Field(..., max_length=MAX_SAMPLES)   # ms
    x: list[float] = Field(..., max_length=MAX_SAMPLES)
    y: list[float] = Field(..., max_length=MAX_SAMPLES)
    z: list[float] = Field(..., max_length=MAX_SAMPLES)

    @model_validator(mode="after")
    def same_length(self):
        if not (len(self.t) == len(self.x) == len(self.y) == len(self.z)):
            raise ValueError("t, x, y and z must be the same length")
        return self


class Step(BaseModel):
    movement: Literal["flexion", "extension", "abduction", "external_rotation", "internal_rotation"]
    start: float
    end: float


class SessionIn(BaseModel):
    side: Literal["left", "right"]
    source: Literal["phone", "band", "practice"]


class ExerciseIn(BaseModel):
    readings: Readings
    steps: list[Step] = Field(..., min_length=1, max_length=10)


def _session(sid: int, user: dict) -> dict:
    s = db.q1("SELECT * FROM mobility_sessions WHERE id=? AND user_id=?", sid, user["id"])
    if not s:
        raise HTTPException(404, "No such mobility check.")
    return s


def _store(sid: int, phase: str, r: Readings, steps: list | None = None) -> None:
    blob = gzip.compress(json.dumps(r.model_dump(), separators=(",", ":")).encode())
    db.ex("""INSERT INTO mobility_readings VALUES (?,?,?,?) ON CONFLICT(session_id, phase)
             DO UPDATE SET steps=excluded.steps, data=excluded.data""",
          sid, phase, db.jdump(steps) if steps is not None else None, blob)


def _view(s: dict) -> dict:
    return {"id": s["id"], "created_at": s["created_at"], "side": s["side"], "source": s["source"],
            "status": s["status"], "zeroed_at": s["zeroed_at"], "completed_at": s["completed_at"],
            "calibration": db.jload(s["calibration"]), "results": db.jload(s["results"]),
            "summary": db.jload(s["summary"])}


@router.get("/protocol")
def protocol(user=Depends(current_user)):
    return {"steps": PROTOCOL, "timing": TIMING, "norms": algo.NORMS,
            "band_streaming": False}   # flips when the SDK bridge exists


@router.post("/sessions", status_code=201)
def start(body: SessionIn, user=Depends(current_user)):
    if body.source == "band":
        raise HTTPException(501, "Reading the band's accelerometer live needs the Sensor Bio mobile SDK, "
                                 "which isn't connected yet. Use your phone's motion sensor for now.")
    sid = db.ex("INSERT INTO mobility_sessions (user_id, created_at, side, source) VALUES (?,?,?,?)",
                user["id"], iso(utcnow()), body.side, body.source)
    return {**_view(db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid)), "protocol": PROTOCOL, "timing": TIMING}


@router.post("/sessions/{sid}/zero")
def zero(sid: int, body: Readings, user=Depends(current_user)):
    s = _session(sid, user)
    if s["status"] == "done":
        raise HTTPException(409, "This check is already finished. Start a new one.")
    try:
        cal = algo.calibrate(algo.Samples.from_payload(body.model_dump()))
    except algo.MeasureError as e:
        raise HTTPException(422, str(e))
    _store(sid, "zero", body)
    db.ex("UPDATE mobility_sessions SET status='zeroed', zeroed_at=?, calibration=? WHERE id=?",
          iso(utcnow()), db.jdump(cal), sid)
    return _view(db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid))


def _height(uid: int) -> float | None:
    p = db.q1("SELECT height_cm FROM health_profiles WHERE user_id=?", uid)
    return p["height_cm"] if p else None


def run(sid: int) -> dict:
    """(Re)compute results from the stored readings."""
    s = db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid)
    cal = db.jload(s["calibration"])
    row = db.q1("SELECT * FROM mobility_readings WHERE session_id=? AND phase='exercise'", sid)
    samples = algo.Samples.from_payload(json.loads(gzip.decompress(row["data"])))
    height = _height(s["user_id"])
    results = []
    for st in db.jload(row["steps"]):
        try:
            results.append(algo.measure(st["movement"], samples.between(st["start"] / 1000, st["end"] / 1000),
                                        cal["reference"], cal["gravity"], height))
        except algo.MeasureError as e:
            n = algo.NORMS[st["movement"]]
            results.append({"movement": st["movement"], "label": n["label"], "error": str(e),
                            "normal": {"typical": n["typical"], "lower": n["lower"]}})
    results = algo.orient(results)
    summary = algo.summarise(results)
    summary["height_cm"] = height or algo.DEFAULT_HEIGHT_CM
    summary["height_known"] = height is not None
    return {"results": results, "summary": summary}


@router.post("/sessions/{sid}/readings")
def exercise(sid: int, body: ExerciseIn, user=Depends(current_user)):
    s = _session(sid, user)
    if s["status"] not in ("zeroed", "done", "failed"):
        raise HTTPException(409, "Zero the sensor first.")
    _store(sid, "exercise", body.readings, [st.model_dump() for st in body.steps])
    try:
        out = run(sid)
    except algo.MeasureError as e:
        db.ex("UPDATE mobility_sessions SET status='failed' WHERE id=?", sid)
        raise HTTPException(422, str(e))
    status = "failed" if out["summary"]["status"] == "incomplete" else "done"
    db.ex("UPDATE mobility_sessions SET status=?, completed_at=?, results=?, summary=? WHERE id=?",
          status, iso(utcnow()), db.jdump(out["results"]), db.jdump(out["summary"]), sid)
    if status == "done":
        practice = " (practice run)" if s["source"] == "practice" else ""
        activity.log(user["id"], "mobility", f"{s['side'].title()} shoulder check{practice}: {out['summary']['text']}",
                     actor=user["id"], subject=user["id"], detail={"session_id": sid, "status": out["summary"]["status"]})
        events.emit("mobility.completed", user_id=user["id"], session_id=sid)
    return _view(db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid))


@router.get("/sessions")
def history(user=Depends(current_user)):
    rows = db.q("SELECT * FROM mobility_sessions WHERE user_id=? AND status='done' ORDER BY id DESC LIMIT 50", user["id"])
    return [_view(r) for r in rows]


@router.get("/sessions/{sid}")
def get_session(sid: int, user=Depends(current_user)):
    return _view(_session(sid, user))


@router.delete("/sessions/{sid}")
def delete_session(sid: int, user=Depends(current_user)):
    _session(sid, user)
    db.ex("DELETE FROM mobility_readings WHERE session_id=?", sid)
    db.ex("DELETE FROM mobility_sessions WHERE id=?", sid)
    return {"ok": True}
