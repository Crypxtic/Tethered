import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    @State private var error: String?
    @State private var confirmSignOut = false

    var body: some View {
        List {
            if let me = app.me {
                Section("Account") {
                    LabeledContent("Name", value: me.name)
                    if let email = me.email { LabeledContent("Email", value: email) }
                    if let tz = me.settings.tz { LabeledContent("Time zone", value: tz) }
                }

                Section {
                    Toggle("Wind-down before bed", isOn: reminder(\.bedtimeReminder) { SettingsUpdate(bedtimeReminder: $0) })
                    Toggle("Move after sitting a while", isOn: reminder(\.moveReminder) { SettingsUpdate(moveReminder: $0) })
                    Toggle("Drink water", isOn: reminder(\.waterReminder) { SettingsUpdate(waterReminder: $0) })
                } header: {
                    Text("Private reminders")
                } footer: {
                    Text("Only for you, never sent during your usual sleep hours.")
                }
            }

            if app.me?.isAdmin == true {
                Section {
                    NavigationLink("Admin: link bands") { AdminView() }
                } footer: {
                    Text("Match people to their Sensor Bio account.")
                }
            }

            if let error {
                Section { ErrorBanner(message: error) }
            }

            Section {
                LabeledContent("Server", value: app.serverURL)
                Button("Sign out", role: .destructive) { confirmSignOut = true }
            }
        }
        .navigationTitle("You")
        .refreshable { try? await app.reloadMe() }
        .confirmationDialog("Sign out?", isPresented: $confirmSignOut, titleVisibility: .visible) {
            Button("Sign out", role: .destructive) {
                Task {
                    // The SDK session belongs to this Tethered account, so end it too.
                    if band.isSignedIn { await band.signOut() }
                    await app.signOut()
                }
            }
        } message: {
            Text(band.isSignedIn ? "This also unpairs your band from this phone." : "")
        }
    }

    private func reminder(_ key: KeyPath<ReminderSettings, Bool?>, _ make: @escaping (Bool) -> SettingsUpdate) -> Binding<Bool> {
        Binding(
            get: { app.me?.settings[keyPath: key] ?? true },
            set: { on in
                Task {
                    do { try await app.updateReminders(make(on)) } catch { self.error = error.localizedDescription }
                }
            }
        )
    }
}
