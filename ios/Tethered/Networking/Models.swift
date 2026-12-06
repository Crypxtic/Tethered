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

    var displayName: String {
        switch provider {
        case "demo": return "Demo band (recorded week)"
        case "sensorbio": return authMode == "org" ? "Sensor Bio (organization)" : "Sensor Bio account"
        default: return provider.capitalized
        }
    }
}

struct BandLinkResponse: Decodable { let link: BandLink? }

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
    let expiresAt: String
    var id: String { code }
}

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
