import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var app
    @State private var dash: Dashboard?
    @State private var now: NowResponse?
    @State private var error: String?
    @State private var relink: String?
    @State private var loading = false
    @State private var selectedDate: String?

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            if let relink {
                Section {
                    Text("Reconnect your band").font(.headline)
                    Muted(relink)
                    Button("Go to Band") { app.go(.band) }
                }
            } else if let d = dash ?? app.lastDashboard {
                if !d.linked {
                    Section {
                        Text("No band linked").font(.headline)
                        Muted("Link a Sensor Bio band to see your own sleep, heart and activity here. Without one you can still be part of groups and look out for others.")
                        Button("Link a band") { app.go(.band) }
                        Button("Go to groups") { app.go(.groups) }
                    }
                } else {
                    header(d)
                    if let note = d.note {
                        Section {
                            Muted(note)
                            Button("Connect my band →") { app.go(.band) }
                        }
                    }
                    daySelector(d)
                    if let rec = pastRecord(d) {
                        pastDayContent(d, rec)
                    } else {
                        howYoureDoing(d)
                        if let now { RightNowSection(now: now) }
                        scores(d)
                        steps(d)
                        if let s = d.sleep { lastNight(d, s) }
                        if let v = d.vitals { heart(d, v) }
                    }
                    yourUsual(d)
                    bandCard(d)
                }
            } else if loading {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .navigationTitle(titleText)
        .toolbar {
            if let d = dash ?? app.lastDashboard, pastRecord(d) != nil {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Back to today") { selectedDate = nil }
                }
            }
        }
        .refreshable { await load() }
        .task { await load() }
    }

    // MARK: day selector

    private var titleText: String {
        guard let sel = selectedDate, let d = DateText.day(sel) else { return "Today" }
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "Today" }
        if cal.isDateInYesterday(d) { return "Yesterday" }
        return d.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day())
    }

    /// The record for the chosen day when it is not the latest one.
    private func pastRecord(_ d: Dashboard) -> DayRecord? {
        guard let sel = selectedDate, sel != d.asOf else { return nil }
        return (d.days ?? []).first { $0.date == sel }
    }

    private func daySelector(_ d: Dashboard) -> some View {
        let days = d.days ?? []
        let current = selectedDate ?? d.asOf ?? days.last?.date
        return Section {
            if days.count > 1 {
                ScrollViewReader { proxy in
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(days) { day in
                                let on = day.date == current
                                Button { selectedDate = day.date } label: {
                                    VStack(spacing: 2) {
                                        Text(day.day.map { $0.formatted(.dateTime.weekday(.abbreviated)) } ?? "").font(.caption)
                                        Text(day.day.map { $0.formatted(.dateTime.day()) } ?? "").font(.headline)
                                    }
                                    .frame(width: 48, height: 52)
                                    .background(on ? Color.accentColor : Color.secondary.opacity(0.15), in: RoundedRectangle(cornerRadius: 12))
                                    .foregroundStyle(on ? Color.white : .primary)
                                }
                                .buttonStyle(.plain)
                                .id(day.date)
                            }
                        }
                        .padding(.vertical, 2)
                    }
                    .onAppear { proxy.scrollTo(current, anchor: .trailing) }
                }
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets())
            }
        } footer: {
            if pastRecord(d) != nil, let sel = selectedDate, let day = DateText.day(sel) {
                Text("Showing \(day.formatted(date: .abbreviated, time: .omitted)). Live heart and band details are for today only.")
            }
        }
    }

    private func pastDayContent(_ d: Dashboard, _ r: DayRecord) -> some View {
        Group {
            Section("Scores") {
                HStack {
                    ScoreRing(title: "Sleep", value: r.sleepScore, tint: .sleepTint)
                    ScoreRing(title: "Recovery", value: r.recoveryScore, tint: .heartTint)
                    ScoreRing(title: "Activity", value: r.activityScore, tint: .activityTint)
                }
            }
            Section("Steps") {
                let goal = d.goals?.steps ?? 8000
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(Fmt.int(r.steps)).font(.title.bold().monospacedDigit())
                    Muted("of \(Fmt.int(goal)) steps")
                }
                ProgressView(value: min((r.steps ?? 0) / max(goal, 1), 1)).tint(.activityTint)
                let days = d.days ?? []
                if days.count > 1 {
                    Muted("Steps per day, last \(days.count) days")
                    BarSeries(values: days.map(\.steps), labels: days.map(weekday), tint: .activityTint)
                }
            }
            Section("Sleep") {
                HStack {
                    Metric(title: "Asleep", value: DateText.duration(minutes: r.sleepMin), systemImage: "bed.double.fill")
                    Metric(title: "Bedtime", value: r.bedHour.map { DateText.clock(hour: $0.truncatingRemainder(dividingBy: 24)) } ?? "–")
                }
            }
            Section("Heart") {
                HStack {
                    Metric(title: "Resting HR", value: Fmt.int(r.restingHr), unit: "bpm", systemImage: "heart.fill")
                    Metric(title: "HRV", value: Fmt.int(r.restingHrv), unit: "ms", systemImage: "waveform.path.ecg")
                }
            }
            if r.steps == nil && r.sleepMin == nil && r.restingHr == nil {
                Section { Muted("No band data for this day.") }
            }
        }
    }

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            let d: Dashboard = try await app.api.get("/api/dashboard")
            dash = d
            app.lastDashboard = d
            error = nil
            relink = nil
            if d.linked { now = try? await app.api.get("/api/me/now") }
        } catch let e as APIError where e.status == 409 {
            relink = e.message
        } catch {
            self.error = errorMessage(error)
        }
    }

    // MARK: sections

    private func header(_ d: Dashboard) -> some View {
        var parts: [String] = []
        if let day = d.asOf.flatMap(DateText.day) { parts.append(day.formatted(date: .abbreviated, time: .omitted)) }
        if let type = d.device?.type { parts.append(type) }
        if let b = d.device?.battery { parts.append("battery \(Int(b.rounded()))%") }
        if let up = d.device?.lastUpload { parts.append("synced \(DateText.ago(up))") }
        return Section {
            VStack(alignment: .leading, spacing: 4) {
                Text("Hi \(app.me?.firstName ?? "there")").font(.title.bold())
                Muted(parts.joined(separator: " · "))
            }
        }
    }

    private func howYoureDoing(_ d: Dashboard) -> some View {
        Section {
            HStack(spacing: 10) {
                Dot(color: StateStyle.color(d.overall?.state), size: 14)
                Text(d.overall?.text ?? "Getting to know your usual").font(.title3)
            }
            if (d.signals ?? []).isEmpty {
                Muted("Nothing stands out compared with your usual. Nice and steady.")
            }
            ForEach(d.signals ?? [], id: \.self) { s in
                Label(s.text, systemImage: StateStyle.categoryIcon(s.category))
                    .foregroundStyle((s.severity ?? 1) >= 2 ? Color.warn : .primary)
            }
        } header: {
            Text("How you're doing")
        } footer: {
            Text("Compared with your usual (below). These are wellness patterns, not medical advice.")
        }
    }

    private func scores(_ d: Dashboard) -> some View {
        Section("Scores") {
            HStack {
                ScoreRing(title: "Sleep", value: d.scores?.sleep, tint: .sleepTint)
                ScoreRing(title: "Recovery", value: d.scores?.recovery, tint: .heartTint)
                ScoreRing(title: "Activity", value: d.scores?.activity, tint: .activityTint)
            }
        }
    }

    private func steps(_ d: Dashboard) -> some View {
        let day = d.asOf.flatMap(DateText.day)
        let isToday = day.map { Calendar.current.isDateInToday($0) } ?? false
        let steps = d.today?.steps ?? 0
        let goal = d.goals?.steps ?? 8000
        let days = d.days ?? []
        return Section(isToday ? "Today so far" : (day?.formatted(date: .abbreviated, time: .omitted) ?? "Steps")) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(Fmt.int(steps)).font(.title.bold().monospacedDigit())
                Muted("of \(Fmt.int(goal)) steps")
            }
            ProgressView(value: min(steps / max(goal, 1), 1)).tint(.activityTint)
            if days.count > 1 {
                Muted("Steps per day, last \(days.count) days")
                BarSeries(values: days.map(\.steps), labels: days.map(weekday), tint: .activityTint)
            }
            if let v = d.vitals, let hr = v.heartRate {
                Muted("Heart rate \(Fmt.int(hr)) bpm · \(DateText.time(v.heartRateAt))")
            }
            if let a = d.scores?.activity { Muted("Activity score \(Fmt.int(a))") }
        }
    }

    private func weekday(_ day: DayRecord) -> String {
        guard let d = day.day else { return "" }
        return d.formatted(.dateTime.weekday(.narrow))
    }

    private func lastNight(_ d: Dashboard, _ s: SleepNight) -> some View {
        let days = d.days ?? []
        return Section("Last night") {
            HStack {
                Metric(title: "Asleep", value: DateText.duration(minutes: s.asleepMin), systemImage: "bed.double.fill")
                Metric(title: "Bedtime", value: DateText.time(s.start).isEmpty ? "–" : DateText.time(s.start))
                Metric(title: "Score", value: Fmt.int(s.score))
            }
            SleepStagesBar(night: s)
            if days.filter({ $0.sleepMin != nil }).count > 1 {
                Muted("Hours asleep per night, last \(days.count) days")
                LineSeries(values: days.map { $0.sleepMin.map { $0 / 60 } }, tint: .sleepTint, goal: d.goals?.sleepMin.map { $0 / 60 })
            }
        }
    }

    private func heart(_ d: Dashboard, _ v: Vitals) -> some View {
        let days = d.days ?? []
        return Section("Heart") {
            HStack(alignment: .top) {
                VStack(alignment: .leading) {
                    Metric(title: "Resting HR", value: Fmt.int(v.restingHr), unit: "bpm", systemImage: "heart.fill")
                    Muted(vsUsual(v.restingHr, BaselineMetric.restingHr.entry(in: d.baseline), unit: " bpm"))
                }
                VStack(alignment: .leading) {
                    Metric(title: "HRV", value: Fmt.int(v.hrv), unit: "ms", systemImage: "waveform.path.ecg")
                    Muted(vsUsual(v.hrv, BaselineMetric.restingHrv.entry(in: d.baseline), unit: " ms"))
                }
            }
            HStack {
                Metric(title: "Blood oxygen (night)", value: Fmt.int(v.spo2), unit: "%", systemImage: "drop.fill")
                Metric(title: "Breathing (night)", value: Fmt.num(v.respRate, digits: 1), unit: "/min", systemImage: "wind")
            }
            if days.filter({ $0.restingHr != nil }).count > 1 {
                Muted("Resting heart rate by day")
                LineSeries(values: days.map(\.restingHr), tint: .heartTint, fromZero: false)
            }
            if days.filter({ $0.restingHrv != nil }).count > 1 {
                Muted("HRV by day")
                LineSeries(values: days.map(\.restingHrv), tint: .hrvTint, fromZero: false)
            }
        }
    }

    private func vsUsual(_ value: Double?, _ base: BaselineEntry?, unit: String) -> String {
        guard let value, let usual = base?.value else { return "" }
        let diff = Int((value - usual).rounded())
        return diff == 0 ? "Same as your usual" : "\(diff > 0 ? "+" : "")\(diff)\(unit) vs your usual"
    }

    private func yourUsual(_ d: Dashboard) -> some View {
        let n = d.historyDays ?? 0
        return Section {
            ForEach(BaselineMetric.allCases) { metric in
                let e = metric.entry(in: d.baseline)
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(metric.label)
                        Spacer()
                        Text(metric.format(e?.value)).bold()
                        Pill(text: e?.sourceLabel ?? "–")
                    }
                    if let why = e?.why { Muted(why) }
                }
            }
            Button("All days") { app.todayPath.append(.allDays) }
            Button("Status history") { app.go(.activity) }
            Button("Health info") { app.go(.you); app.youPath = [.health] }
        } header: {
            Text("Your usual")
        } footer: {
            Text("Built from \(n) day\(n == 1 ? "" : "s") of your data, plus your health information while there isn't much history yet.")
        }
    }

    @ViewBuilder private func bandCard(_ d: Dashboard) -> some View {
        if let dev = d.device {
            Section {
                LabeledContent("Band", value: dev.type ?? "Sensor Bio band")
                LabeledContent("Battery", value: dev.battery.map { "\(Int($0.rounded()))%" } ?? "Not reported")
                LabeledContent("Last sync", value: dev.lastUpload.map { DateText.ago($0) } ?? "No sync yet")
            } header: {
                Text("Your band")
            } footer: {
                Text("Last sync is when the band last sent data to Sensor Bio. Older than a few hours means the numbers above may be behind.")
            }
        }
    }
}

/// "Right now": presence, bedtime countdown, private sitting check, reminders line.
private struct RightNowSection: View {
    @Environment(AppModel.self) private var app
    let now: NowResponse

    var body: some View {
        if now.presence != nil || now.bedtime != nil || now.movement != nil {
            Section("Right now") {
                if let p = now.presence {
                    Text("\(p.emoji ?? "🟢")  \(p.label)\(p.detail.map { " · \($0)" } ?? "")").fontWeight(.medium)
                    if p.inferred == true {
                        Muted("Estimated from your usual sleep hours and no recent movement. Your band's data arrives when your phone syncs.")
                    }
                }
                if let bed = now.bedtime, let usual = bed.usualTime {
                    Text("🌙 Usual bedtime \(DateText.clock(usual))\(bedtimeWhen(bed.minutesFromBedtime))")
                    Muted(bed.source == "personal" ? "From your recent nights." : "A default until your band has a few nights of sleep.")
                }
                if let mv = now.movement, now.presence?.status != "asleep" {
                    if mv.sitting == true {
                        Text("🪑 Sitting for \(DateText.duration(minutes: mv.stillMin.map(Double.init))) · no new steps across syncs")
                    } else {
                        Text("👟 \(Fmt.int(mv.stepsToday)) steps today\(mv.stillMin.flatMap { $0 > 0 ? " · no new steps in \($0) min" : nil } ?? "")")
                    }
                    Muted("Checked from your band's syncs (last sync \(DateText.ago(mv.lastSync))).")
                }
                Button(remindersLine) { app.go(.you) }
            }
        }
    }

    private func bedtimeWhen(_ m: Int?) -> String {
        guard let m else { return "" }
        if m < 0 { return " · in \(DateText.duration(minutes: Double(-m)))" }
        if m <= 180 { return " · \(DateText.duration(minutes: Double(m))) ago" }
        return ""
    }

    private var remindersLine: String {
        let r = now.reminders
        let on = [r?.bedtimeReminder == true ? "wind-down" : nil, r?.moveReminder == true ? "move" : nil,
                  r?.waterReminder == true ? "water" : nil].compactMap { $0 }
        return on.isEmpty ? "Reminders are off. Change" : "Reminders on: \(on.joined(separator: ", ")). Change"
    }
}

struct SleepStagesBar: View {
    let night: SleepNight

    private var stages: [(String, Double, Color)] {
        [("Deep", night.deepMin ?? 0, Color(red: 0.23, green: 0.25, blue: 0.62)),
         ("Light", night.lightMin ?? 0, Color(red: 0.36, green: 0.56, blue: 0.84)),
         ("REM", night.remMin ?? 0, Color(red: 0.31, green: 0.71, blue: 0.79)),
         ("Awake", night.awakeMin ?? 0, Color.warn)]
    }

    var body: some View {
        let total = stages.reduce(0) { $0 + $1.1 }
        if total > 0 {
            VStack(alignment: .leading, spacing: 6) {
                GeometryReader { geo in
                    HStack(spacing: 2) {
                        ForEach(stages.filter { $0.1 > 0 }, id: \.0) { stage in
                            RoundedRectangle(cornerRadius: 3).fill(stage.2)
                                .frame(width: max(0, geo.size.width * stage.1 / total - 2))
                        }
                    }
                }
                .frame(height: 12)
                HStack(spacing: 12) {
                    ForEach(stages, id: \.0) { stage in
                        HStack(spacing: 4) {
                            Dot(color: stage.2, size: 7)
                            Muted("\(stage.0) \(DateText.duration(minutes: stage.1))")
                        }
                    }
                }
            }
        }
    }
}

/// Every stored day, newest first (the website's "All days" table).
struct AllDaysView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        let days = (app.lastDashboard?.days ?? []).reversed()
        List {
            if days.isEmpty { Muted("No days yet.") }
            ForEach(Array(days)) { d in
                VStack(alignment: .leading, spacing: 6) {
                    Text(d.day.map(DateText.dayLabel) ?? d.date).bold()
                    HStack {
                        cell("Sleep", DateText.duration(minutes: d.sleepMin))
                        cell("Bedtime", d.bedHour.map { DateText.clock(hour: $0) } ?? "–")
                        cell("Steps", Fmt.int(d.steps))
                    }
                    HStack {
                        cell("Resting HR", Fmt.int(d.restingHr))
                        cell("HRV", Fmt.int(d.restingHrv))
                        cell("Scores", [d.sleepScore, d.recoveryScore, d.activityScore].map(Fmt.int).joined(separator: " / "))
                    }
                }
            }
        }
        .navigationTitle("All days")
    }

    private func cell(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading) {
            Muted(title)
            Text(value)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
