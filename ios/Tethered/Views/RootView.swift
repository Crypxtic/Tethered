import SwiftUI

struct RootView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        Group {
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
        // Invite links: tethered://join/CODE, or https://<server>/join/CODE as a universal link.
        .onOpenURL { app.handle(url: $0) }
        .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { activity in
            if let url = activity.webpageURL { app.handle(url: url) }
        }
    }
}

struct MainTabs: View {
    @Environment(AppModel.self) private var app
    @State private var unread = 0

    var body: some View {
        @Bindable var app = app
        TabView(selection: $app.tab) {
            Tab("Today", systemImage: "heart.text.square", value: AppTab.today) {
                NavigationStack { DashboardView() }
            }
            Tab("Groups", systemImage: "person.3", value: AppTab.groups) {
                NavigationStack(path: $app.groupsPath) { GroupsView() }
            }
            Tab("Band", systemImage: "applewatch.radiowaves.left.and.right", value: AppTab.band) {
                NavigationStack { BandView() }
            }
            Tab("Activity", systemImage: "bell", value: AppTab.activity) {
                NavigationStack { ActivityView(unread: $unread) }
            }
            .badge(unread)
            Tab("You", systemImage: "person.crop.circle", value: AppTab.you) {
                NavigationStack { SettingsView() }
            }
        }
        .sheet(item: inviteBinding) { invite in
            JoinGroupSheet(initialCode: invite.code) { groupID in
                app.openGroup(groupID)
            }
        }
        .task { await pollNotifications() }
    }

    /// Shows the join sheet whenever an invite link arrives (or one was kept through sign-up).
    private var inviteBinding: Binding<PendingInvite?> {
        Binding(
            get: { app.pendingInvite.map(PendingInvite.init) },
            set: { if $0 == nil { app.pendingInvite = nil } }
        )
    }

    /// The server has no push yet, so check for new notifications every minute.
    private func pollNotifications() async {
        while !Task.isCancelled {
            if let n: NotificationsResponse = try? await app.api.get("/api/notifications", query: ["limit": "1"]) {
                unread = n.unread
            }
            try? await Task.sleep(for: .seconds(60))
        }
    }
}

struct PendingInvite: Identifiable {
    let code: String
    var id: String { code }
}
