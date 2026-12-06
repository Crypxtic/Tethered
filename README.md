# Tethered

**Stay close to the people you care about, without watching them.**

Tethered turns data from a [Sensor Bio](https://sensorbio.com) wearable band into a few gentle signals the
wearer controls. The band notices when someone has a rough stretch: short sleep, a run-down body, days of
barely moving. The wearer hears about it first. Then the small group of people they chose (family, a
partner, close friends, a care team) get a quiet nudge to check in.

It works like a group chat, not a social network: no feeds, followers, likes or leaderboards. Friends never
see numbers unless the wearer chooses to share them.

---

## The idea

Wearables collect a lot about how a person is doing, but that data stays on one person's phone. Meanwhile
the people who would help often only find out something is wrong much later.

Tethered sits in between:

1. **It compares you with yourself.** "Normal" is the median of your own last 28 days, not a population
   average. So a night owl isn't flagged for late nights, and a short night only counts if it's short
   *for you*. In your first week, your health information (age, goals, medications) fills the gaps, and
   your own data takes over as it builds up. Resting heart rate and HRV are only ever judged against
   your own history. And a change only counts if it's bigger than your normal day-to-day swing: a
   6-hour night is news for someone who always sleeps 7.5, not for someone whose nights range from 6 to 9.
2. **You hear it first.** Anything noticed shows on your own dashboard, with the numbers, before anyone else
   sees anything.
3. **You choose what each group sees.** For each group and each category (sleep, recovery, activity,
   stress, live status) the choice is off, a few gentle words ("Sleep's been rough"), or
   a bit more detail. Groups see words, never raw numbers.
4. **Your people get a nudge, not a feed.** "Maybe check in on Maya?", at most once a day per person, and
   paused for a while after someone has reached out.

The result: support that arrives when it's needed, and privacy that stays with the wearer.

---

## What it does

### For the wearer
- **Personal dashboard:** sleep, resting heart rate, HRV, steps and recovery, each compared with *your
  usual*, plus a plain-language "how you're doing."
- **Right now:** working out, likely asleep, around, or band not syncing, worked out from the band's
  recent syncs.
- **Private reminders** (each can be switched off):
  - a wind-down nudge before your usual bedtime;
  - "get up and move" when syncs show no new steps for 30+ minutes;
  - a drink-water reminder every hour you're awake;
  - "charge your band" at 20%, and "ready to wear" when it's full.

### For groups
- **Groups and invites:** create a group, invite people by link, chat (live), and send nudges.
- **Care groups** are about one person; the supporters themselves aren't tracked.
- **Check-in prompts** go to supporters when the wearer's signals and sharing settings allow it.
- **Asks** ("I could use a call") reach the group even when all sharing is off.

### Privacy and control
- **Sharing is opt-in** per group and per category. New members share only an overall word and whether
  they're around.
- **Groups never see numbers.**
- **Pause all sharing** hides everything from every group instantly, for 24 hours or until you resume.
- **You see exactly what others see.** Your own card in a group shows what the others in it can see.
- **Audit log:** your History shows who viewed your data, when, and in which group.

> Tethered is a wellness tool, not a medical device. It doesn't diagnose anything; talk to a clinician
> about pain or a sudden change.

---

## How it works

```
 Sensor Bio band ──Bluetooth──▶ Sensor Bio phone app ──▶ Sensor Bio cloud
                                                              │  REST API (OAuth, or an organization API key)
                                                              ▼
                                   ┌──────────────── Tethered server (FastAPI) ────────────────┐
                                   │  health.py     sleep, HR, HRV, steps, scores per day       │
                                   │  baseline.py   "your usual" (own last 28 days) + signals   │
                                   │  status.py     signals → one word per group, on change     │
                                   │  privacy.py    the one gate between your data and others   │
                                   │  presence.py   live status from recent syncs               │
                                   │  reminders.py  bedtime / move / water / battery, 5 min     │
                                   └─────────────────────────────┬─────────────────────────────┘
                                                                 ▼
                                             Website: dashboard · groups · history
```

- **The website never talks to the band directly.** The band syncs to Sensor Bio through its phone app;
  the server reads the synced data from Sensor Bio's REST API and refreshes it in the background every
  30 minutes.
- **Three ways to link a band:**
  - sign in to Sensor Bio (OAuth);
  - an admin links it with the organization's API key;
  - a **demo band** that replays a real recorded week, for trying everything without a band.
- **Things only the phone SDK can do:**
  - live sensor data;
  - pairing a band over Bluetooth.

  Tethered is a website, so it doesn't use these.

---

## Getting started

Requires Python 3.10 or newer.

```powershell
cd carecircle
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://localhost:8000>, sign up, and choose **Use demo** to link the demo band. API docs are at
<http://localhost:8000/docs>.

| To… | Do this |
|---|---|
| Run the tests | `cd carecircle` then `python -m pytest` |
| Use real Sensor Bio bands | Set `SENSORBIO_CLIENT_ID` and `SENSORBIO_CLIENT_SECRET` (OAuth), or `SENSORBIO_API_KEY` plus `CARECIRCLE_ADMIN_EMAILS` (organization linking) |
| See a narrated walkthrough in the terminal | `python -m scripts.demo` |

Full setup, every setting, the signal rules and the privacy model are in
[carecircle/README.md](carecircle/README.md).

---

## Project layout

```
carecircle/
  app/        FastAPI server: auth, band linking, health data, signals, privacy, groups,
              reminders, live status
  web/        the website: a single-page app in plain JavaScript, no build step
  pipeline/   turns raw Sensor Bio exports into per-minute and per-day data
  data/       derived/ = the recorded demo week
  scripts/    demo walkthrough and demo seeding
  tests/      pytest suite
```

### Branches
| Branch | What's there |
|---|---|
| `main` | The product: the website and its server. Tethered is website-only; the iOS and Android apps were removed |
| `activefeature` | The shoulder mobility check. No longer being pursued and not merged; kept for reference |

---

## Status and known limits

- **Data is only as fresh as the last sync.** Sensor Bio ended its live REST stream on 30 Sep 2026, so
  "right now" is worked out from the most recent syncs.
- **The website can't control the band.** Pairing, live sensor data and buzzing need the Sensor Bio phone SDK.
