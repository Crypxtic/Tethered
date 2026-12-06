import SwiftUI

struct YouView: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    @State private var error: String?

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            if let me = app.me {
                Section("Account") {
                    Text(me.name).font(.headline)
                    if let email = me.email { Muted(email) }
                }
                Section {
                    reminder("Wind-down before bed", "About 30 minutes before your usual bedtime.", me.settings.bedtimeReminder == true) {
                        SettingsUpdate(bedtimeReminder: $0)
                    }
                    reminder("Time to move", "When you've been sitting for a long stretch.", me.settings.moveReminder == true) {
                        SettingsUpdate(moveReminder: $0)
                    }
                    reminder("Drink some water", "A few gentle reminders through the day.", me.settings.waterReminder == true) {
                        SettingsUpdate(waterReminder: $0)
                    }
                } header: {
                    Text("Reminders")
                } footer: {
                    Text("Sent as notifications, timed to your own evening (\(me.settings.tz ?? "your time zone")).")
                }
                Section("Health") {
                    NavigationLink(value: Screen.health) {
                        navRow("Health information", me.hasProfile ? "Age, height, conditions, goals and emergency contact" : "Not filled in yet")
                    }
                    NavigationLink(value: Screen.mobility) {
                        navRow("Shoulder mobility check", "Measure how far each arm moves, using your phone")
                    }
                }
                if me.isAdmin {
                    Section("Admin") {
                        NavigationLink(value: Screen.admin) {
                            navRow("Organization bands", "Link people to bands your organization manages")
                        }
                    }
                }
                Section("Server") { Muted(app.serverURL) }
                Section {
                    Button("Sign out", role: .destructive) {
                        Task {
                            if band.isSignedIn { await band.signOut() }
                            await app.signOut()
                        }
                    }
                }
            }
        }
        .navigationTitle("You")
    }

    private func reminder(_ title: String, _ detail: String, _ on: Bool, _ update: @escaping (Bool) -> SettingsUpdate) -> some View {
        Toggle(isOn: Binding(get: { on }, set: { value in
            Task {
                do { try await app.updateReminders(update(value)) } catch { self.error = errorMessage(error) }
            }
        })) {
            VStack(alignment: .leading) {
                Text(title)
                Muted(detail)
            }
        }
    }

    private func navRow(_ title: String, _ detail: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).fontWeight(.medium)
            Muted(detail)
        }
    }
}
