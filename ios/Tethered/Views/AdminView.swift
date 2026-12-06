import SwiftUI

/// Admins only: link people's Sensor Bio bands through the organization API key.
/// The admin matches an account here to an org member there, because anyone can sign up with any email.
struct AdminView: View {
    @Environment(AppModel.self) private var app
    @State private var requests: LinkRequests?
    @State private var members: [OrgUser] = []
    @State private var query = ""
    @State private var choice: [Int: String] = [:]     // account id → org member id
    @State private var error: String?
    @State private var orgError: String?
    @State private var notice: String?
    @State private var unlinkTarget: LinkRequests.Linked?

    var body: some View {
        List {
            Section {
                Text("Link people's Sensor Bio bands using the organization API key. Check the person and the band match: anyone can sign up with any email.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            if let error { Section { ErrorBanner(message: error) } }
            if let notice { Section { Label(notice, systemImage: "checkmark.circle.fill").foregroundStyle(.green) } }

            Section("Waiting to be linked (\(requests?.requests.count ?? 0))") {
                if let reqs = requests?.requests, !reqs.isEmpty {
                    ForEach(reqs) { r in
                        VStack(alignment: .leading, spacing: 6) {
                            Text(r.name).font(.headline)
                            Text("\(r.email ?? "") · asked \(DateText.ago(r.requestedAt))").font(.caption).foregroundStyle(.secondary)
                            Picker("Their band", selection: binding(for: r)) {
                                Text("Choose their band…").tag("")
                                ForEach(freeMembers) { m in
                                    Text("\(m.name ?? "Unnamed") · \(m.email ?? m.id)").tag(m.id)
                                }
                            }
                            Button("Link") { Task { await link(r) } }
                                .buttonStyle(.borderedProminent)
                                .disabled((choice[r.userId] ?? "").isEmpty)
                        }
                        .padding(.vertical, 4)
                    }
                } else {
                    Text("No requests right now. People ask from Band → Link through your organization.")
                        .foregroundStyle(.secondary)
                }
            }

            Section("Organization members") {
                HStack {
                    TextField("Search name or email", text: $query)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .onSubmit { Task { await loadOrg() } }
                    Button("Search") { Task { await loadOrg() } }
                }
                if let orgError {
                    Text(orgError).foregroundStyle(.red)
                } else if members.isEmpty {
                    Text("No members found.").foregroundStyle(.secondary)
                }
                ForEach(members) { m in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(m.name ?? "–")
                        Text(m.email ?? "–").font(.caption).foregroundStyle(.secondary)
                        Text(m.linkedTo.map { "Linked to \($0.name)" } ?? "Not linked")
                            .font(.caption2).foregroundStyle(m.linkedTo == nil ? .secondary : .primary)
                    }
                }
            }

            Section("Linked through the organization (\(requests?.linked.count ?? 0))") {
                if let linked = requests?.linked, !linked.isEmpty {
                    ForEach(linked) { l in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(l.name).font(.headline)
                                if let email = l.email { Text(email).font(.caption).foregroundStyle(.secondary) }
                                Text("\(l.externalId ?? "") · \(DateText.ago(l.linkedAt))").font(.caption2).foregroundStyle(.tertiary)
                            }
                            Spacer()
                            Button("Unlink", role: .destructive) { unlinkTarget = l }.buttonStyle(.borderless)
                        }
                    }
                } else {
                    Text("Nobody yet.").foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle("Organization bands")
        .refreshable { await loadAll() }
        .task { await loadAll() }
        .confirmationDialog("Unlink \(unlinkTarget?.name ?? "")'s band?", isPresented: Binding(
            get: { unlinkTarget != nil }, set: { if !$0 { unlinkTarget = nil } }), titleVisibility: .visible) {
            Button("Unlink", role: .destructive) {
                if let l = unlinkTarget { Task { await unlink(l) } }
            }
        }
    }

    private var freeMembers: [OrgUser] { members.filter { $0.linkedTo == nil } }

    /// Preselects the org member whose email matches the request, like the website did.
    private func binding(for r: LinkRequests.Request) -> Binding<String> {
        Binding(
            get: {
                if let c = choice[r.userId] { return c }
                return freeMembers.first { $0.email?.lowercased() == r.email?.lowercased() && r.email != nil }?.id ?? ""
            },
            set: { choice[r.userId] = $0 })
    }

    private func loadAll() async {
        await loadOrg()
        await loadRequests()
    }

    private func loadOrg() async {
        do {
            let q = query.trimmingCharacters(in: .whitespaces)
            let r: OrgUsers = try await app.api.get("/api/admin/org-users", query: q.isEmpty ? [:] : ["q": q])
            members = r.users
            orgError = nil
        } catch {
            members = []
            orgError = error.localizedDescription
        }
    }

    private func loadRequests() async {
        do {
            requests = try await app.api.get("/api/admin/link-requests")
            error = nil
            for r in requests?.requests ?? [] where choice[r.userId] == nil {
                if let match = freeMembers.first(where: { $0.email != nil && $0.email?.lowercased() == r.email?.lowercased() }) {
                    choice[r.userId] = match.id
                }
            }
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func link(_ r: LinkRequests.Request) async {
        guard let ext = choice[r.userId], !ext.isEmpty else { return }
        do {
            let _: OK = try await app.api.post("/api/admin/links", body: AdminLinkBody(userId: r.userId, externalId: ext))
            notice = "Band linked for \(r.name)"
            choice[r.userId] = nil
            await loadAll()
        } catch { self.error = error.localizedDescription }
    }

    private func unlink(_ l: LinkRequests.Linked) async {
        do {
            let _: OK = try await app.api.delete("/api/admin/links/\(l.userId)")
            notice = "Unlinked \(l.name)"
            await loadAll()
        } catch { self.error = error.localizedDescription }
    }
}
