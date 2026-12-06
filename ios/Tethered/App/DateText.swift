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

    /// A calendar day in the phone's own time zone, as "yyyy-MM-dd".
    static func dayString(_ d: Date) -> String { dayFormatter.string(from: d) }

    /// "5 min ago", or the raw string if it can't be parsed.
    static func ago(_ s: String?) -> String {
        guard let d = date(s) else { return s ?? "" }
        return relative.localizedString(for: d, relativeTo: .now)
    }

    static func dateTime(_ s: String?) -> String {
        guard let d = date(s) else { return s ?? "" }
        return d.formatted(date: .abbreviated, time: .shortened)
    }

    /// The calendar day a timestamp falls on, in the phone's time zone.
    static func localDay(_ s: String?) -> Date? {
        date(s).map { Calendar.current.startOfDay(for: $0) }
    }

    /// "Today", "Yesterday", or "Friday, December 4, 2026".
    static func dayLabel(_ d: Date) -> String {
        if Calendar.current.isDateInToday(d) { return "Today" }
        if Calendar.current.isDateInYesterday(d) { return "Yesterday" }
        return d.formatted(date: .complete, time: .omitted)
    }

    static func time(_ s: String?) -> String {
        guard let d = date(s) else { return "" }
        return d.formatted(date: .omitted, time: .shortened)
    }

    /// 23.5 → "11:30 PM"
    static func clock(hour: Double) -> String {
        let h = ((hour.truncatingRemainder(dividingBy: 24)) + 24).truncatingRemainder(dividingBy: 24)
        var comps = DateComponents()
        comps.hour = Int(h)
        comps.minute = Int(((h - Double(Int(h))) * 60).rounded()) % 60
        guard let d = Calendar.current.date(from: comps) else { return "–" }
        return d.formatted(date: .omitted, time: .shortened)
    }

    /// "23:15" → "11:15 PM"
    static func clock(_ hhmm: String?) -> String {
        guard let hhmm else { return "–" }
        let parts = hhmm.split(separator: ":").compactMap { Double($0) }
        guard parts.count == 2 else { return hhmm }
        return clock(hour: parts[0] + parts[1] / 60)
    }

    /// 452 → "7h 32m"
    static func duration(minutes: Double?) -> String {
        guard let m = minutes, m.isFinite else { return "–" }
        let total = Int(m.rounded())
        return total >= 60 ? "\(total / 60)h \(total % 60)m" : "\(total)m"
    }
}
