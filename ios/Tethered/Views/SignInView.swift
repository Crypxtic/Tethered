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
                    Text("On a phone, use your computer's address on the same Wi‑Fi, e.g. http://192.168.1.20:8000.")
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
            self.error = error.localizedDescription
        }
    }
}

/// First run after sign-up: a band is optional, so family can skip straight to groups.
struct OnboardingView: View {
    @Environment(AppModel.self) private var app
    @State private var error: String?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text("Link a band to see your sleep, recovery and activity, and to let the groups you choose know how you're doing. You can also skip this and join a group just to look out for someone.")
                        .foregroundStyle(.secondary)
                }
                Section("Your band") {
                    NavigationLink {
                        BandView()
                    } label: {
                        Label("Set up my band", systemImage: "applewatch")
                    }
                }
                if let error {
                    Section { Text(error).foregroundStyle(.red) }
                }
                Section {
                    Button(app.me?.band == nil ? "Skip for now" : "Continue") {
                        Task {
                            do { try await app.finishOnboarding() } catch { self.error = error.localizedDescription }
                        }
                    }
                    .bold()
                }
            }
            .navigationTitle("Hi, \(app.me?.name.components(separatedBy: " ").first ?? "there")")
            .task { try? await app.reloadMe() }
        }
    }
}
