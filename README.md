# Tethered

**Stay close to the people you care about, without watching them.**

Tethered turns data from a [Sensor Bio](https://sensorbio.com) wearable band into a few gentle signals the
wearer controls. When the band notices a rough stretch (short sleep, a run-down body, days of barely
moving), the wearer hears about it first. Then the small group of people they chose (family, a partner,
close friends) get a quiet nudge to check in.

It works like a group chat, not a social network: no feeds, followers, likes or leaderboards. Groups see a
few kind words, never raw numbers, and only what the wearer chooses to share.

> Tethered is a wellness tool, not a medical device. It doesn't diagnose anything.

---

## How it works

1. **It compares you with yourself.** "Normal" is built from your own recent days, not a population
   average, so a night owl isn't flagged for late nights. While there's little history yet, your health
   information (age, goals) fills the gaps.
2. **You hear it first.** Anything noticed shows on your own dashboard, with the numbers, before anyone
   else sees anything.
3. **You choose what each group sees.** Per group and per category (overall, sleep, recovery, activity,
   stress, right now): off, a short summary, or a bit more detail.
4. **Your people get a nudge, not a feed.** "Maybe check in on Maya?", at most once a day per person.

## Features

**For the wearer**
- Dashboard: sleep, recovery, resting heart rate, HRV and steps, each compared with *your usual*, plus a
  plain-language "how you're doing"
- Right now: around, working out, likely asleep, or band not syncing
- Reminders you can switch off: bedtime wind-down, get up and move, drink water, charge your band
- History of your status changes, and an audit log of who viewed your data

**For groups**
- Two kinds of group: **Friends & family** (everyone shares) and **Looking out for me** (a care group
  around one person)
- Invite links and codes, live group chat, and nudges (including a goodnight nudge near someone's bedtime)
- Group cards show each person's status in words, with the reasons ("Sleeping less than usual for a few
  nights")

**For admins**
- An Admin page to link bands for people whose organization gave them one (needs a Sensor Bio
  organization API key)

## Try it

The live demo comes with seven made-up people and four groups. Sign in with any of these
(password `tethered-demo`):

| Person | Email | Notes |
|---|---|---|
| Maya Chen | maya@example.com | wears a band; in three groups |
| Priya Nair | priya@example.com | having a rough week, so her group notices |
| Sam Ortiz | sam@example.com | a bit off lately |
| Jordan Lee | jordan@example.com | short sleeper |
| Walter Brooks | walter@example.com | 78, slower days |
| Linda Chen | linda@example.com | Maya's mom, no band |
| Dana Brooks | dana@example.com | Walter's daughter, no band |

Demo bands replay a recorded Sensor Bio week; everyone but Maya is a variation of it.

---

## Run it locally

Needs Python 3.13.

```bash
cd carecircle
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.seed_web_demo        # optional: add the demo people (--reset to rebuild them)
uvicorn app.main:app --reload          # http://localhost:8000, API docs at /docs
python -m pytest                       # tests
```

Settings can go in `carecircle/.env` (git-ignored), one `KEY=value` per line.

## Deploy on Render

`render.yaml` describes the whole service. In Render: **New → Blueprint**, pick this repo, and fill in the
secret values it asks for. Or create a Web Service by hand:

| Setting | Value |
|---|---|
| Root Directory | `carecircle` |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `if [ "$SEED_DEMO" = "1" ]; then python -m scripts.seed_web_demo; fi; uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips "*"` |
| Disk | mount path `/var/data`, 1 GB (needs a paid instance; without it every deploy wipes all accounts) |

## Settings

| Variable | What it does |
|---|---|
| `PYTHON_VERSION` | `3.13.5` on Render |
| `CARECIRCLE_DB` | where the SQLite database lives, e.g. `/var/data/carecircle.db` |
| `CARECIRCLE_SECURE_COOKIES` | `1` when served over HTTPS |
| `CARECIRCLE_ADMIN_EMAILS` | comma-separated emails that get the Admin page |
| `CARECIRCLE_PUBLIC_URL` | the site's address, for invite links and Sensor Bio sign-in (automatic on Render) |
| `CARECIRCLE_TZ` | default time zone, e.g. `America/Chicago` |
| `SEED_DEMO` | `1` adds the demo people on start |
| `SENSORBIO_API_KEY` | organization API key: lets admins link bands |
| `SENSORBIO_CLIENT_ID`, `SENSORBIO_CLIENT_SECRET` | "Sign in with Sensor Bio" (register `<site>/api/band/callback` as the redirect URL) |

Never commit keys; set them in Render or in `.env`.

## Project layout

```
carecircle/
  app/        FastAPI server: accounts, band data, baseline and signals, groups, chat, notifications
  web/        the website: a no-build single-page app (app.js shell, pages/, lib/, Constellation theme)
  scripts/    seed_web_demo.py (demo people), demo.py (terminal walkthrough)
  data/       recorded demo week (derived/) and the SQLite database (git-ignored)
  tests/      pytest suite
render.yaml   Render deployment
```

## Privacy

- Sharing is opt-in per group and per category; new members share only an overall word and whether
  they're around.
- Groups never see numbers.
- Pause all sharing at any time.
- Your own card in a group shows exactly what the others can see.
- Passwords are scrypt-hashed; sessions are HttpOnly cookies, and only a hash of each is stored.
