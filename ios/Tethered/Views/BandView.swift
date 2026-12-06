import AuthenticationServices
import Charts
import SensorBioSDK
import SwiftUI

/// Band setup and status: link your band to your Tethered account (Sensor Bio sign-in,
/// your organization, or the demo week), and pair it to this phone over Bluetooth with the
/// Sensor Bio SDK (sign-in via our server's SDK token, pairing, device state, live heart rate).
struct BandView: View {
    var setupMode = false
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    @Environment(\.webAuthenticationSession) private var webAuth
    @State private var error: String?
    @State private var notice: String?
    @State private var busy = false
    @State private var confirmForget = false
    @State private var confirmUnlink = false

    var body: some View {
        List {
            if let msg = error ?? band.lastError {
                Section { ErrorBanner(message: msg) }
            }
            if let notice {
                Section { Label(notice, systemImage: "checkmark.circle.fill").foregroundStyle(.green) }
            }

            serverLink

            if app.me?.sdkAvailable == true {
                sdkSection
            } else if !setupMode {
                Section("Pair over Bluetooth") {
                    Text("Bluetooth pairing needs a Sensor Bio SDK key on the Tethered server (SENSORBIO_SDK_KEY).")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle(setupMode ? "" : "Band")
        .refreshable { try? await app.reloadMe() }
        .confirmationDialog("Forget this band?", isPresented: $confirmForget, titleVisibility: .visible) {
            Button("Forget band", role: .destructive) { Task { await band.signOut() } }
        } message: {
            Text("This unpairs the band, signs this phone out of Sensor Bio and clears band data stored on the phone.")
        }
        .confirmationDialog("Unlink this band?", isPresented: $confirmUnlink, titleVisibility: .visible) {
            Button("Unlink", role: .destructive) {
                Task { await call(done: "Band unlinked") { let _: BandLinkResponse = try await app.api.delete("/api/band") } }
            }
        } message: {
            Text("Your dashboard will be empty until you link one again.")
        }
    }

    // MARK: Tethered account link (what the dashboard and groups read)

    @ViewBuilder
    private var serverLink: some View {
        let me = app.me
        let link = me?.band
        if let link {
            Section {
                VStack(alignment: .leading, spacing: 4) {
                    Label(linkTitle(link), systemImage: "checkmark.circle.fill").foregroundStyle(.green).font(.headline)
                    Text(link.provider == "sensorbio"
                         ? "Last synced \(link.lastSyncedAt.map { DateText.ago($0) } ?? "not yet")."
                         : "Using a recorded Sensor Bio week so you can explore. Switch to your own band any time.")
                        .font(.subheadline).foregroundStyle(.secondary)
                }
                .padding(.vertical, 2)
                if link.needsRelink && link.authMode != "org" {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Your Sensor Bio connection expired.").foregroundStyle(.orange)
                        Button("Reconnect") { Task { await connectSensorBio() } }.disabled(busy)
                    }
                }
                Button("Unlink", role: .destructive) { confirmUnlink = true }
            } header: {
                Text("Your band")
            }
        }

        if link == nil || link?.provider == "demo" {
            Section {
                option(icon: "applewatch",
                       title: "Connect your Sensor Bio band",
                       text: me?.sensorbioAvailable == true
                           ? "You'll sign in to Sensor Bio and approve access. We read your sleep, heart, activity and recovery data, and only ever show your numbers to you."
                           : "Not available yet: this server still needs its Sensor Bio developer credentials.") {
                    Button("Connect") { Task { await connectSensorBio() } }
                        .buttonStyle(.borderedProminent)
                        .disabled(busy || me?.sensorbioAvailable != true)
                }
                if me?.orgAvailable == true {
                    option(icon: "person.3",
                           title: "Link through your organization",
                           text: me?.orgRequest == true
                               ? "Request sent. An admin will match your account to your band, and you'll get a notification when it's linked."
                               : "If your band was set up by your care team or workplace, an admin can link it for you. No Sensor Bio sign-in needed.") {
                        if me?.orgRequest == true {
                            Button("Cancel request") {
                                Task { await call { let _: Empty = try await app.api.delete("/api/band/org-request") } }
                            }
                            .buttonStyle(.bordered)
                        } else {
                            Button("Ask an admin") {
                                Task { await call(done: "Request sent to an admin") { let _: Empty = try await app.api.post("/api/band/org-request") } }
                            }
                            .buttonStyle(.bordered)
                        }
                    }
                }
                if link == nil {
                    option(icon: "play.circle",
                           title: "Try it with a demo band",
                           text: "No band handy? Use a real recorded week from a Sensor Bio band to look around. You can switch later.") {
                        Button("Use demo") {
                            Task { await call(done: "Demo band linked") { let _: BandLinkResponse = try await app.api.post("/api/band/demo") } }
                        }
                        .buttonStyle(.bordered)
                    }
                }
            } header: {
                Text(link == nil ? "Link your band" : "Switch to your own band")
            } footer: {
                Text("This is what your dashboard and groups read from.")
            }
        }
    }

    private func linkTitle(_ link: BandLink) -> String {
        guard link.provider == "sensorbio" else { return "Demo band linked" }
        return link.authMode == "org" ? "Sensor Bio band linked through your organization" : "Sensor Bio band linked"
    }

    private func option<Action: View>(icon: String, title: String, text: String, @ViewBuilder action: () -> Action) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(title, systemImage: icon).font(.headline)
            Text(text).font(.subheadline).foregroundStyle(.secondary)
            action()
        }
        .padding(.vertical, 4)
    }

    /// Sensor Bio account sign-in (OAuth). Runs in Apple's secure sign-in sheet; the server hands the
    /// code back to tethered://band/callback and the app finishes the link with its own session.
    private func connectSensorBio() async {
        busy = true
        defer { busy = false }
        do {
            let start: ConnectResponse = try await app.api.post("/api/band/connect", body: ConnectBody(app: true))
            guard let url = URL(string: start.url) else { throw APIError(status: 0, message: "Sensor Bio sent a bad sign-in address.") }
            let callback = try await webAuth.authenticate(
                using: url,
                callbackURLScheme: start.callbackScheme ?? AppModel.urlScheme,
                preferredBrowserSession: .ephemeral)
            let items = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems ?? []
            let value = { (name: String) in items.first { $0.name == name }?.value }
            if value("error") != nil {
                throw APIError(status: 0, message: "Sensor Bio access wasn't approved, so nothing was linked.")
            }
            guard let code = value("code"), let state = value("state") else {
                throw APIError(status: 0, message: "That link attempt expired. Please try again.")
            }
            let _: Me = try await app.api.post("/api/band/complete", body: CompleteBody(code: code, state: state))
            try await app.reloadMe()
            notice = "Sensor Bio band linked"
            error = nil
        } catch let e as ASWebAuthenticationSessionError where e.code == .canceledLogin {
            // the person closed the sheet: nothing to report
        } catch {
            self.error = error.localizedDescription
        }
    }

    // MARK: SDK

    @ViewBuilder
    private var sdkSection: some View {
        Section {
            if !band.isSignedIn {
                Button {
                    Task { await band.signIn(api: app.api, email: app.me?.email) }
                } label: {
                    HStack {
                        Label("Connect to Sensor Bio", systemImage: "link")
                        if band.isRegistering { Spacer(); ProgressView() }
                    }
                }
                .disabled(band.isRegistering)
            } else if band.pairingState != nil {
                PairingFlow()
            } else if !band.hasDevice {
                Button {
                    band.startPairing()
                } label: {
                    Label("Pair my band", systemImage: "dot.radiowaves.left.and.right")
                }
                if !band.bluetoothAvailable {
                    Text("Bluetooth is off. Turn it on in Control Center.").font(.footnote).foregroundStyle(.orange)
                }
            } else {
                deviceStatus
            }
        } header: {
            Text("Your band on this phone")
        } footer: {
            Text("Keep the band near your phone; it syncs in the background.")
        }

        if band.hasDevice && band.isSignedIn && band.pairingState == nil {
            liveSection
            Section {
                Button("Forget this band", role: .destructive) { confirmForget = true }
            }
        }
    }

    private var deviceStatus: some View {
        Group {
            LabeledContent("Connection") {
                Label(band.connected ? "Connected" : "Not connected",
                      systemImage: band.connected ? "checkmark.circle.fill" : "xmark.circle")
                    .foregroundStyle(band.connected ? .green : .secondary)
            }
            if let level = band.batteryLevel {
                LabeledContent("Battery") {
                    Label("\(level)%\(band.charging == true ? " · charging" : "")",
                          systemImage: band.charging == true ? "battery.100.bolt" : batteryIcon(level))
                }
            }
            if let worn = band.worn {
                LabeledContent("On your wrist", value: worn ? "Yes" : "No")
            }
            if band.syncing {
                VStack(alignment: .leading) {
                    Text("Syncing… \(band.percentSynced)%").font(.subheadline)
                    ProgressView(value: Double(band.percentSynced), total: 100)
                }
            } else if let last = band.lastSync {
                LabeledContent("Last sync", value: last.formatted(.relative(presentation: .named)))
            }
            HStack {
                if !band.connected {
                    Button("Reconnect") { band.reconnect() }.buttonStyle(.bordered)
                }
                Button("Find my band") { Task { await band.findMyBand() } }
                    .buttonStyle(.bordered)
                    .disabled(!band.connected)
            }
        }
    }

    private var liveSection: some View {
        Section("Live heart rate") {
            HStack(alignment: .firstTextBaseline) {
                Image(systemName: "heart.fill").foregroundStyle(.red)
                    .symbolEffect(.pulse, isActive: band.liveHR != nil)
                Text(band.liveHR.map(String.init) ?? "–").font(.largeTitle.monospacedDigit().bold())
                Text("bpm").foregroundStyle(.secondary)
                Spacer()
                if let hrv = band.liveHRV {
                    Text("HRV \(hrv) ms").font(.subheadline).foregroundStyle(.secondary)
                }
            }
            if band.hrSamples.count > 1 {
                Chart(band.hrSamples) { s in
                    LineMark(x: .value("Time", s.at), y: .value("bpm", s.bpm))
                        .interpolationMethod(.catmullRom)
                        .foregroundStyle(.red)
                }
                .chartYScale(domain: .automatic(includesZero: false))
                .frame(height: 110)
            } else {
                Text("Readings appear here while the band is connected and streaming.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    private func batteryIcon(_ level: Int) -> String {
        switch level {
        case ..<15: return "battery.0"
        case ..<40: return "battery.25"
        case ..<65: return "battery.50"
        case ..<90: return "battery.75"
        default: return "battery.100"
        }
    }

    private func call(done: String? = nil, _ work: () async throws -> Void) async {
        do {
            try await work()
            try await app.reloadMe()
            error = nil
            notice = done
        } catch {
            self.error = error.localizedDescription
        }
    }
}

/// Renders the SDK's pairing transaction: scanning → connecting → press the band's button → paired / failed.
private struct PairingFlow: View {
    @EnvironmentObject private var band: BandManager

    var body: some View {
        switch band.pairingState {
        case .scanning(let devices):
            HStack {
                ProgressView()
                Text(devices.isEmpty ? "Looking for bands nearby…" : "Tap your band").padding(.leading, 6)
            }
            ForEach(devices, id: \.bleID) { device in
                Button {
                    band.choose(device)
                } label: {
                    Label(device.displayName, systemImage: "applewatch")
                }
            }
            Button("Cancel", role: .cancel) { band.finishPairing() }

        case .connecting(let device):
            HStack {
                ProgressView()
                Text("Connecting to \(device.displayName)…").padding(.leading, 6)
            }
            Button("Cancel", role: .cancel) { band.finishPairing() }

        case .awaitingConfirmation:
            VStack(alignment: .leading, spacing: 6) {
                Label("Press the button on your band", systemImage: "hand.tap.fill").font(.headline)
                Text("Its light is blinking. Pressing the button confirms it's yours.")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            .padding(.vertical, 4)
            Button("Cancel", role: .cancel) { band.finishPairing() }

        case .paired:
            Label("Band paired", systemImage: "checkmark.seal.fill").foregroundStyle(.green)
            Button("Done") { band.finishPairing() }

        case .failed(let failure):
            Text(BandManager.describe(failure)).foregroundStyle(.orange)
            Button("Try again") { band.retryPairing() }
            Button("Cancel", role: .cancel) { band.finishPairing() }

        case .none:
            EmptyView()

        @unknown default:
            Button("Cancel pairing", role: .cancel) { band.finishPairing() }
        }
    }
}
