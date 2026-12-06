import SwiftUI

struct GroupsView: View {
    @Environment(AppModel.self) private var app
    @State private var groups: [GroupSummary] = []
    @State private var error: String?
    @State private var showNew = false
    @State private var showJoin = false

    var body: some View {
        List {
            if let error {
                Section { ErrorBanner(message: error) }
            }
            if groups.isEmpty && error == nil {
                Section {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("No groups yet").font(.headline)
                        Text("Make a group for friends and family, or a “looking out for me” group about you. Or join one with an invite code.")
                            .foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                }
            }
            ForEach(groups) { g in
                NavigationLink(value: g.id) { GroupRow(group: g) }
            }
        }
        .navigationTitle("Groups")
        .navigationDestination(for: Int.self) { GroupDetailView(groupID: $0) }
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button("New group", systemImage: "plus") { showNew = true }
                    Button("Join with a code", systemImage: "ticket") { showJoin = true }
                } label: {
                    Image(systemName: "plus")
                }
            }
        }
        .sheet(isPresented: $showNew) {
            NewGroupSheet { id in
                Task { await load(); app.openGroup(id) }
            }
        }
        .sheet(isPresented: $showJoin) {
            JoinGroupSheet { id in
                Task { await load(); app.openGroup(id) }
            }
        }
        .refreshable { await load() }
        .task { await load() }
    }

    private func load() async {
        do {
            groups = try await app.api.get("/api/groups")
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }
}

private struct GroupRow: View {
    let group: GroupSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Image(systemName: group.kind == "care" ? "heart.circle.fill" : "person.3.fill")
                    .foregroundStyle(group.kind == "care" ? .pink : .accentColor)
                Text(group.name).font(.headline)
                Spacer()
                if group.unread > 0 {
                    Text("\(group.unread)")
                        .font(.caption.bold()).foregroundStyle(.white)
                        .padding(.horizontal, 7).padding(.vertical, 2)
                        .background(Capsule().fill(.red))
                }
            }
            Text(group.members.map(\.name).joined(separator: ", "))
                .font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
            if !group.attention.isEmpty {
                Label("\(group.attention.joined(separator: ", ")) could use a check-in", systemImage: "hand.wave")
                    .font(.caption).foregroundStyle(.orange)
            }
        }
        .padding(.vertical, 2)
    }
}

struct NewGroupSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    var created: (Int) -> Void
    @State private var name = ""
    @State private var kind = "peer"
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                TextField("Group name", text: $name)
                Picker("Kind", selection: $kind) {
                    Text("Friends & family").tag("peer")
                    Text("Looking out for me").tag("care")
                }
                .pickerStyle(.inline)
                Section {
                    Text(kind == "peer"
                         ? "Everyone can share how they're doing, at the level they choose."
                         : "About you: the people you invite can see what you share and check in. Only you can invite.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("New group")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Create") {
                        Task {
                            do {
                                let r: CreatedID = try await app.api.post("/api/groups", body: NewGroupBody(name: name, kind: kind))
                                dismiss()
                                created(r.id)
                            } catch { self.error = error.localizedDescription }
                        }
                    }
                    .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
    }
}

struct JoinGroupSheet: View {
    var initialCode: String = ""
    var joined: (Int) -> Void
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var code = ""
    @State private var preview: InvitePreview?
    @State private var error: String?
    @State private var joining = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Invite code, e.g. ABCD-2345", text: $code)
                        .textInputAutocapitalization(.characters).autocorrectionDisabled()
                        .onSubmit { Task { await lookUp() } }
                } footer: {
                    Text("You can paste the whole invite link too.")
                }
                if let p = preview {
                    Section {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Join \(p.group.name)?").font(.headline)
                            Text("\(p.invitedBy) invited you. \(p.group.memberCount) \(p.group.memberCount == 1 ? "person is" : "people are") in it.")
                            Text(p.group.kind == "care"
                                 ? "This group is about \(p.invitedBy). You'll see what they choose to share and can check in on them. Your own data isn't shared here."
                                 : "To start, the group only sees a one-word summary of how you're doing (no numbers). You can change what you share or pause it any time.")
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 4)
                        if p.alreadyMember {
                            Button("You're already in this group. Open it") { finish(p.group.id) }
                        } else {
                            Button("Join group") { Task { await accept() } }.bold().disabled(joining)
                        }
                    }
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("Join a group")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Not now") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Look up") { Task { await lookUp() } }.disabled(cleanCode.isEmpty)
                }
            }
            .task {
                if !initialCode.isEmpty && code.isEmpty {
                    code = initialCode
                    await lookUp()
                }
            }
        }
    }

    /// Accepts "ABCD-2345", "abcd2345" or a full ".../join/ABCD-2345" link.
    private var cleanCode: String {
        let last = code.split(separator: "/").last.map(String.init) ?? code
        return last.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func lookUp() async {
        guard !cleanCode.isEmpty else { return }
        do {
            preview = try await app.api.get("/api/invites/\(cleanCode)")
            error = nil
        } catch {
            preview = nil
            self.error = error.localizedDescription
        }
    }

    private func accept() async {
        joining = true
        defer { joining = false }
        do {
            let r: AcceptedInvite = try await app.api.post("/api/invites/\(cleanCode)/accept")
            finish(r.groupId)
        } catch { self.error = error.localizedDescription }
    }

    private func finish(_ groupID: Int) {
        dismiss()
        joined(groupID)
    }
}
