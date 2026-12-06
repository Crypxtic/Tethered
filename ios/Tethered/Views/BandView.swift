import AuthenticationServices
import Charts
import SensorBioSDK
import SwiftUI

/// Everything about the band: linking the account whose data the dashboard reads (Sensor Bio
/// sign-in, organization request, demo), and this phone's Bluetooth connection through the SDK.
struct BandView: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    var setupMode = false

    var body: some View {
        List {
            if let m = app.bandLinkMessage { NoticeBanner(message: m) }
            if let e = app.bandLinkError { ErrorBanner(message: e) }
            if let e = band.lastError { ErrorBanner(message: e) }
            AccountLinkSection()
            if app.me?.sdkAvailable == true { PhoneConnectionSection(setupMode: setupMode) }
        }
        .navigationTitle(setupMode ? "" : "Band")
        .task { try? await app.reloadMe() }
        .sheet(isPresented: pairingBinding) { PairingSheet().interactiveDismissDisabled() }
    }

    private var pairingBinding: Binding<Bool> {
        Binding(get: { band.pairingState != nil }, set: { if !$0 { band.finishPairing() } })
    }
}

// MARK: - account link (whose data the dashboard reads)

private struct AccountLinkSection: View {
    @Environment(AppModel.self) private var app
    @Environment(\.webAuthenticationSession) private var webAuth
    @State private var busy = false
    @State private var error: String?
    @State private var confirmUnlink = false

    var body: some View {
        if let me = app.me {
            Section("Your band's data") {
                if let link = me.band {
                    Text(link.title).font(.headline)
                    if link.needsRelink {
                        Text("Sensor Bio needs you to sign in again before your data can update.").foregroundStyle(Color.warn)
                        if link.authMode == "org" {
                            Muted("Ask your organization's admin to link it again.")
                        } else {
                            Button("Sign in again") { act { try await signInWithSensorBio() } }
                        }
                    }
                    if let at = link.linkedAt { LabeledRow(label: "Linked", value: DateText.ago(at)) }
                    if let at = link.lastSyncedAt { LabeledRow(label: "Data last fetched", value: DateText.ago(at)) }
                    if link.provider == "demo" && me.sensorbioAvailable {
                        Button("Connect my own Sensor Bio band instead") { act { try await signInWithSensorBio() } }
                    }
                    Button("Unlink", role: .destructive) { confirmUnlink = true }
                } else {
                    Text("No band linked").font(.headline)
                    Muted("Tethered reads your sleep, heart and activity from Sensor Bio. Pick how to link:")
                    if me.sensorbioAvailable {
                        Button("Sign in with Sensor Bio") { act { try await signInWithSensorBio() } }.bold()
                        Muted("Opens Sensor Bio's sign-in, then comes back here.")
                    }
                    if me.orgAvailable {
                        if me.orgRequest {
                            Muted("You asked to be linked through your organization. An admin will connect your band soon.")
                            Button("Cancel request") {
                                act { let _: [String: Bool] = try await app.api.delete("/api/band/org-request"); try await app.reloadMe() }
                            }
                        } else {
                            Button("My organization gave me a band") {
                                act { let _: [String: Bool] = try await app.api.post("/api/band/org-request"); try await app.reloadMe() }
                            }
                            Muted("Asks an admin to link it for you.")
                        }
                    }
                    Button("Try with a demo band") {
                        act { let _: BandLinkResponse = try await app.api.post("/api/band/demo"); try await app.reloadMe() }
                    }
                    Muted("Sample data, so you can see how Tethered works.")
                }
                if let error { Text(error).foregroundStyle(.red) }
                if busy { ProgressView() }
            }
            .disabled(busy)
            .confirmationDialog("Unlink your band?", isPresented: $confirmUnlink, titleVisibility: .visible) {
                Button("Unlink", role: .destructive) {
                    act {
                        let _: BandLinkResponse = try await app.api.delete("/api/band")
                        app.lastDashboard = nil
                        try await app.reloadMe()
                    }
                }
            } message: {
                Text("Your dashboard and groups stop getting new data until you link again. Nothing is deleted from Sensor Bio.")
            }
        }
    }

    private func act(_ work: @escaping () async throws -> Void) {
        busy = true
        error = nil
        Task {
            defer { busy = false }
            do { try await work() } catch let e as ASWebAuthenticationSessionError where e.code == .canceledLogin {
                // closed the sign-in sheet: nothing to report
            } catch { self.error = errorMessage(error) }
        }
    }

    /// Sensor Bio sign-in in a secure browser sheet; the server sends it back to tethered://band/callback.
    private func signInWithSensorBio() async throws {
        app.bandLinkMessage = nil
        app.bandLinkError = nil
        let r: ConnectResponse = try await app.api.post("/api/band/connect", body: ConnectBody(app: true))
        guard let url = URL(string: r.url) else { throw APIError(status: 0, message: "Sensor Bio sent a bad sign-in address.") }
        let callback = try await webAuth.authenticate(using: url, callbackURLScheme: r.callbackScheme ?? AppModel.urlScheme)
        app.handle(url: callback)
    }
}

// MARK: - this phone ↔ band (Sensor Bio SDK)

private struct PhoneConnectionSection: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    let setupMode: Bool
    @State private var confirmForget = false

    var body: some View {
        Section {
            if !band.isSignedIn {
                Muted("Connect this phone to Sensor Bio as you, then pair your band.")
                Button {
                    Task { await band.signIn(api: app.api, email: app.me?.email) }
                } label: {
                    if band.isRegistering { ProgressView() } else { Text("Connect this phone").bold() }
                }
                .disabled(band.isRegistering)
            } else if !band.hasDevice {
                if !band.bluetoothAvailable { Text("Bluetooth is off. Turn it on to pair.").foregroundStyle(Color.warn) }
                Muted("Hold your band close to the phone. When it's found, press the band's button to confirm.")
                Button("Pair my band") { band.startPairing() }.bold()
                Muted("Tethered will ask for permission to use Bluetooth.")
                Button("Disconnect this phone from Sensor Bio") { Task { await band.signOut() } }
            } else {
                HStack {
                    Dot(color: band.connected ? .good : .gray, size: 10)
                    Text(band.connected ? "Connected" : "Not connected").fontWeight(.medium)
                }
                if let b = band.batteryLevel { LabeledRow(label: "Battery", value: "\(b)%\(band.charging == true ? " · charging" : "")") }
                if let w = band.worn { LabeledRow(label: "On your wrist", value: w ? "Yes" : "No") }
                if band.syncing {
                    Muted("Syncing \(band.percentSynced)%")
                    ProgressView(value: Double(band.percentSynced), total: 100)
                } else {
                    LabeledRow(label: "Last sync", value: band.lastSync.map { $0.formatted(.relative(presentation: .named)) } ?? "not yet")
                }
                HStack {
                    Button("Sync now") { band.syncNow() }.disabled(band.syncing)
                    Button("Find my band") { Task { await band.findMyBand() } }.disabled(!band.connected)
                    if !band.connected { Button("Reconnect") { band.reconnect() } }
                }
                .buttonStyle(.bordered)
                if !setupMode { LiveHeart() }
                Button("Forget this band", role: .destructive) { confirmForget = true }
            }
        } header: {
            Text("This phone and your band")
        } footer: {
            Text("Pairing lets this phone pull data from your band over Bluetooth and send it to Sensor Bio, and shows your heart rate live.")
        }
        .confirmationDialog("Forget this band?", isPresented: $confirmForget, titleVisibility: .visible) {
            Button("Forget", role: .destructive) { Task { await band.signOut() } }
        } message: {
            Text("This phone disconnects from the band and clears what the Sensor Bio app stored here. Your account link and history stay.")
        }
    }
}

private struct LiveHeart: View {
    @EnvironmentObject private var band: BandManager

    var body: some View {
        HStack {
            Image(systemName: "heart.fill").foregroundStyle(Color.heartTint)
            Text(band.liveHR.map { "\($0) bpm" } ?? "Waiting for heart rate…").font(.headline)
            if let hrv = band.liveHRV { Muted("HRV \(hrv) ms") }
        }
        if band.hrSamples.count > 1 {
            LineSeries(values: band.hrSamples.map { Double($0.bpm) }, tint: .heartTint, fromZero: false)
        } else {
            Muted("Live heart rate shows while the band is connected and on your wrist.")
        }
    }
}

private struct PairingSheet: View {
    @EnvironmentObject private var band: BandManager

    var body: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: 16) {
                switch band.pairingState {
                case .scanning(let devices):
                    ProgressView()
                    Muted(devices.isEmpty ? "Keep the band close to your phone." : "Tap your band:")
                    ForEach(devices, id: \.bleID) { d in
                        Button { band.choose(d) } label: {
                            Text(d.displayName).fontWeight(.medium).frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .buttonStyle(.bordered)
                    }
                case .connecting(let d):
                    ProgressView()
                    Muted(d.displayName)
                case .awaitingConfirmation:
                    Muted("Its light will flash. Press the button once to confirm it's yours.")
                case .paired:
                    Muted("Your band will sync in the background whenever it's near this phone.")
                    Button("Done") { band.finishPairing() }.buttonStyle(.borderedProminent)
                case .failed(let reason):
                    Text(BandManager.describe(reason))
                    Button("Try again") { band.retryPairing() }.buttonStyle(.borderedProminent)
                case nil:
                    EmptyView()
                }
                Spacer()
            }
            .padding()
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if !isPaired {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(isFailed ? "Close" : "Cancel") { band.finishPairing() }
                    }
                }
            }
        }
        .presentationDetents([.medium])
    }

    private var isPaired: Bool { if case .paired = band.pairingState { return true } else { return false } }
    private var isFailed: Bool { if case .failed = band.pairingState { return true } else { return false } }

    private var title: String {
        switch band.pairingState {
        case .scanning: return "Looking for your band"
        case .connecting: return "Connecting"
        case .awaitingConfirmation: return "Press the button on your band"
        case .paired: return "Band paired"
        case .failed: return "Pairing didn't work"
        case nil: return ""
        }
    }
}
