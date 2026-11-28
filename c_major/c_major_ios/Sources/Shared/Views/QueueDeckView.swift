import SwiftUI

/// The queue deck's expansion stage (design plates 16–18): the collapsed
/// bar sits above the composer; expanding opens the panel over the lower
/// half of the timeline; the tall stage reaches nearly to the top. A drag
/// on the grabber moves between the stages; dragging the top edge down

enum QueueDeckStage: Equatable {
    case collapsed
    case open
    case tall

    /// One drag gesture moves a single stage, so the target stays
    /// predictable under the spring animation.
    func shifted(by steps: Int) -> QueueDeckStage {
        let stages: [QueueDeckStage] = [.collapsed, .open, .tall]
        let index = stages.firstIndex(of: self) ?? 0
        return stages[min(max(index + steps, 0), stages.count - 1)]
    }
}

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
        let preview = QueuePromptPreview.text(value)
        let clipped = QueuePromptPreview.clippedText(preview)
        ViewThatFits(in: .horizontal) {
            Text(preview)
                .fixedSize(horizontal: true, vertical: false)
            candidate(clipped, limit: 72)
            candidate(clipped, limit: 64)
            candidate(clipped, limit: 48)
            candidate(clipped, limit: 32)
            candidate(clipped, limit: 16)
            candidate(clipped, limit: 8)
            Text("…")
                .fixedSize()
        }
        .accessibilityLabel(preview)
    }

    private func candidate(_ text: String, limit: Int) -> some View {
        HStack(spacing: 0) {
            Text(String(text.prefix(limit)))
            Text("…")
                .accessibilityHidden(true)
        }
        .fixedSize(horizontal: true, vertical: false)
    }
}

/// The session's queued publishes (api.md §4.2h) as the design's stacked
/// deck (plates 16–20, 48–53): a collapsed bar (`Queue · N · preview`),
/// the expandable card panel, and one visible result per action — the
/// editing chip after a withdraw-with-refill, the dispatching/started/
/// retry states around run, and the fading toast after a remove.
///
/// The parent shows the bar in the layout flow while collapsed and hosts
/// the panel as an overlay over the timeline while expanded, so the deck
/// never competes with the timeline's scroll geometry.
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
        .simultaneousGesture(expandSwipe)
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


    /// handles the plain case, this gesture the swipe.
    private var expandSwipe: some Gesture {
        DragGesture(minimumDistance: 18)
            .onEnded { value in
                if value.translation.height < 0 {
                    onExpand()
                }
            }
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

/// The expanded deck panel (plates 16–18): grabber, "Queue / N messages"
/// header and the scrollable card list. The height animates between the
/// open and tall stages; a drag on the grabber moves one stage per
/// gesture, dragging down past the bar collapses.
struct QueueDeckPanel: View {
    let items: [QueueItem]
    let busyQueueIDs: Set<String>
    let stage: QueueDeckStage
    /// The expanded stage's height change (open ↔ tall), driven by drags.
    let onStageChange: (QueueDeckStage) -> Void
    let onCollapse: () -> Void
    let onRun: (QueueItem) -> Void
    let onEdit: (QueueItem) -> Void
    let onRemove: (QueueItem) -> Void

    /// The collapsed bar's height — the panel never shrinks below it.
    static let barHeight: CGFloat = 48
    /// The open stage covers about the lower half of the timeline area
    /// (plate 16); the tall stage leaves a slim gap at the top (plate 18).
    static let tallTopGap: CGFloat = 12

    /// The live drag offset; held in plain state so the height follows the
    /// finger and only snaps (animated) when the gesture ends.
    @State private var dragTranslation: CGFloat = 0

    @Environment(\.skinPalette) private var palette

    var body: some View {
        GeometryReader { geometry in
            let height = currentHeight(available: geometry.size.height)
            content
                .frame(height: height)
                .frame(maxWidth: .infinity)
                .background(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .fill(palette.color(.bgBase))
                        .overlay(
                            RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .stroke(palette.color(.borderStrong), lineWidth: 1)
                        )
                )
                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        }
    }

    private var content: some View {
        VStack(spacing: 0) {
            grabber
            header
            ScrollView {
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
    }

    /// The grabber strip (plates 16/17): the pill plus a chevron, with the
    /// drag that moves a stage per gesture; downward past the open stage
    /// collapses the deck.
    private var grabber: some View {
        HStack(spacing: 8) {
            Spacer()
            Capsule()
                .fill(palette.color(.textSecondary).opacity(0.45))
                .frame(width: 40, height: 5)
            Spacer()
        }
        .padding(.vertical, 8)
        .contentShape(Rectangle())
        .gesture(collapseDrag)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Queue panel handle")
        .accessibilityHint("Drag down to collapse, up to make taller.")
        .accessibilityAdjustableAction { direction in
            switch direction {
            case .increment: onStageChange(stage.shifted(by: 1))
            case .decrement:
                if stage == .open {
                    onCollapse()
                } else {
                    onStageChange(stage.shifted(by: -1))
                }
            @unknown default:
                break
            }
        }
    }

    private var header: some View {
        HStack {
            Text("Queue")
                .font(.headline)
            Spacer()
            Text("\(items.count) messages")
                .font(.caption)
                .foregroundStyle(palette.color(.textSecondary))
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 10)
    }

    private func currentHeight(available: CGFloat) -> CGFloat {
        let base: CGFloat
        switch stage {
        case .collapsed: base = Self.barHeight
        case .open: base = available * 0.55
        case .tall: base = available - Self.tallTopGap
        }
        return min(max(base + dragTranslation, Self.barHeight), available)
    }

    /// The stage drag: one gesture shifts one stage by the projected end
    /// offset, so a flick up goes open → tall and down open → collapsed.
    private var collapseDrag: some Gesture {
        DragGesture(minimumDistance: 6)
            .onChanged { value in
                dragTranslation = value.translation.height
            }
            .onEnded { value in
                dragTranslation = 0
                let projected = value.predictedEndTranslation.height
                let moved: Int
                if projected < -50 {
                    moved = 1
                } else if projected > 50 {
                    moved = -1
                } else {
                    moved = 0
                }
                if stage == .open, stage.shifted(by: moved) == .collapsed {
                    onCollapse()
                } else if moved != 0 {
                    onStageChange(stage.shifted(by: moved))
                }
            }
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
                .fixedSize(horizontal: false, vertical: true)
            if !attachments.isEmpty {
                Text(attachments.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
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
