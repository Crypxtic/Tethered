"""Narrated walkthrough for the pitch: a signal becomes a check-in.

Run: python -m scripts.demo
"""
import os

os.environ.setdefault("CARECIRCLE_DEMO", "1")  # X-User-Id auth + sim clock

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

c = TestClient(app)
H = lambda uid: {"X-User-Id": str(uid)}  # noqa: E731
MAYA, LINDA, SAM, PRIYA = 1, 2, 3, 4


def say(title):
    print(f"\n━━ {title}")


c.post("/sim/reset")
say("Nov 27 → Nov 30, 9am: replaying Maya's real Sensor Bio data")
print(c.post("/sim/advance", json={"to": "2026-11-30 09:30"}).json())

say("What Maya sees (private, numbers included)")
for n in c.get("/me/nudges", headers=H(MAYA)).json():
    print(" •", n["text"])

say("What her mom Linda sees in 'Maya's people' (words only, what Maya chose to share)")
card = c.get("/circles/1", headers=H(LINDA)).json()["people"][0]
print(f" {card.get('presence', {}).get('emoji', '')} {card['name']}: {card.get('overall', {}).get('text')}")
for s in card["signals"]:
    print("   -", s["text"])

say("Linda's prompt")
p = c.get("/me/prompts", headers=H(LINDA)).json()[0]
print(" ", p["text"], "\n   ideas:", p["suggestions"])

say("Linda checks in, Maya replies")
c.post("/checkins", headers=H(LINDA), json={"circle_id": 1, "to_user": MAYA, "body": p["suggestions"][0], "prompt_id": p["id"]})
msg = c.get("/me/inbox", headers=H(MAYA)).json()[0]
print(f"  Linda → Maya: {msg['body']}")
c.post(f"/messages/{msg['id']}/reply", headers=H(MAYA), json={"body": "Rough night, napping today. Thanks mom ❤️"})
print("  Maya → Linda: Rough night, napping today. Thanks mom ❤️")

say("Sam sees that Linda reached out, so the circle doesn't pile on")
for f in c.get("/circles/1/feed", headers=H(SAM)).json():
    if f["type"] == "checked_in":
        print("  ", f["text"])

say("Dec 2, 3:30pm: Priya (simulated rough week) as seen by Maya")
c.post("/sim/advance", json={"to": "2026-12-02 15:30"})
card = c.get("/circles/3", headers=H(MAYA)).json()["people"][0]
print(f"  {card['name']}: {card['overall']['text']}")
for s in card["signals"]:
    print("   -", s["text"])

say("Priya's own nudge to reach out")
for n in c.get("/me/nudges", headers=H(PRIYA)).json():
    if n["kind"] == "reach_out":
        print("  ", n["text"])
        break

say("Maya hits 'I could use a call' (works even with all sharing off)")
c.post("/asks", headers=H(MAYA), json={"circle_id": 1, "kind": "call"})
print("  Linda's prompts:", [x["text"] for x in c.get("/me/prompts", headers=H(LINDA)).json()][:1])

say("Maya's audit log: who looked")
for a in c.get("/me/audit", headers=H(MAYA)).json()[:4]:
    print(f"   {a['at'][:16]}  {a['viewer']} ({a['circle']}): {a['what']}")
