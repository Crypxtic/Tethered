import AVFoundation
import CoreMotion
import SwiftUI

/// "Held still for N seconds": steady readings and the arm not drifting (same rule as the website).
struct Stillness {
    let g: Double
    private var win: [(t: Double, x: Double, y: Double, z: Double)] = []
    private(set) var since: Double?
    private var angleAt: Double?

    init(g: Double) { self.g = g }

    mutating func push(t: Double, x: Double, y: Double, z: Double, angle: Double?) {
        win.append((t, x, y, z))
        while let first = win.first, t - first.t > 500 { win.removeFirst() }
        var still = win.count >= 5
        if still {
            let n = Double(win.count)
            for axis in [win.map { $0.x }, win.map { $0.y }, win.map { $0.z }] {
                let m = axis.reduce(0, +) / n
                let sd = (axis.reduce(0) { $0 + ($1 - m) * ($1 - m) } / n).squareRoot()
                if sd > 0.06 * g { still = false }
            }
            if abs((x * x + y * y + z * z).squareRoot() / g - 1) > 0.12 { still = false }
        }
        if still, since != nil, let angle, let angleAt, abs(angle - angleAt) > 3 { still = false }
        guard still else { since = nil; angleAt = nil; return }
        if since == nil { since = t; angleAt = angle }
    }

    func seconds(now: Double) -> Double { since.map { (now - $0) / 1000 } ?? 0 }
    mutating func reset() { since = nil; angleAt = nil; win.removeAll() }
}

/// Live angle from the start pose: smoothed gravity direction against the saved reference.
struct LiveAngle {
    private var ref: [Double]?
    private var lp: [Double]?

    mutating func push(_ x: Double, _ y: Double, _ z: Double) {
        if let p = lp { lp = [p[0] * 0.85 + x * 0.15, p[1] * 0.85 + y * 0.15, p[2] * 0.85 + z * 0.15] } else { lp = [x, y, z] }
    }
    mutating func setRef() { if let lp { ref = Self.unit(lp) } }
    var angle: Double? {
        guard let ref, let lp else { return nil }
        let u = Self.unit(lp)
        let dot = min(1, max(-1, u[0] * ref[0] + u[1] * ref[1] + u[2] * ref[2]))
        return acos(dot) * 180 / .pi
    }
    private static func unit(_ v: [Double]) -> [Double] {
        let n = (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).squareRoot()
        return n > 0 ? v.map { $0 / n } : v
    }
}

/// Records the phone's accelerometer (in g, gravity included) with timestamps in ms, from start()
/// until stop(), and keeps a live angle and stillness reading. The server only compares
/// directions, so g here and m/s² on Android give the same angles.
final class MotionRecorder {
    private let manager = CMMotionManager()
    private let queue = OperationQueue()
    private let lock = NSLock()
    private var readings = MotionReadings()
    private var live = LiveAngle()
    private var still = Stillness(g: 1.0)
    private var origin: TimeInterval = 0
    private(set) var running = false
    static let maxSamples = 60_000

    var available: Bool { manager.isAccelerometerAvailable }

    /// Time since start() in ms, on the same clock as the samples (seconds since boot).
    func nowMs() -> Double { (ProcessInfo.processInfo.systemUptime - origin) * 1000 }

    var angle: Double? { lock.withLock { live.angle } }
    func stillSeconds() -> Double { let now = nowMs(); return lock.withLock { still.seconds(now: now) } }
    var stillSince: Double? { lock.withLock { still.since } }
    func resetStillness() { lock.withLock { still.reset() } }
    /// Measure angles from the current position.
    func setReference() { lock.withLock { live.setRef() } }

    func start() {
        guard !running else { return }
        running = true
        lock.withLock { readings = MotionReadings(); live = LiveAngle(); still = Stillness(g: 1.0) }
        origin = ProcessInfo.processInfo.systemUptime
        manager.accelerometerUpdateInterval = 1.0 / 50   // ~50 Hz
        manager.startAccelerometerUpdates(to: queue) { [weak self] data, _ in
            guard let self, let data else { return }
            let ms = (data.timestamp - self.origin) * 1000
            guard ms >= 0 else { return }
            let (x, y, z) = (data.acceleration.x, data.acceleration.y, data.acceleration.z)
            self.lock.withLock {
                self.live.push(x, y, z)
                self.still.push(t: ms, x: x, y: y, z: z, angle: self.live.angle)
                guard self.readings.t.count < Self.maxSamples else { return }
                self.readings.t.append(ms)
                self.readings.x.append(x)
                self.readings.y.append(y)
                self.readings.z.append(z)
            }
        }
    }

    func stop() {
        manager.stopAccelerometerUpdates()
        running = false
    }

    /// The readings recorded between two times (ms since start).
    func slice(from: Double, to: Double) -> MotionReadings {
        lock.withLock {
            var out = MotionReadings()
            for i in readings.t.indices where readings.t[i] >= from && readings.t[i] <= to {
                out.t.append(readings.t[i]); out.x.append(readings.x[i]); out.y.append(readings.y[i]); out.z.append(readings.z[i])
            }
            return out
        }
    }
}

private let backToStart = "Slowly come back to the start: forearm pointing up."
private let zeroDefault = "Lie in the start position, forearm pointing straight up. Relax and keep still."

/// Shoulder mobility check, lying shoulder rotation: lie on your back, upper arm out to the side,
/// elbow bent 90° with the forearm pointing up, phone held in that hand. Zero when still, then
/// rotate toward the legs and toward the head. The band (if connected) and the phone buzz when the
/// start is saved, when each rotation has been held still long enough, and at the end. The server
/// turns the readings into angles and compares them with healthy adult ranges.
struct MobilityView: View {
    @Environment(AppModel.self) private var app
    @EnvironmentObject private var band: BandManager
    @Environment(\.dismiss) private var dismiss

    private enum Stage: Equatable {
        case history, setup
        case zeroing(waitingLong: Bool)
        case zeroFailed(String)
        case ready
        case exercising(index: Int, phase: String, instruction: String, progress: Double?, angle: Double?)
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
            case .zeroing(let waitingLong):
                Section("Zeroing the sensor") {
                    Text(session?.exercise?.zero ?? zeroDefault).font(.headline)
                    Muted(waitingLong ? "Still waiting for you to keep still… Relax your arm and let it rest." : "Wait for the buzz.")
                    ProgressView()
                    Button("Stop", role: .destructive) { cancel() }
                }
            case .zeroFailed(let message):
                Section("Let's try that again") {
                    Text(message).foregroundStyle(.red)
                    Button("Zero again") { if let session { zero(session) } }.bold()
                    Button("Stop", role: .destructive) { cancel() }
                }
            case .ready:
                Section("Zeroed ✓") {
                    Text("Your starting position is saved. Every movement is measured from here.")
                    Text("Next: two slow rotations. After each one, hold still until you feel the buzz, then come back to the start.")
                    Button("I'm ready") { if let session { workout(session) } }.bold()
                    Button("Zero again") { if let session { zero(session) } }
                }
            case .exercising(let index, let phase, let instruction, let progress, let angle):
                let steps = session?.steps ?? []
                Section("Rotation \(index + 1) of \(steps.count)") {
                    if index < steps.count { Text(steps[index].title).font(.title2.bold()) }
                    Text(phase.uppercased()).font(.caption.bold()).foregroundStyle(.tint)
                    Text(instruction).font(.headline)
                    HStack(alignment: .lastTextBaseline) {
                        Text(angle.map { "\(Int($0.rounded()))°" } ?? "–").font(.largeTitle.bold()).monospacedDigit()
                        Muted("approximate, live")
                    }
                    if let progress { ProgressView(value: min(progress, 1)) } else { Muted("Hold still at the end until you feel the buzz.") }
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
            Text("How far does your shoulder rotate?").font(.headline)
            Muted("Two slow rotations lying on your back, about a minute. Your phone's motion sensor measures each one and compares it with healthy adult ranges. This is a wellness check, not a diagnosis.")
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
            Muted("Lie on your back. Move your \(side) upper arm out to the side at shoulder height, resting on the floor, and bend your elbow to 90° so your forearm points straight up. Hold the phone firmly in your \(side) hand.")
            Muted(band.connected ? "Your band buzzes at each cue, and so does the phone."
                  : "The phone vibrates at each cue. Connect your band on the Band tab to feel it on your wrist too.")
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
        Task {
            do {
                let s: MobilitySession = try await app.api.post("/api/mobility/sessions",
                    body: MobilityStart(side: side, source: practice ? "practice" : "phone"))
                session = s
                zero(s)
            } catch {
                self.error = errorMessage(error)
            }
        }
    }

    /// Runs a timed phase, reporting progress 0...1 every 100 ms.
    private func timed(_ seconds: Double, _ show: (Double) -> Void) async throws {
        let began = recorder.nowMs()
        while true {
            let p = (recorder.nowMs() - began) / (seconds * 1000)
            if p >= 1 { break }
            show(p)
            try await Task.sleep(for: .milliseconds(100))
        }
    }

    /// Zero: wait for real stillness in the start pose, buzz, then save it on the server.
    private func zero(_ s: MobilitySession) {
        job?.cancel()
        job = Task {
            guard let timing = s.timing else { return }
            do {
                recorder.start()
                recorder.resetStillness()
                stage = .zeroing(waitingLong: false)
                say(s.exercise?.zero ?? zeroDefault)
                let began = recorder.nowMs()
                while recorder.stillSeconds() < timing.zeroS {
                    if recorder.nowMs() - began > 10_000 { stage = .zeroing(waitingLong: true) }
                    try await Task.sleep(for: .milliseconds(100))
                }
                let now = recorder.nowMs()
                let readings = recorder.slice(from: recorder.stillSince ?? now - timing.zeroS * 1000, to: now)   // just the still part
                band.buzz("zeroed")
                say("Zeroed.")
                let _: MobilitySession = try await app.api.post("/api/mobility/sessions/\(s.id)/zero", body: readings)
                recorder.setReference()
                stage = .ready
            } catch is CancellationError {
            } catch {
                stage = .zeroFailed(errorMessage(error))
            }
        }
    }

    /// The guided rotations: get into position, move and hold still until the buzz, come back.
    private func workout(_ s: MobilitySession) {
        job?.cancel()
        job = Task {
            guard let timing = s.timing else { return }
            let steps = s.steps ?? []
            do {
                let begin = recorder.nowMs()
                var marks: [MobilityStep] = []
                for (i, step) in steps.enumerated() {
                    let start = recorder.nowMs()
                    say("\(step.title). \(step.setup)")
                    try await timed(timing.setupS) { p in
                        stage = .exercising(index: i, phase: "Get into position", instruction: step.setup, progress: p, angle: nil)
                    }
                    recorder.setReference()                     // measured from this start pose

                    say(step.instruction)
                    recorder.resetStillness()
                    let began = recorder.nowMs()
                    var timedOut = false
                    while true {
                        let a = recorder.angle
                        stage = .exercising(index: i, phase: "Move, then hold still", instruction: step.instruction, progress: nil, angle: a)
                        if let a, a >= 10, recorder.stillSeconds() >= timing.holdS { break }
                        if recorder.nowMs() - began > timing.maxMoveS * 1000 { timedOut = true; break }
                        try await Task.sleep(for: .milliseconds(100))
                    }
                    band.buzz("hold_done")

                    let back = timedOut ? "Time's up for this one. \(backToStart)" : backToStart
                    say(back)
                    try await timed(timing.returnS) { p in
                        stage = .exercising(index: i, phase: "Return", instruction: back, progress: p, angle: recorder.angle)
                    }
                    marks.append(MobilityStep(movement: step.movement, start: start, end: recorder.nowMs()))
                }
                let readings = recorder.slice(from: begin, to: recorder.nowMs())
                recorder.stop()
                band.buzz("complete")
                stage = .uploading
                say("All done. Working out your results.")
                let done: MobilitySession = try await app.api.post("/api/mobility/sessions/\(s.id)/readings",
                                                                   body: MobilityExercise(readings: readings, steps: marks))
                result = done
                stage = .done
                await loadHistory()
            } catch is CancellationError {
                recorder.stop()
            } catch {
                recorder.stop()
                self.error = errorMessage(error)
                stage = .setup
            }
        }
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
