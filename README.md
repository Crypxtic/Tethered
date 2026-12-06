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

1. **It compares you with yourself.** "Normal" is your own last two weeks, not a population average. So a
   night owl isn't flagged for late nights, and a short night only counts if it's short *for you*.
2. **You hear it first.** Anything noticed shows on your own dashboard, with the numbers, before anyone else
   sees anything.
3. **You choose what each group sees.** For each group and each category (sleep, recovery, activity,
   stress, live status, shoulder recovery) the choice is off, a few gentle words ("Sleep's been rough"), or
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
  - a drink-water reminder every hour you're awake.
- **Shoulder mobility check:** a guided lying shoulder rotation, toward the legs and then toward the head,
  measured with the accelerometer.
  - Each angle is compared with healthy adult ranges.
  - It's tracked over time as a personal recovery score.
  - Buzz cues tell you when to hold and when you're done, so you don't have to watch a screen while
    lying down.

### For groups
- **Groups and invites:** create a group, invite people by link, chat, and send nudges.
- **Care groups** are about one person; the supporters themselves aren't tracked.
- **Check-in prompts** go to supporters when the wearer's signals and sharing settings allow it.
- **Asks** ("I could use a call") reach the group even when all sharing is off.
- **Shoulder recovery sharing:** friends can follow someone's progress ("Working on their right
  shoulder · improving"), only if that person turns it on.

### Privacy and control
- **Sharing is opt-in** per group and per category. New members share only an overall word and whether
  they're around.
- **Groups never see numbers**, except the mobility score, and only when the wearer picks "More detail."
- **Pause all sharing** hides everything from every group instantly, for 24 hours or until you resume.
- **You see exactly what others see.** Your own card in a group shows what the others in it can see.
- **Audit log:** your History shows who viewed your data, when, and in which group.
- **Sensitive data stays out.** Imported test data has its ids removed and dates shifted, and is never
  committed.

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
                                   │  baseline.py   your own last 14 days = "your usual"        │
                                   │  signals.py    gentle signals vs your usual                │
                                   │  privacy.py    the one gate between your data and others   │
                                   │  presence.py   live status from recent syncs               │
                                   │  reminders.py  bedtime / move / water, every 5 min         │
                                   │  mobility*.py  shoulder angles from the accelerometer      │
                                   └─────────────────────────────┬─────────────────────────────┘
                                                                 ▼
                                             Website: dashboard · groups · mobility · history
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
  - raw accelerometer recordings;
  - making the band buzz.

  For these the server has hand-off points for a companion phone app: a recording upload for the mobility
  check, and a buzz queue the app collects from.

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
| Import someone's raw export as test data | `python -m pipeline.import_raw --zip export.zip --alias person-a` (writes to the git-ignored `data/private/`) |
| Turn on the band option for the mobility check | `CARECIRCLE_BAND_MOBILITY=1` (needs the companion phone app to upload the recording) |
| See a narrated walkthrough in the terminal | `python -m scripts.demo` |

Full setup, every setting, the signal rules and the privacy model are in
[carecircle/README.md](carecircle/README.md).

---

## Project layout

```
carecircle/
  app/        FastAPI server: auth, band linking, health data, signals, privacy, groups,
              reminders, live status, mobility check
  web/        the website: a single-page app in plain JavaScript, no build step
  pipeline/   turns raw Sensor Bio exports into per-minute and per-day data
  data/       derived/ = the recorded demo week; private/ = imported test data (git-ignored)
  scripts/    demo walkthrough and demo seeding
  tests/      pytest suite
```

### Branches
| Branch | What's there |
|---|---|
| `main` | The website and server, plus battery reminders (charge at 20%, "ready to wear" at 100%) and charging detection |
| `activefeature` | The shoulder mobility check with buzz cues, the recovery tracker, and imported test datasets |
| `appfeature` | The first Android companion app |
| `IOSappfeature` | Companion mobile apps (`android/`, `ios/`) with Sensor Bio SDK pairing, plus everything on `activefeature`; the apps run the mobility check and buzz the band |

---

## Status and known limits

- **Data is only as fresh as the last sync.** Sensor Bio ended its live REST stream on 30 Sep 2026, so
  "right now" is worked out from the most recent syncs.
- **The website can't control the band.** Zeroing the sensor is done in software. Buzzing the band needs
  the companion app open on a phone connected to the band, which passes the buzz to the SDK; without it
  the phone vibrates, or beeps where it can't. The apps' own mobility check buzzes the band directly.
- **The mobility check is a wellness measure.** A wrist-worn sensor is usually within 5–10° of a
  clinician's measurement.
- **Imported raw exports have estimated values.** Steps, sleep times and resting HR/HRV are worked out
  from the raw sensors. Sleep stages and Sensor Bio's own scores aren't available in those exports.
