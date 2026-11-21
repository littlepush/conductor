import SwiftUI

/// The session's queued publishes (api.md §4.2h). Rows show the input text
/// and three actions: run now, edit (withdraw + refill the input box) and
/// remove. Withdraw and run wait for their request; frames or the refresh
/// keep the list exact.
///
/// The section sits pinned between the timeline and the input area, so its
/// height is capped and the rows scroll internally: a long queue must never
/// shrink the message reading area (design §3.4 — the timeline keeps its
/// readable region, also while the keyboard is up).
struct QueueListView: View {
    let items: [QueueItem]
    let busyQueueIDs: Set<String>
    let onRun: (QueueItem) -> Void
    let onEdit: (QueueItem) -> Void
    let onRemove: (QueueItem) -> Void

    /// Upper bound for the scrollable rows area: about two cards; longer
    /// queues scroll inside this viewport. (Chosen to bound the pinned
    /// section per the review requirement; not a design-plate value.)
    private static let maxRowsHeight: CGFloat = 210

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            // The count stays visible even when the rows scroll.
            Label("Queue (\(items.count))", systemImage: "list.number")
                .font(.subheadline.weight(.semibold))
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(items) { item in
                        rowView(item)
                    }
                }
            }
            // Size to the content while it is short, cap when it is long:
            // fixedSize lets the scroll view take its ideal (content)
            // height, and the maxHeight frame clamps it — the standard
            // "grows up to a limit, then scrolls" combination.
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxHeight: Self.maxRowsHeight)
        }
    }

    private func rowView(_ item: QueueItem) -> some View {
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
