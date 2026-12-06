import SwiftUI

struct RootView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        switch app.phase {
        case .launching:
            ProgressView("Loading…")
        case .signedOut:
            SignInView()
        case .onboarding:
            OnboardingView()
        case .ready:
            MainTabs()
        }
    }
}

struct MainTabs: View {
    @Environment(AppModel.self) private var app
    @State private var unread = 0

    var body: some View {
        TabView {
            Tab("Today", systemImage: "heart.text.square") {
                NavigationStack { DashboardView() }
            }
            Tab("Groups", systemImage: "person.3") {
                NavigationStack { GroupsView() }
            }
            Tab("Band", systemImage: "applewatch.radiowaves.left.and.right") {
                NavigationStack { BandView() }
            }
            Tab("Activity", systemImage: "bell") {
                NavigationStack { ActivityView(unread: $unread) }
            }
            .badge(unread)
            Tab("You", systemImage: "person.crop.circle") {
                NavigationStack { SettingsView() }
            }
        }
        .task { await pollNotifications() }
    }

    /// The server has no push yet (see README "Still to do"), so check for new notifications every minute.
    private func pollNotifications() async {
        while !Task.isCancelled {
            if let n: NotificationsResponse = try? await app.api.get("/api/notifications", query: ["limit": "1"]) {
                unread = n.unread
            }
            try? await Task.sleep(for: .seconds(60))
        }
    }
}
