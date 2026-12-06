import Charts
import SwiftUI

/// Colour and wording for the server's overall states (same as the Android app).
enum StateStyle {
    static func color(_ state: String?) -> Color {
        switch state {
        case "steady": return Color(red: 0.18, green: 0.62, blue: 0.36)
        case "off": return .warn
        case "rough": return Color(red: 0.84, green: 0.27, blue: 0.27)
        default: return .gray
        }
    }

    static func label(_ state: String?) -> String {
        switch state {
        case "steady": return "Doing steady"
        case "off": return "A bit off"
        case "rough": return "Rough stretch"
        default: return state ?? ""
        }
    }

    static func categoryIcon(_ category: String) -> String {
        switch category {
        case "sleep": return "bed.double.fill"
        case "recovery": return "heart.fill"
        case "activity": return "figure.walk"
        case "stress": return "waveform.path.ecg"
        case "presence": return "dot.radiowaves.left.and.right"
        default: return "circle.fill"
        }
    }
}

extension Color {
    static let warn = Color(red: 0.88, green: 0.54, blue: 0.12)
    static let good = Color(red: 0.18, green: 0.62, blue: 0.36)
    static let sleepTint = Color(red: 0.36, green: 0.37, blue: 0.78)
    static let heartTint = Color(red: 0.84, green: 0.27, blue: 0.48)
    static let activityTint = Color(red: 0.88, green: 0.54, blue: 0.12)
    static let hrvTint = Color(red: 0.24, green: 0.56, blue: 0.43)
}

/// A 0-100 score as a ring.
struct ScoreRing: View {
    let title: String
    let value: Double?
    let tint: Color

    var body: some View {
        VStack(spacing: 6) {
            ZStack {
                Circle().stroke(tint.opacity(0.18), lineWidth: 8)
                Circle()
                    .trim(from: 0, to: CGFloat(min(max((value ?? 0) / 100, 0), 1)))
                    .stroke(tint, style: StrokeStyle(lineWidth: 8, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                Text(value.map { "\(Int($0.rounded()))" } ?? "–")
                    .font(.title3.monospacedDigit().bold())
            }
            .frame(width: 64, height: 64)
            Text(title).font(.caption).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(title) score \(value.map { "\(Int($0.rounded()))" } ?? "unknown")")
    }
}

struct Metric: View {
    let title: String
    let value: String
    var unit: String = ""
    var systemImage: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let systemImage {
                Label(title, systemImage: systemImage).font(.caption).foregroundStyle(.secondary)
            } else {
                Text(title).font(.caption).foregroundStyle(.secondary)
            }
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(value).font(.title2.monospacedDigit().bold())
                if !unit.isEmpty { Text(unit).font(.caption).foregroundStyle(.secondary) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct ErrorBanner: View {
    let message: String
    var body: some View {
        Label(message, systemImage: "exclamationmark.triangle.fill")
            .font(.callout)
            .foregroundStyle(Color.warn)
    }
}

struct NoticeBanner: View {
    let message: String
    var body: some View {
        Label(message, systemImage: "checkmark.circle.fill").font(.callout).foregroundStyle(Color.good)
    }
}

struct Muted: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text).font(.footnote).foregroundStyle(.secondary) }
}

struct Dot: View {
    let color: Color
    var size: CGFloat = 8
    var body: some View { Circle().fill(color).frame(width: size, height: size) }
}

struct Pill: View {
    let text: String
    var body: some View {
        Text(text).font(.caption2)
            .padding(.horizontal, 8).padding(.vertical, 2)
            .background(Color.secondary.opacity(0.15), in: Capsule())
    }
}

struct LabeledRow: View {
    let label: String
    let value: String
    var body: some View {
        HStack {
            Text(label)
            Spacer()
            Text(value).foregroundStyle(.secondary)
        }
    }
}

/// Bars for a short series (e.g. steps per day).
struct BarSeries: View {
    let values: [Double?]
    let labels: [String]
    let tint: Color

    var body: some View {
        Chart {
            ForEach(Array(values.enumerated()), id: \.offset) { i, v in
                BarMark(x: .value("Day", "\(i)"), y: .value("Value", v ?? 0))
                    .foregroundStyle(tint)
                    .cornerRadius(4)
            }
        }
        .chartXAxis {
            AxisMarks { value in
                AxisValueLabel {
                    if let s = value.as(String.self), let i = Int(s), i < labels.count { Text(labels[i]) }
                }
            }
        }
        .chartYAxis(.hidden)
        .frame(height: 110)
    }
}

/// A line over a short series, with an optional dashed goal line.
struct LineSeries: View {
    let values: [Double?]
    let tint: Color
    var goal: Double? = nil
    var fromZero = true

    var body: some View {
        let present = values.compactMap { $0 }
        if present.count >= 2 {
            let lo = fromZero ? 0 : (present.min() ?? 0)
            let hi = max(present.max() ?? 1, goal ?? -.infinity)
            Chart {
                ForEach(Array(values.enumerated()), id: \.offset) { i, v in
                    if let v {
                        LineMark(x: .value("Index", i), y: .value("Value", v)).foregroundStyle(tint)
                        PointMark(x: .value("Index", i), y: .value("Value", v)).foregroundStyle(tint).symbolSize(16)
                    }
                }
                if let goal {
                    RuleMark(y: .value("Goal", goal)).foregroundStyle(.gray).lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 4]))
                }
            }
            .chartYScale(domain: lo...(hi > lo ? hi : lo + 1))
            .chartXAxis(.hidden)
            .frame(height: 110)
        }
    }
}

enum Fmt {
    static func int(_ v: Double?) -> String {
        guard let v, v.isFinite else { return "–" }
        return v.formatted(.number.precision(.fractionLength(0)))
    }

    static func num(_ v: Double?, digits: Int) -> String {
        guard let v, v.isFinite else { return "–" }
        return v.formatted(.number.precision(.fractionLength(digits)))
    }
}

extension String {
    var firstWord: String { split(separator: " ").first.map(String.init) ?? self }
}

/// Runs an API call and turns its error into the message the server sent.
func errorMessage(_ error: Error) -> String {
    (error as? APIError)?.message ?? error.localizedDescription
}
