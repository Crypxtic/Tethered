import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var app
    @State private var dash: Dashboard?
    @State private var now: NowResponse?
    @State private var error: String?
    @State private var loading = false
    @State private var selectedDate: String?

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
        .navigationTitle(titleText)
        .refreshable { await load() }
        .task { await load() }
    }

    /// "Today" / "Yesterday", or the weekday and date of whichever day is picked.
    private var titleText: String {
        guard let days = dash?.days, let latest = days.last,
              let date = DateText.day(selectedDate ?? latest.date) else { return "Today" }
        if Calendar.current.isDateInToday(date) { return "Today" }
        if Calendar.current.isDateInYesterday(date) { return "Yesterday" }
        return date.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day())
    }

    // MARK: sections

    @ViewBuilder
    private func linkedContent(_ d: Dashboard) -> some View {
        if let note = d.note {
            Section { Text(note).font(.footnote).foregroundStyle(.secondary) }
        }

        daySelector(d)

        if let record = pastRecord(d) {
            pastDayContent(d, record)
        } else {
            todayContent(d)
        }
    }

    // MARK: day picker

    /// The record for the chosen day, or nil when the latest day (today) is selected.
    private func pastRecord(_ d: Dashboard) -> DayRecord? {
        guard let selectedDate, let days = d.days, selectedDate != days.last?.date else { return nil }
        return days.first { $0.date == selectedDate }
    }

    @ViewBuilder
    private func daySelector(_ d: Dashboard) -> some View {
        if let days = d.days, days.count > 1 {
            let chosen = selectedDate ?? days.last?.date
            Section {
                ScrollViewReader { proxy in
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(days) { day in
                                let isChosen = day.date == chosen
                                Button { selectedDate = day.date } label: {
                                    VStack(spacing: 2) {
                                        Text(day.day?.formatted(.dateTime.weekday(.abbreviated)) ?? "")
                                            .font(.caption2)
                                        Text(day.day?.formatted(.dateTime.day()) ?? "")
                                            .font(.headline.monospacedDigit())
                                    }
                                    .frame(width: 46, height: 52)
                                    .foregroundStyle(isChosen ? Color.white : Color.primary)
                                    .background(isChosen ? Color.accentColor : Color.secondary.opacity(0.12),
                                                in: RoundedRectangle(cornerRadius: 12))
                                }
                                .buttonStyle(.plain)
                                .id(day.date)
                                .accessibilityLabel(day.day?.formatted(.dateTime.weekday(.wide).month().day()) ?? day.date)
                                .accessibilityAddTraits(isChosen ? .isSelected : [])
                            }
                        }
                        .padding(.horizontal, 16).padding(.vertical, 6)
                    }
                    .onAppear { if let last = days.last?.date { proxy.scrollTo(last, anchor: .trailing) } }
                }
                .listRowInsets(EdgeInsets())
                .listRowBackground(Color.clear)
            } footer: {
                if let chosen, let date = DateText.day(chosen), chosen != days.last?.date {
                    Text("Showing \(date.formatted(.dateTime.weekday(.wide).month().day())). Live heart and band details are for today only.")
                }
            }
        }
    }

    @ViewBuilder
    private func pastDayContent(_ d: Dashboard, _ r: DayRecord) -> some View {
        Section("Scores") {
            HStack {
                ScoreRing(title: "Sleep", value: r.sleepScore, tint: .indigo)
                ScoreRing(title: "Recovery", value: r.recoveryScore, tint: .pink)
                ScoreRing(title: "Activity", value: r.activityScore, tint: .orange)
            }
            .padding(.vertical, 6)
        }

        Section("Steps") {
            let steps = r.steps ?? 0
            let goal = d.goals?.steps ?? 8000
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline) {
                    Text(r.steps == nil ? "–" : formatNumber(steps)).font(.title.monospacedDigit().bold())
                    Text("of \(formatNumber(goal))").foregroundStyle(.secondary)
                }
                ProgressView(value: min(steps / max(goal, 1), 1)).tint(.orange)
            }
            .padding(.vertical, 4)
        }

        Section("Sleep") {
            HStack {
                Metric(title: "Asleep", value: DateText.duration(minutes: r.sleepMin), systemImage: "bed.double")
                Metric(title: "Bedtime", value: bedtimeText(r.bedHour), systemImage: "moon")
            }
        }

        Section("Heart") {
            HStack {
                Metric(title: "Resting HR", value: formatNumber(r.restingHr), unit: "bpm", systemImage: "heart")
                Metric(title: "HRV", value: formatNumber(r.restingHrv), unit: "ms", systemImage: "waveform.path.ecg")
            }
        }

        if r.sleepScore == nil && r.recoveryScore == nil && r.activityScore == nil && r.steps == nil && r.sleepMin == nil {
            Section { Text("No band data for this day.").foregroundStyle(.secondary) }
        }
    }

    /// 23.5 → "11:30 PM"; the server stores bedtime as hours, and after midnight can go past 24.
    private func bedtimeText(_ hour: Double?) -> String {
        guard let hour, hour.isFinite else { return "–" }
        let mins = Int((hour * 60).rounded()) % (24 * 60)
        let comps = DateComponents(hour: mins / 60, minute: mins % 60)
        guard let date = Calendar.current.date(from: comps) else { return "–" }
        return date.formatted(date: .omitted, time: .shortened)
    }

    // MARK: today

    @ViewBuilder
    private func todayContent(_ d: Dashboard) -> some View {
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
                    Text("Steps per day, last \(days.count) days")
                        .font(.caption).foregroundStyle(.secondary)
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
                    Text("Hours asleep per night, last \(days.count) days")
                        .font(.caption).foregroundStyle(.secondary)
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
                LabeledContent("Band", value: dev.type ?? "Sensor Bio band")
                LabeledContent("Battery", value: dev.battery.map { "\(Int($0))%" } ?? "Not reported")
                LabeledContent("Last sync", value: dev.lastUpload.map { DateText.ago($0) } ?? "No sync yet")
            } header: {
                Text("Your band")
            } footer: {
                Text("Last sync is when the band last sent data to Sensor Bio. Older than a few hours means the numbers above may be behind.")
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
