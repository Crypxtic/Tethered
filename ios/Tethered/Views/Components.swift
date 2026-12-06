import SwiftUI

/// Colour and wording for the server's overall states.
enum StateStyle {
    static func color(_ state: String?) -> Color {
        switch state {
        case "steady": return .green
        case "off": return .orange
        case "rough": return .red
        default: return .secondary
        }
    }

    static func icon(_ state: String?) -> String {
        switch state {
        case "steady": return "leaf.fill"
        case "off": return "cloud.sun.fill"
        case "rough": return "cloud.rain.fill"
        default: return "circle.dotted"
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

/// A 0-100 score as a small ring.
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
    var systemImage: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label(title, systemImage: systemImage).font(.caption).foregroundStyle(.secondary)
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(value).font(.title2.monospacedDigit().bold())
                if !unit.isEmpty { Text(unit).font(.caption).foregroundStyle(.secondary) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct PresenceBadge: View {
    let presence: Presence

    var body: some View {
        HStack(spacing: 6) {
            Text(presence.emoji ?? "🟢")
            VStack(alignment: .leading, spacing: 0) {
                Text(presence.label).font(.subheadline.weight(.medium))
                if let detail = presence.detail {
                    Text(detail).font(.caption).foregroundStyle(.secondary)
                }
                if presence.inferred == true {
                    Text("Estimated from their band's last sync").font(.caption2).foregroundStyle(.tertiary)
                }
            }
        }
    }
}

struct ErrorBanner: View {
    let message: String
    var body: some View {
        Label(message, systemImage: "exclamationmark.triangle.fill")
            .font(.callout)
            .foregroundStyle(.orange)
    }
}

func formatNumber(_ v: Double?, digits: Int = 0) -> String {
    guard let v, v.isFinite else { return "–" }
    return v.formatted(.number.precision(.fractionLength(digits)))
}
