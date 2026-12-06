import AudioToolbox
import Combine
import Foundation
import SensorBioSDK

/// The app's one bridge to the Sensor Bio SDK (v4.3.1): sign-in, Bluetooth pairing,
/// device state, sync progress and the live heart-rate stream.
///
/// The SDK publishes with Combine `@Published` / `PassthroughSubject` and isn't an
/// `ObservableObject` itself, so this class mirrors what the UI needs onto the main thread
/// (the pattern the SDK's minimal example uses).
@MainActor
final class BandManager: ObservableObject {
    struct HRSample: Identifiable, Equatable {
        let id = UUID()
        let at: Date
        let bpm: Int
    }

    // account
    @Published private(set) var isSignedIn = false
    @Published private(set) var isRegistering = false

    // device
    @Published private(set) var connected = false
    @Published private(set) var hasDevice = false
    @Published private(set) var bluetoothAvailable = true
    @Published private(set) var batteryLevel: Int?
    @Published private(set) var charging: Bool?
    @Published private(set) var worn: Bool?

    // pairing
    @Published private(set) var pairingState: SB_PairingState?

    // sync
    @Published private(set) var syncing = false
    @Published private(set) var percentSynced = 100
    @Published private(set) var lastSync: Date?

    // live
    @Published private(set) var liveHR: Int?
    @Published private(set) var liveHRV: Int?
    @Published private(set) var hrSamples: [HRSample] = []

    @Published var lastError: String?

    private var bag = Set<AnyCancellable>()
    private static let maxSamples = 120
    /// hapticMotor's intensity. The 4.3.1 docs don't give its range (it goes to the band as one
    /// byte); turn it down if the buzz is too strong.
    private static let buzzIntensity = 100
    private static let idlePollMs = 5_000

    /// Call once at launch, before anything else touches the SDK.
    nonisolated static func configureSDK() {
        #if DEBUG
        SB_SDK.environment = ProcessInfo.processInfo.environment["SENSORBIO_STAGING"] == "1" ? .staging : .production
        #else
        SB_SDK.environment = .production
        #endif
        sensorBio.hydrateSession()
    }

    init() {
        let main = DispatchQueue.main
        sensorBio.$session.map { $0 != nil }.receive(on: main).assign(to: &$isSignedIn)
        sensorBio.$connected.receive(on: main).assign(to: &$connected)
        sensorBio.$haveDevice.receive(on: main).assign(to: &$hasDevice)
        sensorBio.$bluetoothAvailable.receive(on: main).assign(to: &$bluetoothAvailable)
        sensorBio.$batteryLevel.receive(on: main).assign(to: &$batteryLevel)
        sensorBio.$charging.receive(on: main).assign(to: &$charging)
        sensorBio.$worn.receive(on: main).assign(to: &$worn)
        sensorBio.$pairingState.receive(on: main).assign(to: &$pairingState)
        sensorBio.$deviceSyncing.receive(on: main).assign(to: &$syncing)
        sensorBio.$percentSynced.receive(on: main).assign(to: &$percentSynced)
        sensorBio.$lastSyncd.map { $0 as Date? }.receive(on: main).assign(to: &$lastSync)

        // Live streams only emit while the band is connected and streaming. Tuples are (timestamp, value).
        sensorBio.hr
            .receive(on: main)
            .sink { [weak self] sample in self?.record(bpm: sample.1) }
            .store(in: &bag)
        sensorBio.hrv
            .receive(on: main)
            .sink { [weak self] sample in self?.liveHRV = sample.1 }
            .store(in: &bag)

        // Docs: the SDK never signs out on its own; on these, sign out (which also clears its local data).
        sensorBio.reauthenticationRequired
            .receive(on: main)
            .sink { [weak self] _ in
                Task { await self?.signOut(); self?.lastError = "Your Sensor Bio sign-in ended. Connect again." }
            }
            .store(in: &bag)
        sensorBio.subscriptionLost
            .receive(on: main)
            .sink { [weak self] _ in
                Task { await self?.signOut(); self?.lastError = "Your Sensor Bio subscription ended." }
            }
            .store(in: &bag)
    }

    // MARK: sign-in

    /// Signs this phone in to Sensor Bio as the current Tethered account.
    /// Our server mints a single-use SDK token (the SDK key stays server-side) and picks the user id,
    /// so the app can't register as anyone else. A fresh token is minted for every attempt.
    func signIn(api: APIClient, email: String?) async {
        guard !isRegistering else { return }
        isRegistering = true
        lastError = nil
        defer { isRegistering = false }
        do {
            try await register(api: api, email: email)
        } catch SB_AuthError.refreshTokenExpired {
            // Docs: on refreshTokenExpired, mint new credentials and register again with the same user id.
            do { try await register(api: api, email: email) } catch { lastError = Self.message(for: error) }
        } catch {
            lastError = Self.message(for: error)
        }
    }

    private func register(api: APIClient, email: String?) async throws {
        let minted: SDKToken = try await api.post("/api/band/sdk-token")
        SB_SDK.sdkCredentials = SB_SDKCredentials(organizationId: minted.organizationId, sdkToken: minted.sdkToken)
        switch try await sensorBio.registerUser(userId: minted.userId, email: email) {
        case .success:
            isSignedIn = true
        case .failure(let errorCode):
            throw APIError(status: 0, message: "Sensor Bio sign-in failed (\(errorCode)).")
        }
    }

    /// Unlinks the band server-side, disconnects Bluetooth and wipes the SDK's local data.
    func signOut() async {
        do { try await sensorBio.signOut() } catch { lastError = Self.message(for: error) }
        isSignedIn = false
        hrSamples = []
        liveHR = nil
        liveHRV = nil
    }

    // MARK: pairing (one SDK-owned transaction)

    func startPairing() {
        lastError = nil
        sensorBio.beginPairing()
    }

    func choose(_ device: SB_DiscoveredDevice) {
        sensorBio.selectDevice(device.bleID)
    }

    /// Cancels an open transaction, or dismisses a terminal `.paired` / `.failed` state.
    func finishPairing() {
        sensorBio.endPairing()
    }

    func retryPairing() {
        sensorBio.endPairing()
        sensorBio.beginPairing()
    }

    // MARK: device

    /// Blinks the band's LED so the person can tell which one is theirs.
    func findMyBand() async {
        do { try await sensorBio.userLED(green: true, blink: true, for: 5) } catch { lastError = Self.message(for: error) }
    }

    func reconnect() {
        guard let id = sensorBio.pairedDevice?.macAddress else { return }
        sensorBio.connect(id)
    }

    /// The iOS SDK syncs by itself whenever the band connects (it has no sync call), so "Sync now"
    /// reconnects to start one.
    func syncNow() {
        guard !syncing else { return }
        reconnect()
    }

    // MARK: buzzes

    /// A mobility-check cue: buzzes the band if it's connected, and the phone too (it's in the
    /// person's hand during the app's own check). `pattern` is zeroed | hold_done | complete.
    func buzz(_ pattern: String) {
        let cue = Self.cue(pattern)
        Self.vibratePhone(times: cue.phoneBuzzes)
        Task { await buzzBand(cue.band) }
    }

    /// Runs the band's motor. False if no band is connected or the command failed.
    @discardableResult
    func buzzBand(_ buzz: BandBuzz) async -> Bool {
        guard connected else { return false }
        do {
            try await sensorBio.hapticMotor(pulse: buzz.pulse, intensity: Self.buzzIntensity,
                                            for: min(max(buzz.seconds, 1), 10))
            return true
        } catch {
            return false
        }
    }

    /// The website's mobility check can't reach the band, so it queues buzzes on our server; this
    /// collects them and runs the band's motor until the task is cancelled. The server says how soon
    /// to ask again: every second while a check is running, every few seconds otherwise.
    func relayBuzzes(api: APIClient) async {
        while !Task.isCancelled {
            var wait = Self.idlePollMs
            if let got: BandCommands = try? await api.get("/api/band/commands") {
                for (i, c) in got.commands.enumerated() {
                    let buzz = c.band ?? Self.cue(c.pattern).band
                    if i > 0 { try? await Task.sleep(for: .milliseconds(buzz.seconds * 1000 + 300)) }
                    await buzzBand(buzz)
                }
                wait = min(max(got.pollMs ?? Self.idlePollMs, 500), 30_000)
            }
            try? await Task.sleep(for: .milliseconds(wait))
        }
    }

    /// The cues, the same as the website's (server: app/band_haptics.py).
    private static func cue(_ pattern: String) -> (phoneBuzzes: Int, band: BandBuzz) {
        switch pattern {
        case "zeroed": return (1, BandBuzz(pulse: false, seconds: 1))
        case "hold_done": return (1, BandBuzz(pulse: false, seconds: 1))
        default: return (3, BandBuzz(pulse: true, seconds: 2))      // complete
        }
    }

    private static func vibratePhone(times: Int) {
        for i in 0..<times {
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(i * 550)) {
                AudioServicesPlaySystemSound(kSystemSoundID_Vibrate)
            }
        }
    }

    // MARK: helpers

    private func record(bpm: Int) {
        guard bpm > 0 else { return }
        liveHR = bpm
        hrSamples.append(HRSample(at: .now, bpm: bpm))
        if hrSamples.count > Self.maxSamples { hrSamples.removeFirst(hrSamples.count - Self.maxSamples) }
    }

    static func message(for error: Error) -> String {
        if let e = error as? APIError { return e.message }
        if case SB_AuthError.refreshTokenExpired = error { return "Your Sensor Bio sign-in expired. Try again." }
        if case SB_AuthError.missingAuthToken = error { return "Sign in to Sensor Bio first." }
        return error.localizedDescription
    }

    static func describe(_ failure: SB_PairingFailure) -> String {
        switch failure {
        case .bluetoothOff: return "Bluetooth is off. Turn it on in Control Center, then try again."
        case .scanTimeout: return "No band found nearby. Make sure it's charged and close to your phone."
        case .connectTimeout: return "Couldn't connect to the band. Try again."
        case .connectionLost: return "The connection dropped. Keep the band close and try again."
        case .notConfirmed: return "The band's button wasn't pressed in time."
        case .deviceUnavailable: return "That band isn't available. It may be paired to another phone."
        @unknown default: return "Pairing didn't work. Try again."
        }
    }
}

// The SDK docs (4.3.1) don't list SB_DiscoveredDevice's fields; `selectDevice(_:)` takes the
// BLE id as a String. These two accessors are the only places that assume field names:
// if the SDK names them differently, fix them here.
extension SB_DiscoveredDevice {
    var bleID: String { id }
    var displayName: String { name ?? "Sensor Bio band" }
}
