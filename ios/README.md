# Tethered for iOS

The iPhone version of the Tethered app. It has the same screens, features and wording as the
Android app in `../android`, and talks to the same server in `../carecircle`. Together the two
apps replace the website.

SwiftUI, Swift Charts, CoreMotion, and the **Sensor Bio iOS SDK 4.3.1**. iOS 18+, Xcode 16.3+
(the SDK's requirements).

## Build and run (needs a Mac)

```bash
brew install xcodegen
cd ios
xcodegen                 # writes Tethered.xcodeproj and Tethered/Info.plist from project.yml
open Tethered.xcodeproj
```

Xcode fetches the SDK package (`https://github.com/GetSensr-io/mobile_sensorbio_sdk_ios_binary.git`,
exact `4.3.1`). Set your team under Signing & Capabilities to run on a phone. Bluetooth pairing
needs a real iPhone and a Sensor Bio band (the simulator has no Bluetooth).

Start the server so the phone can reach it:

```bash
cd carecircle && uvicorn app.main:app --host 0.0.0.0 --port 8000
```

On the sign-in screen, set **Tethered server**:
- simulator: `http://localhost:8000` (the default)
- iPhone: `http://<your computer's Wi-Fi address>:8000`

Plain `http` is allowed only for local addresses (`NSAllowsLocalNetworking`); use `https` anywhere else.

## Same app on both platforms

| Tab | What it does | iOS file | Android file |
|---|---|---|---|
| **Today** | How you're doing vs. your usual, right now (presence, bedtime, sitting), scores, steps, last night's sleep stages, heart vs. usual, your usual, all days | `DashboardView.swift` | `DashboardScreen.kt` |
| **Groups** | Groups; join by code or link; new group | `GroupsView.swift` | `GroupsScreen.kt` |
| (group) | People, chat, nudges and bedtime nudges, invites (share, copy, revoke), what I share, pause 24 h, leave | `GroupDetailView.swift` | `GroupDetailScreen.kt` |
| **Band** | Sensor Bio sign-in, organization request, demo band, relink, unlink; pair the band over Bluetooth, sync, find my band, live heart rate, forget band | `BandView.swift` | `BandScreen.kt` |
| **Activity** | Notifications (tap to open, mark read); history by day with filters and "Why?" | `ActivityView.swift` | `ActivityScreen.kt` |
| **You** | Reminders, health information, shoulder mobility check, organization bands (admins), sign out | `YouView.swift`, `HealthProfileView.swift`, `MobilityView.swift`, `AdminView.swift` | `YouScreen.kt`, `MobilityScreen.kt`, `AdminScreen.kt` |

Sign-up has the same setup steps (band → health info → all set), and an invite opened before
signing in is kept through sign-up.

Platform differences, by design:
- Sensor Bio sign-in opens in Apple's secure sign-in sheet (`ASWebAuthenticationSession`) instead of
  a Chrome Custom Tab. Both come back through `tethered://band/callback`.
- The iOS SDK syncs by itself whenever the band connects and has no sync call, so **Sync now**
  reconnects to start one.
- The mobility check reads acceleration in g on iPhone and m/s² on Android; the server only
  compares directions, so results match.
- Buzzes work the same as on Android (`BandManager.buzz` and `relayBuzzes`, see the Android README).
  The phone buzzes with the system vibration, and the relay runs only while the app is in the
  foreground, since iOS stops apps polling in the background.

## Invite links

`https://<server>/join/CODE` opens the server's `/join` page, which hands off to
`tethered://join/CODE`. To open the app directly (universal links), uncomment the entitlement in
`project.yml` with your server's host and set `CARECIRCLE_IOS_APP_ID=<TEAMID>.com.tethered.app` on
the server, which then serves `/.well-known/apple-app-site-association`. This needs a paid Apple
developer team.

## Tests

```bash
xcodebuild test -scheme Tethered -destination 'platform=iOS Simulator,name=iPhone 16'
```

`TetheredTests/Fixtures/*.json` are real server responses, the same files the Android tests use
(`android/app/src/test/resources/fixtures`), so both apps are checked against the same API.

## How the band connects

```
App                          Tethered server                    Sensor Bio
 │ POST /api/band/sdk-token ──▶ POST /sdk/v1/token  (SDKKey sbsk_…, server only) ──▶
 │ ◀── {organization_id, sdk_token (single-use, ~5 min), user_id: "tethered-<id>"}
 │ SB_SDK.sdkCredentials = SB_SDKCredentials(organizationId:sdkToken:)
 │ sensorBio.registerUser(userId:)  ─────────────────────────────────────────────────▶
 │ beginPairing() → scanning → selectDevice → connecting → press band button → paired
 │ SDK syncs whenever the band connects (bluetooth-central); hr / hrv stream live
```

All SDK calls live in `Tethered/Band/BandManager.swift`.

## Things to check on the first build

- The SDK docs don't list `SB_DiscoveredDevice`'s fields. The app assumes `id` and `name` in one
  extension at the bottom of `BandManager.swift`; adjust there if the compiler disagrees.
- The docs' minimal example shows `registerUser(userId:sdkToken:)`, which conflicts with the
  authentication page; the app follows the authentication page (`sdkCredentials` + `registerUser(userId:)`).
