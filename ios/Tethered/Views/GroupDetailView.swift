import SwiftUI
import UIKit

struct GroupDetailView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let groupID: Int

    private enum Pane: Hashable { case people, chat }
    private struct NudgeTarget: Identifiable { let member: MemberCard; let kind: String; var id: String { "\(member.userId)-\(kind)" } }

    @State private var detail: GroupDetail?
    @State private var error: String?
    @State private var notice: String?
    @State private var pane = Pane.people
    @State private var showInvite = false
    @State private var showSharing = false
    @State private var confirmLeave = false
    @State private var nudge: NudgeTarget?

    var body: some View {
        VStack(spacing: 0) {
            Picker("", selection: $pane) {
                Text("People").tag(Pane.people)
                Text("Chat").tag(Pane.chat)
            }
            .pickerStyle(.segmented)
            .padding()
            if let error { ErrorBanner(message: error).padding(.horizontal) }
            if let notice { NoticeBanner(message: notice).padding(.horizontal) }
            switch pane {
            case .people: people
            case .chat: ChatPane(groupID: groupID)
            }
        }
        .navigationTitle(detail?.group.name ?? "Group")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                if detail?.me.canInvite == true {
                    Button { showInvite = true } label: { Label("Invite", systemImage: "person.badge.plus") }
                }
                Button { showSharing = true } label: { Label("What I share", systemImage: "slider.horizontal.3") }
                Menu {
                    Button("Leave group", role: .destructive) { confirmLeave = true }
                } label: { Label("More", systemImage: "ellipsis.circle") }
            }
        }
        .task { await load() }
        .sheet(isPresented: $showInvite) { InviteSheet(groupID: groupID, groupName: detail?.group.name ?? "") }
        .sheet(isPresented: $showSharing, onDismiss: { Task { await load() } }) { SharingSheet(groupID: groupID) }
        .sheet(item: $nudge) { target in
            NudgeSheet(groupID: groupID, member: target.member, kind: target.kind) {
                nudge = nil
                notice = "Nudge sent to \(target.member.name.firstWord)"
                Task { await load() }
            }
        }
        .confirmationDialog("Leave \(detail?.group.name ?? "this group")?", isPresented: $confirmLeave, titleVisibility: .visible) {
            Button("Leave", role: .destructive) { Task { await leave() } }
        } message: {
            Text("You'll stop sharing with this group and stop seeing how the others are doing. If you're the last one, the group is removed.")
        }
    }

    private var people: some View {
        List {
            if let d = detail {
                Muted(d.group.kind == "care" ? "A care group: everyone here looks out for the person it's about."
                      : "A peer group: everyone looks out for everyone.")
                ForEach(d.members) { m in
                    MemberCardView(member: m) { kind in nudge = NudgeTarget(member: m, kind: kind) }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .refreshable { await load() }
    }

    private func load() async {
        do {
            detail = try await app.api.get("/api/groups/\(groupID)")
            error = nil
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func leave() async {
        do {
            let _: OK = try await app.api.delete("/api/groups/\(groupID)/members/me")
            dismiss()
        } catch {
            self.error = errorMessage(error)
        }
    }
}

private struct MemberCardView: View {
    let member: MemberCard
    let onNudge: (String) -> Void

    var body: some View {
        let m = member
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Dot(color: StateStyle.color(m.overall?.state), size: 12)
                Text(m.isSelf ? "\(m.name) (you)" : m.name).fontWeight(.semibold)
                Spacer()
                if m.role == "focus" { Pill(text: "Focus") }
            }
            if m.paused == true {
                Muted("Sharing is paused for now.")
            } else if !m.hasBand {
                Muted("No band linked, so there's nothing to show. They can still look out for others.")
            } else if !m.tracked {
                Muted("Not shared with this group.")
            } else {
                if let o = m.overall { Text(o.text) }
                if let p = m.presence { Text("\(p.emoji ?? "🟢")  \(p.label)\(p.detail.map { " · \($0)" } ?? "")") }
                if let b = m.bedtime {
                    Muted("🌙 Usual bedtime \(DateText.clock(b.usualTime))\(b.inWindow == true ? " · around now" : b.past == true ? " · past it" : "")")
                }
                ForEach(m.signals ?? [], id: \.self) { s in
                    Label(s.text, systemImage: StateStyle.categoryIcon(s.category)).font(.callout)
                        .foregroundStyle((s.severity ?? 1) >= 2 ? Color.warn : .primary)
                }
                if let synced = m.lastSynced {
                    Muted("Band synced \(DateText.ago(synced))\(m.stale == true ? " · may be out of date" : "")")
                }
            }
            if !m.isSelf {
                if let at = m.lastNudgeAt { Muted("You last nudged \(DateText.ago(at))") }
                HStack {
                    Button("Nudge") { onNudge("general") }.buttonStyle(.bordered)
                    if let bn = m.bedtimeNudge {
                        if bn.available {
                            Button("Bedtime nudge") { onNudge("bedtime") }.buttonStyle(.bordered)
                        } else if let reason = bn.reason {
                            Muted(reason)
                        }
                    }
                }
            }
        }
        .padding(.vertical, 4)
    }
}

private struct NudgeSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let groupID: Int
    let member: MemberCard
    let kind: String
    let onSent: () -> Void
    @State private var text = ""
    @State private var busy = false
    @State private var error: String?

    private var ideas: [String] { kind == "bedtime" ? (member.bedtimeNudge?.ideas ?? []) : (member.nudgeIdeas ?? []) }

    var body: some View {
        let first = member.name.firstWord
        NavigationStack {
            Form {
                if !ideas.isEmpty {
                    Section("Ideas") {
                        ForEach(ideas, id: \.self) { idea in Button(idea) { text = idea } }
                    }
                }
                Section {
                    TextField("Message", text: $text, axis: .vertical).lineLimit(2...5)
                        .onChange(of: text) { text = String(text.prefix(280)) }
                } footer: {
                    Text("\(first) gets a notification, and it shows in the group chat.")
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle(kind == "bedtime" ? "Bedtime nudge for \(first)" : "Nudge \(first)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Send") { Task { await send() } }
                        .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || busy)
                }
            }
            .onAppear { if text.isEmpty { text = ideas.first ?? "" } }
        }
        .presentationDetents([.medium, .large])
    }

    private func send() async {
        busy = true
        defer { busy = false }
        do {
            let _: CreatedID = try await app.api.post("/api/groups/\(groupID)/nudges",
                body: NudgeBody(toUser: member.userId, body: text.trimmingCharacters(in: .whitespacesAndNewlines), kind: kind))
            onSent()
        } catch {
            self.error = errorMessage(error)
        }
    }
}

/// Group chat: polls for new messages every 4 seconds while open.
private struct ChatPane: View {
    @Environment(AppModel.self) private var app
    let groupID: Int
    @State private var messages: [GroupMessage] = []
    @State private var draft = ""
    @State private var error: String?

    var body: some View {
        VStack(spacing: 0) {
            if let error { ErrorBanner(message: error).padding(.horizontal) }
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(spacing: 8) {
                        if messages.isEmpty { Muted("No messages yet. Say hi!").padding() }
                        ForEach(messages) { MessageRow(message: $0, myID: app.me?.id).id($0.id) }
                    }
                    .padding(.horizontal, 12)
                }
                .onChange(of: messages.last?.id) { _, last in
                    if let last { withAnimation { proxy.scrollTo(last, anchor: .bottom) } }
                }
            }
            Divider()
            HStack {
                TextField("Message", text: $draft, axis: .vertical).lineLimit(1...4).textFieldStyle(.roundedBorder)
                    .onChange(of: draft) { draft = String(draft.prefix(2000)) }
                Button { Task { await send() } } label: { Image(systemName: "paperplane.fill") }
                    .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
            .padding(8)
        }
        .task {
            while !Task.isCancelled {
                await poll()
                try? await Task.sleep(for: .seconds(4))
            }
        }
    }

    private func poll() async {
        do {
            let after = messages.last?.id ?? 0
            let fresh: [GroupMessage] = try await app.api.get("/api/groups/\(groupID)/messages", query: ["after": "\(after)"])
            let known = Set(messages.map(\.id))
            messages += fresh.filter { !known.contains($0.id) }
            error = nil
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func send() async {
        let body = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        draft = ""
        do {
            let _: CreatedID = try await app.api.post("/api/groups/\(groupID)/messages", body: MessageBody(body: body))
            await poll()
        } catch {
            draft = body
            self.error = errorMessage(error)
        }
    }
}

private struct MessageRow: View {
    let message: GroupMessage
    let myID: Int?

    var body: some View {
        let msg = message
        if msg.kind == "system" {
            Muted("\(msg.body ?? "") · \(DateText.time(msg.at))").frame(maxWidth: .infinity)
        } else {
            let mine = msg.fromUser == myID
            let who = mine ? "You" : (msg.fromName ?? "Someone")
            let header = msg.kind == "nudge"
                ? "\(who) nudged \(msg.toUser == myID ? "you" : (msg.toName ?? "someone"))\(msg.nudgeType == "bedtime" ? " 🌙" : " 👋")"
                : who
            VStack(alignment: mine ? .trailing : .leading, spacing: 3) {
                Muted("\(header) · \(DateText.time(msg.at))")
                Text(msg.body ?? "(private nudge)")
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(mine ? Color.accentColor.opacity(0.2) : msg.kind == "nudge" ? Color.purple.opacity(0.15) : Color.secondary.opacity(0.15),
                                in: RoundedRectangle(cornerRadius: 14))
                    .frame(maxWidth: 300, alignment: mine ? .trailing : .leading)
            }
            .frame(maxWidth: .infinity, alignment: mine ? .trailing : .leading)
        }
    }
}

/// Invite people: reuse a live invite or make one, then copy or share its link.
private struct InviteSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let groupID: Int
    let groupName: String
    @State private var invites: [Invite]?
    @State private var error: String?
    @State private var copied: String?

    var body: some View {
        NavigationStack {
            List {
                Muted("Send this link. It opens Tethered (or asks them to install it) and lets them join after signing in.")
                if let error { Text(error).foregroundStyle(.red) }
                if invites == nil && error == nil { ProgressView().frame(maxWidth: .infinity) }
                ForEach(invites ?? []) { inv in
                    Section {
                        Text(inv.code).font(.title2.bold().monospaced())
                        Muted(inv.url)
                        Muted("Expires \(DateText.ago(inv.expiresAt))\(inv.maxUses.map { " · used \(inv.uses ?? 0) of \($0)" } ?? "")")
                        ShareLink(item: URL(string: inv.url) ?? URL(string: "https://example.com")!,
                                  message: Text("Join my group \"\(groupName)\" on Tethered: \(inv.url) (code \(inv.code))")) {
                            Label("Share", systemImage: "square.and.arrow.up")
                        }
                        Button {
                            UIPasteboard.general.string = inv.url
                            copied = inv.code
                        } label: {
                            Label(copied == inv.code ? "Link copied" : "Copy link", systemImage: "doc.on.doc")
                        }
                        Button("Revoke", role: .destructive) { Task { await revoke(inv) } }
                    }
                }
                Button("Make a new invite") { Task { await create() } }
            }
            .navigationTitle("Invite to \(groupName)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .task { await load() }
        }
    }

    private func load() async {
        do {
            var list: [Invite] = try await app.api.get("/api/groups/\(groupID)/invites")
            if list.isEmpty { list = [try await app.api.post("/api/groups/\(groupID)/invites")] }
            invites = list
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func create() async {
        do {
            let inv: Invite = try await app.api.post("/api/groups/\(groupID)/invites")
            invites = [inv] + (invites ?? [])
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func revoke(_ inv: Invite) async {
        do {
            let _: OK = try await app.api.delete("/api/groups/\(groupID)/invites/\(inv.code)")
            invites?.removeAll { $0.code == inv.code }
        } catch {
            self.error = errorMessage(error)
        }
    }
}

/// What I share with this group, plus pausing all sharing for a day.
private struct SharingSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let groupID: Int
    @State private var sharing: Sharing?
    @State private var error: String?

    private static let categories = [("overall", "How I'm doing overall"), ("presence", "Whether I'm up, active or asleep"),
                                     ("sleep", "Sleep"), ("recovery", "Recovery"), ("activity", "Activity"), ("stress", "Stress")]
    private static let levels = [("off", "Off"), ("summary", "Summary"), ("trend", "More detail")]

    var body: some View {
        NavigationStack {
            Form {
                Muted("Summary shows a few gentle words. More detail adds which way things are heading. Your raw numbers are never shared.")
                if let error { Text(error).foregroundStyle(.red) }
                if let s = sharing {
                    if s.tracked == false {
                        Muted("Others in this group don't see your status right now (in a care group, only the person it's about is shown).")
                    }
                    ForEach(Self.categories, id: \.0) { item in
                        let (cat, label) = item
                        Section(label) {
                            Picker(label, selection: Binding(get: { s.levels[cat] ?? "off" }, set: { set(cat, $0) })) {
                                ForEach(Self.levels, id: \.0) { Text($0.1).tag($0.0) }
                            }
                            .pickerStyle(.segmented)
                        }
                    }
                    Section {
                        if let until = s.pausedUntil {
                            Text("Sharing is paused with all your groups until \(DateText.dateTime(until)).")
                            Button("Resume sharing") { Task { await pause(0) } }
                        } else {
                            Muted("Need some space? Pause stops sharing anything with all your groups for 24 hours.")
                            Button("Pause sharing for 24 hours") { Task { await pause(24) } }
                        }
                    }
                } else if error == nil {
                    ProgressView()
                }
            }
            .navigationTitle("What I share here")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
            .task {
                do { sharing = try await app.api.get("/api/groups/\(groupID)/sharing") } catch { self.error = errorMessage(error) }
            }
        }
    }

    private func set(_ cat: String, _ level: String) {
        guard let before = sharing else { return }
        sharing?.levels[cat] = level
        Task {
            do {
                let saved: Sharing = try await app.api.put("/api/groups/\(groupID)/sharing", body: SharingUpdate(levels: [cat: level]))
                sharing?.levels = saved.levels
            } catch {
                sharing = before
                self.error = errorMessage(error)
            }
        }
    }

    private func pause(_ hours: Double) async {
        do {
            let r: PauseResponse = try await app.api.post("/me/pause", body: PauseBody(hours: hours))
            sharing?.pausedUntil = r.pausedUntil
        } catch {
            self.error = errorMessage(error)
        }
    }
}
