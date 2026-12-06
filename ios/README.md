# Tethered for iOS

A SwiftUI app for the Tethered (CareCircle) server in `../carecircle`, with your Sensor Bio band
paired directly over Bluetooth through the **Sensor Bio iOS SDK 4.3.1**.

| Tab | What it does | Server routes |
|---|---|---|
| Today | How you're doing vs. your own usual, scores, steps, last night, heart, "Right now" | `/api/dashboard`, `/api/me/now` |
| Groups | Groups, people cards (words, never numbers), nudges incl. goodnight, chat, invites, what you share | `/api/groups/*`, `/api/invites/*` |
| Band | Sensor Bio sign-in, Bluetooth pairing, battery/worn/sync, live heart rate, demo band, unlink | `/api/band/*` + the SDK |
| Activity | Notifications and your history (status changes, nudges, groups, who looked) | `/api/notifications`, `/api/activity` |
| You | Account, private reminders, sign out | `/api/me/settings`, `/api/auth/logout` |

Sign-in uses the same HttpOnly session cookie as the website. There's no push yet, so the app
polls notifications every minute and chat every 4 seconds, like the site.

## Build and run (needs a Mac)

Requirements from the SDK: **Xcode 16.3+** (Swift 6.1 toolchain) and **iOS 18+**.

```bash
brew install xcodegen
cd ios
xcodegen                 # writes Tethered.xcodeproj and Tethered/Info.plist from project.yml
open Tethered.xcodeproj
```

Xcode fetches the SDK package (`https://github.com/GetSensr-io/mobile_sensorbio_sdk_ios_binary.git`,
exact `4.3.1`, product `SensorBioSDK`). Set your team under Signing to run on a phone. Bluetooth
pairing needs a real iPhone; the simulator has no Bluetooth.

Start the server so the phone can reach it, then type its address on the sign-in screen
(e.g. `http://192.168.1.20:8000`; the simulator can use `http://localhost:8000`):

```powershell
cd carecircle; $env:SENSORBIO_SDK_KEY="sbsk_..."; uvicorn app.main:app --host 0.0.0.0
```

Plain `http` is allowed only for local addresses (`NSAllowsLocalNetworking`). Use `https` and
`CARECIRCLE_SECURE_COOKIES=1` anywhere else.

Tests: `xcodebuild test -scheme Tethered -destination 'platform=iOS Simulator,name=iPhone 16'`
(JSON decoding of the server's responses, error parsing, date helpers).

## How the band connects

```
App                          Tethered server                    Sensor Bio
 │ POST /api/band/sdk-token ──▶ POST /sdk/v1/token  (SDKKey sbsk_…, server only) ──▶
 │ ◀── {organization_id, sdk_token (single-use, ~5 min), user_id: "tethered-<id>"}
 │ SB_SDK.sdkCredentials = SB_SDKCredentials(organizationId:sdkToken:)
 │ sensorBio.registerUser(userId:)  ─────────────────────────────────────────────────▶
 │ beginPairing() → scanning → selectDevice → connecting → press band button → paired
 │ SDK syncs in the background (bluetooth-central); hr / hrv subjects stream live
```

- The **SDK key never ships in the app**; the server mints a fresh single-use token per sign-in.
- The **server picks the Sensor Bio user id** (`tethered-<account id>`), so a phone can't register as
  someone else.
- On `SB_AuthError.refreshTokenExpired` the app mints a new token and registers again (per the docs).
- "Forget this band" and signing out call `sensorBio.signOut()`, which unpairs the band and wipes
  the SDK's local data.
- `UIBackgroundModes: bluetooth-central` keeps the band connected and finishes syncs in the background.

All SDK calls live in `Tethered/Band/BandManager.swift`.

## Open items

- **Check on first build:** the SDK docs don't list `SB_DiscoveredDevice`'s fields. The app assumes
  `id: String` and `name` in one extension at the bottom of `BandManager.swift`; adjust there if the
  compiler disagrees. The docs' minimal example also shows `registerUser(userId:sdkToken:)`, which
  conflicts with the authentication page; the app follows the authentication page
  (`sdkCredentials` + `registerUser(userId:)`).
- **Dashboard data still comes from the server's link** (demo band, OAuth or organization key). A band
  paired only through the SDK shows its live state on the Band tab, but the server doesn't yet read
  that user's history. Next step: confirm with Sensor Bio how an SDK-registered `userId` maps to a
  user the organization API key can read, then record that link server-side.
- Push notifications (APNs) once the server hooks `notification.created`.
- App icon artwork (the asset catalog slot is empty).
