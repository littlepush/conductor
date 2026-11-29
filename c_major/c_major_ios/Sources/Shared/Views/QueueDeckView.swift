import SwiftUI

enum QueuePromptPreview {
    static func text(_ value: String, limit: Int = 80) -> String {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return "(attachments only)" }
        guard trimmed.count > limit else { return trimmed }
        return String(trimmed.prefix(limit)) + "…"
    }

    static func clippedText(_ preview: String) -> String {
        preview.hasSuffix("…") ? String(preview.dropLast()) : preview
    }
}

private struct QueuePromptPreviewLabel: View {
    let value: String

    var body: some View {
        // Issue #315 N5: one line, tail ellipsis, against the real bar
        // width — the web behavior (flex 1, min-width 0, nowrap,
        // text-overflow ellipsis). The old ViewThatFits ladder measured
        // against an unbounded proposal inside the bar's HStack and always
        // picked the full 80-char preview, which wrapped and broke layout.
        Text(QueuePromptPreview.text(value, limit: 48))
            .lineLimit(1)
            .truncationMode(.tail)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityLabel(QueuePromptPreview.text(value))
    }
}

/// The queue header keeps its position above the composer while the cards
/// expand above it. It also shows the editing and run status for the first
/// queued item.
struct QueueDeckBar: View {
    let items: [QueueItem]
    let busyQueueIDs: Set<String>
    let runStatus: SessionConsoleModel.QueueRunStatus
    /// The prompt preview of the item being edited (withdraw + refill).
    let editingPrompt: String?
    /// Chevron direction: the iPhone deck opens upward (plates 48–50);
    /// the iPad sheet drops down from the bar (plate 13).
    var chevronDown = false
    let onExpand: () -> Void
    let onRetry: () -> Void
    var onDragChanged: ((CGFloat) -> Void)? = nil
    var onDragEnded: ((CGFloat) -> Void)? = nil

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Button {
            onExpand()
        } label: {
            HStack(spacing: 10) {
                leadingContent
                Spacer(minLength: 8)
                Image(systemName: chevronDown ? "chevron.down" : "chevron.up")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(palette.color(.textSecondary))
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 14)
            .frame(minHeight: 48)
            .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 12))
            .contentShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityText)
        .highPriorityGesture(DragGesture(minimumDistance: 6)
            .onChanged { onDragChanged?($0.translation.height) }
            .onEnded { onDragEnded?($0.predictedEndTranslation.height) })
    }

    /// The bar's left side per the plates: the idle stack (icon, name,
    /// count chip, first prompt), the editing chip, the dispatching
    /// spinner, or — after a failed run — the retry chip. The retry chip is
    /// its own button: the rest of the bar keeps expanding the deck even
    /// when the queue still holds other items (review finding: the whole
    /// bar previously turned into the retry action).
    @ViewBuilder
    private var leadingContent: some View {
        if let editingPrompt {
            HStack(spacing: 8) {
                Image(systemName: "pencil")
                    .font(.footnote.weight(.semibold))
                Text("Queue")
                    .font(.subheadline.weight(.semibold))
                Text("Editing")
                    .font(.caption.weight(.semibold))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 2)
                    .background(palette.color(.warn).opacity(0.18), in: Capsule())
                    .foregroundStyle(palette.color(.warn))
                QueuePromptPreviewLabel(value: editingPrompt)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        } else if case .failed(let label, _) = runStatus {
            HStack(spacing: 8) {
                Button {
                    onRetry()
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "arrow.clockwise")
                        Text("Retry \(label)")
                    }
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(palette.color(.warn))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Retry \(label)")
                Text("\(items.count)")
                    .font(.caption.monospacedDigit().weight(.semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 1)
                    .background(palette.color(.textSecondary).opacity(0.18), in: Capsule())
                QueuePromptPreviewLabel(value: firstPreview)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        } else if case .starting = runStatus {
            HStack(spacing: 8) {
                ProgressView()
                    .controlSize(.small)
                Text("Sending…")
                    .font(.subheadline.weight(.semibold))
                Text("\(items.count)")
                    .font(.caption.monospacedDigit().weight(.semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 1)
                    .background(palette.color(.textSecondary).opacity(0.18), in: Capsule())
                QueuePromptPreviewLabel(value: firstPreview)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        } else if case .preempting(let label) = runStatus {
            HStack(spacing: 8) {
                ProgressView()
                    .controlSize(.small)
                Text("Running \(label) next…")
                    .font(.subheadline.weight(.semibold))
                Text("\(items.count)")
                    .font(.caption.monospacedDigit().weight(.semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 1)
                    .background(palette.color(.textSecondary).opacity(0.18), in: Capsule())
                QueuePromptPreviewLabel(value: firstPreview)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        } else {
            HStack(spacing: 8) {
                Image(systemName: "list.bullet")
                    .font(.footnote.weight(.semibold))
                Text("Queue")
                    .font(.subheadline.weight(.semibold))
                Text("\(items.count)")
                    .font(.caption.monospacedDigit().weight(.semibold))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 1)
                    .background(palette.color(.textSecondary).opacity(0.18), in: Capsule())
                QueuePromptPreviewLabel(value: firstPreview)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
    }

    private var firstPreview: String {
        let text = editingPrompt ?? items.first?.promptText ?? ""
        return QueuePromptPreview.text(text)
    }

    private var accessibilityText: String {
        if case .failed(let label, _) = runStatus {
            return "Queue, \(items.count) messages. Retry \(label) is available. Double tap to expand."
        }
        if editingPrompt != nil {
            return "Queue editing. The queue holds \(items.count) messages. Double tap to expand."
        }
        return "Queue, \(items.count) messages. Double tap to expand."
    }
}

/// The run action's result line, shown just above the deck bar (plates
/// 49/50/53): dispatching while the request is in flight, the started
/// confirmation, and the red failure line.
struct QueueRunStatusLine: View {
    let status: SessionConsoleModel.QueueRunStatus

    @Environment(\.skinPalette) private var palette

    var body: some View {
        switch status {
        case .starting:
            Text("Starting queued instruction…")
                .font(.footnote)
                .foregroundStyle(palette.color(.textSecondary))
        case .preempting(let label):
            Text("Stopping the current turn to run \(label)…")
                .font(.footnote)
                .foregroundStyle(palette.color(.textSecondary))
        case .started:
            Text("Queued instruction started")
                .font(.footnote)
                .foregroundStyle(palette.color(.textSecondary))
        case .failed(let label, _):
            Text("Could not run \(label). Retry.")
                .font(.footnote)
                .foregroundStyle(palette.color(.err))
        case .idle:
            EmptyView()
        }
    }
}

private struct QueueCardsHeightKey: PreferenceKey {
    static var defaultValue: CGFloat = 0

    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}

enum QueueDeckLayout {
    static let maximumCardsHeight: CGFloat = 320

    static func visibleHeight(contentHeight: CGFloat, expanded: Bool, dragDistance: CGFloat) -> CGFloat {
        let limit = min(contentHeight, maximumCardsHeight)
        return min(max((expanded ? limit : 0) - dragDistance, 0), limit)
    }
}

/// The queue stays in the layout above the composer. Its header remains in
/// place while a drag reveals or hides the cards above it.
struct QueueDeckPanel: View {
    let items: [QueueItem]
    let busyQueueIDs: Set<String>
    let runStatus: SessionConsoleModel.QueueRunStatus
    let editingPrompt: String?
    @Binding var expanded: Bool
    let onRetry: () -> Void
    let onRun: (QueueItem) -> Void
    let onEdit: (QueueItem) -> Void
    let onRemove: (QueueItem) -> Void

    @State private var cardsHeight: CGFloat = 0
    @State private var dragDistance: CGFloat = 0
    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                cards
                    .background(GeometryReader { geometry in
                        Color.clear.preference(
                            key: QueueCardsHeightKey.self, value: geometry.size.height
                        )
                    })
            }
            .scrollBounceBehavior(.basedOnSize)
            .frame(height: visibleCardsHeight)
            .clipped()
            QueueDeckBar(
                items: items, busyQueueIDs: busyQueueIDs,
                runStatus: runStatus, editingPrompt: editingPrompt,
                chevronDown: expanded,
                onExpand: toggle, onRetry: onRetry,
                onDragChanged: { dragDistance = $0 },
                onDragEnded: finishDrag
            )
        }
        .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 12))
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .onPreferenceChange(QueueCardsHeightKey.self) { cardsHeight = $0 }
    }

    private var maximumCardsHeight: CGFloat {
        min(cardsHeight, QueueDeckLayout.maximumCardsHeight)
    }

    private var visibleCardsHeight: CGFloat {
        QueueDeckLayout.visibleHeight(
            contentHeight: cardsHeight, expanded: expanded, dragDistance: dragDistance
        )
    }

    private func toggle() {
        withAnimation(.interactiveSpring(response: 0.3, dampingFraction: 0.88)) {
            expanded.toggle()
            dragDistance = 0
        }
    }

    private func finishDrag(_ projectedDistance: CGFloat) {
        let shouldExpand: Bool
        if projectedDistance < -35 {
            shouldExpand = true
        } else if projectedDistance > 35 {
            shouldExpand = false
        } else {
            shouldExpand = visibleCardsHeight > maximumCardsHeight / 2
        }
        withAnimation(.interactiveSpring(response: 0.3, dampingFraction: 0.88)) {
            expanded = shouldExpand
            dragDistance = 0
        }
    }

    private var cards: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                QueueCardView(
                    item: item,
                    position: index + 1,
                    busy: busyQueueIDs.contains(item.queueID),
                    onRun: { onRun(item) },
                    onEdit: { onEdit(item) },
                    onRemove: { onRemove(item) }
                )
            }
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 14)
    }
}

/// One queued item card (plates 16/18): position number, Next/Waiting
/// chip, the prompt, the attachment names or the ordering footnote, and
/// the three actions (run, edit, remove) right-aligned.
struct QueueCardView: View {
    let item: QueueItem
    let position: Int
    let busy: Bool
    let onRun: () -> Void
    let onEdit: () -> Void
    let onRemove: () -> Void

    @Environment(\.skinPalette) private var palette

    private var attachments: [String] {
        item.prompt.compactMap { block -> String? in
            guard case .resourceLink(let uri, let name) = block else { return nil }
            return name ?? (uri as NSString).lastPathComponent
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Text(String(format: "%02d", position))
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(palette.color(.textSecondary))
                Spacer()
                statusChip
            }
            Text(item.promptText.isEmpty ? "(attachments only)" : item.promptText)
                .font(.subheadline.weight(.medium))
                .lineLimit(3)
                .truncationMode(.tail)
            if !attachments.isEmpty {
                Text(attachments.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                    .lineLimit(1)
                    .truncationMode(.tail)
            } else if !item.preferred {
                Text("runs after the current turn")
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            HStack(spacing: 4) {
                Spacer()
                actionButton(icon: "play.fill", label: "Run this queued item now", action: onRun)
                actionButton(icon: "square.and.pencil", label: "Edit this queued item", action: onEdit)
                actionButton(icon: "trash", label: "Remove this queued item", destructive: true, action: onRemove)
            }
        }
        .padding(12)
        .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 12))
        .opacity(busy ? 0.6 : 1)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Queued item \(position): \(item.promptText)")
    }

    @ViewBuilder
    private var statusChip: some View {
        if item.preferred {
            Text("Next")
                .font(.caption2.weight(.semibold))
                .padding(.horizontal, 8)
                .padding(.vertical, 2)
                .background(palette.color(.warn).opacity(0.18), in: Capsule())
                .foregroundStyle(palette.color(.warn))
        } else {
            Text("Waiting")
                .font(.caption2.weight(.semibold))
                .padding(.horizontal, 8)
                .padding(.vertical, 2)
                .background(palette.color(.textSecondary).opacity(0.15), in: Capsule())
                .foregroundStyle(palette.color(.textSecondary))
        }
    }

    private func actionButton(
        icon: String, label: String, destructive: Bool = false, action: @escaping () -> Void
    ) -> some View {
        CampusIconButton(
            systemImage: icon,
            accessibilityLabel: label,
            fontSize: 13,
            style: .quiet,
            role: destructive ? .destructive : .regular,
            action: action
        )
        .disabled(busy)
    }
}

/// The iPad queue stays in the reading column instead of opening another
/// sheet. Its compact rows keep the message order visible while leaving the
/// composer in place below it.
struct PadQueueInlineList: View {
    let items: [QueueItem]
    let busyQueueIDs: Set<String>
    let runStatus: SessionConsoleModel.QueueRunStatus
    let expanded: Bool
    let onToggle: () -> Void
    let onRetry: () -> Void
    let onRun: (QueueItem) -> Void
    let onEdit: (QueueItem) -> Void
    let onRemove: (QueueItem) -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Button(action: onToggle) {
                HStack(spacing: 14) {
                    Image(systemName: expanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 10))
                    Text("Queued")
                        .font(.system(size: 12, weight: .medium, design: .monospaced))
                    Text("\(items.count)")
                        .font(.system(size: 11, design: .monospaced))
                    Spacer()
                    Text("Runs after the current turn")
                        .font(.system(size: 11))
                        .foregroundStyle(palette.color(.secondaryText))
                }
                .foregroundStyle(palette.color(.primaryText))
                .frame(minHeight: 36)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(expanded ? "Collapse queued messages" : "Expand queued messages")

            if expanded {
                ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                    row(item, position: index + 1)
                }
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
    }

    private func row(_ item: QueueItem, position: Int) -> some View {
        HStack(spacing: 10) {
            Text("q\(position)")
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(palette.color(.metadataText))
                .frame(width: 24, alignment: .leading)
            Text(item.promptText.isEmpty ? "(attachments only)" : item.promptText)
                .font(.system(size: 12))
                .foregroundStyle(palette.color(.primaryText))
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            let attachmentCount = item.prompt.reduce(into: 0) { count, block in
                if case .resourceLink = block { count += 1 }
            }
            if attachmentCount > 0 {
                Label("\(attachmentCount)", systemImage: "paperclip")
                    .labelStyle(.titleAndIcon)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.color(.secondaryText))
            }
            if case .failed(_, let queueID) = runStatus, queueID == item.queueID {
                action(
                    "arrow.clockwise",
                    label: "Retry this queued item",
                    item: item,
                    handler: { _ in onRetry() }
                )
            } else {
                action("play", label: "Run this queued item now", item: item, handler: onRun)
            }
            action("pencil", label: "Edit this queued item", item: item, handler: onEdit)
            action("xmark", label: "Remove this queued item", item: item, handler: onRemove)
        }
        .frame(minHeight: 40)
        .opacity(busyQueueIDs.contains(item.queueID) ? 0.5 : 1)
    }

    private func action(
        _ image: String,
        label: String,
        item: QueueItem,
        handler: @escaping (QueueItem) -> Void
    ) -> some View {
        CampusIconButton(
            systemImage: image,
            accessibilityLabel: label,
            fontSize: 11,
            style: .quiet,
            role: image == "xmark" ? .destructive : .regular
        ) {
            handler(item)
        }
        .disabled(busyQueueIDs.contains(item.queueID))
    }
}

/// The deck's transient pieces around the bar: the withdrawn item's fading
/// toast (plate 51) below the bar.
struct QueueWithdrawnToast: View {
    let prompt: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Text(prompt.isEmpty ? "(attachments only)" : prompt)
            .font(.footnote)
            .foregroundStyle(palette.color(.textSecondary))
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 4)
            .transition(.opacity)
    }
}
