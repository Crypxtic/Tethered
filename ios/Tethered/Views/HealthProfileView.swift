import SwiftUI

/// Health information: helps the server read numbers in context (baseline expectations,
/// heart-rate and sleep norms). All optional and private. Stored metric; imperial is for display.
struct HealthProfileView: View {
    var saveLabel = "Save"
    /// Called after saving; when nil (opened from You), the screen closes.
    var onSaved: (() -> Void)? = nil
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var profile = HealthProfile()
    @State private var loaded = false
    @State private var saving = false
    @State private var error: String?
    @State private var saved = false

    // editing helpers
    @State private var hasBirthDate = false
    @State private var birthDate = Calendar.current.date(byAdding: .year, value: -40, to: .now) ?? .now
    @State private var heightText = ""
    @State private var feetText = ""
    @State private var inchesText = ""
    @State private var weightText = ""
    @State private var stepsText = ""
    @State private var sleepHoursText = ""

    private static let cmPerInch = 2.54
    private static let kgPerLb = 0.45359237

    private var imperial: Bool { profile.units == "imperial" }

    var body: some View {
        Form {
            Section {
                Muted("Used to set your starting \"usual\" until your band has a couple of weeks of data. Only you see this.")
            }
            Section {
                Picker("Units", selection: Binding(get: { profile.units }, set: { switchUnits(to: $0) })) {
                    Text("Metric").tag("metric")
                    Text("Imperial").tag("imperial")
                }
                .pickerStyle(.segmented)
                Toggle("Date of birth", isOn: $hasBirthDate)
                if hasBirthDate {
                    DatePicker("Born", selection: $birthDate, in: ...Date.now, displayedComponents: .date)
                }
                Picker("Sex", selection: Binding(get: { profile.sex ?? "" }, set: { profile.sex = $0.isEmpty ? nil : $0 })) {
                    Text("Choose…").tag("")
                    Text("Female").tag("female")
                    Text("Male").tag("male")
                    Text("Intersex").tag("intersex")
                    Text("Prefer not to say").tag("prefer_not")
                }
                if imperial {
                    HStack {
                        Text("Height")
                        Spacer()
                        TextField("ft", text: $feetText).keyboardType(.numberPad).multilineTextAlignment(.trailing).frame(width: 50)
                        Text("ft").foregroundStyle(.secondary)
                        TextField("in", text: $inchesText).keyboardType(.decimalPad).multilineTextAlignment(.trailing).frame(width: 50)
                        Text("in").foregroundStyle(.secondary)
                    }
                } else {
                    numberRow("Height", text: $heightText, unit: "cm")
                }
                numberRow("Weight", text: $weightText, unit: imperial ? "lb" : "kg")
            } header: {
                Text("About you")
            } footer: {
                Text("Sex is used for heart-rate and sleep norms.")
            }

            Section {
                ChipListEditor(title: "Health conditions", placeholder: "e.g. asthma", items: $profile.conditions)
                ChipListEditor(title: "Medications", placeholder: "e.g. metformin 500mg", items: $profile.medications)
                ChipListEditor(title: "Allergies", placeholder: "e.g. penicillin", items: $profile.allergies)
            } header: {
                Text("Health background")
            } footer: {
                Text("Optional. Only you can see this. A beta-blocker in your medications lowers your expected resting heart rate.")
            }

            Section {
                numberRow("Daily steps", text: $stepsText, unit: "steps", placeholder: "8000")
                numberRow("Sleep", text: $sleepHoursText, unit: "h a night", placeholder: "8")
            } header: {
                Text("Goals")
            } footer: {
                Text("Leave blank to use your band's goals.")
            }

            Section {
                TextField("Name", text: Binding(get: { profile.emergencyName ?? "" }, set: { profile.emergencyName = $0 }))
                    .textContentType(.name)
                TextField("Phone", text: Binding(get: { profile.emergencyPhone ?? "" }, set: { profile.emergencyPhone = $0 }))
                    .keyboardType(.phonePad).textContentType(.telephoneNumber)
            } header: {
                Text("Emergency contact")
            } footer: {
                Text("Shown only to you, so it's handy when you need it.")
            }

            if let error {
                Section { Text(error).foregroundStyle(.red) }
            }
            Section {
                Button {
                    Task { await save() }
                } label: {
                    HStack {
                        Spacer()
                        if saving { ProgressView() } else { Text(saved ? "Saved ✓" : saveLabel).bold() }
                        Spacer()
                    }
                }
                .disabled(saving || !loaded)
            }
        }
        .navigationTitle("Health information")
        .task {
            guard !loaded else { return }
            await load()
        }
    }

    private func numberRow(_ title: String, text: Binding<String>, unit: String, placeholder: String = "") -> some View {
        HStack {
            Text(title)
            Spacer()
            TextField(placeholder, text: text)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: 90)
            Text(unit).foregroundStyle(.secondary)
        }
    }

    // MARK: load / save

    private func load() async {
        do {
            profile = try await app.api.get("/api/profile")
            if let b = profile.birthDate, let d = DateText.day(b) {
                hasBirthDate = true
                birthDate = d
            }
            fillFields()
            stepsText = profile.goalSteps.map(String.init) ?? ""
            sleepHoursText = profile.goalSleepMin.map { trim(Double($0) / 60) } ?? ""
            loaded = true
        } catch {
            self.error = errorMessage(error)
        }
    }

    /// Unit switching re-reads what was typed, then shows it in the new units.
    private func switchUnits(to units: String) {
        readFields()
        profile.units = units
        fillFields()
    }

    private func fillFields() {
        if imperial {
            if let cm = profile.heightCm {
                let totalIn = cm / Self.cmPerInch
                feetText = String(Int(totalIn / 12))
                inchesText = trim(((totalIn.truncatingRemainder(dividingBy: 12)) * 10).rounded() / 10)
            } else { feetText = ""; inchesText = "" }
            weightText = profile.weightKg.map { trim(($0 / Self.kgPerLb * 10).rounded() / 10) } ?? ""
        } else {
            heightText = profile.heightCm.map { trim(($0 * 10).rounded() / 10) } ?? ""
            weightText = profile.weightKg.map { trim(($0 * 10).rounded() / 10) } ?? ""
        }
    }

    private func readFields() {
        if imperial {
            let ft = Double(feetText) ?? 0, inch = Double(inchesText.replacingOccurrences(of: ",", with: ".")) ?? 0
            profile.heightCm = (ft > 0 || inch > 0) ? ((ft * 12 + inch) * Self.cmPerInch * 10).rounded() / 10 : nil
            profile.weightKg = number(weightText).map { ($0 * Self.kgPerLb * 10).rounded() / 10 }
        } else {
            profile.heightCm = number(heightText)
            profile.weightKg = number(weightText)
        }
    }

    private func save() async {
        readFields()
        profile.birthDate = hasBirthDate ? DateText.dayString(birthDate) : nil
        profile.goalSteps = number(stepsText).map { Int($0.rounded()) }
        profile.goalSleepMin = number(sleepHoursText).map { Int(($0 * 60).rounded()) }
        profile.emergencyName = profile.emergencyName?.trimmingCharacters(in: .whitespaces).nilIfEmpty
        profile.emergencyPhone = profile.emergencyPhone?.trimmingCharacters(in: .whitespaces).nilIfEmpty
        saving = true
        defer { saving = false }
        do {
            profile = try await app.api.put("/api/profile", body: profile)
            fillFields()
            error = nil
            saved = true
            try? await app.reloadMe()
            if let onSaved { onSaved() } else { dismiss() }
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func number(_ s: String) -> Double? {
        Double(s.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: "."))
    }

    private func trim(_ v: Double) -> String {
        v == v.rounded() ? String(Int(v)) : String(v)
    }
}

/// A list of short entries (conditions, medications, allergies) with add and swipe-free remove.
struct ChipListEditor: View {
    let title: String
    let placeholder: String
    @Binding var items: [String]
    @State private var draft = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.subheadline.weight(.medium))
            if !items.isEmpty {
                FlowRow(items: items) { item in
                    Button {
                        items.removeAll { $0 == item }
                    } label: {
                        HStack(spacing: 4) {
                            Text(item)
                            Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary)
                        }
                        .font(.caption)
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(Capsule().fill(Color(.secondarySystemFill)))
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove \(item)")
                }
            }
            HStack {
                TextField(placeholder, text: $draft).onSubmit(add)
                Button("Add", action: add).disabled(draft.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(.vertical, 4)
    }

    private func add() {
        let v = draft.trimmingCharacters(in: .whitespaces).trimmingCharacters(in: CharacterSet(charactersIn: ","))
        if !v.isEmpty && !items.contains(v) && items.count < 30 { items.append(String(v.prefix(120))) }
        draft = ""
    }
}

/// Wraps its items onto as many lines as they need.
struct FlowRow<Content: View>: View {
    let items: [String]
    @ViewBuilder let content: (String) -> Content

    var body: some View {
        FlowLayout(spacing: 6) {
            ForEach(items, id: \.self) { content($0) }
        }
    }
}

struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0, maxX: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0 && x + s.width > width { x = 0; y += rowHeight + spacing; rowHeight = 0 }
            x += s.width + spacing
            maxX = max(maxX, x - spacing)
            rowHeight = max(rowHeight, s.height)
        }
        return CGSize(width: maxX, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowHeight: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > bounds.minX && x + s.width > bounds.maxX { x = bounds.minX; y += rowHeight + spacing; rowHeight = 0 }
            v.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(s))
            x += s.width + spacing
            rowHeight = max(rowHeight, s.height)
        }
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}
