import AVFoundation
import CoreMotion
import SwiftUI

/// Records the phone's accelerometer (in g, gravity included) with timestamps in ms.
/// The server only compares directions, so g here and m/s² on Android give the same angles.
final class MotionRecorder {
    private let manager = CMMotionManager()
    private let queue = OperationQueue()
    private let lock = NSLock()
    private var readings = MotionReadings()
    private var origin: TimeInterval = 0
    static let maxSamples = 60_000

    var available: Bool { manager.isAccelerometerAvailable }

    /// Time since start() in ms, on the same clock as the samples (seconds since boot).
    func nowMs() -> Double { (ProcessInfo.processInfo.systemUptime - origin) * 1000 }

    func start() {
        lock.withLock { readings = MotionReadings() }
        origin = ProcessInfo.processInfo.systemUptime
        manager.accelerometerUpdateInterval = 1.0 / 50   // ~50 Hz
        manager.startAccelerometerUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            let ms = (data.timestamp - self.origin) * 1000
            guard ms >= 0 else { return }
            self.lock.withLock {
                guard self.readings.t.count < Self.maxSamples else { return }
                self.readings.t.append(ms)
                self.readings.x.append(data.acceleration.x)
                self.readings.y.append(data.acceleration.y)
                self.readings.z.append(data.acceleration.z)
            }
        }
    }

    @discardableResult
    func stop() -> MotionReadings {
        manager.stopAccelerometerUpdates()
        return lock.withLock { readings }
    }
}

/// Shoulder mobility check: hold the phone in the hand of the arm being checked (screen facing out,
/// like a band on the wrist), zero it with the arm relaxed, then do five guided movements. The
/// server turns the readings into angles and compares them with typical ranges.
struct MobilityView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss

    private enum Stage: Equatable {
        case history, setup
        case zeroing(secondsLeft: Int, recording: Bool)
        case exercising(index: Int, phase: String, instruction: String, progress: Double)
        case uploading
        case done
    }

    @State private var stage = Stage.history
    @State private var session: MobilitySession?
    @State private var result: MobilitySession?
    @State private var history: [MobilitySession]?
    @State private var error: String?
    @State private var side = "right"
    @State private var practice = false
    @State private var speak = true
    @State private var job: Task<Void, Never>?
    @State private var confirmDelete: MobilitySession?
    @State private var recorder = MotionRecorder()
    @State private var speech = AVSpeechSynthesizer()

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            switch stage {
            case .history: historyView
            case .setup: setupView
            case .zeroing(let left, let recording):
                Section("Zeroing") {
                    Text(recording ? "Keep still… \(left)" : "Let your arm hang relaxed at your side").font(.title2.bold())
                    Muted("This is the starting point every movement is measured from.")
                    Button("Stop", role: .destructive) { cancel() }
                }
            case .exercising(let index, let phase, let instruction, let progress):
                let steps = session?.steps ?? []
                Section("Movement \(index + 1) of \(steps.count)") {
                    if index < steps.count { Text(steps[index].title).font(.title2.bold()) }
                    Text(phase.uppercased()).font(.caption.bold()).foregroundStyle(.tint)
                    Text(instruction).font(.headline)
                    ProgressView(value: progress)
                    Button("Stop", role: .destructive) { cancel() }
                }
            case .uploading:
                Section {
                    Text("Working out your results…")
                    ProgressView()
                }
            case .done:
                if let result {
                    Section("Your results") { SessionSummary(session: result, onDelete: nil) }
                }
                Section {
                    Button("Done") { stage = .history }
                    Button("Check the other arm") { side = side == "left" ? "right" : "left"; stage = .setup }
                }
            }
        }
        .navigationTitle("Shoulder mobility")
        .navigationBarBackButtonHidden(stage != .history)
        .toolbar {
            if stage != .history {
                ToolbarItem(placement: .cancellationAction) { Button("Back") { cancel() } }
            }
        }
        .task { await loadHistory() }
        .onDisappear { job?.cancel(); recorder.stop(); speech.stopSpeaking(at: .immediate) }
        .confirmationDialog("Delete this check?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), titleVisibility: .visible) {
            Button("Delete", role: .destructive) { if let s = confirmDelete { Task { await delete(s) } } }
        } message: {
            Text("Its results and recorded readings are removed.")
        }
    }

    // MARK: stages

    @ViewBuilder private var historyView: some View {
        Section {
            Text("How far does each arm move?").font(.headline)
            Muted("Five guided movements, about two minutes. Your phone's motion sensor measures each one and compares it with typical ranges. This is a wellness check, not a diagnosis.")
            Button("Start a check") { error = nil; stage = .setup }.bold()
        }
        Section("Past checks") {
            if let list = history {
                if list.isEmpty { Muted("None yet.") }
                ForEach(list) { s in SessionSummary(session: s) { confirmDelete = s } }
            } else {
                Muted("Loading…")
            }
        }
    }

    @ViewBuilder private var setupView: some View {
        Section("Before you start") {
            Picker("Which arm?", selection: $side) {
                Text("Left").tag("left")
                Text("Right").tag("right")
            }
            .pickerStyle(.segmented)
            Muted("Hold the phone firmly in your \(side) hand, screen facing away from your body, like a band on your wrist. Stand with space around you.")
            Toggle(isOn: $speak) {
                VStack(alignment: .leading) { Text("Spoken instructions"); Muted("So you don't need to look at the screen.") }
            }
            Toggle(isOn: $practice) {
                VStack(alignment: .leading) { Text("Practice run"); Muted("Marked as practice in your history.") }
            }
            Button("Begin") { begin() }.bold()
            Button("Cancel") { stage = .history }
        }
    }

    // MARK: flow

    private func say(_ text: String) {
        guard speak else { return }
        speech.stopSpeaking(at: .immediate)
        speech.speak(AVSpeechUtterance(string: text))
    }

    private func cancel() {
        job?.cancel()
        job = nil
        recorder.stop()
        speech.stopSpeaking(at: .immediate)
        stage = .history
    }

    private func begin() {
        error = nil
        guard recorder.available else { error = "This phone has no motion sensor."; return }
        job = Task {
            do {
                let s: MobilitySession = try await app.api.post("/api/mobility/sessions",
                    body: MobilityStart(side: side, source: practice ? "practice" : "phone"))
                session = s
                try await perform(s)
            } catch is CancellationError {
                recorder.stop()
            } catch {
                recorder.stop()
                self.error = errorMessage(error)
                stage = .setup
            }
        }
    }

    /// Zero (3 s still), then the guided movements, recording the whole way through.
    private func perform(_ s: MobilitySession) async throws {
        guard let timing = s.timing else { return }
        let steps = s.steps ?? []
        // zero
        stage = .zeroing(secondsLeft: 3, recording: false)
        say("Let your arm hang relaxed at your side, holding the phone. Keep still.")
        try await Task.sleep(for: .seconds(4))
        recorder.start()
        for left in stride(from: 3, through: 1, by: -1) {
            stage = .zeroing(secondsLeft: left, recording: true)
            try await Task.sleep(for: .seconds(1))
        }
        let zero = recorder.stop()
        let _: MobilitySession = try await app.api.post("/api/mobility/sessions/\(s.id)/zero", body: zero)
        say("Zeroed.")
        try await Task.sleep(for: .seconds(1))

        // movements
        recorder.start()
        var marks: [MobilityStep] = []
        for (i, step) in steps.enumerated() {
            let start = recorder.nowMs()
            func phase(_ name: String, _ text: String, _ seconds: Double) async throws {
                say(text)
                let total = Int(seconds * 1000)
                var elapsed = 0
                while elapsed < total {
                    stage = .exercising(index: i, phase: name, instruction: text, progress: Double(elapsed) / Double(total))
                    try await Task.sleep(for: .milliseconds(100))
                    elapsed += 100
                }
            }
            try await phase("Get ready", "\(step.title). \(step.setup)", timing.setupS)
            try await phase("Move", step.instruction, timing.moveS)
            try await phase("Hold", step.hold, timing.holdS)
            try await phase("Return", "Back to the start, and relax.", timing.returnS)
            marks.append(MobilityStep(movement: step.movement, start: start, end: recorder.nowMs()))
            try await Task.sleep(for: .seconds(1))
        }
        let readings = recorder.stop()
        stage = .uploading
        say("All done. Working out your results.")
        let done: MobilitySession = try await app.api.post("/api/mobility/sessions/\(s.id)/readings",
                                                           body: MobilityExercise(readings: readings, steps: marks))
        result = done
        stage = .done
        await loadHistory()
    }

    private func loadHistory() async {
        do { history = try await app.api.get("/api/mobility/sessions") } catch { self.error = errorMessage(error) }
    }

    private func delete(_ s: MobilitySession) async {
        do {
            let _: OK = try await app.api.delete("/api/mobility/sessions/\(s.id)")
            await loadHistory()
        } catch {
            self.error = errorMessage(error)
        }
    }
}

private struct SessionSummary: View {
    let session: MobilitySession
    let onDelete: (() -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                VStack(alignment: .leading) {
                    Text("\(session.side.capitalized) shoulder\(session.source == "practice" ? " (practice)" : "")").fontWeight(.semibold)
                    Muted(DateText.dateTime(session.completedAt ?? session.createdAt))
                }
                Spacer()
                if let onDelete { Button("Delete", action: onDelete).buttonStyle(.borderless) }
            }
            if let summary = session.summary { Text(summary.text) }
            ForEach(session.results ?? []) { r in
                HStack {
                    Dot(color: color(r.status), size: 8)
                    Text(r.label)
                    Spacer()
                    Text(value(r)).foregroundStyle(color(r.status))
                }
                if let e = r.error { Muted(e) }
            }
        }
    }

    private func color(_ status: String?) -> Color {
        switch status {
        case "normal": return .good
        case "slightly_under": return .warn
        case "under": return StateStyle.color("rough")
        default: return .secondary
        }
    }

    private func value(_ r: MobilityResult) -> String {
        if r.error != nil { return "Couldn't measure" }
        guard let a = r.angle else { return "–" }
        return "\(Int(a.rounded()))°\(r.normal.map { " of ~\(Int($0.typical.rounded()))°" } ?? "")"
    }
}
