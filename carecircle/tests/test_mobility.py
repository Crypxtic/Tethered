"""Shoulder mobility: zeroing, angles from accelerometer readings, spherical coordinates, norms."""
import math

import pytest
from fastapi.testclient import TestClient

from app import config as cfg
from app import db
from app import mobility_algo as algo
from app.main import app

WANT = {"flexion": 172, "extension": 41, "abduction": 150, "external_rotation": 88, "internal_rotation": 40}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "m.db")
    monkeypatch.setattr(db, "DB_PATH", cfg.DB_PATH)
    db.reset(cfg.DB_PATH)
    c = TestClient(app)
    c.post("/api/auth/signup", json={"name": "Ana", "email": "ana@example.com", "password": "long enough pw"})
    c.put("/api/profile", json={"height_cm": 175})
    return c


def run_algo(angles, **kw):
    zero, cap, steps = algo.simulate(angles, **kw)
    cal = algo.calibrate(algo.Samples.from_payload(zero))
    s = algo.Samples.from_payload(cap)
    res = [algo.measure(st["movement"], s.between(st["start"] / 1000, st["end"] / 1000),
                        cal["reference"], cal["gravity"], 175) for st in steps]
    return {r["movement"]: r for r in algo.orient(res)}


def test_angles_recovered_within_a_few_degrees():
    for seed in (1, 2, 3):
        got = run_algo(WANT, seed=seed, noise=0.02)
        for mv, a in WANT.items():
            assert abs(got[mv]["angle"] - a) < 3, (mv, got[mv]["angle"])


def test_slow_smooth_movements():
    """Moving slowly looks "still" to an accelerometer; the hold must still be found."""
    got = run_algo(WANT, shake=0.0, noise=0.005)
    for mv, a in WANT.items():
        assert abs(got[mv]["angle"] - a) < 3, (mv, got[mv]["angle"])
        assert got[mv]["held_s"] < 4


def test_spherical_coordinates_and_positions():
    got = run_algo(WANT)
    arm = 175 * (algo.UPPER_ARM + algo.FOREARM)
    f = got["flexion"]
    assert f["spherical"]["r_cm"] == pytest.approx(arm, abs=0.2)
    assert f["spherical"]["polar_deg"] == pytest.approx(180 - f["angle"], abs=0.2)     # θ from straight up
    assert f["spherical"]["azimuth_deg"] == 0                                          # forward defines 0°
    # back reach points backward, side raise sideways
    assert abs(abs(got["extension"]["spherical"]["azimuth_deg"]) - 180) < 5
    assert abs(abs(got["abduction"]["spherical"]["azimuth_deg"]) - 90) < 5
    # x, y, z agree with the spherical form
    p, sp = got["abduction"]["position_cm"], got["abduction"]["spherical"]
    th, ph = math.radians(sp["polar_deg"]), math.radians(sp["azimuth_deg"])
    assert p["z"] == pytest.approx(sp["r_cm"] * math.cos(th), abs=0.3)
    assert p["y"] == pytest.approx(sp["r_cm"] * math.sin(th) * math.sin(ph), abs=0.3)
    # rotations, lying down: forearm from the elbow, starting straight up; θ is the rotation itself,
    # toward the head is φ = 0°, toward the legs φ = 180°
    er, ir = got["external_rotation"], got["internal_rotation"]
    assert er["spherical"]["r_cm"] == pytest.approx(175 * algo.FOREARM, abs=0.2)
    assert er["spherical"]["polar_deg"] == pytest.approx(er["angle"], abs=0.2) and er["spherical"]["azimuth_deg"] == 0
    assert ir["spherical"]["polar_deg"] == pytest.approx(ir["angle"], abs=0.2) and abs(ir["spherical"]["azimuth_deg"]) == 180
    assert er["position_cm"]["x"] > 20 and ir["position_cm"]["x"] > -25 and ir["position_cm"]["x"] < -10


def test_compared_with_normal_ranges():
    got = run_algo(WANT)
    assert got["flexion"]["status"] == "normal"                     # 172 ≥ 160
    assert got["external_rotation"]["status"] == "normal"           # 88 ≥ 80
    assert got["abduction"]["status"] == "slightly_under"           # 150: under 160, over 120
    assert got["internal_rotation"]["status"] == "under"            # 40 < 0.75 × 60
    assert algo.summarise(list(got.values()))["status"] == "under"
    healthy = run_algo({k: v["typical"] - 5 for k, v in algo.NORMS.items()})
    assert algo.summarise(list(healthy.values()))["status"] == "normal"


def test_wrist_twist_does_not_change_the_angle():
    zero, cap, steps = algo.simulate({"flexion": 120})
    cal = algo.calibrate(algo.Samples.from_payload(zero))
    s = algo.Samples.from_payload(cap)
    twist = algo._rot(algo.np.array(cal["reference"]), 40)          # spin about the arm's own axis
    s.a = s.a @ twist.T
    st = steps[0]
    r = algo.measure("flexion", s.between(st["start"] / 1000, st["end"] / 1000), cal["reference"], cal["gravity"])
    assert abs(r["angle"] - 120) < 2


def test_zeroing_needs_stillness():
    zero, _, _ = algo.simulate({"flexion": 90})
    zero["x"] = [v + (5 if i % 7 == 0 else 0) for i, v in enumerate(zero["x"])]   # shaking
    with pytest.raises(algo.MeasureError):
        algo.calibrate(algo.Samples.from_payload(zero))


def test_api_flow(client):
    assert client.post("/api/mobility/sessions", json={"side": "right", "source": "band"}).status_code == 501
    s = client.post("/api/mobility/sessions", json={"side": "right", "source": "practice"}).json()
    assert [p["movement"] for p in s["protocol"]] == ["internal_rotation", "external_rotation"]
    assert {p["pose"] for p in s["protocol"]} == {"supine"} and "Lie on your back" in s["exercise"]["start"]
    zero, cap, steps = algo.simulate(WANT)
    assert client.post(f"/api/mobility/sessions/{s['id']}/readings",
                       json={"readings": cap, "steps": steps}).status_code == 409     # not zeroed yet
    z = client.post(f"/api/mobility/sessions/{s['id']}/zero", json=zero).json()
    assert z["status"] == "zeroed" and len(z["calibration"]["raw_mean"]) == 3          # stored readings
    done = client.post(f"/api/mobility/sessions/{s['id']}/readings", json={"readings": cap, "steps": steps}).json()
    assert done["status"] == "done" and done["summary"]["height_known"]
    got = {r["movement"]: r for r in done["results"]}
    assert abs(got["flexion"]["angle"] - 172) < 3
    assert db.q1("SELECT COUNT(*) n FROM mobility_readings WHERE session_id=?", s["id"])["n"] == 2
    assert [h["id"] for h in client.get("/api/mobility/sessions").json()] == [s["id"]]
    acts = client.get("/api/activity").json()
    assert any(a["kind"] == "mobility" for a in (acts["items"] if isinstance(acts, dict) else acts))


def test_movement_that_was_never_held(client):
    s = client.post("/api/mobility/sessions", json={"side": "left", "source": "phone"}).json()
    zero, cap, steps = algo.simulate({"flexion": 150})
    client.post(f"/api/mobility/sessions/{s['id']}/zero", json=zero)
    steps[0]["end"] = steps[0]["start"] + 1500                        # cut off before the hold
    out = client.post(f"/api/mobility/sessions/{s['id']}/readings", json={"readings": cap, "steps": steps}).json()
    assert out["status"] == "failed" and "error" in out["results"][0]


def test_sessions_are_private(client):
    s = client.post("/api/mobility/sessions", json={"side": "left", "source": "phone"}).json()
    other = TestClient(app)
    other.post("/api/auth/signup", json={"name": "Ben", "email": "ben@example.com", "password": "long enough pw"})
    assert other.get(f"/api/mobility/sessions/{s['id']}").status_code == 404


# ------------------------------------------------------------------ progress, sharing, band recordings
def check(c, angles, side="right", source="phone", seed=1):
    s = c.post("/api/mobility/sessions", json={"side": side, "source": source}).json()
    zero, cap, steps = algo.simulate(angles, seed=seed)
    c.post(f"/api/mobility/sessions/{s['id']}/zero", json=zero)
    return c.post(f"/api/mobility/sessions/{s['id']}/readings", json={"readings": cap, "steps": steps}).json()


STIFF = {"flexion": 120, "extension": 35, "abduction": 110, "external_rotation": 50, "internal_rotation": 40}
BETTER = {"flexion": 150, "extension": 45, "abduction": 140, "external_rotation": 70, "internal_rotation": 55}


def test_progress_between_checks(client):
    first = check(client, STIFF)
    assert "first check" in first["summary"]["progress"]["text"]
    second = check(client, BETTER, seed=2)
    p = second["summary"]["progress"]
    assert p["since_previous"]["verdict"] == "improving" and p["since_previous"]["score_change"] > 10
    assert p["since_previous"]["moves"]["flexion"]["verdict"] == "improving"
    third = check(client, {k: v + 2 for k, v in BETTER.items()}, seed=3)      # within sensor noise
    p = third["summary"]["progress"]
    assert p["since_previous"]["verdict"] == "steady" and p["since_first"]["verdict"] == "improving"
    assert "Since your first: improving" in p["text"]

    # practice runs are tracked apart and never move the real tracker
    check(client, {k: 170 for k in STIFF}, source="practice")
    t = client.get("/api/mobility/progress", params={"side": "right"}).json()
    want = [algo_score(a) for a in (STIFF, BETTER, {k: v + 2 for k, v in BETTER.items()})]
    assert len(t["series"]) == 3 and all(abs(x["score"] - w) < 1.5 for x, w in zip(t["series"], want))
    assert client.get("/api/mobility/progress", params={"side": "left"}).json()["series"] == []


def algo_score(angles):
    rot = {m: a for m, a in angles.items() if m in ("internal_rotation", "external_rotation")}   # only rotations score
    return 100 * sum(min(a / algo.NORMS[m]["typical"], 1) for m, a in rot.items()) / len(rot)


def friend_in_group(client):
    from app import db as _db
    gid = client.post("/api/groups", json={"name": "Rehab crew", "kind": "peer"}).json()["id"]
    code = client.post(f"/api/groups/{gid}/invites").json()["code"]
    ben = TestClient(app)
    ben.post("/api/auth/signup", json={"name": "Ben", "email": "ben@example.com", "password": "long enough pw"})
    ben.post(f"/api/invites/{code}/accept")
    ana_id = client.get("/api/me").json()["id"]
    return gid, ben, ana_id


def card(c, gid, uid):
    return next(m for m in c.get(f"/api/groups/{gid}").json()["members"] if m["user_id"] == uid)


def test_recovery_is_private_until_shared(client):
    gid, ben, ana = friend_in_group(client)
    check(client, STIFF)
    check(client, BETTER, seed=2)
    assert "mobility" not in card(ben, gid, ana)
    assert not [n for n in ben.get("/api/notifications").json()["items"] if n["kind"].startswith("member_mobility")]


def test_shared_recovery_and_friend_notifications(client):
    gid, ben, ana = friend_in_group(client)
    client.put(f"/api/groups/{gid}/sharing", json={"levels": {"mobility": "summary"}})
    check(client, STIFF)
    check(client, BETTER, seed=2)
    mob = card(ben, gid, ana)["mobility"]["sides"][0]
    assert mob["text"] == "Working on their right shoulder · improving"
    assert "score" not in mob and "detail" not in mob                  # summary: words only
    notes = [n for n in ben.get("/api/notifications").json()["items"] if n["kind"].startswith("member_mobility")]
    assert len(notes) == 1 and "right shoulder check" in notes[0]["title"]   # second check within 12 h: no repeat

    client.put(f"/api/groups/{gid}/sharing", json={"levels": {"mobility": "trend"}})
    mob = card(ben, gid, ana)["mobility"]["sides"][0]
    assert mob["score"] > 60 and "up from" in mob["detail"] and len(mob["series"]) == 2
    # practice runs are never shared
    check(client, {k: 170 for k in STIFF}, side="left", source="practice")
    assert [s["side"] for s in card(ben, gid, ana)["mobility"]["sides"]] == ["right"]


def imu_csv(readings, t0_ms, cols=("ts(ns)", "acc_x", "acc_y", "acc_z")):
    lines = [",".join(cols)]
    for t, x, y, z in zip(readings["t"], readings["x"], readings["y"], readings["z"]):
        lines.append(f"{int((t0_ms + t) * 1_000_000)},{x},{y},{z}")
    return "\n".join(lines)


def test_band_recording_uploaded_after(client, monkeypatch):
    monkeypatch.setattr(cfg, "BAND_MOBILITY", True)
    s = client.post("/api/mobility/sessions", json={"side": "right", "source": "band"}).json()
    code = s["upload_code"]
    assert s["status"] == "recording" and code
    zero, cap, steps = algo.simulate(BETTER)
    t0 = 1_765_000_000_000                       # epoch ms when the website started
    rec = {k: zero[k] + cap[k] for k in "txyz"}  # the band records the whole time
    anon = TestClient(app)                       # the phone app: no browser cookie
    assert anon.post(f"/api/mobility/band-upload/{code}", json={"csv": imu_csv(rec, t0)}).status_code == 409  # no times yet
    client.post(f"/api/mobility/sessions/{s['id']}/markers", json={
        "zero": {"start": t0 + zero["t"][0], "end": t0 + zero["t"][-1]},
        "steps": [{**st, "start": t0 + st["start"], "end": t0 + st["end"]} for st in steps]})
    done = anon.post(f"/api/mobility/band-upload/{code.lower()}", json={"csv": imu_csv(rec, t0)}).json()
    assert done["status"] == "done"
    got = {r["movement"]: r["angle"] for r in done["results"]}
    assert all(abs(got[m] - a) < 3 for m, a in BETTER.items())
    assert anon.post(f"/api/mobility/band-upload/{code}", json={"csv": imu_csv(rec, t0)}).status_code == 404  # one use


def test_band_option_off_by_default(client):
    assert client.post("/api/mobility/sessions", json={"side": "right", "source": "band"}).status_code == 501


# ------------------------------------------------------------------ the lying rotation routine
LYING = {"internal_rotation": 55, "external_rotation": 85}


def test_lying_rotation_routine(client):
    s = client.post("/api/mobility/sessions", json={"side": "right", "source": "phone"}).json()
    zero, cap, steps = algo.simulate(LYING)               # zero in the start pose: forearm up
    assert abs(zero["x"][0] + 9.81) < 1                    # gravity toward the elbow
    assert client.post(f"/api/mobility/sessions/{s['id']}/zero", json=zero).status_code == 200
    done = client.post(f"/api/mobility/sessions/{s['id']}/readings", json={"readings": cap, "steps": steps}).json()
    got = {r["movement"]: r for r in done["results"]}
    assert abs(got["internal_rotation"]["angle"] - 55) < 3 and abs(got["external_rotation"]["angle"] - 85) < 3
    assert got["internal_rotation"]["status"] == "slightly_under" and got["external_rotation"]["status"] == "normal"
    assert got["internal_rotation"]["label"] == "Rotation toward your legs (internal)"
    # the score only counts the two rotations: (55/70 + 85/90) / 2
    assert done["summary"]["progress"]["score"] == pytest.approx(100 * (55 / 70 + 85 / 90) / 2, abs=3)


def test_lying_rotation_ignores_a_wrist_twist():
    zero, cap, steps = algo.simulate({"internal_rotation": 60})
    s = algo.Samples.from_payload(cap)
    s.a = s.a @ algo._rot(algo.np.array([-1.0, 0, 0]), 35).T      # twist about the forearm
    st = steps[0]
    r = algo.measure("internal_rotation", s.between(st["start"] / 1000, st["end"] / 1000), [0, 0, 1], None)
    assert abs(r["angle"] - 60) < 3


# ------------------------------------------------------------------ buzzes for the band
def test_buzzes_wait_for_the_phone_app(client):
    from app import band_haptics
    r = client.post("/api/band/buzz", json={"pattern": "hold_done"}).json()
    assert r["band"] is False                                         # no app has checked in yet
    assert client.post("/api/band/buzz", json={"pattern": "wiggle"}).status_code == 422
    got = client.get("/api/band/commands").json()["commands"]         # the app collects it...
    assert [c["pattern"] for c in got] == ["hold_done"] and got[0]["vibrate_ms"] == [300]
    assert got[0]["band"] == {"pulse": False, "seconds": 1}
    assert client.get("/api/band/commands").json()["commands"] == []  # ...once
    assert client.post("/api/band/buzz", json={"pattern": "complete"}).json()["band"] is True
    assert client.get("/api/mobility/protocol").json()["band_haptics"] is True
    # a buzz nobody collected in time is dropped: too late is worse than none
    uid = db.q1("SELECT id FROM users")["id"]
    later = band_haptics.utcnow() + band_haptics.timedelta(seconds=band_haptics.EXPIRE_S + 1)
    assert band_haptics.take(uid, later) == []
    # and they're per person
    other = TestClient(app)
    other.post("/api/auth/signup", json={"name": "Bo", "email": "bo@example.com", "password": "long enough pw"})
    client.post("/api/band/buzz", json={"pattern": "zeroed"})
    assert other.get("/api/band/commands").json()["commands"] == []


def test_app_polls_fast_only_while_a_check_runs(client):
    from app import band_haptics
    uid = db.q1("SELECT id FROM users")["id"]
    assert client.get("/api/band/commands").json()["poll_ms"] == band_haptics.POLL_IDLE_MS
    sid = client.post("/api/mobility/sessions", json={"side": "right", "source": "phone"}).json()["id"]
    assert client.get("/api/band/commands").json()["poll_ms"] == band_haptics.POLL_BUSY_MS
    later = band_haptics.utcnow() + band_haptics.timedelta(seconds=band_haptics.BUSY_S + 60)
    assert band_haptics.poll_ms(uid, later) == band_haptics.POLL_IDLE_MS      # an abandoned check stops counting
    db.ex("UPDATE mobility_sessions SET status='done' WHERE id=?", sid)
    assert band_haptics.poll_ms(uid) == band_haptics.POLL_IDLE_MS
    client.post("/api/band/buzz", json={"pattern": "zeroed"})                  # someone asked for a buzz
    assert band_haptics.poll_ms(uid) == band_haptics.POLL_BUSY_MS
