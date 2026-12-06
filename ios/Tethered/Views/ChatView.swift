import SwiftUI

/// Group chat. The server has no WebSocket yet, so new messages are fetched every 4 seconds
/// (same as the website), asking only for ids after the newest one we have.
struct ChatView: View {
    let groupID: Int
    @Environment(AppModel.self) private var app
    @State private var messages: [GroupMessage] = []
    @State private var draft = ""
    @State private var error: String?

    var body: some View {
        VStack(spacing: 0) {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        ForEach(messages) { m in
                            MessageBubble(message: m, mine: m.fromUser == app.me?.id).id(m.id)
                        }
                    }
                    .padding()
                }
                .onChange(of: messages.last?.id) { _, last in
                    if let last { withAnimation { proxy.scrollTo(last, anchor: .bottom) } }
                }
            }
            if let error {
                Text(error).font(.caption).foregroundStyle(.red).padding(.horizontal)
            }
            HStack(alignment: .bottom) {
                TextField("Message", text: $draft, axis: .vertical)
                    .lineLimit(1...5)
                    .textFieldStyle(.roundedBorder)
                Button {
                    Task { await send() }
                } label: {
                    Image(systemName: "arrow.up.circle.fill").font(.title2)
                }
                .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .accessibilityLabel("Send")
            }
            .padding()
            .background(.bar)
        }
        .task { await poll() }
    }

    private func poll() async {
        while !Task.isCancelled {
            await fetchNew()
            try? await Task.sleep(for: .seconds(4))
        }
    }

    private func fetchNew() async {
        let after = messages.last?.id ?? 0
        do {
            let new: [GroupMessage] = try await app.api.get("/api/groups/\(groupID)/messages", query: ["after": "\(after)"])
            if !new.isEmpty { messages.append(contentsOf: new) }
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func send() async {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        do {
            let _: CreatedID = try await app.api.post("/api/groups/\(groupID)/messages", body: MessageBody(body: text))
            await fetchNew()
        } catch {
            draft = text
            self.error = error.localizedDescription
        }
    }
}

private struct MessageBubble: View {
    let message: GroupMessage
    let mine: Bool

    var body: some View {
        switch message.kind {
        case "system":
            Text(message.body ?? "")
                .font(.caption).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity)
        case "nudge":
            let who = mine ? "You" : (message.fromName ?? "Someone")
            let to = message.toName ?? "someone"
            VStack(alignment: .leading, spacing: 2) {
                Label("\(who) sent \(to) a \(message.nudgeType == "bedtime" ? "goodnight nudge 🌙" : "nudge")", systemImage: "hand.wave")
                    .font(.caption.weight(.medium))
                if let body = message.body { Text("“\(body)”").font(.subheadline) }
            }
            .padding(10)
            .background(RoundedRectangle(cornerRadius: 12).fill(Color.accentColor.opacity(0.1)))
            .frame(maxWidth: .infinity, alignment: .center)
        default:
            VStack(alignment: mine ? .trailing : .leading, spacing: 2) {
                if !mine { Text(message.fromName ?? "").font(.caption2).foregroundStyle(.secondary) }
                Text(message.body ?? "")
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(RoundedRectangle(cornerRadius: 16).fill(mine ? Color.accentColor : Color(.secondarySystemBackground)))
                    .foregroundStyle(mine ? .white : .primary)
                Text(DateText.time(message.at)).font(.caption2).foregroundStyle(.tertiary)
            }
            .frame(maxWidth: .infinity, alignment: mine ? .trailing : .leading)
        }
    }
}
