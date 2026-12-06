import SwiftUI

struct GroupsView: View {
    @Environment(AppModel.self) private var app
    @State private var groups: [GroupSummary]?
    @State private var error: String?
    @State private var creating = false
    @State private var joining = false

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            if let groups {
                if groups.isEmpty {
                    Section {
                        Text("No groups yet").font(.headline)
                        Muted("A group is the few people who look out for each other: family, close friends, or a care group around one person. Start one and invite them, or join with a code someone sent you.")
                        Button("Start a group") { creating = true }
                        Button("Join with a code") { joining = true }
                    }
                }
                ForEach(groups) { g in
                    NavigationLink(value: g.id) { GroupRow(group: g) }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .navigationTitle("Groups")
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                Button { joining = true } label: { Label("Join with a code", systemImage: "person.badge.plus") }
                Button { creating = true } label: { Label("New group", systemImage: "plus") }
            }
        }
        .refreshable { await load() }
        .task { await load() }
        .sheet(isPresented: $creating) {
            NewGroupSheet { id in
                creating = false
                Task { await load() }
                app.groupsPath = [id]
            }
        }
        .sheet(isPresented: $joining) {
            JoinGroupSheet(initialCode: "") { id in
                joining = false
                Task { await load() }
                app.groupsPath = [id]
            }
        }
    }

    private func load() async {
        do {
            groups = try await app.api.get("/api/groups")
            error = nil
        } catch {
            self.error = errorMessage(error)
        }
    }
}

private struct GroupRow: View {
    let group: GroupSummary

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 3) {
                HStack {
                    Text(group.name).fontWeight(.semibold)
                    Pill(text: group.kind == "care" ? "Care group" : "Peer group")
                }
                let names = group.members.map(\.name.firstWord).joined(separator: ", ")
                Muted("\(group.memberCount) member\(group.memberCount == 1 ? "" : "s")\(names.isEmpty ? "" : " · \(names)")")
                ForEach(group.attention, id: \.self) { Text("• \($0)").font(.footnote).foregroundStyle(Color.warn) }
            }
            Spacer()
            if group.unread > 0 {
                Text("\(group.unread)").font(.caption.bold()).foregroundStyle(.white)
                    .padding(.horizontal, 7).padding(.vertical, 2).background(.red, in: Capsule())
            }
        }
    }
}

struct NewGroupSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var kind = "peer"
    @State private var busy = false
    @State private var error: String?
    let onCreated: (Int) -> Void

    var body: some View {
        NavigationStack {
            Form {
                TextField("Name", text: $name).onChange(of: name) { name = String(name.prefix(60)) }
                Section {
                    kindRow("peer", "Peer group", "Everyone looks out for everyone, e.g. friends or siblings.")
                    kindRow("care", "Care group", "Built around you: the others look out for you, and only you can invite.")
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("New group")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Create") { Task { await create() } }
                        .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty || busy)
                }
            }
        }
    }

    private func kindRow(_ value: String, _ title: String, _ detail: String) -> some View {
        Button { kind = value } label: {
            HStack(alignment: .top) {
                Image(systemName: kind == value ? "largecircle.fill.circle" : "circle").foregroundStyle(.tint)
                VStack(alignment: .leading) {
                    Text(title).fontWeight(.medium).foregroundStyle(.primary)
                    Muted(detail)
                }
            }
        }
    }

    private func create() async {
        busy = true
        defer { busy = false }
        do {
            let created: CreatedID = try await app.api.post("/api/groups", body: NewGroupBody(name: name.trimmingCharacters(in: .whitespaces), kind: kind))
            onCreated(created.id)
        } catch {
            self.error = errorMessage(error)
        }
    }
}

/// Join by code or invite link. Looks the invite up first so people see what they're joining.
struct JoinGroupSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let initialCode: String
    let onJoined: (Int) -> Void
    @State private var code = ""
    @State private var preview: InvitePreview?
    @State private var busy = false
    @State private var error: String?

    init(initialCode: String, onJoined: @escaping (Int) -> Void) {
        self.initialCode = initialCode
        self.onJoined = onJoined
        _code = State(initialValue: initialCode)
    }

    private var normalized: String {
        (code.split(separator: "/").last.map(String.init) ?? code).trimmingCharacters(in: .whitespaces)
    }

    var body: some View {
        NavigationStack {
            Form {
                if let p = preview {
                    Section {
                        Text(p.group.name).font(.headline)
                        Muted("\(p.group.kind == "care" ? "Care group" : "Peer group") · \(p.group.memberCount) member\(p.group.memberCount == 1 ? "" : "s") · invited by \(p.invitedBy)")
                        Muted(p.alreadyMember ? "You're already in this group."
                              : "When you join, the group sees a simple summary of how you're doing. You choose exactly what to share in the group's settings.")
                    }
                } else {
                    TextField("Invite code or link", text: $code, prompt: Text("ABCD-EFGH"))
                        .textInputAutocapitalization(.characters).autocorrectionDisabled()
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("Join a group")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Not now") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(preview == nil ? "Look up" : preview!.alreadyMember ? "Open group" : "Join") {
                        Task { preview == nil ? await lookUp() : await join() }
                    }
                    .disabled(busy || normalized.isEmpty)
                }
            }
            .task { if !initialCode.isEmpty { await lookUp() } }
        }
        .presentationDetents([.medium])
    }

    private func lookUp() async {
        busy = true
        error = nil
        defer { busy = false }
        do {
            preview = try await app.api.get("/api/invites/\(normalized)")
        } catch {
            preview = nil
            self.error = errorMessage(error)
        }
    }

    private func join() async {
        guard let p = preview else { return }
        busy = true
        defer { busy = false }
        do {
            let accepted: AcceptedInvite = try await app.api.post("/api/invites/\(p.code)/accept")
            onJoined(accepted.groupId)
        } catch {
            self.error = errorMessage(error)
        }
    }
}
