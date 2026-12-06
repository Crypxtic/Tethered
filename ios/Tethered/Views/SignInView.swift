import SwiftUI

struct SignInView: View {
    @Environment(AppModel.self) private var app
    @State private var creating = false
    @State private var name = ""
    @State private var email = ""
    @State private var password = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        @Bindable var app = app
        NavigationStack {
            Form {
                Section {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Tethered").font(.largeTitle.bold())
                        Text("Stay close to the people you care about. Your band notices a rough stretch, you hear about it first, and the people you chose get a gentle nudge to check in.")
                            .font(.subheadline).foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                    if app.pendingInvite != nil {
                        Muted("Sign in or create an account to join the group you were invited to.")
                    }
                }

                Picker("", selection: $creating) {
                    Text("Sign in").tag(false)
                    Text("Create account").tag(true)
                }
                .pickerStyle(.segmented)
                .listRowBackground(Color.clear)

                Section {
                    if creating {
                        TextField("Your name", text: $name).textContentType(.name)
                    }
                    TextField("Email", text: $email)
                        .textContentType(.emailAddress).keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField(creating ? "Password (8+ characters)" : "Password", text: $password)
                        .textContentType(creating ? .newPassword : .password)
                }

                Section {
                    TextField("Server", text: $app.serverURL)
                        .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                } header: {
                    Text("Tethered server")
                } footer: {
                    Text("Simulator: http://localhost:8000. Phone: your computer's address on the same Wi‑Fi, e.g. http://192.168.1.20:8000.")
                }

                if let error {
                    Section { Text(error).foregroundStyle(.red) }
                }

                Section {
                    Button {
                        Task { await submit() }
                    } label: {
                        HStack {
                            Spacer()
                            if busy { ProgressView() } else { Text(creating ? "Create account" : "Sign in").bold() }
                            Spacer()
                        }
                    }
                    .disabled(busy || !valid)
                }
            }
            .navigationTitle(creating ? "Welcome" : "Welcome back")
            .navigationBarTitleDisplayMode(.inline)
        }
    }

    private var valid: Bool {
        email.contains("@") && password.count >= (creating ? 8 : 1) && (!creating || !name.trimmingCharacters(in: .whitespaces).isEmpty)
    }

    private func submit() async {
        busy = true
        error = nil
        defer { busy = false }
        do {
            if creating {
                try await app.signUp(name: name, email: email, password: password)
            } else {
                try await app.signIn(email: email, password: password)
            }
        } catch {
            self.error = errorMessage(error)
        }
    }
}

/// First run after sign-up: 1. link your band, 2. health information, 3. all set.
/// A band is optional, so family can skip straight to groups.
struct OnboardingView: View {
    enum Step: Hashable { case profile, done }
    @Environment(AppModel.self) private var app
    @State private var path: [Step] = []

    var body: some View {
        NavigationStack(path: $path) {
            BandView(setupMode: true)
                .safeAreaInset(edge: .top) {
                    VStack(spacing: 4) {
                        SetupSteps(current: 0)
                        Muted("Your dashboard fills in from your Sensor Bio band.")
                    }
                    .frame(maxWidth: .infinity).padding(.vertical, 6).background(.bar)
                }
                .navigationTitle("Hi \(app.me?.name.components(separatedBy: " ").first ?? "there"), let's link your band")
                .navigationBarTitleDisplayMode(.inline)
                .safeAreaInset(edge: .bottom) {
                    VStack(spacing: 6) {
                        Button {
                            path.append(.profile)
                        } label: {
                            Text(app.me?.band == nil ? "I don't have a band" : "Continue").bold().frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.large)
                        if app.me?.band == nil {
                            Text("No band? You can still join groups to look out for friends and family, and link one later.")
                                .font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center)
                        }
                    }
                    .padding()
                    .background(.bar)
                }
                .navigationDestination(for: Step.self) { step in
                    switch step {
                    case .profile:
                        HealthProfileView(saveLabel: "Save and continue") { path.append(.done) }
                            .safeAreaInset(edge: .top) { SetupSteps(current: 1).padding(.vertical, 6).frame(maxWidth: .infinity).background(.bar) }
                            .toolbar {
                                ToolbarItem(placement: .confirmationAction) { Button("Skip") { path.append(.done) } }
                            }
                    case .done:
                        SetupDoneView()
                            .safeAreaInset(edge: .top) { SetupSteps(current: 2).padding(.vertical, 6).frame(maxWidth: .infinity).background(.bar) }
                    }
                }
        }
        .task { try? await app.reloadMe() }
    }
}

private struct SetupDoneView: View {
    @Environment(AppModel.self) private var app
    @State private var error: String?

    var body: some View {
        VStack(spacing: 16) {
            Spacer()
            Image(systemName: "checkmark.seal.fill").font(.system(size: 56)).foregroundStyle(.tint)
            Text("You're all set").font(.title.bold())
            Text(message).multilineTextAlignment(.center).foregroundStyle(.secondary)
            if let error { Text(error).foregroundStyle(.red) }
            Spacer()
            Button {
                Task { await finish() }
            } label: {
                Text(app.pendingInvite != nil ? "Continue to your invite" : app.me?.band != nil ? "Go to my dashboard" : "Go to groups")
                    .bold().frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
        }
        .padding()
        .navigationBarBackButtonHidden(false)
    }

    private var message: String {
        guard let band = app.me?.band else {
            return "You can join or start a group now, and link a band later from the Band tab."
        }
        return band.provider == "demo"
            ? "Your dashboard is showing the demo band. Connect your own Sensor Bio band from the Band tab whenever you're ready."
            : "Your dashboard will keep itself up to date as your band syncs."
    }

    private func finish() async {
        let hasBand = app.me?.band != nil
        do {
            try await app.finishOnboarding()
            app.go(hasBand ? .today : .groups)   // a pending invite opens its join sheet on top
        } catch {
            self.error = errorMessage(error)
        }
    }
}

/// "1. Your band  2. Health info  3. All set", like the Android app's setup header.
private struct SetupSteps: View {
    let current: Int

    var body: some View {
        HStack(spacing: 12) {
            ForEach(Array(["1. Your band", "2. Health info", "3. All set"].enumerated()), id: \.offset) { i, label in
                Text(label)
                    .font(.footnote.weight(i == current ? .bold : .regular))
                    .foregroundStyle(i <= current ? Color.accentColor : .secondary)
            }
        }
    }
}
