import SwiftUI

/// For admins: people who asked to be linked through the organization, the organization's Sensor Bio
/// members, and who is linked to which band. An admin confirms which member a person is.
struct AdminView: View {
    @Environment(AppModel.self) private var app
    @State private var requests: LinkRequests?
    @State private var members: [OrgUser]?
    @State private var query = ""
    @State private var error: String?
    @State private var notice: String?
    @State private var linking: LinkRequests.Request?
    @State private var unlinkTarget: LinkRequests.Linked?

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            if let notice { NoticeBanner(message: notice) }
            Section("Waiting to be linked") {
                if let r = requests {
                    if r.requests.isEmpty { Muted("No requests right now.") }
                    ForEach(r.requests) { req in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(req.name).fontWeight(.medium)
                                Muted("\(req.email ?? "") · asked \(DateText.ago(req.requestedAt))")
                            }
                            Spacer()
                            Button("Link") { linking = req }.buttonStyle(.bordered)
                        }
                    }
                } else {
                    Muted("Loading…")
                }
            }
            Section("Linked through the organization") {
                if let r = requests, r.linked.isEmpty { Muted("Nobody yet.") }
                ForEach(requests?.linked ?? []) { l in
                    HStack {
                        VStack(alignment: .leading) {
                            Text(l.name).fontWeight(.medium)
                            Muted([l.email, l.externalId.map { "member \($0)" }, l.linkedAt.map { "linked \(DateText.ago($0))" },
                                   l.status == "needs_relink" ? "needs relinking" : nil].compactMap { $0 }.joined(separator: " · "))
                        }
                        Spacer()
                        Button("Unlink", role: .destructive) { unlinkTarget = l }.buttonStyle(.borderless)
                    }
                }
            }
            Section("Organization members") {
                TextField("Search by name or email", text: $query)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .submitLabel(.search)
                    .onSubmit { Task { await loadMembers() } }
                if let list = members {
                    if list.isEmpty { Muted("No members found.") }
                    ForEach(list) { m in
                        VStack(alignment: .leading) {
                            Text(m.name ?? m.email ?? m.id).fontWeight(.medium)
                            Muted([m.email, "id \(m.id)", m.linkedTo.map { "linked to \($0.name)" }].compactMap { $0 }.joined(separator: " · "))
                        }
                    }
                }
            }
        }
        .navigationTitle("Organization bands")
        .refreshable { await load() }
        .task { await load() }
        .sheet(item: $linking) { req in
            LinkMemberSheet(request: req, members: members ?? []) { member in
                linking = nil
                Task { await link(req, member) }
            }
        }
        .confirmationDialog("Unlink \(unlinkTarget?.name ?? "")?", isPresented: Binding(
            get: { unlinkTarget != nil }, set: { if !$0 { unlinkTarget = nil } }), titleVisibility: .visible) {
            Button("Unlink", role: .destructive) { if let l = unlinkTarget { Task { await unlink(l) } } }
        }
    }

    private func load() async {
        do {
            requests = try await app.api.get("/api/admin/link-requests")
            error = nil
        } catch {
            self.error = errorMessage(error)
        }
        await loadMembers()
    }

    private func loadMembers() async {
        do {
            let q = query.trimmingCharacters(in: .whitespaces)
            let r: OrgUsers = try await app.api.get("/api/admin/org-users", query: q.isEmpty ? [:] : ["q": q])
            members = r.users
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func link(_ req: LinkRequests.Request, _ member: OrgUser) async {
        do {
            let _: OK = try await app.api.post("/api/admin/links", body: AdminLinkBody(userId: req.userId, externalId: member.id))
            notice = "Linked \(req.name) to \(member.name ?? member.email ?? member.id)"
            await load()
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func unlink(_ l: LinkRequests.Linked) async {
        do {
            let _: OK = try await app.api.delete("/api/admin/links/\(l.userId)")
            notice = "Unlinked \(l.name)"
            await load()
        } catch {
            self.error = errorMessage(error)
        }
    }
}

/// Pick which organization member this person is. Members whose email matches are listed first.
private struct LinkMemberSheet: View {
    @Environment(\.dismiss) private var dismiss
    let request: LinkRequests.Request
    let members: [OrgUser]
    let onPick: (OrgUser) -> Void
    @State private var filter = ""
    @State private var confirm: OrgUser?

    private var sorted: [OrgUser] {
        let f = filter.trimmingCharacters(in: .whitespaces)
        let shown = members.filter { m in
            f.isEmpty || [m.name, m.email, m.id].compactMap { $0 }.contains { $0.localizedCaseInsensitiveContains(f) }
        }
        let email = request.email?.lowercased()
        let matches: (OrgUser) -> Bool = { email != nil && $0.email?.lowercased() == email }
        return shown.filter(matches) + shown.filter { !matches($0) }
    }

    var body: some View {
        NavigationStack {
            List {
                Muted("They signed up as \(request.email ?? "an unknown email"). Check before linking: they'll see this band's data.")
                ForEach(sorted.prefix(50)) { m in
                    let taken = m.linkedTo != nil && m.linkedTo?.userId != request.userId
                    HStack {
                        VStack(alignment: .leading) {
                            Text(m.name ?? m.email ?? m.id)
                            Muted(taken ? "already linked to \(m.linkedTo?.name ?? "someone")" : (m.email ?? "id \(m.id)"))
                        }
                        Spacer()
                        Button("Pick") { confirm = m }.disabled(taken)
                    }
                }
            }
            .searchable(text: $filter, prompt: "Filter")
            .navigationTitle("Which member is \(request.name)?")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
            .alert("Link \(request.name)?", isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } })) {
                Button("Link") { if let m = confirm { onPick(m) } }
                Button("Cancel", role: .cancel) { confirm = nil }
            } message: {
                if let m = confirm {
                    Text("\(request.name) (\(request.email ?? "no email")) will be linked to \(m.name ?? m.email ?? m.id)'s band.")
                }
            }
        }
    }
}
