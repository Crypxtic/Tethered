import SwiftUI

struct RootView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        Group {
            switch app.phase {
            case .launching: ProgressView()
            case .signedOut: SignInView()
            case .onboarding: OnboardingView()
            case .ready: MainTabs()
            }
        }
        // tethered://join/CODE, tethered://band/callback, and https://<server>/join/CODE (universal link).
        .onOpenURL { app.handle(url: $0) }
        .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { activity in
            if let url = activity.webpageURL { app.handle(url: url) }
        }
    }
}

struct MainTabs: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    @Environment(\.scenePhase) private var scenePhase
    @State private var unread = 0

    var body: some View {
        @Bindable var app = app
        TabView(selection: $app.tab) {
            Tab("Today", systemImage: "heart.text.square", value: AppTab.today) {
                NavigationStack(path: $app.todayPath) {
                    DashboardView().navigationDestination(for: Screen.self, destination: destination)
                }
            }
            Tab("Groups", systemImage: "person.3", value: AppTab.groups) {
                NavigationStack(path: $app.groupsPath) {
                    GroupsView().navigationDestination(for: Int.self) { GroupDetailView(groupID: $0) }
                }
            }
            Tab("Band", systemImage: "applewatch.radiowaves.left.and.right", value: AppTab.band) {
                NavigationStack { BandView() }
            }
            Tab("Activity", systemImage: "bell", value: AppTab.activity) {
                NavigationStack { ActivityView(unread: $unread) }
            }
            .badge(unread)
            Tab("You", systemImage: "person.crop.circle", value: AppTab.you) {
                NavigationStack(path: $app.youPath) {
                    YouView().navigationDestination(for: Screen.self, destination: destination)
                }
            }
        }
        // Invite links, or one kept through sign-up.
        .sheet(item: inviteBinding) { invite in
            JoinGroupSheet(initialCode: invite.code) { groupID in
                app.setInvite(nil)
                app.openGroup(groupID)
            }
        }
        .task { await pollNotifications() }
        // Pass the website's buzzes on to the band while the app is open and the band connected.
        .task(id: scenePhase == .active && band.connected) {
            if scenePhase == .active && band.connected { await band.relayBuzzes(api: app.api) }
        }
    }

    @ViewBuilder
    private func destination(_ screen: Screen) -> some View {
        switch screen {
        case .allDays: AllDaysView()
        case .health: HealthProfileView()
        case .admin: AdminView()
        case .mobility: MobilityView()
        }
    }

    private var inviteBinding: Binding<PendingInvite?> {
        Binding(
            get: { app.pendingInvite.map(PendingInvite.init) },
            set: { if $0 == nil { app.setInvite(nil) } }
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
