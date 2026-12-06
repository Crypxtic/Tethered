"""End-to-end tests on the real recording. Run: pytest -q"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app

MAYA, LINDA, SAM, PRIYA = 1, 2, 3, 4
MAYAS, WALK, PRIYAS = 1, 2, 3


def H(uid):
    return {"X-User-Id": str(uid)}


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    import app.config as cfg
    cfg.DB_PATH = tmp_path_factory.mktemp("db") / "test.db"
    db.DB_PATH = cfg.DB_PATH
    client = TestClient(app)
    client.post("/sim/reset")
    # replay through Maya's rough patch and Priya's rough week
    client.post("/sim/advance", json={"to": "2026-12-01 12:00"})
    return client


def test_supporter_gets_prompt_after_real_rough_night(c):
    prompts = c.get("/me/prompts", headers=H(LINDA)).json()
    assert any(p["about_name"] == "Maya" for p in prompts)


def test_circle_never_sees_numbers(c):
    for viewer, circle in [(LINDA, MAYAS), (SAM, MAYAS), (MAYA, PRIYAS), (SAM, PRIYAS)]:
        body = json.dumps(c.get(f"/circles/{circle}", headers=H(viewer)).json()["people"])
        body += json.dumps(c.get(f"/circles/{circle}/feed", headers=H(viewer)).json())
        body += json.dumps(c.get("/me/prompts", headers=H(viewer)).json())
        assert "evidence" not in body
        assert not re.search(r"\d+(\.\d+)?\s*(h\b|bpm|%|steps)", body), body


def test_wearer_sees_own_numbers(c):
    nudges = c.get("/me/nudges", headers=H(MAYA)).json()
    assert any("h last night" in n["text"] for n in nudges)
    dash = c.get("/me/dashboard", headers=H(MAYA)).json()
    assert dash["last_7_days"] and "sleep_min" in dash["last_7_days"][0]


def test_unshared_category_hidden(c):
    # Maya shares sleep and recovery with her care circle, but not stress or activity
    people = c.get(f"/circles/{MAYAS}", headers=H(LINDA)).json()["people"]
    cats = {s["category"] for s in people[0]["signals"]}
    assert cats <= {"sleep", "recovery"}


def test_summary_level_is_vaguer_than_trend(c):
    maya_view = c.get(f"/circles/{MAYAS}", headers=H(LINDA)).json()["people"][0]
    assert all(s["severity"] is None for s in maya_view["signals"])  # summary hides severity
    priya_view = c.get(f"/circles/{PRIYAS}", headers=H(SAM)).json()["people"][0]
    assert any(s["severity"] for s in priya_view["signals"])  # trend shows it


def test_summary_presence_hides_activity_type(c):
    from app.privacy import render_presence
    p = {"status": "active", "label": "Active", "detail": "Out for a walk", "emoji": "🚶"}
    s = render_presence(p, "summary")
    assert s["emoji"] == "⚡" and "detail" not in s
    assert render_presence(p, "trend")["detail"] == "Out for a walk"
    assert render_presence(p, "off") is None


def test_supporters_are_not_tracked_in_care_circle(c):
    people = c.get(f"/circles/{MAYAS}", headers=H(MAYA)).json()["people"]
    assert [p["name"] for p in people] == ["Maya"]


def test_own_card_previews_what_circle_sees(c):
    # Maya shares only activity + presence with Walk buddies; her own card must match
    me = [p for p in c.get(f"/circles/{WALK}", headers=H(MAYA)).json()["people"] if p["name"] == "Maya"][0]
    assert me["preview_of_what_others_see"]
    assert all(s["category"] == "activity" for s in me["signals"])
    assert "overall" not in me


def test_non_member_cannot_see_circle(c):
    assert c.get(f"/circles/{WALK}", headers=H(LINDA)).status_code == 404
    assert c.get(f"/circles/{PRIYAS}", headers=H(LINDA)).status_code == 404


def test_views_are_audited(c):
    c.get(f"/circles/{MAYAS}", headers=H(LINDA))
    log = c.get("/me/audit", headers=H(MAYA)).json()
    assert any(a["viewer"] == "Linda" for a in log)


def test_checkin_flow_and_coordination(c):
    p = [p for p in c.get("/me/prompts", headers=H(SAM)).json() if p["about_name"] == "Priya"][0]
    r = c.post("/checkins", headers=H(SAM), json={"circle_id": PRIYAS, "to_user": PRIYA,
                                                  "body": p["suggestions"][0], "prompt_id": p["id"]})
    assert r.status_code == 201
    # Priya sees it and replies
    inbox = c.get("/me/inbox", headers=H(PRIYA)).json()
    msg = [m for m in inbox if m["kind"] == "checkin"][0]
    assert c.post(f"/messages/{msg['id']}/reply", headers=H(PRIYA), json={"body": "thanks, rough week"}).status_code == 201
    # Maya sees that Sam checked in, but not what he said
    feed = c.get(f"/circles/{PRIYAS}/feed", headers=H(MAYA)).json()
    seen = [f for f in feed if f["type"] == "checked_in"]
    assert seen and "Sam checked in with Priya" in seen[0]["text"]
    assert not any(f.get("body") == p["suggestions"][0] for f in feed)
    # Maya's open prompt about Priya now says someone already reached out
    mp = [x for x in c.get("/me/prompts", headers=H(MAYA)).json() if x["about_name"] == "Priya"]
    assert mp and mp[0]["already_checked_in"]["name"] == "Sam"


def test_pause_hides_everything(c):
    c.post("/me/pause", headers=H(MAYA), json={"hours": 2})
    card = c.get(f"/circles/{MAYAS}", headers=H(LINDA)).json()["people"][0]
    assert card.get("paused") and "signals" not in card and "presence" not in card
    c.post("/me/pause", headers=H(MAYA), json={"hours": 0})
    card = c.get(f"/circles/{MAYAS}", headers=H(LINDA)).json()["people"][0]
    assert not card.get("paused")


def test_ask_reaches_circle_even_with_sharing_off(c):
    c.put(f"/circles/{MAYAS}/sharing", headers=H(MAYA),
          json={"levels": {k: "off" for k in ["overall", "sleep", "recovery", "activity", "stress", "presence"]}})
    r = c.post("/asks", headers=H(MAYA), json={"circle_id": MAYAS, "kind": "call", "note": "long day"})
    assert r.status_code == 201
    prompts = c.get("/me/prompts", headers=H(LINDA)).json()
    assert any("could use a call" in p["text"] for p in prompts)
    card = c.get(f"/circles/{MAYAS}", headers=H(LINDA)).json()["people"][0]
    assert card["signals"] == [] and "overall" not in card


def test_only_focus_can_invite_to_care_circle(c):
    r = c.post(f"/circles/{MAYAS}/members", headers=H(SAM), json={"user_id": PRIYA})
    assert r.status_code == 403
