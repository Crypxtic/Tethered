import SwiftUI

/// Notifications plus your history: every status update, nudge and group event, and who looked.
/// Only you can see this.
struct ActivityView: View {
    @Binding var unread: Int
    @Environment(AppModel.self) private var app
    @State private var notifications: [AppNotification] = []
    @State private var items: [ActivityItem] = []
    @State private var filter = "all"
    @State private var error: String?

    private let filters = [("all", "Everything"), ("status", "Status updates"), ("nudges", "Nudges"),
                           ("groups", "Groups"), ("views", "Who looked")]

    var body: some View {
        List {
            if let error {
                Section { ErrorBanner(message: error) }
            }
            if !notifications.isEmpty {
                Section {
                    ForEach(notifications) { n in
                        Button { Task { await open(n) } } label: { NotificationRow(n: n) }
                            .buttonStyle(.plain)
                    }
                } header: {
                    HStack {
                        Text("Notifications")
                        Spacer()
                        if unread > 0 {
                            Button("Mark all read") { Task { await markRead(nil) } }.font(.caption)
                        }
                    }
                }
            }

            Section {
                Picker("Show", selection: $filter) {
                    ForEach(filters, id: \.0) { Text($0.1).tag($0.0) }
                }
                .pickerStyle(.menu)
            } footer: {
                Text("Every status update, nudge and group event, so you can look back. Only you can see this.")
            }

            if items.isEmpty {
                Section {
                    Text("Nothing here yet. Status changes, nudges and group activity will show up as they happen.")
                        .foregroundStyle(.secondary)
                }
            }
            ForEach(days, id: \.key) { day in
                Section(day.label) {
                    ForEach(day.items) { item in
                        HistoryRow(item: item)
                    }
                }
            }
        }
        .navigationTitle("Activity")
        .refreshable { await load() }
        .task(id: filter) { await load() }
    }

    private var days: [(key: String, label: String, items: [ActivityItem])] {
        var out: [(key: String, label: String, items: [ActivityItem])] = []
        for item in items {
            let date = DateText.date(item.at)
            let key = date.map(DateText.dayString) ?? String(item.at.prefix(10))
            if out.last?.key == key {
                out[out.count - 1].items.append(item)
            } else {
                let label: String
                if let date {
                    label = Calendar.current.isDateInToday(date) ? "Today"
                        : Calendar.current.isDateInYesterday(date) ? "Yesterday"
                        : date.formatted(date: .complete, time: .omitted)
                } else { label = key }
                out.append((key, label, [item]))
            }
        }
        return out
    }

    private func load() async {
        do {
            async let n: NotificationsResponse = app.api.get("/api/notifications")
            async let a: [ActivityItem] = app.api.get("/api/activity", query: ["kind": filter, "limit": "200"])
            let (nr, ar) = try await (n, a)
            notifications = nr.items
            unread = nr.unread
            items = ar
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func open(_ n: AppNotification) async {
        if n.readAt == nil { await markRead([n.id]) }
        app.open(link: n.link)
    }

    private func markRead(_ ids: [Int]?) async {
        do {
            let _: Empty = try await app.api.post("/api/notifications/read", body: ReadBody(ids: ids))
            await load()
        } catch { self.error = error.localizedDescription }
    }
}

private struct NotificationRow: View {
    let n: AppNotification

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Circle().fill(n.readAt == nil ? Color.blue : Color.clear).frame(width: 8, height: 8).padding(.top, 6)
            VStack(alignment: .leading, spacing: 2) {
                Text(n.title).font(.subheadline.weight(n.readAt == nil ? .semibold : .regular))
                if let body = n.body { Text(body).font(.caption).foregroundStyle(.secondary) }
                Text(DateText.ago(n.createdAt)).font(.caption2).foregroundStyle(.tertiary)
            }
            Spacer()
            if n.link != nil { Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary) }
        }
        .contentShape(Rectangle())
    }
}

private struct HistoryRow: View {
    let item: ActivityItem
    @Environment(AppModel.self) private var app

    private static let icons: [String: String] = [
        "status": "circle.lefthalf.filled", "member_status": "circle.righthalf.filled",
        "nudge_sent": "arrow.up.right", "nudge_received": "arrow.down.left", "group_created": "plus.circle",
        "group_joined": "arrow.right.circle", "member_joined": "person.badge.plus", "group_left": "arrow.left.circle",
        "invite_created": "envelope", "sharing_changed": "gearshape", "viewed": "eye", "band_linked": "applewatch",
        "mobility": "figure.arms.open",
    ]
    private static let stateLabel = ["steady": "Doing steady", "off": "A bit off", "rough": "Rough stretch"]

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: Self.icons[item.kind] ?? "circle.fill")
                    .foregroundStyle(.secondary).frame(width: 20)
                VStack(alignment: .leading, spacing: 2) {
                    if item.kind == "status" {
                        Text("Your status: \(Self.stateLabel[item.detail?.state ?? ""] ?? item.summary)").bold()
                    } else {
                        Text(item.summary)
                    }
                    HStack(spacing: 6) {
                        Text(DateText.time(item.at))
                        if let g = item.group {
                            if let gid = item.groupId {
                                Button("· \(g)") { app.openGroup(gid) }.buttonStyle(.borderless)
                            } else {
                                Text("· \(g)")
                            }
                        }
                    }
                    .font(.caption).foregroundStyle(.secondary)
                }
            }
            if item.kind == "status", let d = item.detail {
                DisclosureGroup("Why") {
                    VStack(alignment: .leading, spacing: 6) {
                        if let notes = d.notes, !notes.isEmpty {
                            ForEach(notes, id: \.self) { Text("• \($0)").font(.subheadline) }
                        } else {
                            Text("Nothing stood out compared with your usual.").font(.subheadline).foregroundStyle(.secondary)
                        }
                        if let prev = d.previous {
                            Text("Before this: \(Self.stateLabel[prev] ?? prev).").font(.caption).foregroundStyle(.secondary)
                        }
                        Text("Your usual at the time\(d.day.map { " (\($0))" } ?? "")").font(.caption.bold())
                        ForEach(BaselineMetric.allCases) { m in
                            let e = m.entry(in: d.baseline)
                            HStack(alignment: .firstTextBaseline) {
                                Text(m.label).font(.caption)
                                Spacer()
                                Text(m.format(e?.value)).font(.caption.monospacedDigit())
                            }
                            if let why = e?.why {
                                Text(why).font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .padding(.top, 4)
                }
                .font(.caption)
                .padding(.leading, 30)
            }
        }
        .padding(.vertical, 2)
    }
}
