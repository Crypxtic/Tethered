"""Add a cast of fake people to the website, for demos.

Everyone signs up, links a demo band (or none), fills in their health information and joins
groups through the real API, so what you see is exactly what real use produces. People
with a band replay the recorded Sensor Bio week; all but Maya are synthetic variations of it
(their own rhythm, step counts, heart rate and sleep), and Priya has a rough stretch from
Nov 30, so her groups have something to notice.

  Maya Chen      band (the real recording)
  Linda Chen     Maya's mom, no band
  Sam Ortiz      band, more active
  Priya Nair     band, rough week from Nov 30
  Jordan Lee     band, short sleeper
  Walter Brooks  band, 78, slower days
  Dana Brooks    Walter's daughter, no band

  Maya's people   care group around Maya    (Linda, Sam)
  Walk buddies    peer group                (Maya, Sam, Jordan)
  Priya's corner  care group around Priya   (Maya, Sam, Jordan)
  Dad's check-ins care group around Walter  (Dana, Linda)

Everyone's password is the same (PASSWORD below); emails are <first name>@example.com.
Existing accounts are left alone.

Run:  python -m scripts.seed_web_demo           # add the cast (skips if already there)
      python -m scripts.seed_web_demo --reset   # remove the cast first, then add it again
"""
from __future__ import annotations

import sys

from fastapi.testclient import TestClient

from app import db
from app.main import app

PASSWORD = "tethered-demo"
DOMAIN = "example.com"

# name -> (band data source or None, health profile)
PEOPLE: dict[str, tuple[dict | None, dict]] = {
    "Maya Chen": ({"kind": "real"}, {
        "birth_date": "1994-04-12", "sex": "female", "height_cm": 165, "weight_kg": 58,
        "conditions": ["Mild asthma"], "medications": ["Albuterol inhaler (as needed)"],
        "emergency_name": "Linda Chen", "emergency_phone": "+1 512 555 0142", "goal_steps": 9000, "goal_sleep_min": 480}),
    "Linda Chen": (None, {
        "birth_date": "1963-09-30", "sex": "female", "height_cm": 160, "weight_kg": 64,
        "conditions": ["High blood pressure"], "medications": ["Lisinopril 10 mg"],
        "emergency_name": "Maya Chen", "emergency_phone": "+1 512 555 0177"}),
    "Sam Ortiz": ({"kind": "synthetic", "seed": 4, "steps_scale": 1.25, "hr_shift": -4, "sleep_scale": 0.95}, {
        "birth_date": "1992-01-22", "sex": "male", "height_cm": 180, "weight_kg": 76,
        "emergency_name": "Rosa Ortiz", "emergency_phone": "+1 512 555 0110", "goal_steps": 12000}),
    "Priya Nair": ({"kind": "synthetic", "seed": 3, "steps_scale": 0.85, "hr_shift": 4, "rough_from": "2026-11-30"}, {
        "birth_date": "1995-06-03", "sex": "female", "height_cm": 158, "weight_kg": 55,
        "conditions": ["Migraines"], "allergies": ["Penicillin"],
        "emergency_name": "Arjun Nair", "emergency_phone": "+1 512 555 0163", "goal_sleep_min": 450}),
    "Jordan Lee": ({"kind": "synthetic", "seed": 9, "steps_scale": 1.0, "hr_shift": 2, "sleep_scale": 0.85}, {
        "birth_date": "1998-11-14", "sex": "prefer_not", "height_cm": 172, "weight_kg": 68,
        "emergency_name": "Chris Lee", "emergency_phone": "+1 512 555 0129"}),
    "Walter Brooks": ({"kind": "synthetic", "seed": 11, "steps_scale": 0.5, "hr_shift": 7, "sleep_scale": 1.05}, {
        "birth_date": "1948-02-08", "sex": "male", "height_cm": 175, "weight_kg": 81,
        "conditions": ["Type 2 diabetes", "Osteoarthritis (knees)"], "medications": ["Metformin 500 mg", "Atorvastatin 20 mg"],
        "emergency_name": "Dana Brooks", "emergency_phone": "+1 512 555 0188", "goal_steps": 4000}),
    "Dana Brooks": (None, {
        "birth_date": "1976-07-19", "sex": "female", "height_cm": 168, "weight_kg": 70,
        "emergency_name": "Walter Brooks", "emergency_phone": "+1 512 555 0190"}),
}

# (name, kind, owner, members, sharing for each person who wears a band, chat)
GROUPS = [
    ("Maya's people", "care", "Maya Chen", ["Linda Chen", "Sam Ortiz"],
     {"Maya Chen": {"overall": "trend", "sleep": "summary", "recovery": "summary", "activity": "summary", "presence": "summary"}},
     [("Linda Chen", "Morning sweetheart! Did you sleep ok? 💛"),
      ("Maya Chen", "Pretty good! Up early for a run actually"),
      ("Sam Ortiz", "Show-off 😄 Coffee Saturday?"),
      ("Maya Chen", "Yes! 10am at the usual place?"),
      ("Linda Chen", "Have fun you two. Call me Sunday?")]),
    ("Walk buddies", "peer", "Sam Ortiz", ["Maya Chen", "Jordan Lee"],
     {p: {"activity": "trend", "presence": "trend", "sleep": "summary"} for p in ("Sam Ortiz", "Maya Chen", "Jordan Lee")},
     [("Sam Ortiz", "Lady Bird Lake loop after work? 6:15 at the boathouse"),
      ("Jordan Lee", "I'm in. Need the steps, today has been all meetings"),
      ("Maya Chen", "Count me in 🙋‍♀️"),
      ("Sam Ortiz", "Nice, 3 of us. Bring water, it's warm")]),
    ("Priya's corner", "care", "Priya Nair", ["Maya Chen", "Sam Ortiz", "Jordan Lee"],
     {"Priya Nair": {"overall": "trend", "sleep": "trend", "recovery": "trend", "stress": "summary", "presence": "summary"}},
     [("Priya Nair", "Made this so you all can keep an eye on me during finals 🙃"),
      ("Maya Chen", "Love that. We've got you"),
      ("Priya Nair", "Honestly sleeping terribly this week"),
      ("Jordan Lee", "Want to study together tomorrow? Library, snacks on me"),
      ("Priya Nair", "That would actually help a lot. Thank you ❤️")]),
    ("Dad's check-ins", "care", "Walter Brooks", ["Dana Brooks", "Linda Chen"],
     {"Walter Brooks": {"overall": "trend", "activity": "trend", "sleep": "summary", "presence": "summary"}},
     [("Dana Brooks", "Hi Dad, how was physio today?"),
      ("Walter Brooks", "Knees are grumbling but I did all the exercises"),
      ("Linda Chen", "Proud of you Walt! Still on for cards Thursday?"),
      ("Walter Brooks", "Wouldn't miss it. Bring your A game")]),
]

# (from, to, group, text)
NUDGES = [("Sam Ortiz", "Priya Nair", "Priya's corner", "Thinking of you. Want to grab a quick walk between study sessions?")]


def email(name: str) -> str:
    return f"{name.split()[0].lower()}@{DOMAIN}"


def remove_cast() -> None:
    """Delete the demo people and every group only they belong to."""
    ids = [r["user_id"] for r in db.q(
        f"SELECT user_id FROM accounts WHERE email IN ({','.join('?' * len(PEOPLE))})", *map(email, PEOPLE))]
    if not ids:
        return
    marks = ",".join("?" * len(ids))
    groups = [r["id"] for r in db.q(f"""SELECT c.id FROM circles c WHERE c.created_by IN ({marks}) AND NOT EXISTS
                 (SELECT 1 FROM memberships m WHERE m.circle_id=c.id AND m.user_id NOT IN ({marks}))""", *ids, *ids)]
    conn = db.connect()
    conn.execute("PRAGMA foreign_keys=OFF")   # rows go in an order the schema can't always follow
    try:
        with db.tx() as c:
            _remove(c, ids, groups, marks)
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _remove(c, ids: list[int], groups: list[int], marks: str) -> None:
    for table, col in [("memberships", "circle_id"), ("share_settings", "circle_id"), ("circle_invites", "circle_id"),
                       ("group_messages", "circle_id"), ("group_reads", "circle_id"), ("circle_meta", "circle_id"),
                       ("prompts", "circle_id"), ("messages", "circle_id"), ("audit_log", "circle_id")]:
        if col in {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}:
            c.executemany(f"DELETE FROM {table} WHERE {col}=?", [(g,) for g in groups])
    c.executemany("DELETE FROM circles WHERE id=?", [(g,) for g in groups])
    for table, col in db_user_refs(c):
        c.execute(f"DELETE FROM {table} WHERE {col} IN ({marks})", ids)
    c.execute(f"DELETE FROM users WHERE id IN ({marks})", ids)


def db_user_refs(c) -> list[tuple[str, str]]:
    """Every (table, column) that points at users.id, found from the schema."""
    refs = []
    for (table,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='users'").fetchall():
        for fk in c.execute(f"PRAGMA foreign_key_list({table})").fetchall():
            if fk[2] == "users":
                refs.append((table, fk[3]))
    # tables that name a user without a foreign key
    for table, col in (("group_messages", "from_user"), ("group_messages", "to_user"), ("activity", "user_id"),
                       ("activity", "actor"), ("notifications", "user_id")):
        cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
        if col in cols and (table, col) not in refs:
            refs.append((table, col))
    return refs


def seed() -> dict:
    db.connect()
    if "--reset" in sys.argv:
        remove_cast()
    elif db.q1("SELECT 1 FROM accounts WHERE email=?", email("Maya Chen")):
        print("The demo cast is already there. Run with --reset to rebuild it.")
        return {}

    try:
        return _add_cast()
    except Exception:
        remove_cast()   # don't leave half a cast behind: it would block the next run
        raise


def _add_cast() -> dict:
    clients: dict[str, TestClient] = {}
    ids: dict[str, int] = {}
    for name, (source, profile) in PEOPLE.items():
        c = TestClient(app, base_url="https://localhost")  # https: the session cookie may be Secure-only
        r = c.post("/api/auth/signup", json={"name": name, "email": email(name), "password": PASSWORD})
        r.raise_for_status()
        ids[name] = r.json()["id"]
        if source:
            c.post("/api/band/demo", json={}).raise_for_status()
            if source["kind"] == "synthetic":
                db.ex("UPDATE users SET data_source=? WHERE id=?", db.jdump(source), ids[name])
        c.put("/api/profile", json=profile).raise_for_status()
        c.post("/api/onboarding/complete").raise_for_status()
        clients[name] = c

    group_ids = {}
    for gname, kind, owner, members, sharing, chat in GROUPS:
        gid = clients[owner].post("/api/groups", json={"name": gname, "kind": kind}).json()["id"]
        group_ids[gname] = gid
        code = clients[owner].post(f"/api/groups/{gid}/invites").json()["code"]
        for m in members:
            clients[m].post(f"/api/invites/{code}/accept").raise_for_status()
        for person, levels in sharing.items():
            clients[person].put(f"/api/groups/{gid}/sharing", json={"levels": levels}).raise_for_status()
        for who, text in chat:
            clients[who].post(f"/api/groups/{gid}/messages", json={"body": text}).raise_for_status()
        # load each band wearer's status once so group pages have it straight away
        for m in [owner, *members]:
            if PEOPLE[m][0]:
                clients[m].get("/api/dashboard")

    for frm, to, gname, text in NUDGES:
        clients[frm].post(f"/api/groups/{group_ids[gname]}/nudges",
                          json={"to_user": ids[to], "body": text}).raise_for_status()

    return {"people": {n: email(n) for n in PEOPLE}, "password": PASSWORD, "groups": group_ids}


if __name__ == "__main__":
    out = seed()
    if out:
        print(f"Demo cast added. Password for everyone: {out['password']}")
        for n, e in out["people"].items():
            print(f"  {n:<14} {e}")
