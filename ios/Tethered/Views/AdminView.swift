import SwiftUI

// MARK: - Shapes of `/api/admin/*` (admins only)

struct AdminRequest: Decodable, Identifiable, Equatable {
    let userId: Int
    let email: String?
    let name: String?
    let requestedAt: String?
    var id: Int { userId }
}

struct AdminLinked: Decodable, Identifiable, Equatable {
    let userId: Int
    let name: String?
    let email: String?
    let externalId: String?
    let linkedAt: String?
    let status: String?
    var id: Int { userId }
}

struct AdminLinkRequests: Decodable {
    let requests: [AdminRequest]
    let linked: [AdminLinked]
}

struct AdminOrgUser: Decodable, Identifiable, Equatable {
    struct LinkedTo: Decodable, Equatable { let userId: Int?; let name: String? }
    let id: String
    let email: String?
    let name: String?
    let linkedTo: LinkedTo?
}

struct AdminOrgUsers: Decodable { let users: [AdminOrgUser] }

struct AdminAccount: Decodable, Identifiable, Equatable {
    let id: Int
    let name: String?
    let email: String?
    let provider: String?
    let authMode: String?
}

struct AdminLinkBody: Encodable { let userId: Int; let externalId: String }

/// The person on this server a band is being linked to.
struct AdminPerson: Identifiable, Equatable {
    let id: Int
    let name: String
    let email: String?
}

// MARK: - Screen

/// Lets an admin link a person's account to a member of the Sensor Bio organization.
/// The server decides who is an admin (`CARECIRCLE_ADMIN_EMAILS`); everything here is enforced there.
struct AdminView: View {
    @Environment(AppModel.self) private var app
    @State private var data: AdminLinkRequests?
    @State private var accounts: [AdminAccount] = []
    @State private var search = ""
    @State private var error: String?
    @State private var linking: AdminPerson?
    @State private var unlinkTarget: AdminLinked?
    @State private var loading = true

    var body: some View {
        List {
            if let error { Section { ErrorBanner(message: error) } }

            Section {
                if loading && data == nil {
                    ProgressView()
                } else if let requests = data?.requests, !requests.isEmpty {
                    ForEach(requests) { r in
                        Button { linking = AdminPerson(id: r.userId, name: r.name ?? r.email ?? "Person \(r.userId)", email: r.email) } label: {
                            personRow(name: r.name, email: r.email, trailing: "Link")
                        }
                    }
                } else {
                    Text("No one is waiting for a link.").foregroundStyle(.secondary)
                }
            } header: {
                Text("Waiting for approval")
            }

            Section {
                TextField("Search people by name or email", text: $search)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .onSubmit { Task { await loadAccounts() } }
                ForEach(accounts) { a in
                    Button { linking = AdminPerson(id: a.id, name: a.name ?? a.email ?? "Person \(a.id)", email: a.email) } label: {
                        personRow(name: a.name, email: a.email, trailing: a.provider == nil ? "Link" : "Relink")
                    }
                }
            } header: {
                Text("Link someone else")
            } footer: {
                Text("Search, then choose a person to match them to their Sensor Bio account.")
            }

            if let linked = data?.linked, !linked.isEmpty {
                Section("Linked through the organization") {
                    ForEach(linked) { l in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(l.name ?? l.email ?? "Person \(l.userId)")
                            Text(l.email ?? "").font(.footnote).foregroundStyle(.secondary)
                            Text("Sensor Bio id \(l.externalId ?? "?")").font(.caption2).foregroundStyle(.secondary)
                        }
                        .swipeActions {
                            Button("Unlink", role: .destructive) { unlinkTarget = l }
                        }
                    }
                }
            }
        }
        .navigationTitle("Admin")
        .task { await reload() }
        .refreshable { await reload() }
        .sheet(item: $linking) { person in
            NavigationStack { MemberPicker(person: person) { await reload() } }
        }
        .confirmationDialog("Unlink this band?", isPresented: Binding(get: { unlinkTarget != nil }, set: { if !$0 { unlinkTarget = nil } }),
                            titleVisibility: .visible, presenting: unlinkTarget) { target in
            Button("Unlink", role: .destructive) { Task { await unlink(target) } }
        } message: { target in
            Text("\(target.name ?? target.email ?? "This person") will need a new link to see their data.")
        }
    }

    private func personRow(name: String?, email: String?, trailing: String) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(name ?? email ?? "Unknown").foregroundStyle(.primary)
                if let email { Text(email).font(.footnote).foregroundStyle(.secondary) }
            }
            Spacer()
            Text(trailing).font(.subheadline.bold())
        }
    }

    private func reload() async {
        do {
            data = try await app.api.get("/api/admin/link-requests")
            error = nil
        } catch { self.error = error.localizedDescription }
        loading = false
        await loadAccounts()
    }

    private func loadAccounts() async {
        do { accounts = try await app.api.get("/api/admin/accounts", query: ["q": search]) }
        catch { self.error = error.localizedDescription }
    }

    private func unlink(_ l: AdminLinked) async {
        do {
            let _: OK = try await app.api.delete("/api/admin/links/\(l.userId)")
            await reload()
        } catch { self.error = error.localizedDescription }
    }
}

/// Search the Sensor Bio organization and pick the member this person is.
private struct MemberPicker: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let person: AdminPerson
    let done: () async -> Void

    @State private var query = ""
    @State private var members: [AdminOrgUser] = []
    @State private var error: String?
    @State private var busy = false
    @State private var confirm: AdminOrgUser?

    var body: some View {
        List {
            if let error { Section { ErrorBanner(message: error) } }
            Section {
                TextField("Search by name or email", text: $query)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .onSubmit { Task { await load() } }
            } footer: {
                Text("Linking \(person.name). Pick the Sensor Bio member that is really them.")
            }
            Section("Sensor Bio members") {
                ForEach(members) { m in
                    Button { confirm = m } label: {
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(m.name ?? m.email ?? m.id).foregroundStyle(.primary)
                                if let email = m.email { Text(email).font(.footnote).foregroundStyle(.secondary) }
                            }
                            Spacer()
                            if let taken = m.linkedTo {
                                Text("Linked to \(taken.name ?? "someone")").font(.caption).foregroundStyle(.orange)
                            }
                        }
                    }
                    .disabled(busy || (m.linkedTo != nil && m.linkedTo?.userId != person.id))
                }
            }
        }
        .navigationTitle("Choose a band")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        .task { await load() }
        .confirmationDialog("Link \(person.name)?", isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } }),
                            titleVisibility: .visible, presenting: confirm) { m in
            Button("Link to \(m.name ?? m.email ?? "this member")") { Task { await link(m) } }
        } message: { m in
            Text("\(person.name) will see \(m.name ?? "this member")'s sleep, heart and activity data.")
        }
    }

    private func load() async {
        do {
            let r: AdminOrgUsers = try await app.api.get("/api/admin/org-users", query: query.isEmpty ? [:] : ["q": query])
            members = r.users
            error = nil
        } catch { self.error = error.localizedDescription }
    }

    private func link(_ m: AdminOrgUser) async {
        busy = true
        defer { busy = false }
        do {
            let _: OK = try await app.api.post("/api/admin/links", body: AdminLinkBody(userId: person.id, externalId: m.id))
            await done()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
