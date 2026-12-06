# Tethered for iOS

The Tethered app for iPhone. It talks to the server in `../carecircle` and replaces the website.

SwiftUI, Swift Charts and the **Sensor Bio iOS SDK 4.3.1**. iOS 18+, Xcode 16.3+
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

## Screens

| Tab | What it does | File |
|---|---|---|
| **Today** | How you're doing vs. your usual, right now (presence, bedtime, sitting), scores, steps, last night's sleep stages, heart vs. usual, your usual, all days | `DashboardView.swift` |
| **Groups** | Groups; join by code or link; new group | `GroupsView.swift` |
| (group) | People, chat, nudges and bedtime nudges, invites (share, copy, revoke), what I share, pause 24 h, leave | `GroupDetailView.swift` |
| **Band** | Sensor Bio sign-in, organization request, demo band, relink, unlink; pair the band over Bluetooth, sync, find my band, live heart rate, forget band | `BandView.swift` |
| **Activity** | Notifications (tap to open, mark read); history by day with filters and "Why?" | `ActivityView.swift` |
| **You** | Reminders, health information, organization bands (admins), sign out | `YouView.swift`, `HealthProfileView.swift`, `AdminView.swift` |

Sign-up has the same setup steps (band → health info → all set), and an invite opened before
signing in is kept through sign-up.

- Sensor Bio sign-in opens in Apple's secure sign-in sheet (`ASWebAuthenticationSession`) and comes
  back through `tethered://band/callback`.
- The iOS SDK syncs by itself whenever the band connects and has no sync call, so **Sync now**
  reconnects to start one.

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

`TetheredTests/Fixtures/*.json` are real server responses, so the app's models are checked against the API.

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
