import Foundation

// Shapes of the Tethered server's JSON (snake_case is converted by APIClient).
// Health numbers are Doubles: the server sends floats from pandas and ints from the profile.

// MARK: - Account

struct Me: Decodable, Equatable {
    let id: Int
    let name: String
    let email: String?
    let onboarded: Bool
    let band: BandLink?
    let hasProfile: Bool
    let sensorbioAvailable: Bool
    let orgAvailable: Bool
    let sdkAvailable: Bool?          // added for the iOS app; older servers omit it
    let orgRequest: Bool
    let isAdmin: Bool
    let settings: ReminderSettings

    var firstName: String {
        let first = name.trimmingCharacters(in: .whitespaces).split(separator: " ").first.map(String.init) ?? ""
        return first.isEmpty ? "there" : first
    }
}

struct ReminderSettings: Codable, Equatable {
    var bedtimeReminder: Bool?
    var moveReminder: Bool?
    var waterReminder: Bool?
    var tz: String?
}

struct SettingsUpdate: Encodable {
    var bedtimeReminder: Bool?
    var moveReminder: Bool?
    var waterReminder: Bool?
}

struct SignupBody: Encodable { let name: String; let email: String; let password: String }
struct LoginBody: Encodable { let email: String; let password: String }
struct TimezoneBody: Codable { let tz: String }

// MARK: - Band

struct BandLink: Decodable, Equatable {
    let provider: String              // "demo" | "sensorbio"
    let authMode: String?             // "oauth" | "org"
    let externalId: String?
    let linkedAt: String?
    let lastSyncedAt: String?
    let status: String?

    var needsRelink: Bool { status == "needs_relink" }

    var title: String {
        if provider != "sensorbio" { return "Demo band linked" }
        return authMode == "org" ? "Sensor Bio band linked through your organization" : "Sensor Bio band linked"
    }
}

struct BandLinkResponse: Decodable { let link: BandLink? }

/// `POST /api/band/connect {"app": true}`: Sensor Bio's sign-in page, which hands back to `callbackScheme://band/callback`.
struct ConnectResponse: Decodable { let url: String; let callbackScheme: String? }
struct ConnectBody: Encodable { let app: Bool }
struct CompleteBody: Encodable { let code: String; let state: String }

/// `POST /api/band/sdk-token`: single-use credentials for `registerUser`. The SDK key never leaves the server.
struct SDKToken: Decodable {
    let organizationId: String
    let sdkToken: String
    let userId: String
    let expiresAt: String?
    let expiresInSeconds: Int?
}

// MARK: - Dashboard

struct Dashboard: Decodable {
    let linked: Bool
    let source: String?
    let status: String?
    let asOf: String?
    let note: String?
    let goals: Goals?
    let scores: Scores?
    let today: Today?
    let sleep: SleepNight?
    let vitals: Vitals?
    let device: DeviceInfo?
    let days: [DayRecord]?
    let historyDays: Int?
    let overall: Overall?
    let signals: [Signal]?
    let baseline: [String: BaselineEntry]?

    struct Goals: Decodable { let steps: Double?; let sleepMin: Double? }
    struct Scores: Decodable { let sleep: Double?; let recovery: Double?; let activity: Double? }
    struct Today: Decodable { let steps: Double? }
}

struct SleepNight: Decodable {
    let date: String?
    let score: Double?
    let start: String?
    let end: String?
    let asleepMin: Double?
    let deepMin: Double?
    let lightMin: Double?
    let remMin: Double?
    let awakeMin: Double?
    let efficiency: Double?
}

struct Vitals: Decodable {
    let restingHr: Double?
    let hrv: Double?
    let spo2: Double?
    let respRate: Double?
    let heartRate: Double?
    let heartRateAt: String?
}

struct DeviceInfo: Decodable {
    let type: String?
    let battery: Double?
    let lastUpload: String?
}

struct DayRecord: Decodable, Identifiable {
    let date: String
    let steps: Double?
    let sleepMin: Double?
    let restingHr: Double?
    let restingHrv: Double?
    let sleepScore: Double?
    let recoveryScore: Double?
    let activityScore: Double?
    let bedHour: Double?

    var id: String { date }
    var day: Date? { DateText.day(date) }
}

/// A person's "usual" for one metric. Keys arrive camel-cased by the decoder ("sleepMin", "restingHr", ...).
struct BaselineEntry: Decodable, Equatable {
    let value: Double?
    let spread: Double?
    let days: Int?
    let source: String?           // personal | blended | profile | learning
    let why: String?

    var sourceLabel: String {
        switch source {
        case "personal": return "Yours"
        case "blended": return "Learning"
        case "profile": return "Expected"
        case "learning": return "Not yet"
        default: return "–"
        }
    }
}

/// The metrics a baseline covers, in display order.
enum BaselineMetric: String, CaseIterable, Identifiable {
    case sleepMin, restingHr, restingHrv, steps, bedHour
    var id: String { rawValue }

    var label: String {
        switch self {
        case .sleepMin: return "Sleep"
        case .restingHr: return "Resting heart rate"
        case .restingHrv: return "HRV"
        case .steps: return "Steps"
        case .bedHour: return "Bedtime"
        }
    }

    /// Looks the entry up under either key spelling, since dictionary keys may or may not be converted.
    func entry(in baseline: [String: BaselineEntry]?) -> BaselineEntry? {
        guard let baseline else { return nil }
        let snake = rawValue.replacingOccurrences(of: "([A-Z])", with: "_$1", options: .regularExpression).lowercased()
        return baseline[rawValue] ?? baseline[snake]
    }

    func format(_ v: Double?) -> String {
        guard let v, v.isFinite else { return "–" }
        switch self {
        case .sleepMin: return DateText.duration(minutes: v)
        case .restingHr: return "\(Int(v.rounded())) bpm"
        case .restingHrv: return "\(Int(v.rounded())) ms"
        case .steps: return v.formatted(.number.precision(.fractionLength(0)))
        case .bedHour: return DateText.clock(hour: v)
        }
    }
}

struct Overall: Decodable, Equatable {
    let state: String                 // "steady" | "off" | "rough"
    let text: String
}

struct Signal: Decodable, Hashable {
    let kind: String?
    let category: String
    let severity: Int?
    let text: String
    let day: String?
}

// MARK: - Right now

struct NowResponse: Decodable {
    let presence: Presence?
    let bedtime: NowBedtime?
    let movement: Movement?
    let reminders: ReminderSettings?
}

struct Presence: Decodable, Equatable {
    let status: String                // active | around | asleep | offline | unknown
    let label: String
    let emoji: String?
    let detail: String?
    let inferred: Bool?
}

struct NowBedtime: Decodable {
    let usualTime: String?
    let source: String?
    let inWindow: Bool?
    let minutesFromBedtime: Int?
}

/// Private sitting detection (never shared with groups).
struct Movement: Decodable {
    let stepsToday: Double?
    let lastSync: String?
    let stillSince: String?
    let stillMin: Int?
    let sitting: Bool?
    let syncAgeMin: Int?
}

// MARK: - Groups

struct GroupSummary: Decodable, Identifiable {
    let id: Int
    let name: String
    let kind: String                  // "peer" | "care"
    let focusUser: Int?
    let role: String
    let memberCount: Int
    let unread: Int
    let members: [MemberRef]
    let attention: [String]

    struct MemberRef: Decodable, Identifiable { let id: Int; let name: String }
}

struct GroupDetail: Decodable {
    let group: Info
    let me: MyRole
    let members: [MemberCard]

    struct Info: Decodable { let id: Int; let name: String; let kind: String; let createdAt: String? }
    struct MyRole: Decodable { let role: String; let canInvite: Bool }
}

struct MemberCard: Decodable, Identifiable {
    let userId: Int
    let name: String
    let role: String
    let isSelf: Bool
    let hasBand: Bool
    let tracked: Bool
    let paused: Bool?
    let presence: Presence?
    let bedtime: SharedBedtime?
    let overall: Overall?
    let signals: [SharedSignal]?
    let lastSynced: String?
    let stale: Bool?
    let lastNudgeAt: String?
    let nudgeIdeas: [String]?
    let bedtimeNudge: BedtimeNudge?

    var id: Int { userId }
}

struct SharedBedtime: Decodable { let usualTime: String; let inWindow: Bool?; let past: Bool? }
struct SharedSignal: Decodable, Hashable { let category: String; let text: String; let severity: Int?; let day: String? }

struct BedtimeNudge: Decodable {
    let available: Bool
    let reason: String?
    let usualTime: String?
    let sentAt: String?
    let ideas: [String]?
}

struct NewGroupBody: Encodable { let name: String; let kind: String }
struct CreatedID: Decodable { let id: Int }

struct GroupMessage: Decodable, Identifiable {
    let id: Int
    let kind: String                  // text | nudge | system
    let at: String
    let fromUser: Int?
    let fromName: String?
    let toUser: Int?
    let toName: String?
    let body: String?
    let nudgeType: String?
}

struct MessageBody: Encodable { let body: String }
struct NudgeBody: Encodable { let toUser: Int; let body: String; let kind: String }

struct Sharing: Codable {
    var levels: [String: String]
    var tracked: Bool?
    var pausedUntil: String?
}
struct SharingUpdate: Encodable { let levels: [String: String] }

struct Invite: Decodable, Identifiable {
    let code: String
    let url: String
    let appUrl: String?
    let expiresAt: String
    let uses: Int?
    let maxUses: Int?
    var id: String { code }
}

struct PauseBody: Encodable { let hours: Double }
struct PauseResponse: Decodable { let pausedUntil: String? }

struct InvitePreview: Decodable {
    let code: String
    let group: Group
    let invitedBy: String
    let alreadyMember: Bool
    struct Group: Decodable { let id: Int; let name: String; let kind: String; let memberCount: Int }
}

struct AcceptedInvite: Decodable { let groupId: Int; let alreadyMember: Bool }

// MARK: - History & notifications

struct ActivityItem: Decodable, Identifiable {
    let id: String
    let at: String
    let kind: String
    let summary: String
    let group: String?
    let groupId: Int?
    let actor: String?
    let detail: StatusDetail?

    enum CodingKeys: String, CodingKey { case id, at, kind, summary, group, groupId, actor, detail }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        at = try c.decode(String.self, forKey: .at)
        kind = try c.decode(String.self, forKey: .kind)
        summary = try c.decode(String.self, forKey: .summary)
        group = try c.decodeIfPresent(String.self, forKey: .group)
        groupId = try c.decodeIfPresent(Int.self, forKey: .groupId)
        actor = try c.decodeIfPresent(String.self, forKey: .actor)
        // `detail` differs per kind; only status changes carry what the app shows ("Why").
        detail = kind == "status" ? (try? c.decodeIfPresent(StatusDetail.self, forKey: .detail)) : nil
    }
}

/// Why a status changed: the notes and the baseline used at the time.
struct StatusDetail: Decodable {
    let state: String?
    let previous: String?
    let day: String?
    let notes: [String]?
    let baseline: [String: BaselineEntry]?
}

struct NotificationsResponse: Decodable {
    let unread: Int
    let items: [AppNotification]
}

struct AppNotification: Decodable, Identifiable {
    let id: Int
    let kind: String
    let title: String
    let body: String?
    let link: String?
    let createdAt: String
    let readAt: String?
}

struct ReadBody: Encodable { let ids: [Int]? }

// MARK: - Health profile (GET/PUT /api/profile, stored metric)

struct HealthProfile: Codable, Equatable {
    var birthDate: String?            // yyyy-MM-dd
    var sex: String?                  // female | male | intersex | prefer_not
    var heightCm: Double?
    var weightKg: Double?
    var units: String = "metric"      // metric | imperial (display only)
    var conditions: [String] = []
    var medications: [String] = []
    var allergies: [String] = []
    var emergencyName: String?
    var emergencyPhone: String?
    var goalSteps: Int?
    var goalSleepMin: Int?

    enum CodingKeys: String, CodingKey {
        case birthDate, sex, heightCm, weightKg, units, conditions, medications, allergies
        case emergencyName, emergencyPhone, goalSteps, goalSleepMin
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        birthDate = try c.decodeIfPresent(String.self, forKey: .birthDate)
        sex = try c.decodeIfPresent(String.self, forKey: .sex)
        heightCm = try c.decodeIfPresent(Double.self, forKey: .heightCm)
        weightKg = try c.decodeIfPresent(Double.self, forKey: .weightKg)
        units = try c.decodeIfPresent(String.self, forKey: .units) ?? "metric"
        conditions = try c.decodeIfPresent([String].self, forKey: .conditions) ?? []
        medications = try c.decodeIfPresent([String].self, forKey: .medications) ?? []
        allergies = try c.decodeIfPresent([String].self, forKey: .allergies) ?? []
        emergencyName = try c.decodeIfPresent(String.self, forKey: .emergencyName)
        emergencyPhone = try c.decodeIfPresent(String.self, forKey: .emergencyPhone)
        goalSteps = try c.decodeIfPresent(Double.self, forKey: .goalSteps).map { Int($0) }
        goalSleepMin = try c.decodeIfPresent(Double.self, forKey: .goalSleepMin).map { Int($0) }
    }

    /// Sends every field, nulls included, so clearing a field on the phone clears it on the server.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(birthDate, forKey: .birthDate)
        try c.encode(sex, forKey: .sex)
        try c.encode(heightCm, forKey: .heightCm)
        try c.encode(weightKg, forKey: .weightKg)
        try c.encode(units, forKey: .units)
        try c.encode(conditions, forKey: .conditions)
        try c.encode(medications, forKey: .medications)
        try c.encode(allergies, forKey: .allergies)
        try c.encode(emergencyName, forKey: .emergencyName)
        try c.encode(emergencyPhone, forKey: .emergencyPhone)
        try c.encode(goalSteps, forKey: .goalSteps)
        try c.encode(goalSleepMin, forKey: .goalSleepMin)
    }
}

// MARK: - Admin (organization band linking)

struct OrgUsers: Decodable {
    let users: [OrgUser]
}

struct OrgUser: Decodable, Identifiable {
    let id: String
    let email: String?
    let name: String?
    let linkedTo: LinkedTo?
    struct LinkedTo: Decodable { let userId: Int; let name: String }

    enum CodingKeys: String, CodingKey { case id, email, name, linkedTo }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        // Sensor Bio member ids may be strings or numbers; the admin link API takes a string.
        if let s = try? c.decode(String.self, forKey: .id) { id = s } else { id = String(try c.decode(Int.self, forKey: .id)) }
        email = try c.decodeIfPresent(String.self, forKey: .email)
        name = try c.decodeIfPresent(String.self, forKey: .name)
        linkedTo = try c.decodeIfPresent(LinkedTo.self, forKey: .linkedTo)
    }
}

struct LinkRequests: Decodable {
    let requests: [Request]
    let linked: [Linked]

    struct Request: Decodable, Identifiable {
        let userId: Int
        let email: String?
        let requestedAt: String
        let name: String
        var id: Int { userId }
    }

    struct Linked: Decodable, Identifiable {
        let userId: Int
        let name: String
        let email: String?
        let externalId: String?
        let linkedAt: String?
        let status: String?
        var id: Int { userId }
    }
}

struct AdminLinkBody: Encodable { let userId: Int; let externalId: String }

// MARK: - Shoulder mobility check (/api/mobility)

struct MobilityProtocolStep: Decodable, Identifiable, Equatable {
    let movement: String
    let title: String
    let setup: String
    let instruction: String           // the server's "do"
    let hold: String
    let pose: String
    var id: String { movement }

    enum CodingKeys: String, CodingKey {
        case movement, title, setup, hold, pose
        case instruction = "do"
    }
}

struct MobilityTiming: Decodable, Equatable {
    let setupS: Double
    let moveS: Double
    let holdS: Double                 // seconds held still at the far end before the buzz
    let returnS: Double
    private let maxMove: Double?
    private let zero: Double?
    /// Give up waiting for the hold after this.
    var maxMoveS: Double { maxMove ?? 20 }
    /// Seconds held still in the start pose to zero.
    var zeroS: Double { zero ?? 3 }

    enum CodingKeys: String, CodingKey {
        case setupS, moveS, holdS, returnS
        case maxMove = "maxMoveS", zero = "zeroS"
    }
}

/// The one exercise: where to start, and what to do while zeroing.
struct MobilityPose: Decodable, Equatable {
    let title: String
    let start: String
    let zero: String
}

struct MobilitySession: Decodable, Identifiable {
    let id: Int
    let createdAt: String
    let side: String
    let source: String
    let status: String                // new | zeroed | done | failed
    let completedAt: String?
    let results: [MobilityResult]?
    let summary: MobilitySummary?
    // only on POST /sessions
    let steps: [MobilityProtocolStep]?
    let timing: MobilityTiming?
    let exercise: MobilityPose?

    enum CodingKeys: String, CodingKey {
        case id, createdAt, side, source, status, completedAt, results, summary, timing, exercise
        case steps = "protocol"
    }
}

struct MobilityResult: Decodable, Identifiable {
    let movement: String
    let label: String
    let angle: Double?
    let status: String?               // normal | slightly_under | under
    let percentOfTypical: Double?
    let error: String?
    let normal: Normal?
    var id: String { movement }
    struct Normal: Decodable { let typical: Double; let lower: Double }
}

struct MobilitySummary: Decodable {
    let status: String
    let text: String
}

struct MobilityStart: Encodable { let side: String; let source: String }

/// Accelerometer readings: t in ms, x/y/z in g (gravity included).
struct MotionReadings: Encodable {
    var t: [Double] = []
    var x: [Double] = []
    var y: [Double] = []
    var z: [Double] = []
}

struct MobilityStep: Encodable { let movement: String; let start: Double; let end: Double }
struct MobilityExercise: Encodable { let readings: MotionReadings; let steps: [MobilityStep] }

// MARK: - Buzzes for the band (/api/band/commands)

/// How the band's motor should buzz: the SDK's hapticMotor only takes whole seconds.
struct BandBuzz: Decodable, Equatable {
    var pulse: Bool = false
    var seconds: Int = 1
}

struct BandCommand: Decodable, Identifiable {
    let id: Int
    let kind: String
    let pattern: String               // zeroed | hold_done | complete
    let band: BandBuzz?
}

struct BandCommands: Decodable {
    let commands: [BandCommand]
    let pollMs: Int?
}
