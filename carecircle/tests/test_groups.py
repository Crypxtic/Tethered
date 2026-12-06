"""Groups: invites, status sharing through privacy, nudges, chat, activity log, baseline."""
import json
from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import baseline, db, health
from app import config as cfg
from app.main import app

TODAY = date(2026, 12, 4)


@pytest.fixture
def mk(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "groups.db")
    monkeypatch.setattr(db, "DB_PATH", cfg.DB_PATH)
    db.reset(cfg.DB_PATH)

    def make(name):
        c = TestClient(app)
        r = c.post("/api/auth/signup", json={"name": name, "email": f"{name.lower()}@example.com",
                                             "password": "long enough pw"})
        assert r.status_code == 201
        c.uid = r.json()["id"]
        return c
    return make


def fake_days(sleep_last=(480, 480), steps=9000, hrv_last=80):
    """12 ordinary days, then the last two nights as given."""
    days = [TODAY - timedelta(days=i) for i in range(13, -1, -1)]
    rows = []
    for i, d in enumerate(days):
        tail = i >= len(days) - 2
        rows.append({"date": d, "steps": steps, "sleep_min": sleep_last[i - len(days) + 2] if tail else 470 + i % 3 * 10,
                     "resting_hr": 55, "resting_hrv": hrv_last if i == len(days) - 1 else 80, "bed_hour": 23.5,
                     "sleep_score": 80, "recovery_score": 60, "activity_score": 70, "worn_min": 1200})
    return pd.DataFrame(rows).set_index("date")


@pytest.fixture
def fake_band(monkeypatch):
    """Per-user fake band data; set `fake_band[uid] = DataFrame`."""
    store = {}

    def load(uid):
        if uid not in store:
            return None
        return {"as_of": TODAY, "days": store[uid], "note": None,
                "snapshot": {"sleep": None, "vitals": {}, "device": {"type": "test", "battery": 80,
                                                                     "last_upload": "2026-12-04T08:00:00+00:00"}}}
    monkeypatch.setattr(health, "load", load)

    def link(uid, frame):
        store[uid] = frame
        db.ex("INSERT OR REPLACE INTO band_links (user_id, provider, linked_at) VALUES (?, 'demo', '2026-12-01')", uid)
    return link


def group_with(ana, ben, kind="peer"):
    gid = ana.post("/api/groups", json={"name": "Family", "kind": kind}).json()["id"]
    inv = ana.post(f"/api/groups/{gid}/invites").json()
    # codes are forgiving: lower case and no dash still work
    code = inv["code"].replace("-", "").lower()
    assert ben.get(f"/api/invites/{code}").json()["group"]["name"] == "Family"
    assert ben.post(f"/api/invites/{code}/accept").json()["group_id"] == gid
    return gid, inv


# ------------------------------------------------------------------ invites
def test_create_invite_join(mk):
    ana, ben = mk("Ana"), mk("Ben")
    gid, inv = group_with(ana, ben)
    assert inv["url"].endswith(f"/#/join/{inv['code']}")
    names = {m["name"] for m in ana.get(f"/api/groups/{gid}").json()["members"]}
    assert names == {"Ana", "Ben"}
    # Ana was told; Ben's join is in both logs; the chat shows it
    assert any(n["kind"] == "member_joined" for n in ana.get("/api/notifications").json()["items"])
    assert any(a["kind"] == "group_joined" for a in ben.get("/api/activity").json())
    assert any(m["kind"] == "system" and "Ben joined" in m["body"] for m in ana.get(f"/api/groups/{gid}/messages").json())
    # outsiders can't see the group
    assert mk("Cal").get(f"/api/groups/{gid}").status_code == 404


def test_bad_revoked_and_care_invites(mk):
    ana, ben = mk("Ana"), mk("Ben")
    assert ben.get("/api/invites/ABCD-EFGH").status_code == 404
    gid = ana.post("/api/groups", json={"name": "Ana's corner", "kind": "care"}).json()["id"]
    code = ana.post(f"/api/groups/{gid}/invites").json()["code"]
    ben.post(f"/api/invites/{code}/accept")
    assert ben.post(f"/api/groups/{gid}/invites").status_code == 403  # only the focus person invites
    ana.delete(f"/api/groups/{gid}/invites/{code}")
    assert mk("Cal").post(f"/api/invites/{code}/accept").status_code == 404


def test_leave_group(mk):
    ana, ben = mk("Ana"), mk("Ben")
    gid, _ = group_with(ana, ben)
    ben.delete(f"/api/groups/{gid}/members/me")
    assert ben.get(f"/api/groups/{gid}").status_code == 404
    assert [g["id"] for g in ana.get("/api/groups").json()] == [gid]


# ------------------------------------------------------------------ status, privacy, nudges
def test_status_change_reaches_group_without_numbers(mk, fake_band):
    ana, ben = mk("Ana"), mk("Ben")
    gid, _ = group_with(ana, ben)
    fake_band(ana.uid, fake_days())
    assert ben.get(f"/api/groups/{gid}").status_code == 200
    card = next(m for m in ben.get(f"/api/groups/{gid}").json()["members"] if m["name"] == "Ana")
    assert card["overall"]["state"] == "steady"

    # two short nights and an HRV dip
    fake_band(ana.uid, fake_days(sleep_last=(300, 290), hrv_last=50))
    d = ana.get("/api/dashboard")  # refreshes Ana's status
    assert d.status_code == 200 and d.json()["overall"]["state"] != "steady"

    view = ben.get(f"/api/groups/{gid}").json()
    card = next(m for m in view["members"] if m["name"] == "Ana")
    assert card["overall"]["state"] in ("off", "rough")
    assert card["signals"] == []  # Ana shares only the overall word by default
    body = json.dumps(view) + json.dumps(ben.get("/api/activity").json())
    assert not any(t in body for t in ("evidence", "sleep_min", "hrv", "300", "290"))

    # Ben was nudged to check in, and it's in his log
    assert any(n["title"].startswith("Ana seems") for n in ben.get("/api/notifications").json()["items"])
    assert any(a["kind"] == "member_status" for a in ben.get("/api/activity?kind=status").json())
    # Ana's own log has the full detail
    mine = ana.get("/api/activity?kind=status").json()
    assert mine[0]["detail"]["notes"] and mine[0]["detail"]["baseline"]["sleep_min"]["value"]
    assert len(ana.get("/api/status/history").json()) == 2
    # Ana can see that Ben looked
    assert any(a["kind"] == "viewed" and a["actor"] == "Ben" for a in ana.get("/api/activity?kind=views").json())


def test_trend_sharing_shows_categories(mk, fake_band):
    ana, ben = mk("Ana"), mk("Ben")
    gid, _ = group_with(ana, ben)
    ana.put(f"/api/groups/{gid}/sharing", json={"levels": {"sleep": "trend"}})
    fake_band(ana.uid, fake_days(sleep_last=(300, 290)))
    ana.get("/api/dashboard")
    card = next(m for m in ben.get(f"/api/groups/{gid}").json()["members"] if m["name"] == "Ana")
    assert any(s["category"] == "sleep" for s in card["signals"])
    assert card["nudge_ideas"]


def test_pause_hides_everything(mk, fake_band, monkeypatch):
    monkeypatch.setenv("CARECIRCLE_DEMO", "0")
    ana, ben = mk("Ana"), mk("Ben")
    gid, _ = group_with(ana, ben)
    fake_band(ana.uid, fake_days(sleep_last=(300, 290)))
    ana.get("/api/dashboard")
    assert ana.post("/me/pause", json={"hours": 2}).status_code == 200
    card = next(m for m in ben.get(f"/api/groups/{gid}").json()["members"] if m["name"] == "Ana")
    assert card["paused"] and "overall" not in card


def test_nudge_flow(mk):
    ana, ben, cal = mk("Ana"), mk("Ben"), mk("Cal")
    gid, inv = group_with(ana, ben)
    cal.post(f"/api/invites/{inv['code']}/accept")
    assert ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ben.uid, "body": "hi"}).status_code == 400
    r = ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "Thinking of you"})
    assert r.status_code == 201
    assert ben.post(f"/api/groups/{gid}/nudges", json={"to_user": ana.uid, "body": "again"}).status_code == 429

    assert ana.get("/api/notifications").json()["items"][0]["title"] == "Ben sent you a nudge"
    assert ana.get("/api/activity?kind=nudges").json()[0]["kind"] == "nudge_received"
    assert ben.get("/api/activity?kind=nudges").json()[0]["kind"] == "nudge_sent"
    # Cal sees that Ben nudged Ana, not what it said
    nudge = [m for m in cal.get(f"/api/groups/{gid}/messages").json() if m["kind"] == "nudge"][0]
    assert nudge["body"] is None and nudge["to_name"] == "Ana"
    assert [m for m in ana.get(f"/api/groups/{gid}/messages").json() if m["kind"] == "nudge"][0]["body"] == "Thinking of you"


def test_chat_and_unread(mk):
    ana, ben = mk("Ana"), mk("Ben")
    gid, _ = group_with(ana, ben)
    m1 = ben.post(f"/api/groups/{gid}/messages", json={"body": "Walk Saturday?"}).json()["id"]
    assert next(g for g in ana.get("/api/groups").json())["unread"] == 1
    msgs = ana.get(f"/api/groups/{gid}/messages").json()
    assert msgs[-1]["body"] == "Walk Saturday?" and msgs[-1]["from_name"] == "Ben"
    assert next(g for g in ana.get("/api/groups").json())["unread"] == 0
    assert ana.get(f"/api/groups/{gid}/messages?after={m1}").json() == []
    assert ben.post(f"/api/groups/{gid}/messages", json={"body": ""}).status_code == 422
    n = ana.get("/api/notifications").json()
    assert n["unread"] >= 1
    ana.post("/api/notifications/read", json={})
    assert ana.get("/api/notifications").json()["unread"] == 0


def test_supporter_without_band_can_finish_setup(mk):
    c = mk("Mom")
    assert c.post("/api/onboarding/complete").status_code == 400   # health information is required
    c.put("/api/profile", json={"birth_date": "1965-03-01", "sex": "female", "height_cm": 165, "weight_kg": 70})
    assert c.post("/api/onboarding/complete").json()["onboarded"]


# ------------------------------------------------------------------ baseline
def test_baseline_uses_profile_until_history_builds(mk):
    ana = mk("Ana")
    ana.put("/api/profile", json={"birth_date": "1950-01-01", "sex": "male", "medications": ["Metoprolol 25mg"]})
    b = baseline.compute(ana.uid, TODAY, pd.DataFrame(columns=list(baseline.METRICS)))
    assert b["sleep_min"]["value"] == 450 and b["sleep_min"]["source"] == "profile"   # 65+
    assert b["steps"]["value"] == 6000
    assert b["resting_hr"]["value"] == 57 and "medication" in b["resting_hr"]["why"]
    assert b["resting_hrv"]["source"] == "learning"

    frame = fake_days()
    some = baseline.compute(ana.uid, TODAY, frame.tail(4))  # 3 prior days → blended
    assert some["sleep_min"]["source"] == "blended" and 450 < some["sleep_min"]["value"] < 490
    full = baseline.compute(ana.uid, TODAY, frame)            # 13 prior days → their own
    assert full["sleep_min"]["source"] == "personal" and full["resting_hrv"]["value"] == 80


def test_goals_set_expectations(mk):
    ana = mk("Ana")
    ana.put("/api/profile", json={"goal_sleep_min": 540, "goal_steps": 12000})
    b = baseline.compute(ana.uid, TODAY, pd.DataFrame(columns=list(baseline.METRICS)))
    assert b["sleep_min"]["value"] == 540 and b["steps"]["why"] == "your step goal"


def _days(n, **cols):
    idx = [TODAY - timedelta(days=n - 1 - i) for i in range(n)]
    cols = {m: float("nan") for m in baseline.METRICS} | cols   # real sources always have every column
    return pd.DataFrame({c: v if isinstance(v, list) else [v] * n for c, v in cols.items()}, index=idx)


def test_compute_from_needs_no_stored_user():
    # The demo engine replays a recording with no stored history: same baseline, same rules.
    frame = _days(10, sleep_min=480.0, resting_hr=50.0, resting_hrv=80.0, steps=9000.0, bed_hour=23.0)
    b = baseline.compute_from(frame, TODAY, None)
    assert b["sleep_min"]["value"] == 480 and b["sleep_min"]["source"] == "personal" and b["sleep_min"]["days"] == 9


def test_resting_hr_rise_is_judged_against_their_own_median():
    # A fit person (48 bpm) up 6 bpm: blending with the adult default (66) would hide it.
    frame = _days(6, resting_hr=[48.0, 49.0, 46.0, 48.0, 49.0, 54.0])
    b = baseline.compute_from(frame, TODAY, None)
    assert b["resting_hr"]["source"] == "personal" and b["resting_hr"]["value"] == 48
    sigs = baseline.evaluate(frame, TODAY, b)
    assert [s.kind for s in sigs] == ["recovery_low"] and sigs[0].evidence["resting_hr_rise_bpm"] == 6

    two = frame.tail(3)   # 2 days of their own: blended, so no rise is judged yet
    b2 = baseline.compute_from(two, TODAY, None)
    assert b2["resting_hr"]["source"] == "blended" and baseline.evaluate(two, TODAY, b2) == []


def test_a_normal_swing_for_a_variable_sleeper_is_not_flagged():
    # Same usual (7.5 h) and the same two nights at 6.2 h (83%): a steady sleeper is flagged,
    # someone whose sleep swings ±1.5 h night to night is not.
    steady = _days(10, sleep_min=[450.0, 455.0, 445.0, 450.0, 452.0, 448.0, 450.0, 450.0, 372.0, 372.0])
    swingy = _days(10, sleep_min=[360.0, 540.0, 450.0, 370.0, 530.0, 450.0, 365.0, 535.0, 372.0, 372.0])
    for frame, flagged in ((steady, True), (swingy, False)):
        b = baseline.compute_from(frame, TODAY, None)
        assert b["sleep_min"]["value"] == 450
        kinds = [s.kind for s in baseline.evaluate(frame, TODAY, b)]
        assert ("sleep_low" in kinds) is flagged, (b["sleep_min"], kinds)


def test_bedtime_spread_is_in_hours_not_percent():
    b = baseline.compute_from(_days(10, bed_hour=23.0), TODAY, None)
    assert b["bed_hour"]["spread"] == 0.25   # not 5% of 23:00 (over an hour)


def test_three_short_nights_are_worth_a_check_in():
    frame = _days(10, sleep_min=[480.0] * 7 + [390.0] * 3)   # 81% of usual, 3 nights running
    sigs = baseline.evaluate(frame, TODAY, baseline.compute_from(frame, TODAY, None))
    assert [(s.kind, s.severity) for s in sigs] == [("sleep_low", 2)]


def test_low_wear_only_when_the_source_knows_wear_time():
    frame = _days(10, sleep_min=480.0, worn_min=[900] * 9 + [200])
    sigs = baseline.evaluate(frame, TODAY, baseline.compute_from(frame, TODAY, None))
    assert [s.kind for s in sigs] == ["low_wear"] and sigs[0].category == "presence"
    no_wear = frame.drop(columns="worn_min")   # stored daily_metrics have no wear time
    assert baseline.evaluate(no_wear, TODAY, baseline.compute_from(no_wear, TODAY, None)) == []


def test_history_accumulates(mk, fake_band):
    ana = mk("Ana")
    fake_band(ana.uid, fake_days().tail(5))
    ana.get("/api/dashboard")
    fake_band(ana.uid, fake_days().head(9))  # older days arrive later: both are kept
    d = ana.get("/api/dashboard").json()
    assert d["history_days"] == 14 and len(d["days"]) == 14


def test_resting_hr_and_sleep_expectations_use_body_data():
    from datetime import date
    base = {"birth_date": "1990-01-01", "sex": "male"}
    lean = baseline.profile_expectations({**base, "height_cm": 180, "weight_kg": 72}, date(2026, 6, 1))
    heavy = baseline.profile_expectations({**base, "height_cm": 175, "weight_kg": 100}, date(2026, 6, 1))
    assert heavy["resting_hr"]["value"] > lean["resting_hr"]["value"] and "BMI" in heavy["resting_hr"]["why"]
    teen = baseline.profile_expectations({"birth_date": "2012-01-01"}, date(2026, 6, 1))
    assert teen["sleep_min"]["value"] == 540 and teen["resting_hr"]["value"] > 64
    assert baseline.max_hr({"birth_date": "1986-06-01"}, date(2026, 6, 1)) == 180


def test_websocket_pushes_new_messages_to_members_only(mk):
    from starlette.websockets import WebSocketDisconnect
    ana, bo, eve = mk("Ana"), mk("Bo"), mk("Eve")
    gid = ana.post("/api/groups", json={"name": "Crew", "kind": "peer"}).json()["id"]
    code = ana.post(f"/api/groups/{gid}/invites").json()["code"]
    assert bo.post(f"/api/invites/{code}/accept").json()["group_id"] == gid
    with bo.websocket_connect(f"/api/groups/{gid}/ws") as ws:
        ws.receive_json()                                   # history on connect (the system messages)
        ana.post(f"/api/groups/{gid}/messages", json={"body": "hello live"})
        got = ws.receive_json()
        assert got["type"] == "messages" and got["messages"][-1]["body"] == "hello live"
    try:                                                    # outsiders are refused
        with eve.websocket_connect(f"/api/groups/{gid}/ws"):
            raise AssertionError("outsider connected")
    except WebSocketDisconnect as e:
        assert e.code == 4401
