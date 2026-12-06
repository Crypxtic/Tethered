import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var app
    @State private var dash: Dashboard?
    @State private var now: NowResponse?
    @State private var error: String?
    @State private var loading = false

    var body: some View {
        List {
            if let error {
                Section { ErrorBanner(message: error) }
            }
            if let dash {
                if dash.linked {
                    linkedContent(dash)
                } else {
                    notLinked
                }
            } else if loading {
                Section { HStack { Spacer(); ProgressView(); Spacer() } }
            }
        }
        .navigationTitle("Today")
        .refreshable { await load() }
        .task { await load() }
    }

    // MARK: sections

    @ViewBuilder
    private func linkedContent(_ d: Dashboard) -> some View {
        if let note = d.note {
            Section { Text(note).font(.footnote).foregroundStyle(.secondary) }
        }

        Section {
            HStack(spacing: 14) {
                Image(systemName: StateStyle.icon(d.overall?.state))
                    .font(.title)
                    .foregroundStyle(StateStyle.color(d.overall?.state))
                VStack(alignment: .leading, spacing: 2) {
                    Text(d.overall?.text ?? "Getting to know your usual")
                        .font(.headline)
                    Text("Compared with your own usual\(d.historyDays.map { " · \($0) days of history" } ?? "")")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            .padding(.vertical, 4)
            ForEach(d.signals ?? [], id: \.self) { s in
                Label(s.text, systemImage: StateStyle.categoryIcon(s.category))
                    .font(.subheadline)
            }
        } footer: {
            Text("Wellness patterns, not diagnoses.")
        }

        if let now, now.presence != nil || now.movement?.sitting == true || now.bedtime?.usualTime != nil {
            Section("Right now") {
                if let p = now.presence { PresenceBadge(presence: p) }
                if let m = now.movement, m.sitting == true, let mins = m.stillMin {
                    Label("Probably sitting for \(DateText.duration(minutes: Double(mins))). Time for a short walk?",
                          systemImage: "figure.stand")
                        .font(.subheadline)
                }
                if let bed = now.bedtime?.usualTime {
                    Label("Usual bedtime \(bed)", systemImage: "moon.zzz")
                        .font(.subheadline).foregroundStyle(.secondary)
                }
            }
        }

        Section("Scores") {
            HStack {
                ScoreRing(title: "Sleep", value: d.scores?.sleep, tint: .indigo)
                ScoreRing(title: "Recovery", value: d.scores?.recovery, tint: .pink)
                ScoreRing(title: "Activity", value: d.scores?.activity, tint: .orange)
            }
            .padding(.vertical, 6)
        }

        Section("Steps") {
            let steps = d.today?.steps ?? 0
            let goal = d.goals?.steps ?? 8000
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline) {
                    Text(formatNumber(steps)).font(.title.monospacedDigit().bold())
                    Text("of \(formatNumber(goal))").foregroundStyle(.secondary)
                }
                ProgressView(value: min(steps / max(goal, 1), 1))
                    .tint(.orange)
                if let days = d.days, days.count > 1 {
                    Chart(days) { day in
                        if let date = day.day, let s = day.steps {
                            BarMark(x: .value("Day", date, unit: .day), y: .value("Steps", s))
                                .foregroundStyle(.orange.gradient)
                        }
                    }
                    .chartXAxis { AxisMarks(values: .stride(by: .day)) { _ in AxisValueLabel(format: .dateTime.weekday(.narrow)) } }
                    .frame(height: 120)
                }
            }
            .padding(.vertical, 4)
        }

        if let s = d.sleep {
            Section("Last night") {
                HStack {
                    Metric(title: "Asleep", value: DateText.duration(minutes: s.asleepMin), systemImage: "bed.double")
                    Metric(title: "Bedtime", value: DateText.time(s.start), systemImage: "moon")
                }
                SleepStagesBar(sleep: s)
                if let days = d.days, days.contains(where: { $0.sleepMin != nil }) {
                    Chart(days) { day in
                        if let date = day.day, let m = day.sleepMin {
                            LineMark(x: .value("Day", date, unit: .day), y: .value("Hours", m / 60))
                                .interpolationMethod(.catmullRom)
                            PointMark(x: .value("Day", date, unit: .day), y: .value("Hours", m / 60))
                        }
                        if let goal = d.goals?.sleepMin {
                            RuleMark(y: .value("Goal", goal / 60))
                                .lineStyle(StrokeStyle(lineWidth: 1, dash: [4]))
                                .foregroundStyle(.secondary)
                        }
                    }
                    .foregroundStyle(.indigo)
                    .chartYAxisLabel("hours")
                    .frame(height: 120)
                }
            }
        }

        if let v = d.vitals {
            Section("Heart") {
                HStack {
                    Metric(title: "Resting HR", value: formatNumber(v.restingHr), unit: "bpm", systemImage: "heart")
                    Metric(title: "HRV", value: formatNumber(v.hrv), unit: "ms", systemImage: "waveform.path.ecg")
                }
                HStack {
                    Metric(title: "SpO₂", value: formatNumber(v.spo2), unit: "%", systemImage: "lungs")
                    Metric(title: "Breathing", value: formatNumber(v.respRate, digits: 1), unit: "/min", systemImage: "wind")
                }
                if let hr = v.heartRate {
                    Text("Latest heart rate \(formatNumber(hr)) bpm \(DateText.ago(v.heartRateAt))")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }

        if let dev = d.device {
            Section {
                LabeledContent(dev.type ?? "Band") {
                    Text(dev.battery.map { "\(Int($0))% battery" } ?? "")
                }
                if let up = dev.lastUpload {
                    LabeledContent("Last sync", value: DateText.ago(up))
                }
            }
        }
    }

    private var notLinked: some View {
        Section {
            VStack(alignment: .leading, spacing: 10) {
                Text("No band linked yet").font(.headline)
                Text("Pair your Sensor Bio band on the Band tab, or try the recorded demo week.")
                    .foregroundStyle(.secondary)
                Button("Use the demo band") {
                    Task {
                        let _: BandLinkResponse? = try? await app.api.post("/api/band/demo")
                        try? await app.reloadMe()
                        await load()
                    }
                }
                .buttonStyle(.borderedProminent)
            }
            .padding(.vertical, 6)
        }
    }

    // MARK: data

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            dash = try await app.api.get("/api/dashboard")
            error = nil
            if dash?.linked == true {
                now = try? await app.api.get("/api/me/now")
            }
        } catch {
            self.error = error.localizedDescription
        }
    }
}

struct SleepStagesBar: View {
    let sleep: SleepNight

    var body: some View {
        let stages: [(String, Double, Color)] = [
            ("Deep", sleep.deepMin ?? 0, .indigo),
            ("Light", sleep.lightMin ?? 0, .blue),
            ("REM", sleep.remMin ?? 0, .cyan),
            ("Awake", sleep.awakeMin ?? 0, .orange),
        ]
        let total = stages.reduce(0) { $0 + $1.1 }
        if total > 0 {
            VStack(alignment: .leading, spacing: 6) {
                GeometryReader { geo in
                    HStack(spacing: 2) {
                        ForEach(stages, id: \.0) { stage in
                            if stage.1 > 0 {
                                RoundedRectangle(cornerRadius: 3)
                                    .fill(stage.2)
                                    .frame(width: max(geo.size.width * stage.1 / total - 2, 2))
                            }
                        }
                    }
                }
                .frame(height: 12)
                HStack(spacing: 12) {
                    ForEach(stages, id: \.0) { stage in
                        HStack(spacing: 4) {
                            Circle().fill(stage.2).frame(width: 7, height: 7)
                            Text("\(stage.0) \(DateText.duration(minutes: stage.1))")
                        }
                    }
                }
                .font(.caption2)
                .foregroundStyle(.secondary)
            }
            .padding(.vertical, 4)
        }
    }
}
