import Foundation
import Observation

enum AppTab: Hashable { case today, groups, band, activity, you }

/// Screens pushed inside the Today and You tabs.
enum Screen: Hashable { case allDays, health, admin, mobility }

/// App-wide state: which server we talk to, who is signed in, and where the app is showing.
@MainActor
@Observable
final class AppModel {
    enum Phase: Equatable { case launching, signedOut, onboarding, ready }

    static let defaultServer = "http://localhost:8000"   // the simulator reaches your Mac as localhost
    static let urlScheme = "tethered"
    private static let serverKey = "tethered.serverURL"
    private static let inviteKey = "tethered.pendingInvite"

    private(set) var phase: Phase = .launching
    private(set) var me: Me?
    var serverURL: String
    let api: APIClient

    // navigation
    var tab: AppTab = .today
    var todayPath: [Screen] = []
    var groupsPath: [Int] = []
    var youPath: [Screen] = []
    /// The last dashboard loaded, for the "All days" screen.
    var lastDashboard: Dashboard?
    /// Result of a Sensor Bio sign-in that came back through tethered://band/callback.
    var bandLinkMessage: String?
    var bandLinkError: String?
    /// An invite opened from a link, kept through sign-up and setup (like the website did).
    var pendingInvite: String? {
        didSet { UserDefaults.standard.set(pendingInvite, forKey: Self.inviteKey) }
    }

    init() {
        let saved = UserDefaults.standard.string(forKey: Self.serverKey) ?? Self.defaultServer
        serverURL = saved
        api = APIClient(baseURL: URL(string: saved) ?? URL(string: Self.defaultServer)!)
        pendingInvite = UserDefaults.standard.string(forKey: Self.inviteKey)
    }

    // MARK: links

    /// `tethered://join/CODE`, an https invite link `<server>/join/CODE` (universal link), and
    /// `tethered://band/callback?code&state` (Sensor Bio sign-in hand-back).
    func handle(url: URL) {
        let parts = url.pathComponents.filter { $0 != "/" }
        if url.scheme == Self.urlScheme, url.host() == "join", let code = parts.first {
            setInvite(code)
        } else if url.scheme == Self.urlScheme, url.host() == "band", parts.first == "callback" {
            Task { await finishSensorBioLink(url) }
        } else if ["http", "https"].contains(url.scheme ?? ""), parts.count == 2, parts[0] == "join" {
            setInvite(parts[1])
        }
    }

    func setInvite(_ code: String?) {
        let trimmed = code?.trimmingCharacters(in: .whitespacesAndNewlines)
        pendingInvite = (trimmed?.isEmpty ?? true) ? nil : trimmed
    }

    func go(_ tab: AppTab) {
        self.tab = tab
        switch tab {
        case .today: todayPath = []
        case .groups: groupsPath = []
        case .you: youPath = []
        default: break
        }
    }

    private func finishSensorBioLink(_ url: URL) async {
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        func value(_ name: String) -> String? { items.first { $0.name == name }?.value }
        bandLinkMessage = nil
        bandLinkError = nil
        if value("error") != nil {
            bandLinkError = "Sensor Bio access wasn't approved, so nothing was linked."
            return
        }
        guard let code = value("code"), !code.isEmpty, let state = value("state"), !state.isEmpty else {
            bandLinkError = "That link attempt expired. Please try again."
            return
        }
        do {
            let updated: Me = try await api.post("/api/band/complete", body: CompleteBody(code: code, state: state))
            apply(updated)
            bandLinkMessage = "Sensor Bio band linked"
        } catch {
            bandLinkError = (error as? APIError)?.message ?? error.localizedDescription
        }
    }

    func openGroup(_ id: Int) {
        tab = .groups
        groupsPath = [id]
    }

    /// Notification links are server paths: "/groups/5", "/dashboard", "/history", "/profile".
    func open(link: String?) {
        guard let link else { return }
        let parts = link.split(separator: "/").map(String.init)
        switch parts.first {
        case "groups": if parts.count > 1, let id = Int(parts[1]) { openGroup(id) } else { go(.groups) }
        case "dashboard": go(.today)
        case "history": go(.activity)
        case "profile", "setup": go(.you)
        case "join": if parts.count > 1 { setInvite(parts[1]) }
        default: break
        }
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
        tab = .today
        todayPath = []
        groupsPath = []
        youPath = []
        lastDashboard = nil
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
