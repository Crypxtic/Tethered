import SwiftUI

/// Notifications (what needs you) and the full history of what happened, grouped by day.
struct ActivityView: View {
    @Binding var unread: Int
    @State private var pane = 0

    var body: some View {
        VStack(spacing: 0) {
            Picker("", selection: $pane) {
                Text("Notifications").tag(0)
                Text("History").tag(1)
            }
            .pickerStyle(.segmented)
            .padding()
            if pane == 0 { NotificationsPane(unread: $unread) } else { HistoryPane() }
        }
        .navigationTitle("Activity")
    }
}

private struct NotificationsPane: View {
    @Environment(AppModel.self) private var app
    @Binding var unread: Int
    @State private var data: NotificationsResponse?
    @State private var error: String?

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            if let d = data {
                if d.unread > 0 {
                    HStack { Spacer(); Button("Mark all read") { Task { await markRead(nil) } } }
                }
                if d.items.isEmpty {
                    Muted("Nothing yet. Nudges, new members and changes in how people are doing show up here.")
                }
                ForEach(d.items) { n in
                    Button {
                        Task {
                            if n.readAt == nil { await markRead([n.id]) }
                            app.open(link: n.link)
                        }
                    } label: {
                        HStack(alignment: .top, spacing: 10) {
                            Dot(color: n.readAt == nil ? .accentColor : .clear, size: 8).padding(.top, 6)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(n.title).fontWeight(n.readAt == nil ? .semibold : .regular).foregroundStyle(.primary)
                                if let body = n.body { Text(body).font(.callout).foregroundStyle(.primary) }
                                Muted(DateText.ago(n.createdAt))
                            }
                        }
                    }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .refreshable { await load() }
        .task { await load() }
    }

    private func load() async {
        do {
            let r: NotificationsResponse = try await app.api.get("/api/notifications", query: ["limit": "100"])
            data = r
            unread = r.unread
            error = nil
        } catch {
            self.error = errorMessage(error)
        }
    }

    private func markRead(_ ids: [Int]?) async {
        do {
            let _: OK = try await app.api.post("/api/notifications/read", body: ReadBody(ids: ids))
            await load()
        } catch {
            self.error = errorMessage(error)
        }
    }
}

private struct HistoryPane: View {
    @Environment(AppModel.self) private var app
    @State private var filter = "all"
    @State private var history: [ActivityItem]?
    @State private var error: String?
    @State private var loadingMore = false
    @State private var exhausted = false
    @State private var expanded: Set<String> = []

    private static let filters = [("all", "All"), ("status", "How I was"), ("nudges", "Nudges"), ("groups", "Groups"), ("views", "Who looked")]

    var body: some View {
        VStack(spacing: 0) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(Self.filters, id: \.0) { item in
                        Button(item.1) { filter = item.0 }
                            .buttonStyle(.bordered)
                            .tint(filter == item.0 ? .accentColor : .secondary)
                    }
                }
                .padding(.horizontal)
            }
            List {
                if let error { ErrorBanner(message: error) }
                if let list = history {
                    if list.isEmpty { Muted("Nothing here yet.") }
                    ForEach(days(list), id: \.0) { group in
                        let (day, items) = group
                        Section(day.map(DateText.dayLabel) ?? "Earlier") {
                            ForEach(items) { a in
                                HistoryRow(item: a, expanded: expanded.contains(a.id)) {
                                    if expanded.contains(a.id) { expanded.remove(a.id) } else { expanded.insert(a.id) }
                                }
                            }
                        }
                    }
                    if !exhausted && !list.isEmpty {
                        Button(loadingMore ? "Loading…" : "Show older") { Task { await load(more: true) } }
                            .disabled(loadingMore).frame(maxWidth: .infinity)
                    }
                } else {
                    ProgressView().frame(maxWidth: .infinity)
                }
            }
            .refreshable { await load() }
        }
        .task(id: filter) { await load() }
    }

    /// Items grouped by the local day they happened, newest first.
    private func days(_ list: [ActivityItem]) -> [(Date?, [ActivityItem])] {
        var order: [Date?] = []
        var groups: [Date?: [ActivityItem]] = [:]
        for a in list {
            let d = DateText.localDay(a.at)
            if groups[d] == nil { order.append(d) }
            groups[d, default: []].append(a)
        }
        return order.map { ($0, groups[$0] ?? []) }
    }

    private func load(more: Bool = false) async {
        if more { loadingMore = true }
        defer { loadingMore = false }
        var query = ["kind": filter, "limit": "100"]
        if more, let last = history?.last?.at { query["before"] = last }
        do {
            let page: [ActivityItem] = try await app.api.get("/api/activity", query: query)
            if more {
                let known = Set((history ?? []).map(\.id))
                history = (history ?? []) + page.filter { !known.contains($0.id) }
            } else {
                history = page
            }
            exhausted = page.count < 100
            error = nil
        } catch {
            self.error = errorMessage(error)
        }
    }
}

private struct HistoryRow: View {
    @Environment(AppModel.self) private var app
    let item: ActivityItem
    let expanded: Bool
    let onToggle: () -> Void

    var body: some View {
        let a = item
        Button {
            if a.detail != nil { onToggle() } else if let gid = a.groupId, a.kind != "group_left" { app.openGroup(gid) }
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    if let d = a.detail { Dot(color: StateStyle.color(d.state), size: 10) }
                    Text(a.summary).foregroundStyle(.primary)
                    Spacer()
                    Muted(DateText.time(a.at))
                }
                if let g = a.group { Muted(g) }
                if let d = a.detail {
                    if !expanded {
                        Muted("Why?")
                    } else {
                        VStack(alignment: .leading, spacing: 4) {
                            if let prev = d.previous { Muted("Before: \(StateStyle.label(prev))") }
                            if let day = d.day.flatMap(DateText.day) { Muted("Based on \(DateText.dayLabel(day))") }
                            if (d.notes ?? []).isEmpty { Muted("Nothing stood out compared with your usual.") }
                            ForEach(d.notes ?? [], id: \.self) { Text("• \($0)").font(.callout).foregroundStyle(.primary) }
                            let base = BaselineMetric.allCases.compactMap { m in
                                m.entry(in: d.baseline)?.value.map { "\(m.label) \(m.format($0))" }
                            }
                            if !base.isEmpty { Muted("Your usual then: \(base.joined(separator: " · "))") }
                        }
                    }
                }
            }
        }
    }
}
