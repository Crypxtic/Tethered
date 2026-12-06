import SwiftUI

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
            InviteSheet(invite: inv)
        }
        .sheet(isPresented: $showSharing) {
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

    private func makeInvite() async {
        do { invite = try await app.api.post("/api/groups/\(groupID)/invites") } catch { self.error = error.localizedDescription }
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
    let invite: Invite
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                Text("Share this code or link").font(.headline)
                Text(invite.code)
                    .font(.system(.largeTitle, design: .monospaced).bold())
                    .textSelection(.enabled)
                if let url = URL(string: invite.url) {
                    ShareLink(item: url, message: Text("Join my group on Tethered with code \(invite.code)")) {
                        Label("Share invite", systemImage: "square.and.arrow.up")
                    }
                    .buttonStyle(.borderedProminent)
                }
                Text("Works for 7 days or 25 people. Expires \(DateText.ago(invite.expiresAt)).")
                    .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
            }
            .padding()
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .presentationDetents([.medium])
    }
}

/// Per-group, per-category sharing levels. Groups never see numbers, only words.
struct SharingSheet: View {
    let groupID: Int
    let groupName: String
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var levels: [String: String] = [:]
    @State private var error: String?

    private let categories: [(String, String)] = [
        ("overall", "How I'm doing overall"), ("sleep", "Sleep"), ("recovery", "Recovery"),
        ("activity", "Activity"), ("stress", "Stress"), ("presence", "Right now"),
    ]

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    ForEach(categories, id: \.0) { cat in
                        Picker(cat.1, selection: binding(cat.0)) {
                            Text("Off").tag("off")
                            Text("Summary").tag("summary")
                            Text("More detail").tag("trend")
                        }
                    }
                } footer: {
                    Text("Summary is a few gentle words. More detail adds direction and, for Right now, which workout. \(groupName) never sees your numbers.")
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("What I share")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Save") { Task { await save() } } }
            }
            .task {
                do {
                    let s: Sharing = try await app.api.get("/api/groups/\(groupID)/sharing")
                    levels = s.levels
                } catch { self.error = error.localizedDescription }
            }
        }
    }

    private func binding(_ cat: String) -> Binding<String> {
        Binding(get: { levels[cat] ?? "off" }, set: { levels[cat] = $0 })
    }

    private func save() async {
        do {
            let _: Sharing = try await app.api.put("/api/groups/\(groupID)/sharing", body: SharingUpdate(levels: levels))
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
