import SwiftUI
import UIKit

struct GroupDetailView: View {
    let groupID: Int
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var detail: GroupDetail?
    @State private var error: String?
    @State private var section = 0
    @State private var nudgeTarget: MemberCard?
    @State private var invite: Invite?
    @State private var showSharing = false
    @State private var confirmLeave = false

    var body: some View {
        VStack(spacing: 0) {
            Picker("", selection: $section) {
                Text("People").tag(0)
                Text("Chat").tag(1)
            }
            .pickerStyle(.segmented)
            .padding(.horizontal).padding(.vertical, 8)

            if section == 0 {
                people
            } else {
                ChatView(groupID: groupID)
            }
        }
        .navigationTitle(detail?.group.name ?? "Group")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if detail?.me.canInvite == true {
                        Button("Invite someone", systemImage: "person.badge.plus") { Task { await makeInvite() } }
                    }
                    Button("What I share here", systemImage: "eye") { showSharing = true }
                    Button("Leave group", systemImage: "rectangle.portrait.and.arrow.right", role: .destructive) {
                        confirmLeave = true
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                }
            }
        }
        .sheet(item: $nudgeTarget) { m in
            NudgeSheet(groupID: groupID, member: m) { Task { await load() } }
        }
        .sheet(item: $invite) { inv in
            InviteSheet(groupID: groupID, groupName: detail?.group.name ?? "this group", invite: inv)
        }
        .sheet(isPresented: $showSharing, onDismiss: { Task { await load() } }) {
            SharingSheet(groupID: groupID, groupName: detail?.group.name ?? "this group")
        }
        .confirmationDialog("Leave \(detail?.group.name ?? "this group")?", isPresented: $confirmLeave, titleVisibility: .visible) {
            Button("Leave", role: .destructive) { Task { await leave() } }
        } message: {
            Text("They'll stop seeing anything you share. If you're the last one here, the group is removed.")
        }
        .task { await load() }
    }

    private var people: some View {
        List {
            if let error {
                Section { ErrorBanner(message: error) }
            }
            ForEach(detail?.members ?? []) { m in
                MemberRow(member: m, groupKind: detail?.group.kind ?? "peer") { nudgeTarget = m }
            }
        }
        .refreshable { await load() }
    }

    private func load() async {
        do {
            detail = try await app.api.get("/api/groups/\(groupID)")
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    /// Reuses your active invite rather than minting a new code every time.
    private func makeInvite() async {
        do {
            let active: [Invite] = try await app.api.get("/api/groups/\(groupID)/invites")
            if let first = active.first {
                invite = first
            } else {
                invite = try await app.api.post("/api/groups/\(groupID)/invites")
            }
        } catch { self.error = error.localizedDescription }
    }

    private func leave() async {
        do {
            let _: OK = try await app.api.delete("/api/groups/\(groupID)/members/me")
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}

private struct MemberRow: View {
    let member: MemberCard
    let groupKind: String
    var nudge: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(member.name + (member.isSelf ? " (you)" : "")).font(.headline)
                if member.role == "focus" {
                    Text(groupKind == "care" ? "this group is about them" : "focus")
                        .font(.caption2).foregroundStyle(.secondary)
                }
                Spacer()
                if let o = member.overall {
                    Image(systemName: StateStyle.icon(o.state)).foregroundStyle(StateStyle.color(o.state))
                }
            }

            if member.paused == true {
                Label("Taking a break from sharing", systemImage: "pause.circle").font(.subheadline).foregroundStyle(.secondary)
            } else if member.tracked {
                if let o = member.overall { Text(o.text).font(.subheadline) }
                ForEach(member.signals ?? [], id: \.self) { s in
                    Label(s.text, systemImage: StateStyle.categoryIcon(s.category))
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let p = member.presence { PresenceBadge(presence: p) }
                if let bed = member.bedtime {
                    Label("Usually in bed around \(bed.usualTime)", systemImage: "moon.zzz")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if member.stale == true, let synced = member.lastSynced {
                    Text("Band last synced \(DateText.ago(synced))").font(.caption2).foregroundStyle(.tertiary)
                }
            } else if !member.hasBand {
                Text("Here to support").font(.subheadline).foregroundStyle(.secondary)
            }

            if member.isSelf {
                Text("This is exactly what others in this group see about you.")
                    .font(.caption2).foregroundStyle(.tertiary)
            } else {
                HStack {
                    Button(action: nudge) {
                        Label(member.bedtimeNudge?.available == true ? "Nudge · goodnight?" : "Send a nudge", systemImage: "hand.wave")
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    if let last = member.lastNudgeAt {
                        Text("You nudged \(DateText.ago(last))").font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .padding(.vertical, 4)
    }
}

struct NudgeSheet: View {
    let groupID: Int
    let member: MemberCard
    var sent: () -> Void
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var kind = "general"
    @State private var text = ""
    @State private var error: String?
    @State private var sending = false

    private var ideas: [String] {
        kind == "bedtime" ? (member.bedtimeNudge?.ideas ?? []) : (member.nudgeIdeas ?? [])
    }

    var body: some View {
        NavigationStack {
            Form {
                if member.bedtimeNudge?.available == true {
                    Picker("Kind", selection: $kind) {
                        Text("Check in").tag("general")
                        Text("Goodnight 🌙").tag("bedtime")
                    }
                    .pickerStyle(.segmented)
                }
                Section("Ideas") {
                    ForEach(ideas, id: \.self) { idea in
                        Button(idea) { text = idea }
                    }
                }
                Section {
                    TextField("Or write your own", text: $text, axis: .vertical).lineLimit(2...5)
                } footer: {
                    Text("Only \(member.name) sees what you wrote. Others in the group just see that you reached out.")
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("Nudge \(member.name)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Send") { Task { await send() } }
                        .disabled(sending || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || text.count > 280)
                }
            }
            .onChange(of: kind) { text = "" }
        }
        .presentationDetents([.medium, .large])
    }

    private func send() async {
        sending = true
        defer { sending = false }
        do {
            let _: CreatedID = try await app.api.post("/api/groups/\(groupID)/nudges",
                                                       body: NudgeBody(toUser: member.userId, body: text, kind: kind))
            dismiss()
            sent()
        } catch { self.error = error.localizedDescription }
    }
}

struct InviteSheet: View {
    let groupID: Int
    let groupName: String
    let invite: Invite
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var copied: String?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text("Send this link to friends or family. They'll open it in the Tethered app, create an account (or sign in) and join.")
                        .font(.subheadline).foregroundStyle(.secondary)
                    if let url = URL(string: invite.url) {
                        ShareLink(item: url, message: Text("Join \(groupName) on Tethered. Code: \(invite.code)")) {
                            Label("Share invite link", systemImage: "square.and.arrow.up")
                        }
                    }
                    Button { copy(invite.url, "Link") } label: { Label("Copy link", systemImage: "link") }
                }
                Section {
                    HStack {
                        Spacer()
                        Text(invite.code)
                            .font(.system(.largeTitle, design: .monospaced).bold())
                            .textSelection(.enabled)
                            .accessibilityLabel("Invite code \(invite.code)")
                        Spacer()
                    }
                    Button { copy(invite.code, "Code") } label: { Label("Copy code", systemImage: "doc.on.doc") }
                } header: {
                    Text("Or they can enter this code")
                } footer: {
                    Text("In the app: Groups → + → Join with a code.")
                }
                Section {
                    Text("Works until \(DateText.date(invite.expiresAt)?.formatted(date: .abbreviated, time: .shortened) ?? invite.expiresAt)\(usesText).")
                        .font(.footnote).foregroundStyle(.secondary)
                    Button("Turn off this invite", role: .destructive) { Task { await revoke() } }
                }
                if let copied { Section { Label("\(copied) copied", systemImage: "checkmark").foregroundStyle(.green) } }
                if let error { Section { Text(error).foregroundStyle(.red) } }
            }
            .navigationTitle("Invite people")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }

    private var usesText: String {
        guard let uses = invite.uses, uses > 0 else { return "" }
        return ", used \(uses) time\(uses == 1 ? "" : "s")"
    }

    private func copy(_ text: String, _ what: String) {
        UIPasteboard.general.string = text
        copied = what
    }

    private func revoke() async {
        do {
            let _: OK = try await app.api.delete("/api/groups/\(groupID)/invites/\(invite.code)")
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}

/// Per-group, per-category sharing levels, plus pausing all sharing. Groups never see numbers, only words.
struct SharingSheet: View {
    let groupID: Int
    let groupName: String
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var sharing: Sharing?
    @State private var levels: [String: String] = [:]
    @State private var error: String?

    private let categories: [(String, String, String)] = [
        ("overall", "Overall", "A one-word summary, like “doing steady”."),
        ("sleep", "Sleep", "Shorter or later nights, and your usual bedtime."),
        ("recovery", "Recovery", "When your body seems run-down."),
        ("activity", "Activity", "Moving less than usual."),
        ("stress", "Stress", "Tense stretches during the day."),
        ("presence", "Right now", "Working out, likely asleep, around. More detail says which workout."),
    ]

    var body: some View {
        NavigationStack {
            Form {
                if let s = sharing {
                    if s.tracked == false {
                        Section {
                            Text("This group is about someone else, so your own data isn't shared here.")
                                .foregroundStyle(.secondary)
                        }
                    } else {
                        Section {
                            ForEach(categories, id: \.0) { cat in
                                VStack(alignment: .leading, spacing: 6) {
                                    Text(cat.1).font(.subheadline.weight(.medium))
                                    Picker(cat.1, selection: binding(cat.0)) {
                                        Text("Off").tag("off")
                                        Text("Summary").tag("summary")
                                        Text("More detail").tag("trend")
                                    }
                                    .pickerStyle(.segmented)
                                    .labelsHidden()
                                    Text(cat.2).font(.caption).foregroundStyle(.secondary)
                                }
                                .padding(.vertical, 2)
                            }
                        } footer: {
                            Text("Nobody in \(groupName) ever sees your numbers, only words like “sleeping less than usual”. More detail adds which area and how strong.")
                        }
                        Section {
                            if let until = s.pausedUntil {
                                Text("Sharing is paused in all groups until \(DateText.date(until)?.formatted(date: .abbreviated, time: .shortened) ?? until).")
                                    .font(.subheadline)
                                Button("Resume sharing") { Task { await pause(hours: 0) } }
                            } else {
                                Button("Pause all sharing for 24 hours") { Task { await pause(hours: 24) } }
                            }
                        } footer: {
                            Text("Pausing hides everything from every group right away. Asks for help still get through.")
                        }
                    }
                } else if error == nil {
                    ProgressView()
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("What \(groupName) sees")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                if sharing?.tracked != false {
                    ToolbarItem(placement: .confirmationAction) { Button("Save") { Task { await save() } } }
                }
            }
            .task { await load() }
        }
    }

    private func binding(_ cat: String) -> Binding<String> {
        Binding(get: { levels[cat] ?? "off" }, set: { levels[cat] = $0 })
    }

    private func load() async {
        do {
            let s: Sharing = try await app.api.get("/api/groups/\(groupID)/sharing")
            sharing = s
            levels = s.levels
        } catch { self.error = error.localizedDescription }
    }

    private func save() async {
        do {
            let _: Sharing = try await app.api.put("/api/groups/\(groupID)/sharing", body: SharingUpdate(levels: levels))
            dismiss()
        } catch { self.error = error.localizedDescription }
    }

    /// Quiet mode covers every group (POST /me/pause; 0 hours resumes).
    private func pause(hours: Double) async {
        do {
            let _: PauseResponse = try await app.api.post("/me/pause", body: PauseBody(hours: hours))
            await load()
        } catch { self.error = error.localizedDescription }
    }
}
