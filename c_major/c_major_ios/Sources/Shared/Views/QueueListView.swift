import SwiftUI

/// The session's queued publishes (api.md §4.2h). Rows show the input text
/// and three actions: run now, edit (withdraw + refill the input box) and
/// remove. Withdraw and run wait for their request; frames or the refresh
/// keep the list exact.
struct QueueListView: View {
    let items: [QueueItem]
    let busyQueueIDs: Set<String>
    let onRun: (QueueItem) -> Void
    let onEdit: (QueueItem) -> Void
    let onRemove: (QueueItem) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Queue (\(items.count))", systemImage: "list.number")
                .font(.subheadline.weight(.semibold))
            ForEach(items) { item in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 6) {
                        if item.preferred {
                            Image(systemName: "bolt.fill")
                                .foregroundStyle(.orange)
                                .accessibilityLabel("This item will run next")
                        }
                        Text(item.promptText.isEmpty ? "(attachments only)" : item.promptText)
                            .font(.footnote)
                            .lineLimit(3)
                        Spacer()
                    }
                    HStack(spacing: 8) {
                        Button {
                            onRun(item)
                        } label: {
                            Label("Run now", systemImage: "play.fill")
                                .font(.caption.weight(.medium))
                        }
                        .buttonStyle(.bordered)
                        .disabled(busyQueueIDs.contains(item.queueID))
                        Button {
                            onEdit(item)
                        } label: {
                            Label("Edit", systemImage: "pencil")
                                .font(.caption.weight(.medium))
                        }
                        .buttonStyle(.bordered)
                        .disabled(busyQueueIDs.contains(item.queueID))
                        Button(role: .destructive) {
                            onRemove(item)
                        } label: {
                            Label("Remove", systemImage: "trash")
                                .font(.caption.weight(.medium))
                        }
                        .buttonStyle(.bordered)
                        .disabled(busyQueueIDs.contains(item.queueID))
                        Spacer()
                    }
                }
                .padding(10)
                .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 10))
                .accessibilityElement(children: .contain)
            }
        }
    }
}
