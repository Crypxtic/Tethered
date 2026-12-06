import Charts
import SensorBioSDK
import SwiftUI

/// Band setup and status: Sensor Bio sign-in (via our server's SDK token), Bluetooth pairing,
/// device state, sync progress and live heart rate. Also the demo band and unlinking.
struct BandView: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    @State private var error: String?
    @State private var confirmForget = false

    var body: some View {
        List {
            if let msg = error ?? band.lastError {
                Section { ErrorBanner(message: msg) }
            }

            serverLink

            if app.me?.sdkAvailable == true {
                sdkSection
            } else {
                Section("Pair over Bluetooth") {
                    Text("Bluetooth pairing needs a Sensor Bio SDK key on the Tethered server (SENSORBIO_SDK_KEY).")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle("Band")
        .refreshable { try? await app.reloadMe() }
        .confirmationDialog("Forget this band?", isPresented: $confirmForget, titleVisibility: .visible) {
            Button("Forget band", role: .destructive) { Task { await band.signOut() } }
        } message: {
            Text("This unpairs the band, signs this phone out of Sensor Bio and clears band data stored on the phone.")
        }
    }

    // MARK: server-side link (what the dashboard and groups read)

    @ViewBuilder
    private var serverLink: some View {
        Section {
            if let link = app.me?.band {
                LabeledContent("Linked", value: link.displayName)
                if let synced = link.lastSyncedAt {
                    LabeledContent("Server last read it", value: DateText.ago(synced))
                }
                if link.status == "relink" {
                    Text("Your Sensor Bio connection needs to be renewed.").foregroundStyle(.orange)
                }
                Button("Unlink from Tethered", role: .destructive) {
                    Task { await call { let _: BandLinkResponse = try await app.api.delete("/api/band") } }
                }
            } else {
                Text("No band linked to your Tethered account yet.").foregroundStyle(.secondary)
                Button("Use the demo band (recorded week)") {
                    Task { await call { let _: BandLinkResponse = try await app.api.post("/api/band/demo") } }
                }
                if app.me?.orgAvailable == true {
                    if app.me?.orgRequest == true {
                        Text("Waiting for an admin to link your band through the organization.")
                            .font(.footnote).foregroundStyle(.secondary)
                        Button("Cancel request") {
                            Task { await call { let _: Empty = try await app.api.delete("/api/band/org-request") } }
                        }
                    } else {
                        Button("Link through your organization") {
                            Task { await call { let _: Empty = try await app.api.post("/api/band/org-request") } }
                        }
                    }
                }
            }
        } header: {
            Text("Tethered account")
        } footer: {
            Text("This is what your dashboard and groups read from.")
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

    private func call(_ work: () async throws -> Void) async {
        do {
            try await work()
            try await app.reloadMe()
            error = nil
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
