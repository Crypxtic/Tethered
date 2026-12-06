import Foundation

/// Parsing and friendly formatting for the server's timestamps (ISO 8601, sometimes with a space
/// instead of "T" when they come from pandas).
enum DateText {
    private static let iso: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()
    private static let isoFractional: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()
    private static let dayFormatter: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()
    private static let relative: RelativeDateTimeFormatter = {
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .short
        return f
    }()

    static func date(_ s: String?) -> Date? {
        guard var s, !s.isEmpty else { return nil }
        if s.count > 10, s[s.index(s.startIndex, offsetBy: 10)] == " " {
            s.replaceSubrange(s.index(s.startIndex, offsetBy: 10)...s.index(s.startIndex, offsetBy: 10), with: "T")
        }
        return iso.date(from: s) ?? isoFractional.date(from: s)
    }

    static func day(_ s: String) -> Date? { dayFormatter.date(from: String(s.prefix(10))) }

    /// "5 min ago", or the raw string if it can't be parsed.
    static func ago(_ s: String?) -> String {
        guard let d = date(s) else { return s ?? "" }
        return relative.localizedString(for: d, relativeTo: .now)
    }

    static func time(_ s: String?) -> String {
        guard let d = date(s) else { return "" }
        return d.formatted(date: .omitted, time: .shortened)
    }

    /// 452 → "7h 32m"
    static func duration(minutes: Double?) -> String {
        guard let m = minutes, m.isFinite else { return "–" }
        let total = Int(m.rounded())
        return total >= 60 ? "\(total / 60)h \(total % 60)m" : "\(total)m"
    }
}
