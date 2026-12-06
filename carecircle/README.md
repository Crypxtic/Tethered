# Care Circles: backend

Private, consent-based circles on top of Sensor Bio wearable data. The band notices a
rough stretch, the wearer hears about it first, and the people they chose get a gentle
nudge to check in. Group chat, not Instagram: no feeds, followers or leaderboards.

## Quick start

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload           # website at http://localhost:8000, API docs at /docs
python -m scripts.demo                  # narrated circles walkthrough in the terminal
python -m scripts.seed_web_demo         # add 7 fake people and 4 groups to the website (--reset to rebuild)
```

Demo people sign in as `maya@`, `linda@`, `sam@`, `priya@`, `jordan@`, `walter@` or `dana@example.com`,
password `tethered-demo`. Priya is having a rough week, so her group has something to notice.

To use the old circle demo over HTTP (`X-User-Id` header auth and `POST /sim/reset`), start
the server with `CARECIRCLE_DEMO=1`. Both are off by default because they let anyone act as
anyone, and `/sim/reset` wipes the database, website accounts included.

## Website (Tethered)

Sign up / sign in → link your band → health information → personal dashboard.

| | |
|---|---|
| `web/` | Static single-page app, no build step. `app.js` is the shell, `features.js` the page registry, `pages/` the screens, `lib/` helpers and SVG charts |
| `app/api.py` | `/api/*`: auth, band linking, profile, dashboard |
| `app/auth.py` | scrypt password hashes; HttpOnly session cookie (only its sha256 is stored) |
| `app/sensorbio.py` | Sensor Bio OAuth2 + HTTP/2 API client, token refresh, 10-minute response cache |
| `app/health.py` | One dashboard shape for both live Sensor Bio and the recorded demo band; reuses `signals.py` for the "how you're doing" notes |
| `app/events.py` | Tiny event bus (`user.signed_up`, `band.linked`, …) for notifications and other features to hook into |

### Connecting real Sensor Bio bands
1. In platform.sensorbio.com → Developers, create an OAuth application.
2. Register the redirect URI `http://localhost:8000/api/band/callback` (or `{CARECIRCLE_PUBLIC_URL}/api/band/callback`).
3. Start the server with the credentials (the secret only ever stays server-side):
   ```powershell
   $env:SENSORBIO_CLIENT_ID="..."; $env:SENSORBIO_CLIENT_SECRET="..."; uvicorn app.main:app
   ```
Without them, "Connect" is disabled and people can link the **demo band** (the recorded week in `data/derived`).

Other settings: `CARECIRCLE_PUBLIC_URL` (default `http://localhost:8000`), `CARECIRCLE_SECURE_COOKIES=1` behind HTTPS.

### Linking bands with the organization API key
For bands that belong to your Sensor Bio organization, people don't have to sign in to Sensor Bio:
1. Set the key and who the admins are (both server-side only; the key never reaches a browser):
   ```powershell
   $env:SENSORBIO_API_KEY="..."; $env:CARECIRCLE_ADMIN_EMAILS="you@example.com,other@example.com"; uvicorn app.main:app
   ```
2. A person clicks **Health & band → Link through your organization → Ask an admin**.
3. An admin opens **Admin** (only shown to admins), picks which organization member is theirs, and clicks **Link**.
   We check the key can read that member, prefill their profile from Sensor Bio, and notify them.

The admin step is deliberate: sign-up doesn't verify emails, so matching by email alone would let anyone
read someone else's band. Data is then read with `Authorization: APIKey …` plus `user_id=<their Sensor Bio id>`.

### Live status and bedtime
- **Right now** (dashboard and group cards): *Working out* (e.g. "Out for a run"), *Likely asleep*, *Around*
  (e.g. "Finished a run 40 min ago") or *Band not syncing*. Sensor Bio turned off its live stream
  (`/v1/timeseries/biometrics/cm`) on 30 Sep 2026, so `app/presence.py` builds this from `/v1/activities`,
  `/v1/steps`, `/v1/biometrics` and `/v1/device-info`. Band data arrives when the phone syncs, so "asleep"
  is an estimate (their usual sleep hours + no movement) and is labelled that way.
  Shared under **Right now**: *Summary* says "Working out"; *More detail* says which workout.
- **Usual bedtime** comes from their recent nights (11 pm until there are 3). The browser tells the server
  the person's time zone (`POST /api/me/timezone`).
- **"Time for bed" nudge:** offered in a group from 30 min before to 3 h after someone's usual bedtime, only
  if they share **Sleep** with that group and don't already seem asleep. Once per person per evening (12 h),
  separate from the 4 h limit on other nudges.
- **Sitting detection** (`app/movement.py`): every 5 minutes we note today's step total as of the band's
  latest sync (`step_snapshots`). If a sync 30+ minutes after the total last changed still shows the same
  number, you've probably been sitting since then. No new sync means no verdict: missing data isn't
  counted as sitting. Shown privately on your dashboard's **Right now** card; not shared with groups.

### Private reminders (`app/reminders.py`)
All on by default, each with its own switch under **Health & band → Reminders**, and never sent during
your usual sleep hours (usual bedtime + usual sleep length + 30 min).
- **Wind-down:** ~30 min before your usual bedtime, once a day.
- **Move:** when sitting is detected (above), then every hour you stay put; resets once new steps show up.
- **Water:** every hour you're usually awake, starting 30 min after you usually wake.
- **Battery:** "charge your band" at 20% or below (once until it has been charged again), and
  "fully charged, ready to wear" when it reaches 100% on the charger (once per charge). A note
  that comes due overnight waits until you're up.

They're sent by a 5-minute background loop (off when `CARECIRCLE_REFRESH_MINUTES=0`).

### Battery and charging (`app/charging.py`)
Each check reads the band's battery level from `/v1/device-info` (`battery_percentage`, as of the
last sync). Sensor Bio's REST API has no charging flag, so the app decides whether the band is
charging from the best evidence it has:
1. **The band says so.** The phone SDK reports `batteryLevel` and `charging`. A companion app can
   pass them on with `POST /api/band/device-state {"battery": 64, "charging": true}`. A
   `charging`/`is_charging` field in device-info would be used too.
2. **The level between syncs.** Going up means charging; going down means it's off the charger.
   At 100% the level stops moving, so the charge ends when the level drops or new steps sync.
3. **The wrist sensors**, when there's no battery level (the recorded demo band). Either of these
   counts as charging:
   - the band is perfectly still (magnitude SD < 0.005 g) and cold (≤ 28.5 °C, or 4 °C under
     the person's usual) for 15+ minutes;
   - there's a 15+ minute gap in the recording (the band doesn't record while charging) that
     ends ≥ 2.5 °C colder than before it.

   The battery level is then estimated: 0.6%/h off the charger, 1.2%/min on it.

Time on the charger doesn't count as data:
- those minutes are "not worn", with no heart rate, HRV or steps;
- they don't add to sitting time (the count restarts when the charge ends);
- live status says **Charging band** (groups never see the level);
- each day records `charging_min`.

### Groups, nudges, chat, history
| | |
|---|---|
| `app/groups.py` | `/api/groups`, invites, nudges, chat, `/api/activity`, `/api/notifications` |
| `app/status.py` | band data → history → baseline → status; records changes and tells group members (through `privacy.py`) |
| `app/baseline.py` | a person's "usual" from their stored history, blended with expectations from their health profile |
| `app/activity.py` | per-person activity log + in-app notifications |
| `web/pages/groups.js`, `group.js`, `join.js`, `history.js` | the screens |

- **Groups** are the existing `circles`: *Friends & family* (everyone can share) or *Looking out for me*
  (about the creator; others support). A band is optional, so family can join just to check in.
- **Invites:** a link (`/#/join/ABCD-2345`) or the code itself, valid 7 days / 25 uses, can be turned off.
  A link opened before signing up is remembered through sign-up and setup.
- **Status:** each person is compared with *their own* baseline. Groups only see words, at the level
  each person picked per group and category (overall, sleep, recovery, activity, right now), and
  nothing while they've paused sharing. Viewing someone's status is recorded in their "Who looked" log.
- **Nudges:** one per person every 4 h; suggested wording never mentions the data. Others in the group
  see that a nudge happened, not what it said.
- **When someone's status gets worse**, members who can see it get a "maybe send a nudge?" notification
  (at most once a day per person).
- **History** (`/#/history`): every status change (with the notes and the baseline used at the time),
  status updates shared with you, nudges sent/received, group events, and who looked at your status.
- **Background refresh:** the server re-checks everyone with a band every
  `CARECIRCLE_REFRESH_MINUTES` (default 30, `0` = off), so changes reach groups without anyone opening the site.

### Baseline
`daily_metrics` keeps every day ever seen per person, so history keeps growing past what one API call returns.
For each of sleep, resting HR, HRV, steps and bedtime, the baseline is the median of the last 28 stored days:
- **7+ days:** the person's own data only.
- **1-6 days:** blended with an expectation from their health information (weighted like 3 days).
- **No data:** the expectation alone. Sleep: their goal, else 9 h under 18 / 8 h / 7.5 h from 65. Steps: their goal,
  else 8,000 (6,000 from 65). Resting HR: 66 (female) / 62 (male) / 64, minus 8 with a beta-blocker in their medications.
  HRV and bedtime have no default (they vary too much between people and devices) and wait for 3 days of data.

Notes come from: last night under 70% of usual sleep or 2 of 3 nights under 85%; bedtime 1 h+ later on 2 of 3 nights;
HRV 25%+ below usual and/or resting HR 4+ bpm above (not judged on a population default); 2 of the last 3 finished
days under 60% of usual steps. These are wellness patterns, not diagnoses.

### Shoulder mobility check (`/#/mobility`)
A guided check of how far the shoulder rotates, from accelerometer readings. One exercise, **lying
shoulder rotation**: lie on your back, upper arm out to the side at shoulder height on the floor, elbow bent
90° so the forearm points straight up.
| | |
|---|---|
| `app/mobility_algo.py` | the maths: stillness detection, angles, positions, spherical coordinates, normal ranges, a simulator |
| `app/mobility.py` | `/api/mobility/...`: sessions, zeroing, readings upload, results, history |
| `app/band_haptics.py` | buzzes: queued for the phone app to pass to the band |
| `web/pages/mobility.js` | the guided flow: zero → ready → two rotations → results |

Cues are **buzzes, not countdowns** (lying down, you can't watch a screen): a short buzz once the zero is
saved, one after holding still for 3 s at the far end of each rotation ("come back"), and a long one when
the routine is done.

1. **Zero.** The person lies in the start pose and keeps still. Once the readings have been steady for 3 s,
   they (raw mean x, y, z and the "down" direction) are stored as the session's reference. The band has no
   zero command, so zeroing is done in software: every later reading is measured against the stored one.
2. **Workout.** Rotate the forearm toward the legs (internal rotation), then toward the head (external).
   Each: get into position (3 s) → move slowly, then hold still → buzz after 3 s still (or after 20 s if
   it never settles) → return (3 s). "Still" is the same test the server uses plus the live angle not
   drifting, since a slow movement also looks steady. The page records every reading plus when each
   rotation started and ended, exactly as before.
3. **Server.** For each move: low-pass the readings, find held-still stretches, turn each into a unit "down"
   vector, take the angle to the reference (arccos of the dot product), and keep the furthest position held
   ≥ 0.8 s. A rotation is measured from its own start pose (forearm up), so the elbow landing a little
   differently from the zero doesn't matter, and a wrist twist doesn't change the angle either. The hand's
   position is placed forearm length from the elbow and given as x, y, z (z up at the ceiling, x toward the
   head) and as spherical (r, polar θ from straight up = the rotation, azimuth φ = 0° toward the head,
   180° toward the legs).
4. **Compared with** healthy adult ranges (AAOS, Greene & Heckman 1994): external rotation 80–90°, internal
   rotation 60–70°. At or above the low end: normal; ≥ 75% of it: a little under; below that: under.
   Wellness only, not a diagnosis. (Older checks also had flexion, extension and abduction; the server still
   reads them.)

**Buzzing the band** (`app/band_haptics.py`). Only Sensor Bio's phone SDK can talk to the band's haptic
motor; neither the website nor the REST API can. So the website queues each buzz (`POST /api/band/buzz
{"pattern": "zeroed" | "hold_done" | "complete"}`) and a phone app with the SDK collects it
(`GET /api/band/commands`, about once a second during a check) and calls the SDK's haptic command. A buzz
not collected within 8 s is dropped. Until that app exists, the website also vibrates the phone itself, or
beeps where it can't (iPhone browsers don't support vibration). The Mobility page says which will happen.

**Progress and the recovery tracker** (`app/mobility_progress.py`). Each check gets a *mobility score*: the
average over the two rotations of how far each got as a share of the typical healthy range (100% = full range;
older checks count only their rotations, so scores stay comparable).
A check is compared with the previous and the first check of the same shoulder: a move counts as better or
worse only beyond 5° and the score beyond 3 points, about what the sensor can tell apart. The Mobility page
shows the score over time and each move's change since the first check. Practice runs are tracked apart and
never shared.

**Friends.** "Shoulder recovery" is a sharing category like the others, off until the person turns it on per
group. *Summary* shows "Working on their right shoulder · improving"; *More detail* adds the score and how far
it has come ("Mobility 78% of a healthy range, up from 61% at their first check"). This is the only category that
shows a group numbers, and only by choice. After each real check, people in those groups get an activity entry
and a notification (at most every 12 h per person).

**Sensors.**
- *Phone:* the browser's motion sensor (`devicemotion`, acceleration including gravity), with the phone
  strapped to the forearm. Needs a phone browser over HTTPS.
- *Practice:* made-up readings that follow the on-screen steps, so the flow can be tried on a computer.
- *Sensor Bio band:* record now, upload after. Neither the REST API nor the SDK (iOS/Android 4.3.1) streams
  the accelerometer live or can zero it. The band records raw motion in the SDK's offline mode with raw logging
  on, and the SDK hands it over afterwards (`getDevicePackets` → `imu` CSV, first column `ts(ns)`). So:
  1. the website times the zero and the two rotations (the band can't stream, so here the hold is a fixed
     3 s, still ending in a buzz) and sends those wall-clock times (`POST .../markers`);
  2. a phone app with the SDK uploads the band's `imu` CSV to `POST /api/mobility/band-upload/{code}` (no cookie;
     the one-time code from the session is the key, valid 24 h);
  3. the server cuts the recording at those times and runs the same analysis.

  Off until that app exists: `CARECIRCLE_BAND_MOBILITY=1` turns the option on. Still to confirm with
  Sensor Bio: that offline mode + raw logging can be on for our organization, and the `imu` column
  names, units and sample rate. The parser takes `x`/`y`/`z`-named columns, else the three after the
  timestamp, and the analysis doesn't depend on units or axis directions.

### Still to do
- Push/email delivery for notifications (hook `notification.created` in `app/events.py`); the site polls today.
- Group admin tools (remove a member, rename), message edit/delete, 1:1 chats.
- Real-time chat (WebSocket/SSE) instead of 4-second polling.

## How it fits together

```
Sensor Bio export (raw imu/ppg/bbi/skin temp + processed activity/biometrics/sleep/scores)
   │  pipeline/preprocess.py         runs once, ~25 s for 6 days of raw data
   ▼
data/derived/minutes.csv             per minute: worn?, activity, intensity, cadence, HR, HRV, skin temp, asleep
data/derived/daily.csv               per day: sleep, resting HR/HRV, recovery, steps, active min, bedtime, wear
   │  app/data.py                    RealSource = the recording; SyntheticSource = extra people for the demo
   ▼
app/signals.py                       compares each person to *their own* usual → gentle signals
app/engine.py                        clock → signals → private nudges → check-in prompts (rate limited)
app/privacy.py                       the one gate between a person's data and anyone else
app/main.py                          FastAPI endpoints
```

### What the pipeline gets from the raw data
- **Worn / not worn:** sensor gaps plus "perfectly still and cooling toward room temperature."
  This means a band left on the charger doesn't count as "inactive" and doesn't trigger nudges.
- **Activity per minute:** still, light, moving, walking, running, or strength (rhythmic arm motion
  with few steps). Uses accelerometer intensity (ENMO), variability and the dominant rhythm (FFT).
- **Sleep, naps, resting HR and HRV** from the processed export. Per-minute HR and RMSSD come from
  beat-to-beat data where there are enough clean beats.

### Other people's exports as test data (`pipeline/import_raw.py`)
For raw-only exports (`imu.csv`, `bbi.csv`, `skin_temperature.csv`, `ppg.csv` per day, no
processed folders), run this once per person:

```
python -m pipeline.import_raw --zip path\to\export.zip --alias person-a
```

It reads straight from the zip and writes `data/private/<alias>/derived/`. That folder is
git-ignored: never commit it.

- **Left out:** the Sensor Bio user id (the zip's top folder) and the export job id (in the
  file name). The dataset is known only by its alias, so don't use a real name as the alias.
  `ppg.csv` (the raw optical waveform) is never opened.
- **Dates:** every timestamp moves by whole calendar days, so the last full day becomes
  yesterday. Local clock times and the weekly rhythm stay the same.
- **Worked out locally,** because there's no processed export:
  - steps, from walking rhythm;
  - main sleep, from wrist stillness (angle moving < 5°, smoothed over 30 min, at least 3 h,
    starting 6 pm–6 am);
  - resting HR, as the lowest 30 minutes during sleep;
  - resting HRV, as the median RMSSD during sleep.

  Sleep stages and Sensor Bio's scores stay blank.

Using an imported dataset: on the profile page, a demo band shows a **Recorded data** picker
(or call `POST /api/band/demo {"dataset": "person-a"}`). Each person can use a different dataset.
Switching to another dataset, or from the demo to a real band, clears that person's stored
daily history, so the baseline is built only from the new data.

### Signals (all relative to the person's own last 14 days, need ≥3 days of baseline)
| Signal | Trigger | Circle sees (trend / summary) |
|---|---|---|
| sleep_low | last night <70% of usual, or 2 of 3 nights <85% | "Sleeping less than usual…" / "Sleep's been rough" |
| late_nights | bedtime >1 h later than usual on 2 of 3 nights | "Later nights than usual" / "Off their usual rhythm" |
| recovery_low | overnight HRV ≥25% below usual and/or resting HR ≥4 bpm above | "Body seems more run-down…" / "Running low" |
| activity_low | 2 of 3 days under 60% of usual steps | "Moving less than usual…" / "Quieter than usual" |
| stress_stretch | HR ≥15 bpm over calm baseline for 20 of 30 still minutes | "Had a tense afternoon (Mon)" / "Tense day" |
| low_wear | band on <6 h | "Hasn't been wearing their band much" |
| move nudge (private only) | ≥90 min still while awake, 9am–9pm | never shared |

These are wellness patterns, not diagnoses, and the wording stays observational.
Check-in suggestions deliberately don't mention the data ("want to grab coffee?",
not "I saw your HRV dropped").

## Privacy model (enforced in `app/privacy.py`, covered by tests)
- **Opt-in per circle, per category** (overall, sleep, recovery, activity, stress, presence),
  at level `off`, `summary` (a few gentle words) or `trend` (direction, severity, activity type).
  New members default to sharing only the overall word and whether they're around.
- **Circles never see numbers.** Evidence stays in the wearer's own view.
- **Pause** hides everything from every circle immediately.
- **Care circles** are about one person; supporters aren't tracked. Only the focus person can invite.
- **Your own card in a circle shows exactly what others see** there.
- **Audit log:** the wearer can see who viewed their data, when, and in which circle.
- **Asks** ("I could use a call") reach the circle even when all sharing is off.
- **No piling on:** each supporter gets at most 1 prompt per person per day, and prompts pause
  for 6 h after someone checks in. Others see "Linda checked in with Maya," not the message.

## Demo cast (`scripts/seed_demo.py`)
| Who | Data |
|---|---|
| Maya | **real** Sensor Bio recording (Nov 25 – Dec 3). Her short night and HRV drop on Nov 30 are real. |
| Linda | Maya's mom: supporter, no band |
| Sam | friend: simulated from the recording (different day order, more steps) |
| Priya | friend: simulated, with a rough week injected from Nov 30 |

Circles: *Maya's people* (care: Linda, Sam), *Walk buddies* (Maya + Sam),
*Priya's corner* (care: Maya, Sam). The clock starts Nov 27, 08:00. Move it with
`POST /sim/advance {"to": "2026-11-30 09:30"}` or `{"minutes": 60}`.

## Main circle endpoints (session cookie; or `X-User-Id` with `CARECIRCLE_DEMO=1`)
| | |
|---|---|
| `GET /me/dashboard` | own full view with numbers |
| `GET /me/nudges` | private suggestions (rest, move, reach out) |
| `GET /me/prompts` | "maybe check in on X" as a supporter, with message ideas and who already reached out |
| `GET /circles/{id}` | people cards, filtered by sharing |
| `GET /circles/{id}/feed` | signals, asks, and "X checked in with Y" |
| `GET/PUT /circles/{id}/sharing` | your sharing levels for that circle |
| `POST /me/pause` | quiet mode |
| `POST /checkins`, `POST /messages/{id}/reply`, `POST /asks` | the human part |
| `GET /me/audit` | who looked |
| `POST /sim/reset`, `POST /sim/advance`, `GET /sim` | demo clock |

## Known limits / next steps
- Website auth is in place; still to do before real users: encrypting Sensor Bio tokens and the
  health profile at rest, email verification / password reset, account deletion, rate limiting on login.
- Thresholds are tuned on one person's 9 days. Treat them as starting points.
- The stress proxy (HR up while still) can also be caffeine, heat or illness. The wording reflects that.
- No gyroscope in the export, so activity types are broad.
- Swap `RealSource` for a live Sensor Bio API client, and call `engine.advance_to(now)` from a scheduler.
