"""Reset the database and set up the demo cast.

  Maya   wears the band: the real Sensor Bio recording
  Linda  Maya's mom: supporter, no band
  Sam    Maya's friend: wears a band (simulated from the recording)
  Priya  friend of both: wears a band, simulated to have a rough week from Nov 30

  "Maya's people"    care circle around Maya     (Linda, Sam)
  "Walk buddies"     buddy circle                (Maya, Sam)
  "Priya's corner"   care circle around Priya    (Maya, Sam)

The clock starts on Nov 27 at 08:00, so there are a few days of baseline first.
Run: python -m scripts.seed_demo
"""
from __future__ import annotations

import pandas as pd

from app import db, engine
from app.config import TZ

START = "2026-11-27 08:00"


def seed() -> dict:
    db.reset()
    users = {
        "Maya": {"kind": "real"},
        "Linda": None,
        "Sam": {"kind": "synthetic", "seed": 5, "steps_scale": 1.15, "hr_shift": -3},
        "Priya": {"kind": "synthetic", "seed": 3, "steps_scale": 0.85, "hr_shift": 4, "rough_from": "2026-11-30"},
    }
    ids = {name: db.ex("INSERT INTO users (name, data_source) VALUES (?,?)", name, db.jdump(spec) if spec else None)
           for name, spec in users.items()}

    def circle(name, kind, creator, members, focus=None):
        cid = db.ex("INSERT INTO circles (name, kind, focus_user, created_by) VALUES (?,?,?,?)",
                    name, kind, ids[focus] if focus else None, ids[creator])
        for m in members:
            role = "focus" if focus == m else ("supporter" if kind == "care" else "peer")
            db.ex("INSERT INTO memberships VALUES (?,?,?)", cid, ids[m], role)
        return cid

    def share(user, cid, **levels):
        for cat, lvl in levels.items():
            db.ex("INSERT INTO share_settings VALUES (?,?,?,?)", ids[user], cid, cat, lvl)

    mayas = circle("Maya's people", "care", "Maya", ["Maya", "Linda", "Sam"], focus="Maya")
    share("Maya", mayas, overall="trend", sleep="summary", recovery="summary", presence="summary")  # stress: off

    walk = circle("Walk buddies", "buddy", "Maya", ["Maya", "Sam"])
    share("Maya", walk, activity="trend", presence="trend")
    share("Sam", walk, activity="trend", presence="trend")

    priyas = circle("Priya's corner", "care", "Priya", ["Priya", "Maya", "Sam"], focus="Priya")
    share("Priya", priyas, overall="trend", sleep="trend", recovery="trend", stress="trend", presence="summary")

    db.ex("INSERT INTO sim_state (key, value) VALUES ('now', ?)", str(pd.Timestamp(START, tz=TZ)))
    return {"users": ids, "circles": {"Maya's people": mayas, "Walk buddies": walk, "Priya's corner": priyas},
            "now": str(engine.now())}


if __name__ == "__main__":
    print(seed())
