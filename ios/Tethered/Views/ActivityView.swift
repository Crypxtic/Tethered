import SwiftUI

/// Notifications plus the personal activity log: status changes, nudges, group events and who looked.
struct ActivityView: View {
    @Binding var unread: Int
    @Environment(AppModel.self) private var app
    @State private var notifications: [AppNotification] = []
    @State private var items: [ActivityItem] = []
    @State private var filter = "all"
    @State private var error: String?

    private let filters = [("all", "All"), ("status", "Status"), ("nudges", "Nudges"), ("groups", "Groups"), ("views", "Who looked")]

    var body: some View {
        List {
            if let error {
                Section { ErrorBanner(message: error) }
            }
            if !notifications.isEmpty {
                Section {
                    ForEach(notifications) { n in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                if n.readAt == nil { Circle().fill(.blue).frame(width: 8, height: 8) }
                                Text(n.title).font(.subheadline.weight(n.readAt == nil ? .semibold : .regular))
                            }
                            if let body = n.body { Text(body).font(.caption).foregroundStyle(.secondary) }
                            Text(DateText.ago(n.createdAt)).font(.caption2).foregroundStyle(.tertiary)
                        }
                    }
                } header: {
                    HStack {
                        Text("Notifications")
                        Spacer()
                        if unread > 0 {
                            Button("Mark all read") { Task { await markAllRead() } }.font(.caption)
                        }
                    }
                }
            }

            Section {
                Picker("Show", selection: $filter) {
                    ForEach(filters, id: \.0) { Text($0.1).tag($0.0) }
                }
                .pickerStyle(.menu)
                ForEach(items) { item in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.summary).font(.subheadline)
                        HStack(spacing: 6) {
                            Text(DateText.ago(item.at))
                            if let g = item.group { Text("· \(g)") }
                        }
                        .font(.caption2).foregroundStyle(.secondary)
                    }
                }
                if items.isEmpty {
                    Text("Nothing here yet.").foregroundStyle(.secondary)
                }
            } header: {
                Text("History")
            }
        }
        .navigationTitle("Activity")
        .refreshable { await load() }
        .task(id: filter) { await load() }
    }

    private func load() async {
        do {
            async let n: NotificationsResponse = app.api.get("/api/notifications")
            async let a: [ActivityItem] = app.api.get("/api/activity", query: ["kind": filter])
            let (nr, ar) = try await (n, a)
            notifications = nr.items
            unread = nr.unread
            items = ar
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func markAllRead() async {
        do {
            let _: Empty = try await app.api.post("/api/notifications/read", body: ReadBody(ids: nil))
            await load()
        } catch { self.error = error.localizedDescription }
    }
}
