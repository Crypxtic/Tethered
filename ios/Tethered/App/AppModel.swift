import Foundation
import Observation

/// App-wide state: which server we talk to and who is signed in.
@MainActor
@Observable
final class AppModel {
    enum Phase: Equatable { case launching, signedOut, onboarding, ready }

    static let defaultServer = "http://localhost:8000"
    private static let serverKey = "tethered.serverURL"

    private(set) var phase: Phase = .launching
    private(set) var me: Me?
    var serverURL: String
    let api: APIClient

    init() {
        let saved = UserDefaults.standard.string(forKey: Self.serverKey) ?? Self.defaultServer
        serverURL = saved
        api = APIClient(baseURL: URL(string: saved) ?? URL(string: Self.defaultServer)!)
    }

    // MARK: session

    func bootstrap() async {
        do {
            try await reloadMe()
            await sendTimezone()
        } catch {
            phase = .signedOut
        }
    }

    func reloadMe() async throws {
        let me: Me = try await api.get("/api/me")
        apply(me)
    }

    func signIn(email: String, password: String) async throws {
        try applyServerURL()
        let me: Me = try await api.post("/api/auth/login", body: LoginBody(email: email, password: password))
        apply(me)
        await sendTimezone()
    }

    func signUp(name: String, email: String, password: String) async throws {
        try applyServerURL()
        let me: Me = try await api.post("/api/auth/signup", body: SignupBody(name: name, email: email, password: password))
        apply(me)
        await sendTimezone()
    }

    func finishOnboarding() async throws {
        let me: Me = try await api.post("/api/onboarding/complete")
        apply(me)
    }

    func signOut() async {
        let _: OK? = try? await api.post("/api/auth/logout")
        HTTPCookieStorage.shared.cookies(for: api.baseURL)?.forEach(HTTPCookieStorage.shared.deleteCookie)
        me = nil
        phase = .signedOut
    }

    func updateReminders(_ update: SettingsUpdate) async throws {
        let me: Me = try await api.put("/api/me/settings", body: update)
        apply(me)
    }

    /// Bedtime and reminders use the person's own evening, so tell the server our time zone.
    private func sendTimezone() async {
        let _: TimezoneBody? = try? await api.post("/api/me/timezone", body: TimezoneBody(tz: TimeZone.current.identifier))
    }

    private func apply(_ me: Me) {
        self.me = me
        phase = me.onboarded ? .ready : .onboarding
    }

    private func applyServerURL() throws {
        let trimmed = serverURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: trimmed), let scheme = url.scheme, ["http", "https"].contains(scheme), url.host() != nil else {
            throw APIError(status: 0, message: "Enter a server address like http://192.168.1.20:8000")
        }
        serverURL = trimmed
        UserDefaults.standard.set(trimmed, forKey: Self.serverKey)
        api.setBaseURL(url)
    }
}
