# Tethered for Android

The Tethered app. It replaces the CareCircle website: everything the website did now happens
here, talking to the same FastAPI server in `../carecircle`.

Kotlin, Jetpack Compose (Material 3), kotlinx.serialization, OkHttp, and the Sensor Bio
Android SDK 4.3.1. minSdk 29 (Android 10), target/compile SDK 36.

## Build and run

You need Android Studio (it brings the JDK and Android SDK).

1. Start the server (from `carecircle/`):
   ```powershell
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
   `--host 0.0.0.0` lets a phone on your Wi-Fi reach it. Set `SENSORBIO_SDK_KEY` on the server to
   turn on band pairing, and the Sensor Bio client id/secret for "Sign in with Sensor Bio".
2. Open the `android/` folder in Android Studio, let Gradle sync, and press Run.
3. On the sign-in screen, set **Tethered server**:
   - emulator: `http://10.0.2.2:8000` (the default)
   - real phone: `http://<your computer's Wi-Fi address>:8000`

Debug builds allow plain `http://`; release builds need `https://`.

Bluetooth pairing needs a real phone and a Sensor Bio band (emulators have no Bluetooth).

### Settings (`gradle.properties`)

| Property | What it is |
|---|---|
| `tethered.defaultServer` | Server address filled in on first launch |
| `tethered.inviteHost` | Host of your public server, so `https://<host>/join/CODE` invite links open the app |

For invite links to open the app without a chooser (Android App Links), set on the server
`CARECIRCLE_ANDROID_CERT_SHA256` to your signing certificate's SHA-256 fingerprint
(Android Studio: Gradle panel → `signingReport`); the server then serves `/.well-known/assetlinks.json`.
Without it, links still work through the `/join/CODE` page, which hands off to `tethered://join/CODE`.

## What's in the app

| Tab | Website page it replaces |
|---|---|
| **Today** | Dashboard: how you're doing vs. your usual, right now (presence, bedtime, sitting), scores, steps, last night's sleep stages, heart vs. usual, your usual, all days |
| **Groups** | Groups, group page: people, chat, nudges (general and bedtime), invites (share, copy, revoke), what I share, pause sharing for 24 h, leave; join by code or link |
| **Band** | Band setup: Sensor Bio sign-in (Custom Tab, hands back via `tethered://band/callback`), ask your organization, demo band, relink, unlink; pairing this phone with the band over Bluetooth, sync, find my band, live heart rate |
| **Activity** | Notifications (tap to open, mark read) and history by day with filters and "Why?" for status changes |
| **You** | Reminders, health information, shoulder mobility check, organization bands (admins), sign out |

Sign-up has the same three-step setup as the website (band, health info, done). An invite
opened before signing in is kept through sign-up and offered at the end.

### Shoulder mobility check

The same lying shoulder rotation as the website: lie on your back, upper arm out to the side, elbow
bent 90° with the forearm pointing up, phone held in that hand. The phone's accelerometer (~50 Hz)
waits for 3 s of stillness to zero, then each rotation (toward the legs, then toward the head) ends
when you've held still for 3 s at the far end. Spoken instructions are optional. The server does the
maths (`/api/mobility/*`).

### Buzzing the band

At each cue (start saved, rotation held, routine done) the app vibrates the phone and, if a band is
connected, runs its motor with the SDK's `hapticMotor` (`BandManager.buzz`). The band's motor only
takes whole seconds, and the SDK doesn't document the intensity range: tune `BUZZ_INTENSITY` in
`BandManager.kt` if it's too strong.

The website's mobility check can't reach the band, so it queues buzzes on the server. While the app
is open, signed in and connected to a band, it collects them from `/api/band/commands` and passes
them to the band: every second while a check is running, every 5 seconds otherwise. Buzzing needs a
real phone and band; the emulator has no Bluetooth.

## Code map

```
app/src/main/java/com/tethered/app/
  TetheredApplication.kt   starts the Sensor Bio SDK, AppModel, BandManager
  MainActivity.kt          Compose host; handles tethered:// and https://…/join/ links
  AppModel.kt              session, server address, navigation requests, invite/band hand-offs
  data/Api.kt              OkHttp client, JSON setup, persistent session cookie
  data/Models.kt           server JSON shapes
  data/DateText.kt         date/number formatting
  band/BandManager.kt      the only place that talks to the Sensor Bio SDK
  ui/*.kt                  screens
```

## Tests

In Android Studio, right-click `app/src/test` → **Run 'Tests in …'**. The repo doesn't include
the Gradle wrapper scripts; Android Studio uses `gradle/wrapper/gradle-wrapper.properties`
directly. To run from a terminal, generate them once from Android Studio's terminal with
`gradle wrapper`, then:

```powershell
./gradlew testDebugUnitTest
```

`app/src/test/resources/fixtures/*.json` are real responses from the server, so `ModelsTest`
fails if the app and the API drift apart.

### Refreshing the test fixtures

They were produced by running the FastAPI app in-process with two demo-band accounts: sign up,
link the demo band, make a group, invite, chat, nudge, pause, save a health profile, and run a
simulated mobility check (`mobility_algo.simulate`), saving each response. Repeat that whenever
the API changes shape.

## Things to check on the first build

The Sensor Bio Android docs leave a few details open. They're isolated so a compile error points
at one place:

- **Package name**: imports assume `com.sensorbio.sdk.*`.
- **`SdkFields`** (bottom of `band/BandManager.kt`): heart-rate/HRV sample field names, the
  `userLED(...)` parameters, and `pairedDevice?.macAddress`.
- Whether `registerUser`, `signOut` and `syncDeviceData` are `suspend` (they're called from
  coroutines on `Dispatchers.IO`, which works either way).
- Background sync: if the SDK wants a foreground service declared for syncing while the app is
  closed, add it to `AndroidManifest.xml` as its docs describe.
