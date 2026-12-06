import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var app
    @State private var dash: Dashboard?
    @State private var now: NowResponse?
    @State private var error: String?
    @State private var relink: String?
    @State private var loading = false

    var body: some View {
        List {
            if let error {
                Section { ErrorBanner(message: error) }
            }
            if let relink {
                Section {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Reconnect your band").font(.headline)
                        Text(relink).foregroundStyle(.secondary)
                        Button("Go to Band") { app.tab = .band }.buttonStyle(.borderedProminent)
                    }
                    .padding(.vertical, 4)
                }
            } else if let dash {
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
        Section {
            VStack(alignment: .leading, spacing: 2) {
                Text("Hi \(app.me?.name.components(separatedBy: " ").first ?? "there")").font(.title2.bold())
                Text(headerLine(d)).font(.caption).foregroundStyle(.secondary)
            }
        }
        if let note = d.note {
            Section {
                Text(note).font(.footnote).foregroundStyle(.secondary)
                Button("Connect my band") { app.tab = .band }.font(.footnote)
            }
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
            if (d.signals ?? []).isEmpty {
                Text("Nothing stands out compared with your usual. Nice and steady.")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            ForEach(d.signals ?? [], id: \.self) { s in
                Label(s.text, systemImage: StateStyle.categoryIcon(s.category))
                    .font(.subheadline)
                    .foregroundStyle((s.severity ?? 1) >= 2 ? Color.orange : Color.primary)
            }
        } footer: {
            Text("Compared with your usual (below). These are wellness patterns, not medical advice.")
        }

        if let now, now.presence != nil || now.movement?.sitting == true || now.bedtime?.usualTime != nil {
            Section("Right now") {
                if let p = now.presence { PresenceBadge(presence: p) }
                if let m = now.movement, m.sitting == true, let mins = m.stillMin {
                    Label("Probably sitting for \(DateText.duration(minutes: Double(mins))). Time for a short walk?",
                          systemImage: "figure.stand")
                        .font(.subheadline)
                }
                if let p = now.presence, p.inferred == true {
                    Text("Estimated from your usual sleep hours and no recent movement. Your band's data arrives when your phone syncs.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let b = now.bedtime, let usual = b.usualTime {
                    VStack(alignment: .leading, spacing: 2) {
                        Label("Usual bedtime \(DateText.clock(usual))\(bedtimeWhen(b.minutesFromBedtime))", systemImage: "moon.zzz")
                            .font(.subheadline)
                        Text(b.source == "personal" ? "From your recent nights." : "A default until your band has a few nights of sleep.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                if let m = now.movement, m.sitting != true, now.presence?.status != "asleep", let steps = m.stepsToday {
                    Label("\(formatNumber(steps)) steps today\(m.stillMin.map { $0 > 0 ? " · no new steps in \($0) min" : "" } ?? "")",
                          systemImage: "shoeprints.fill")
                        .font(.subheadline)
                }
                Button(remindersLine(now.reminders)) { app.tab = .you }
                    .font(.caption).foregroundStyle(.secondary)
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
                    VStack(alignment: .leading) {
                        Metric(title: "Resting HR", value: formatNumber(v.restingHr), unit: "bpm", systemImage: "heart")
                        Text(vsUsual(v.restingHr, BaselineMetric.restingHr.entry(in: d.baseline), unit: " bpm"))
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                    VStack(alignment: .leading) {
                        Metric(title: "HRV", value: formatNumber(v.hrv), unit: "ms", systemImage: "waveform.path.ecg")
                        Text(vsUsual(v.hrv, BaselineMetric.restingHrv.entry(in: d.baseline), unit: " ms"))
                            .font(.caption2).foregroundStyle(.secondary)
                    }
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

        Section {
            ForEach(BaselineMetric.allCases) { metric in
                let entry = metric.entry(in: d.baseline)
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(metric.label)
                        Spacer()
                        Text(metric.format(entry?.value)).monospacedDigit().bold()
                        Text(entry?.sourceLabel ?? "–")
                            .font(.caption2)
                            .padding(.horizontal, 6).padding(.vertical, 2)
                            .background(Capsule().fill(Color(.secondarySystemFill)))
                    }
                    if let why = entry?.why {
                        Text(why).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            NavigationLink("All days") { AllDaysView(days: d.days ?? []) }
            Button("Status history") { app.tab = .activity }
            Button("Update health information") { app.tab = .you }
        } header: {
            Text("Your usual")
        } footer: {
            Text("Built from \(d.historyDays ?? 0) day\(d.historyDays == 1 ? "" : "s") of your data, plus your health information while there isn't much history yet.")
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
                Text("No band linked").font(.headline)
                Text("Link a Sensor Bio band to see your own sleep, heart and activity here. Without one you can still be part of groups and look out for others.")
                    .foregroundStyle(.secondary)
                HStack {
                    Button("Link a band") { app.tab = .band }.buttonStyle(.borderedProminent)
                    Button("Go to groups") { app.tab = .groups }.buttonStyle(.bordered)
                }
            }
            .padding(.vertical, 6)
        }
    }

    // MARK: text helpers

    private func headerLine(_ d: Dashboard) -> String {
        var parts: [String] = []
        if let day = d.asOf.flatMap(DateText.day) { parts.append(day.formatted(date: .abbreviated, time: .omitted)) }
        if let type = d.device?.type { parts.append(type) }
        if let b = d.device?.battery { parts.append("battery \(Int(b))%") }
        if let up = d.device?.lastUpload { parts.append("synced \(DateText.ago(up))") }
        return parts.joined(separator: " · ")
    }

    private func vsUsual(_ value: Double?, _ base: BaselineEntry?, unit: String) -> String {
        guard let value, let usual = base?.value else { return "" }
        let diff = Int((value - usual).rounded())
        if diff == 0 { return "Same as your usual" }
        return "\(diff > 0 ? "+" : "")\(diff)\(unit) vs your usual"
    }

    private func bedtimeWhen(_ minutes: Int?) -> String {
        guard let m = minutes else { return "" }
        if m < 0 { return " · in \(DateText.duration(minutes: Double(-m)))" }
        if m <= 180 { return " · \(DateText.duration(minutes: Double(m))) ago" }
        return ""
    }

    private func remindersLine(_ r: ReminderSettings?) -> String {
        let on = [(r?.bedtimeReminder, "wind-down"), (r?.moveReminder, "move"), (r?.waterReminder, "water")]
            .filter { $0.0 == true }.map(\.1)
        return on.isEmpty ? "Reminders are off. Change" : "Reminders on: \(on.joined(separator: ", ")). Change"
    }

    // MARK: data

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            dash = try await app.api.get("/api/dashboard")
            error = nil
            relink = nil
            if dash?.linked == true {
                now = try? await app.api.get("/api/me/now")
            }
        } catch let e as APIError where e.status == 409 {
            relink = e.message
        } catch {
            self.error = error.localizedDescription
        }
    }
}

/// Every stored day, newest first (the website's "All days" table).
struct AllDaysView: View {
    let days: [DayRecord]

    var body: some View {
        List(Array(days.reversed())) { d in
            VStack(alignment: .leading, spacing: 6) {
                Text(d.day?.formatted(date: .complete, time: .omitted) ?? d.date).font(.headline)
                Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 4) {
                    GridRow {
                        cell("Sleep", DateText.duration(minutes: d.sleepMin))
                        cell("Bedtime", d.bedHour.map { DateText.clock(hour: $0) } ?? "–")
                        cell("Steps", formatNumber(d.steps))
                    }
                    GridRow {
                        cell("Resting HR", formatNumber(d.restingHr))
                        cell("HRV", formatNumber(d.restingHrv))
                        cell("Scores", [d.sleepScore, d.recoveryScore, d.activityScore].map { formatNumber($0) }.joined(separator: " / "))
                    }
                }
            }
            .padding(.vertical, 4)
        }
        .navigationTitle("All days")
        .overlay { if days.isEmpty { ContentUnavailableView("No days yet", systemImage: "calendar") } }
    }

    private func cell(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.subheadline.monospacedDigit())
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
