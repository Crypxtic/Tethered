"""Shoulder mobility check: API.

Flow (the Android app drives it: android/.../ui/MobilityScreen.kt):
  POST /api/mobility/sessions                 start: pick arm + sensor; get the protocol
  POST /api/mobility/sessions/{id}/zero       still in the start pose (lying down, forearm up): store those readings
                                              as the reference ("zeroing")
  POST /api/mobility/sessions/{id}/readings   the whole workout's readings + when each movement
                                              started/ended → angles, positions, verdicts
  GET  /api/mobility/sessions[/{id}]          history

With the band (CARECIRCLE_BAND_MOBILITY=1), nothing streams live: the Sensor Bio SDK
has no live accelerometer stream and no zero command. Instead the band records,
the website times the steps (POST .../markers, wall-clock ms), and the phone app
uploads the band's recorded `imu` CSV afterwards (POST /api/mobility/band-upload/{code},
from SDK getDevicePackets). The server cuts the recording at the marked times.

The band can't be told to zero itself (neither the REST API nor the SDK has such a
command), so zeroing is done here, in software: the readings at rest become the
reference every later reading is measured against. Raw readings are kept (gzip)
so results can be recomputed if the algorithm improves.
"""
from __future__ import annotations

import gzip
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

import csv
import io
import re
import secrets
from datetime import datetime, timedelta

from . import activity, db, events
from . import config as cfg
from . import mobility_algo as algo
from . import mobility_progress as progress
from .auth import current_user, iso, utcnow

router = APIRouter(prefix="/api/mobility", tags=["mobility"])
MAX_SAMPLES = 60_000          # 20 min at 50 Hz

# One exercise: lying shoulder rotation. Both moves start from the same pose.
EXERCISE = {
    "title": "Lying shoulder rotation",
    "start": "Lie on your back. Move your upper arm out to the side at shoulder height, resting on the floor, "
             "and bend your elbow to 90° so your forearm points straight up at the ceiling.",
    "zero": "Lie in the start position, forearm pointing straight up. Relax and keep still.",
}
PROTOCOL = [
    {"movement": "internal_rotation", "title": "Rotate toward your legs",
     "setup": "Forearm pointing straight up, elbow on the floor and bent 90°.",
     "do": "Keeping your elbow on the floor and bent, slowly rotate your forearm forward, toward your legs, "
           "as far as is comfortable. Then hold still.",
     "hold": "Hold still there", "pose": "supine"},
    {"movement": "external_rotation", "title": "Rotate toward your head",
     "setup": "Forearm back to pointing straight up, elbow on the floor and bent 90°.",
     "do": "Keeping your elbow on the floor and bent, slowly rotate your forearm back, toward your head, "
           "as far as is comfortable. Then hold still.",
     "hold": "Hold still there", "pose": "supine"},
]
# hold_s: how long to stay still at the end before the buzz (with a live sensor the website
# waits for 3 s of real stillness, up to max_move_s; with the band, which can't stream, it's timed)
TIMING = {"setup_s": 3, "move_s": 4, "hold_s": 3, "return_s": 3, "max_move_s": 20, "zero_s": 3}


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
            "summary": db.jload(s["summary"]),
            "upload_code": s["upload_token"] if s["status"] in ("recording", "awaiting_band") else None}


@router.get("/protocol")
def protocol(user=Depends(current_user)):
    from .band_haptics import app_connected
    return {"exercise": EXERCISE, "steps": PROTOCOL, "timing": TIMING, "norms": algo.NORMS,
            "band_haptics": app_connected(user["id"]),   # a phone app is passing buzzes on to the band
            "band_streaming": False,          # the SDK has no live accelerometer stream
            "band_recorded": cfg.BAND_MOBILITY}


@router.post("/sessions", status_code=201)
def start(body: SessionIn, user=Depends(current_user)):
    token = None
    if body.source == "band":
        if not cfg.BAND_MOBILITY:
            raise HTTPException(501, "Checks with the band need the Tethered phone app (with the Sensor Bio SDK) "
                                     "to upload its recording. Use your phone's motion sensor for now.")
        token = "-".join(secrets.token_hex(2).upper() for _ in range(3))
    sid = db.ex("""INSERT INTO mobility_sessions (user_id, created_at, side, source, status, upload_token)
                   VALUES (?,?,?,?,?,?)""", user["id"], iso(utcnow()), body.side, body.source,
                "recording" if token else "started", token)
    return {**_view(db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid)), "exercise": EXERCISE,
            "protocol": PROTOCOL, "timing": TIMING,
            "upload_code": token}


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


def _complete(sid: int, user_id: int) -> dict:
    s = db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid)
    try:
        out = run(sid)
    except algo.MeasureError as e:
        db.ex("UPDATE mobility_sessions SET status='failed' WHERE id=?", sid)
        raise HTTPException(422, str(e))
    status = "failed" if out["summary"]["status"] == "incomplete" else "done"
    db.ex("UPDATE mobility_sessions SET status=?, completed_at=?, results=?, summary=? WHERE id=?",
          status, iso(utcnow()), db.jdump(out["results"]), db.jdump(out["summary"]), sid)
    if status == "done":
        s = db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid)
        prog = progress.compare(user_id, s)
        out["summary"]["progress"] = prog
        db.ex("UPDATE mobility_sessions SET summary=? WHERE id=?", db.jdump(out["summary"]), sid)
        practice = " (practice run)" if s["source"] == "practice" else ""
        activity.log(user_id, "mobility", f"{s['side'].title()} shoulder check{practice}: {out['summary']['text']}",
                     actor=user_id, subject=user_id,
                     detail={"session_id": sid, "status": out["summary"]["status"], "score": prog.get("score"),
                             "progress": prog.get("text")})
        progress.tell_groups(user_id, s, prog)
        events.emit("mobility.completed", user_id=user_id, session_id=sid)
    return _view(db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid))


@router.post("/sessions/{sid}/readings")
def exercise(sid: int, body: ExerciseIn, user=Depends(current_user)):
    s = _session(sid, user)
    if s["source"] == "band":
        raise HTTPException(409, "Band checks get their readings from the phone app.")
    if s["status"] not in ("zeroed", "done", "failed"):
        raise HTTPException(409, "Zero the sensor first.")
    _store(sid, "exercise", body.readings, [st.model_dump() for st in body.steps])
    return _complete(sid, user["id"])


# ------------------------------------------------------------------ band: record now, upload after
class Window(BaseModel):
    start: float     # epoch ms
    end: float


class MarkersIn(BaseModel):
    zero: Window
    steps: list[Step] = Field(..., min_length=1, max_length=10)


@router.post("/sessions/{sid}/markers")
def markers(sid: int, body: MarkersIn, user=Depends(current_user)):
    """The website says when the zero and each move happened (wall clock, ms)."""
    s = _session(sid, user)
    if s["source"] != "band" or s["status"] not in ("recording", "awaiting_band"):
        raise HTTPException(409, "This check isn't waiting for band times.")
    db.ex("UPDATE mobility_sessions SET status='awaiting_band', markers=? WHERE id=?",
          db.jdump(body.model_dump()), sid)
    return _view(db.q1("SELECT * FROM mobility_sessions WHERE id=?", sid))


AXES = [re.compile(rf"(^|[^a-z]){a}(_?\(.*\))?$|^(acc|accel|a)_?{a}") for a in "xyz"]


def parse_imu_csv(text: str) -> dict:
    """The SDK's `imu` CSV → readings {t (epoch ms), x, y, z}. First column is ts(ns);
    the docs don't name the other columns, so take x/y/z-named ones, else the next three."""
    rows = list(csv.reader(io.StringIO(text.strip())))
    if len(rows) < 6:
        raise algo.MeasureError("The band recording is empty.")
    head = [h.strip().lower() for h in rows[0]]
    idx = []
    for pat in AXES:
        hit = next((i for i, h in enumerate(head) if i > 0 and pat.search(h)), None)
        idx.append(hit)
    if None in idx or len(set(idx)) < 3:
        idx = [1, 2, 3]
    t, x, y, z = [], [], [], []
    for r in rows[1:]:
        try:
            ts = float(r[0])
            vals = [float(r[i]) for i in idx]
        except (ValueError, IndexError):
            continue
        # ts is documented as nanoseconds; accept µs / ms / s too
        ms = ts / 1e6 if ts > 1e17 else ts / 1e3 if ts > 1e14 else ts if ts > 1e11 else ts * 1e3
        t.append(ms); x.append(vals[0]); y.append(vals[1]); z.append(vals[2])
    if len(t) < 6:
        raise algo.MeasureError("Couldn't read accelerometer columns from the band recording.")
    return {"t": t, "x": x, "y": y, "z": z}


def _slice(r: dict, start: float, end: float) -> Readings:
    keep = [i for i, t in enumerate(r["t"]) if start <= t <= end]
    return Readings(**{k: [r[k][i] for i in keep] for k in ("t", "x", "y", "z")})


class BandUploadIn(BaseModel):
    csv: str = Field(..., max_length=20_000_000)
    stream: Literal["imu"] = "imu"


@router.post("/band-upload/{code}")
def band_upload(code: str, body: BandUploadIn):
    """Called by the phone app (no browser cookie): the upload code is the key, one
    check only, valid 24 h, and only after the website has sent the step times."""
    s = db.q1("SELECT * FROM mobility_sessions WHERE upload_token=?", code.strip().upper())
    if not s or s["status"] not in ("recording", "awaiting_band"):
        raise HTTPException(404, "Unknown or used upload code.")
    if datetime.fromisoformat(s["created_at"]) < utcnow() - timedelta(hours=24):
        raise HTTPException(410, "That upload code has expired. Start a new check.")
    if s["status"] != "awaiting_band":
        raise HTTPException(409, "Finish the exercise on the website first.")
    m = db.jload(s["markers"])
    try:
        rec = parse_imu_csv(body.csv)
        zero_r = _slice(rec, m["zero"]["start"], m["zero"]["end"])
        cal = algo.calibrate(algo.Samples.from_payload(zero_r.model_dump()))
    except algo.MeasureError as e:
        raise HTTPException(422, f"{e} (Does the recording cover the time of the check?)")
    first, last = m["steps"][0]["start"], m["steps"][-1]["end"]
    _store(s["id"], "zero", zero_r)
    _store(s["id"], "exercise", _slice(rec, first, last), m["steps"])
    db.ex("UPDATE mobility_sessions SET zeroed_at=?, calibration=?, upload_token=NULL WHERE id=?",
          iso(utcnow()), db.jdump(cal), s["id"])
    return _complete(s["id"], s["user_id"])


# ------------------------------------------------------------------ progress
@router.get("/progress")
def get_progress(side: Literal["left", "right"], practice: bool = False, user=Depends(current_user)):
    return progress.tracker(user["id"], side, practice)


@router.get("/sessions")
def list_sessions(user=Depends(current_user)):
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
