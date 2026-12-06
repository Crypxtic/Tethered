import SwiftUI
import SensorBioSDK

@main
struct TetheredApp: App {
    @State private var app = AppModel()
    @StateObject private var band = BandManager()

    init() {
        // Per the SDK docs: pick the environment before first use, then restore the keychain session.
        BandManager.configureSDK()
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(app)
                .environmentObject(band)
                .task { await app.bootstrap() }
        }
    }
}
