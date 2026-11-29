import SwiftUI
import UIKit

/// Measured spacing from the Campus live-session boards. The disclosure
/// control and the details control keep separate tap areas.
enum CampusSessionLayoutMetrics {
    static let phoneTimelineInset = CampusLayoutMetrics.phoneSessionInset
    static let padTimelineInset = CampusLayoutMetrics.padSessionInset
    static let expandedTurnInset = CampusLayoutMetrics.expandedTurnInset
    static let disclosureTargetWidth = CampusControlMetrics.touchTarget
    static let phoneTurnHeaderLeadingOffset = -CampusLayoutMetrics.phoneSessionInset
    static let padTurnHeaderLeadingOffset: CGFloat = -31
    static let padDisclosureIconOffset: CGFloat = 8
    static let phoneDetailsInset: CGFloat = 24
    static let padInspectorInset = CampusLayoutMetrics.padInspectorInset
    static let compactPadHeaderHorizontalInset: CGFloat = 24
    static let compactPadBannerHorizontalInset: CGFloat = 22
    static let compactPadWindowTopInset: CGFloat = 44
    static let compactPadBannerTopInset: CGFloat = 11

    static func timelineInset(isPad: Bool) -> CGFloat {
        isPad ? padTimelineInset : phoneTimelineInset
    }

    static func turnHeaderLeadingOffset(isPad: Bool) -> CGFloat {
        isPad ? padTurnHeaderLeadingOffset : phoneTurnHeaderLeadingOffset
    }

    static func disclosureIconOffset(isPad: Bool) -> CGFloat {
        isPad ? padDisclosureIconOffset : 0
    }

    static func disclosureLeadingPosition(isPad: Bool) -> CGFloat {
        timelineInset(isPad: isPad) + turnHeaderLeadingOffset(isPad: isPad)
    }

    static func disclosureTrailingPosition(isPad: Bool) -> CGFloat {
        disclosureLeadingPosition(isPad: isPad) + disclosureTargetWidth
    }

    static func detailsLeadingPosition(isPad: Bool) -> CGFloat {
        disclosureTrailingPosition(isPad: isPad)
    }
}

/// One saved reading position (design §3.6: scroll positions stay per
/// session; §3.3: the width switch returns to the same session and detail).
/// The anchor is the content row (turn header, message, tool call, human
/// request or final response) sitting nearest above the viewport's top —
/// row granularity, so the position mid-way through a long turn comes
/// back to the same row even though a pixel offset cannot be replayed.
struct TimelineReadingPosition: Equatable, Sendable {
    enum InitialScrollTarget: Equatable, Sendable {
        case top
        case bottom
        case row(String)
    }

    /// The composite row id (`<turnID>/<rowID>`) the reader is on.
    let anchorRowID: String?
    /// True when the reader sat on the tail; restoring then resumes
    /// bottom-follow behavior.
    let atBottom: Bool

    /// A session opens on its latest turn: a first open (no saved position)
    /// lands at the bottom, matching the web console where the tail is the
    /// entry point. A saved position restores its visible row, or resumes
    /// bottom-follow when it was recorded at the tail.
    static func initialScrollTarget(
        for savedPosition: TimelineReadingPosition?,
        followRequested: Bool = false
    ) -> InitialScrollTarget {
        if let savedPosition {
            if savedPosition.atBottom { return .bottom }
            if let anchorRowID = savedPosition.anchorRowID {
                return .row(anchorRowID)
            }
        }
        return .bottom
    }

    /// Finds the loaded turn nearest the reader's top edge.
    static func topmostTurn(
        in rowFrames: [String: CGRect], viewportMinY: CGFloat, tolerance: CGFloat
    ) -> String? {
        nearestAnchor(in: rowFrames, viewportMinY: viewportMinY, tolerance: tolerance)
    }

    /// Returns the row nearest the viewport top from the rows above it or
    /// within the accepted tolerance. Equal positions use the row id so the
    /// result never depends on dictionary traversal order.
    static func nearestAnchor(
        in rowFrames: [String: CGRect], viewportMinY: CGFloat, tolerance: CGFloat
    ) -> String? {
        var candidate: String?
        var candidateMinY = -CGFloat.infinity
        for (anchor, frame) in rowFrames
        where frame.minY <= viewportMinY + tolerance {
            if frame.minY > candidateMinY
                || (frame.minY == candidateMinY && anchor < (candidate ?? anchor)) {
                candidate = anchor
                candidateMinY = frame.minY
            }
        }
        return candidate
    }
}

/// The timeline's bottom-follow state. A first open lands on the tail and
/// follows it; scrolling up stops the following, and normal distance-based
/// tracking resumes from there. An explicit send request immediately
/// follows bottom.
struct TimelineFollowState: Equatable, Sendable {
    private(set) var isNearBottom = true
    private(set) var preservesInitialPosition = false

    mutating func settle(at target: TimelineReadingPosition.InitialScrollTarget) {
        switch target {
        case .bottom:
            isNearBottom = true
            preservesInitialPosition = false
        case .top, .row:
            isNearBottom = false
            preservesInitialPosition = true
        }
    }

    mutating func update(distanceToBottom: CGFloat, threshold: CGFloat) {
        if preservesInitialPosition {
            isNearBottom = false
            if distanceToBottom >= threshold {
                preservesInitialPosition = false
            }
            return
        }
        isNearBottom = distanceToBottom < threshold
    }

    mutating func requestBottomFollow() {
        isNearBottom = true
        preservesInitialPosition = false
    }
}

/// The message timeline shared by both devices: turns in order, each with
/// its sub-agent groups, tool rows, human request records and the streaming
/// bubbles. Follows the reading-position rules from the design: while the
/// user is at the bottom, new content keeps the view pinned there; once the
/// user scrolls up, content stops moving and a "new messages" pill appears.
///
/// UIKit owns row reuse and height estimates; SwiftUI renders the visible
/// cells. The reading position is saved by the first visible record ID.
struct MessageTimelineView: View {
    let state: TimelineState
    let collapsedGroups: Set<String>
    let onToggleGroup: (String) -> Void
    /// Opens a file target in the pushed content page (tool chips, message
    /// links, attachments).
    let onOpenFile: (FileOpenAction) -> Void
    /// Opens one `http`/`https` message link in the in-app web container
    /// (design §4.4). Nil keeps the system behavior.
    var onOpenWebLink: ((URL) -> Void)? = nil
    /// The loaded artifacts per turn (api.md §4.2c); the producing job's
    /// group shows its chips (design plate 01).
    var artifactsByTurn: [String: [ArtifactItem]] = [:]
    /// The loaded routing results per turn.
    var transitionsByTurn: [String: [TransitionRecord]] = [:]
    /// Builds a turn's artifact load key (turn status + finished job
    /// count) — provided by the console model.
    var artifactsLoadKey: ((TurnEntry) -> String)? = nil
    /// Loads a turn's artifacts when its load key changes (turn id, key).
    var onLoadArtifacts: ((String, String) async -> Void)? = nil
    /// Loads a turn's routing results when its load key changes.
    var onLoadTransitions: ((String, String) async -> Void)? = nil
    /// Opens one artifact's preview (turn id, artifact name).
    var onOpenArtifact: ((String, String) -> Void)? = nil
    /// Opens a turn's artifact list page (turn id).
    var onOpenArtifacts: ((String) -> Void)? = nil
    /// Opens or selects one turn's details. On iPhone this pushes a page;
    /// on iPad it updates the inspector.
    var onOpenTurnDetails: ((String) -> Void)? = nil
    /// Successful sends increase this value. The initial nonzero value is
    /// the send that created a new session before this view appeared.
    var followRequestID: Int = 0
    /// Increases only when a server frame updates the timeline, not for disclosure taps.
    var contentUpdateID: Int = 0
    /// The position to restore on the first fill (iPad window switch).
    /// Nil starts a newly opened session at the bottom. A saved bottom
    /// position resumes bottom-follow behavior.
    var savedReadingPosition: TimelineReadingPosition? = nil
    /// Reports the current position as the reader scrolls (nil on iPhone —
    /// positions are only kept per session on the Pad shell).
    var onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil
    /// Pulling down at the top explicitly requests one complete older page.
    var onLoadOlderTurns: (() async -> Void)? = nil

    @State private var collapsedTurnIDs: Set<String> = []
    @State private var expandedThinkingKeys: Set<String> = []
    @State private var expandedToolKeys: Set<String> = []
    @State private var expandedRawToolKeys: Set<String> = []
    @State private var unreadTail = false
    @State private var manualFollowRequestID = 0
    @State private var sectionStore = NativeTimelineSectionStore()
    @State private var requestedLoadKeys: [String: String] = [:]

    @Environment(\.skinPalette) private var palette

    var body: some View {
        let sections = sectionStore.sections(
            state: state, artifactsByTurn: artifactsByTurn,
            transitionsByTurn: transitionsByTurn,
            collapsedTurns: collapsedTurnIDs,
            collapsedGroups: collapsedGroups,
            expandedThinking: expandedThinkingKeys,
            expandedTools: expandedToolKeys,
            expandedRawTools: expandedRawToolKeys,
            showsArtifacts: onOpenArtifacts != nil
        )
        return NativeTimelineTable(
            sections: sections,
            palette: palette,
            content: { row in AnyView(tableRowContent(row)) },
            onLoadOlder: onLoadOlderTurns,
            onVisibleTurn: loadVisibleTurn,
            onReadingPosition: onReadingPositionChanged,
            onUnreadChange: { unreadTail = $0 },
            savedPosition: savedReadingPosition,
            followRequestID: followRequestID + manualFollowRequestID,
            contentUpdateID: contentUpdateID
        )
        .overlay(alignment: .center) {
            if sections.isEmpty {
                Text("No messages yet. Send the first input below.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .overlay(alignment: .bottom) {
            if unreadTail {
                Button {
                    manualFollowRequestID += 1
                    unreadTail = false
                } label: {
                    Label("New messages", systemImage: "arrow.down")
                        .font(.footnote.weight(.medium))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(.thinMaterial, in: Capsule())
                }
                .padding(.bottom, 12)
            }
        }
        .onDisappear { unreadTail = false }
    }

    @ViewBuilder
    private func tableRowContent(_ row: NativeTimelineRow) -> some View {
        if let entry = state.turns[row.turnID] {
            let inset = CampusSessionLayoutMetrics.timelineInset(
                isPad: UIDevice.current.userInterfaceIdiom == .pad
            )
            switch row.kind {
            case .turnHeader(_, let number, let expanded, _):
                TurnHeaderView(
                    entry: entry,
                    number: number,
                    expanded: expanded,
                    onToggle: { toggleTurn(row.turnID) },
                    onSelect: { onOpenTurnDetails?(row.turnID) }
                )
                .padding(.horizontal, inset)
                .padding(.vertical, 8)
            case .artifacts(let count):
                if let onOpenArtifacts {
                    Button {
                        onOpenArtifacts(row.turnID)
                    } label: {
                        Label("Artifacts (\(count))", systemImage: "cylinder")
                            .font(.caption.weight(.medium))
                    }
                    .buttonStyle(.bordered)
                    .accessibilityLabel("This turn's artifacts")
                    .padding(.leading, inset + CampusSessionLayoutMetrics.expandedTurnInset)
                    .padding(.vertical, 5)
                }
            case .jobHeader(let job, let number):
                JobHeaderView(job: job, number: number)
                    .padding(.leading, inset + CampusSessionLayoutMetrics.expandedTurnInset)
                    .padding(.trailing, inset)
                    .padding(.vertical, 5)
            case .groupHeader(let name, let count, let collapsed, let key):
                Button {
                    onToggleGroup(key)
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: collapsed ? "chevron.right" : "chevron.down")
                            .font(.caption.weight(.semibold))
                        Image(systemName: "shippingbox")
                            .font(.caption)
                        Text(name)
                            .font(.subheadline.weight(.semibold))
                        Spacer()
                        Text("\(count) items")
                            .font(.caption)
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.textPrimary))
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    palette.color(.bgElevated),
                    in: UnevenRoundedRectangle(
                        topLeadingRadius: 10,
                        bottomLeadingRadius: collapsed ? 10 : 0,
                        bottomTrailingRadius: collapsed ? 10 : 0,
                        topTrailingRadius: 10
                    )
                )
                .padding(.leading, inset + CampusSessionLayoutMetrics.expandedTurnInset)
                .padding(.trailing, inset)
                .padding(.top, 5)
            case .record(let item, let inGroup, let lastInGroup, _, let toolExpanded, let rawExpanded):
                let verticalInset: CGFloat = {
                    if case .tool = item { return 0 }
                    return inGroup ? 4 : 5
                }()
                if inGroup {
                    rowView(item, entry: entry, toolExpanded: toolExpanded, rawExpanded: rawExpanded)
                        .padding(.horizontal, 10)
                        .padding(.vertical, verticalInset)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            palette.color(.bgElevated),
                            in: UnevenRoundedRectangle(
                                topLeadingRadius: 0,
                                bottomLeadingRadius: lastInGroup ? 10 : 0,
                                bottomTrailingRadius: lastInGroup ? 10 : 0,
                                topTrailingRadius: 0
                            )
                        )
                        .padding(.leading, inset + CampusSessionLayoutMetrics.expandedTurnInset)
                        .padding(.trailing, inset)
                } else {
                    rowView(item, entry: entry, toolExpanded: toolExpanded, rawExpanded: rawExpanded)
                        .padding(.leading, inset + CampusSessionLayoutMetrics.expandedTurnInset)
                        .padding(.trailing, inset)
                        .padding(.vertical, verticalInset)
                }
            }
        }
    }

    private func toggleTurn(_ turnID: String) {
        if collapsedTurnIDs.contains(turnID) {
            collapsedTurnIDs.remove(turnID)
        } else {
            collapsedTurnIDs.insert(turnID)
        }
    }

    private func loadVisibleTurn(_ turnID: String) {
        guard let entry = state.turns[turnID] else { return }
        let loadKey = artifactsLoadKey?(entry) ?? entry.turn.status
        guard requestedLoadKeys[turnID] != loadKey else { return }
        requestedLoadKeys[turnID] = loadKey
        Task {
            await onLoadArtifacts?(turnID, loadKey)
            await onLoadTransitions?(turnID, loadKey)
        }
    }

    // MARK: - Rows

    @ViewBuilder
    private func rowView(
        _ row: ConsoleRow, entry: TurnEntry,
        toolExpanded: Bool, rawExpanded: Bool
    ) -> some View {
        switch row {
        case .jobHeader:
            EmptyView()
        case .message(let message):
            if message.role == "reasoning" {
                thinkingRow(
                    key: LiveMessage.key(
                        messageID: message.messageID,
                        role: message.role,
                        subagent: message.subagent
                    ),
                    text: message.text,
                    live: message.endedAt == nil
                )
            } else {
                MessageRowView(
                    message: message,
                    workdir: entry.turn.workdir,
                    onOpenFile: onOpenFile,
                    onOpenWebLink: onOpenWebLink
                )
            }
        case .live(let live):
            if live.role == "reasoning" {
                thinkingRow(key: live.id, text: live.text, live: live.isWriting)
            } else {
                LiveMessageRowView(live: live)
            }
        case .tool(let tool):
            let key = "\(entry.turn.turnID)/\(row.id)"
            ToolCallRowView(
                tool: tool,
                onOpenFile: onOpenFile,
                detailsExpanded: toolExpanded,
                rawExpanded: rawExpanded,
                onToggleDetails: {
                    if !expandedToolKeys.insert(key).inserted {
                        expandedToolKeys.remove(key)
                    }
                },
                onToggleRaw: {
                    if !expandedRawToolKeys.insert(key).inserted {
                        expandedRawToolKeys.remove(key)
                    }
                }
            )
        case .humanRequest(let request, let answers, let outcome):
            HumanRequestRecordRowView(request: request, answers: answers, outcome: outcome)
        case .formatter(let job, let ordinal):
            JobHeaderView(job: job, number: ordinal)
        case .artifact(let artifact):
            ArtifactTimelineRowView(artifact: artifact) {
                onOpenArtifact?(entry.turn.turnID, artifact.name)
            }
        case .verdict(let transition):
            VerdictTimelineRowView(text: ConsoleRowBuilder.verdictText(transition))
        case .finalResponse(let turn, let artifacts):
            FinalResponseRowView(
                turn: turn,
                artifacts: artifacts,
                onOpenFile: onOpenFile,
                onOpenWebLink: onOpenWebLink,
                onOpenArtifact: { artifact in
                    onOpenArtifact?(entry.turn.turnID, artifact.name)
                }
            )
        case .failure(let turn):
            TurnFailureRowView(turn: turn)
        }
    }

    private func thinkingRow(key: String, text: String, live: Bool) -> some View {
        let expanded = expandedThinkingKeys.contains(key)
        return VStack(alignment: .leading, spacing: 4) {
            Button {
                if expanded {
                    expandedThinkingKeys.remove(key)
                } else {
                    expandedThinkingKeys.insert(key)
                }
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: expanded ? "chevron.down" : "chevron.right")
                    Image(systemName: "brain")
                    Text("Thinking")
                    if live { ProgressView().controlSize(.mini) }
                }
                .font(.caption)
            }
            .buttonStyle(.plain)
            .foregroundStyle(palette.color(.textSecondary))
            if expanded {
                Text(text)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
                    .textSelection(.enabled)
            }
        }
    }
}

/// One turn row. Earlier turns stay on this single line until opened; the
/// current turn expands below it into jobs, tools, and messages.
struct TurnHeaderView: View {
    let entry: TurnEntry
    let number: Int
    let expanded: Bool
    let onToggle: () -> Void
    let onSelect: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        let isPad = UIDevice.current.userInterfaceIdiom == .pad
        return HStack(spacing: 0) {
            CampusIconButton(
                systemImage: expanded ? "chevron.down" : "chevron.right",
                accessibilityLabel: expanded
                    ? "Collapse Turn \(number)" : "Expand Turn \(number)",
                fontSize: 12,
                style: .quiet,
                action: onToggle
            )

            Button(action: onSelect) {
                CampusDataRow(
                    title: String(format: "Turn %02d", number),
                    detail: promptTitle,
                    titleStyle: .control,
                    titleColor: statusColor
                ) {
                    if entry.turn.isActive {
                        Text(TurnPresentation.statusLabel(entry.turn.status))
                            .campusTextStyle(.metadata)
                            .foregroundStyle(statusColor)
                    } else {
                        Text(TurnPresentation.duration(
                            startedAt: entry.turn.startedAt,
                            createdAt: entry.turn.createdAt,
                            finishedAt: entry.turn.finishedAt,
                            now: Date()
                        ))
                        .campusTextStyle(.metadata)
                        .foregroundStyle(palette.color(.textSecondary))
                    }
                }
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Show Turn \(number) details")
        }
        .padding(.leading, CampusSessionLayoutMetrics.turnHeaderLeadingOffset(isPad: isPad))
    }

    private var promptTitle: String? {
        entry.messages.first { $0.role == "user" && $0.origin == "podium" }?
            .text.split(separator: "\n", maxSplits: 1).first.map(String.init)
    }

    private var statusColor: Color {
        switch entry.turn.status {
        case "completed": return palette.color(.success)
        case "failed", "error": return palette.color(.failure)
        case "cancelled", "incomplete": return palette.color(.waiting)
        case "pending", "running": return entry.turn.waitKind != nil
            ? palette.color(.waiting)
            : palette.color(.activeText)
        default: return palette.color(.textSecondary)
        }
    }
}

/// A job line between its turn and the messages it produced.
struct JobHeaderView: View {
    let job: Job
    let number: Int

    @Environment(\.skinPalette) private var palette

    var body: some View {
        CampusDataRow(
            title: String(
                format: "Job %02d · %@",
                number,
                job.agent ?? job.provider ?? job.stepID ?? job.kind
            ),
            systemImage: TurnPresentation.statusSymbol(job.status),
            titleStyle: .command
        ) {
            if job.status == "running" || job.status == "pending" {
                Label(
                    TurnPresentation.statusLabel(job.status),
                    systemImage: "waveform.path.ecg"
                )
                .labelStyle(.titleAndIcon)
                .campusTextStyle(.metadata)
                .foregroundStyle(statusColor)
            } else {
                Text(TurnPresentation.duration(
                    startedAt: job.startedAt,
                    createdAt: job.createdAt,
                    finishedAt: job.finishedAt,
                    now: Date()
                ))
                .campusTextStyle(.metadata)
                .foregroundStyle(palette.color(.textSecondary))
            }
        }
    }

    private var statusColor: Color {
        switch job.status {
        case "completed": return palette.color(.success)
        case "failed", "error": return palette.color(.failure)
        case "waiting_human": return palette.color(.waiting)
        case "running", "pending": return palette.color(.activeText)
        default: return palette.color(.textSecondary)
        }
    }
}

/// One closed message. User input keeps the original request readable;
/// assistant text renders markdown, and reasoning uses the secondary style.
struct MessageRowView: View {
    let message: MessageItem
    /// The owning turn's workdir, so message file links resolve against it.
    let workdir: String?
    let onOpenFile: (FileOpenAction) -> Void
    /// One `http`/`https` link to open in the in-app web container.
    var onOpenWebLink: ((URL) -> Void)? = nil

    @Environment(\.skinPalette) private var palette

    var body: some View {
        switch message.role {
        case "user":
            VStack(alignment: .leading, spacing: 4) {
                Text(message.origin == "human" ? "Your answer" : "User request")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                if !message.attachments.isEmpty {
                    attachmentChips
                }
                Text(message.text)
                    .campusTextStyle(.body)
                    .textSelection(.enabled)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case "reasoning":
            VStack(alignment: .leading, spacing: 2) {
                Label("Thinking", systemImage: "brain")
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(message.text)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
                    .textSelection(.enabled)
            }
        case "system":
            VStack(alignment: .leading, spacing: 4) {
                Text("AUTO CHOOSE")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(message.text)
                    .campusTextStyle(.body)
                    .textSelection(.enabled)
            }
        default:
            MarkdownMessageText(
                text: message.text,
                workdir: workdir,
                onOpenFile: onOpenFile,
                onOpenWebLink: onOpenWebLink
            )
        }
    }

    /// The message's uploaded attachments, each opening the content page
    /// through the attachments endpoint (design §3.5).
    private var attachmentChips: some View {
        FlowLayoutCompat(spacing: 6) {
            ForEach(message.attachments, id: \.self) { name in
                Button {
                    onOpenFile(.attachment(name: name, sessionID: message.sessionID))
                } label: {
                    Label(name, systemImage: FSImages.isImageFile(name) ? "photo" : "paperclip")
                        .font(.caption)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .buttonStyle(.bordered)
            }
        }
        .accessibilityElement(children: .contain)
    }
}

/// Assistant text with its markdown interpreted. File-shaped links (`/abs`,
/// `~/home`, `file://` — api.md §13.4) are intercepted and pushed as content
/// pages; `http`/`https` links open the in-app web container (design
/// §4.4); every other link keeps the system behavior.
/// Message text renders through the block-level Campus markdown renderer
/// (issue #314 P2); the old inline-only AttributedString version squeezed
/// headings, lists and code into dense paragraphs. Link taps keep the
/// existing file/web routing through a transparent overlay.
struct MarkdownMessageText: View {
    let text: String
    var workdir: String? = nil
    var onOpenFile: (FileOpenAction) -> Void = { _ in }
    var onOpenWebLink: ((URL) -> Void)? = nil

    var body: some View {
        CampusMarkdownText(text: text)
    }
}

/// A simple wrapping layout for chips (the attachment row). SwiftUI lacks a
/// built-in flow layout before iOS 16; this one wraps rows manually.
struct FlowLayoutCompat<Content: View>: View {
    var spacing: CGFloat = 8
    @ViewBuilder let content: Content

    var body: some View {
        // Wrapping chips read fine as a vertical stack on phone widths; a
        // full flow layout buys nothing here since attachment counts per
        // message are small.
        VStack(alignment: .leading, spacing: spacing) {
            content
        }
    }
}

/// Streaming bubble: the readable text so far plus an activity marker.
struct LiveMessageRowView: View {
    let live: LiveMessage

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if live.role == "reasoning" {
                Text(live.text)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                Text(live.text.isEmpty ? " " : live.text)
                    .textSelection(.enabled)
                    .contentTransition(.opacity)
                    .animation(.easeOut(duration: 0.16), value: live.text)
            }
            if live.isWriting {
                HStack(spacing: 4) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Writing")
                        .font(.caption2)
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Tool call row: activity or completion mark, action, target, and elapsed
/// time. File-changing targets remain buttons into the content page.
struct ToolCallDisplayDetails: Equatable, Sendable {
    let inputSummary: String?
    let outputSummary: String?
    let contentPreview: String?
    let hasRaw: Bool
    let rawText: String?

    var isEmpty: Bool {
        inputSummary == nil && outputSummary == nil
            && contentPreview == nil && !hasRaw
    }

    static func make(
        for tool: ToolCallRecord, includeRawText: Bool = true
    ) -> ToolCallDisplayDetails {
        let rawObject = tool.raw?.objectValue
        let rawInput = rawObject?["rawInput"]
        let rawOutput = rawObject?["rawOutput"]
        let contentText = FileSummary.contentText(tool.content)
        let target = tool.targets?.arrayValue?.first?.stringValue

        let inputSummary = summary(rawInput) ?? derivedInput(
            action: tool.action, target: target, contentText: contentText
        )
        let outputSummary = summary(rawOutput) ?? derivedOutput(
            tool: tool, target: target, contentText: contentText
        )
        return ToolCallDisplayDetails(
            inputSummary: inputSummary,
            outputSummary: outputSummary,
            contentPreview: preview(contentText),
            hasRaw: tool.raw != nil,
            rawText: includeRawText ? tool.raw.flatMap { prettyJSON($0) } : nil
        )
    }

    private static func derivedInput(
        action: String, target: String?, contentText: String
    ) -> String? {
        guard target != nil else { return nil }
        if action == "write_file" {
            return "{ path, bytes: \(contentText.utf16.count) }"
        }
        if ["write_file", "edit_file", "read_file"].contains(action) {
            return "{ path }"
        }
        return nil
    }

    private static func derivedOutput(
        tool: ToolCallRecord, target: String?, contentText: String
    ) -> String? {
        guard target != nil else { return nil }
        let lineCount = contentText.isEmpty
            ? 0
            : contentText.split(separator: "\n", omittingEmptySubsequences: false).count
        switch tool.action {
        case "write_file":
            return "written · \(lineCount) lines"
        case "edit_file":
            let stats = FileSummary.diffStats(for: tool)
            guard stats.added != nil || stats.removed != nil else { return nil }
            return "edited · +\(stats.added ?? 0) -\(stats.removed ?? 0)"
        case "read_file":
            return "\(lineCount) lines"
        default:
            return nil
        }
    }

    private static func summary(_ value: JSONValue?) -> String? {
        guard let value, value != .null else { return nil }
        let text: String?
        if let string = value.stringValue {
            text = string
        } else {
            text = compactJSON(value)
        }
        let normalized = text?
            .components(separatedBy: .whitespacesAndNewlines)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
        guard let normalized, !normalized.isEmpty else { return nil }
        return truncate(normalized, limit: 120)
    }

    private static func preview(_ text: String) -> String? {
        guard !text.isEmpty else { return nil }
        let lines = text.components(separatedBy: "\n")
        let firstLines = lines.prefix(2).joined(separator: "\n")
        let suffix = lines.count > 2 ? " …" : ""
        return truncate(firstLines + suffix, limit: 600)
    }

    private static func truncate(_ text: String, limit: Int) -> String {
        guard text.count > limit else { return text }
        return String(text.prefix(limit)) + "…"
    }

    private static func compactJSON(_ value: JSONValue) -> String? {
        json(value, options: [.fragmentsAllowed, .sortedKeys])
    }

    private static func prettyJSON(_ value: JSONValue) -> String? {
        json(value, options: [.fragmentsAllowed, .prettyPrinted, .sortedKeys])
    }

    private static func json(
        _ value: JSONValue,
        options: JSONSerialization.WritingOptions
    ) -> String? {
        guard let data = try? JSONSerialization.data(
            withJSONObject: value.foundationObject,
            options: options
        ) else { return nil }
        return String(data: data, encoding: .utf8)
    }
}

struct ToolCallRowView: View {
    let tool: ToolCallRecord
    let onOpenFile: (FileOpenAction) -> Void
    var detailsExpanded = false
    var rawExpanded = false
    var onToggleDetails: () -> Void = {}
    var onToggleRaw: () -> Void = {}

    @Environment(\.skinPalette) private var palette

    /// The plausible file targets of a file-changing tool call.
    private var fileTargets: [String] {
        guard FileSummary.fileActions.contains(tool.action) else { return [] }
        return (tool.targets?.arrayValue?.compactMap { $0.stringValue } ?? [])
            .filter { FileTargets.isPlausibleFilePath($0) }
    }

    private var details: ToolCallDisplayDetails {
        ToolCallDisplayDetails.make(
            for: tool, includeRawText: detailsExpanded && rawExpanded
        )
    }

    var body: some View {
        // No extra vertical padding here (issue #315 T7): tool rows sit on
        // the same segment rhythm as every other row — bash output used to
        // read as double-spaced next to the message rows.
        VStack(alignment: .leading, spacing: 4) {
            toolHeader
            if !fileTargets.isEmpty {
                targetChips
            }
            if detailsExpanded {
                detailContent
            }
        }
        .accessibilityElement(children: .contain)
    }

    private var toolHeader: some View {
        CampusDataRow(
            title: tool.title ?? tool.name ?? tool.kind ?? "Tool call",
            customLeading: AnyView(toolStatusIndicator),
            titleStyle: .command,
            isExpanded: details.isEmpty ? nil : detailsExpanded,
            compactExpandableRow: true,
            onToggleExpansion: details.isEmpty ? nil : onToggleDetails
        ) {
            Text(tool.isTerminal
                ? TurnPresentation.duration(
                    startedAt: tool.startedAt,
                    createdAt: tool.startedAt ?? tool.endedAt ?? "",
                    finishedAt: tool.endedAt,
                    now: Date()
                )
                : tool.status == "pending" ? "Pending" : "Running")
                .campusTextStyle(.metadata)
                .foregroundStyle(tool.isTerminal
                    ? palette.color(.textSecondary)
                    : statusColor)
        }
        .contentShape(Rectangle())
    }

    @ViewBuilder
    private var toolStatusIndicator: some View {
        if tool.isTerminal {
            Image(systemName: TurnPresentation.statusSymbol(tool.status))
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(statusColor)
        } else if tool.status == "pending" {
            Image(systemName: "circle")
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(statusColor)
        } else {
            ProgressView()
                .controlSize(.mini)
                .tint(statusColor)
        }
    }

    @ViewBuilder
    private var detailContent: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let input = details.inputSummary {
                detailLine(label: "input", text: input)
            }
            if let output = details.outputSummary {
                detailLine(label: "output", text: output)
            }
            if let preview = details.contentPreview {
                Text(preview)
                    .font(.system(.caption, design: .monospaced))
                    .foregroundStyle(palette.color(.textSecondary))
                    .textSelection(.enabled)
                    .padding(8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(
                        palette.color(.codeBackground).opacity(0.55),
                        in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                    )
            }
            if details.hasRaw {
                Button {
                    onToggleRaw()
                } label: {
                    Label("Raw", systemImage: rawExpanded ? "chevron.down" : "chevron.right")
                        .campusTextStyle(.metadata)
                        .frame(maxWidth: .infinity, minHeight: 32, alignment: .leading)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.textSecondary))
                .accessibilityLabel(rawExpanded ? "Collapse Raw" : "Expand Raw")
                if rawExpanded, let rawText = details.rawText {
                    RawToolContentView(text: rawText)
                }
            }
        }
        .padding(.leading, 19)
        .padding(.top, 2)
    }

    private func detailLine(label: String, text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 4) {
            Text("↳ \(label)")
                .campusTextStyle(.metadata)
                .foregroundStyle(palette.color(.textSecondary))
            Text(text)
                .campusTextStyle(.metadata)
                .textSelection(.enabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var targetChips: some View {
        if !fileTargets.isEmpty {
            FlowLayoutCompat(spacing: 4) {
                ForEach(fileTargets, id: \.self) { target in
                    Button {
                        onOpenFile(.toolTarget(target, tool: tool))
                    } label: {
                        Label(FileTargets.basename(target), systemImage: "doc.text")
                            .campusTextStyle(.metadata)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.color(.textSecondary))
                }
            }
        }
    }

    private var statusColor: Color {
        switch tool.status {
        case "completed": return palette.color(.ok)
        case "failed": return palette.color(.err)
        case "cancelled": return palette.color(.warn)
        default: return palette.color(.info)
        }
    }
}

/// Keeps long JSON inside a fixed-height native text view. A full JSON dump
/// must not turn one reusable table cell into a page taller than the screen.
struct RawToolContentView: View {
    let text: String

    @Environment(\.skinPalette) private var palette

    private static let inlineCharacterLimit = 1_200
    private static let longContentHeight: CGFloat = 240

    var body: some View {
        Group {
            if text.count <= Self.inlineCharacterLimit {
                Text(text)
                    .font(.system(.caption2, design: .monospaced))
                    .foregroundStyle(palette.color(.textSecondary))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(8)
            } else {
                RawToolScrollableText(text: text, color: UIColor(palette.color(.textSecondary)))
                    .frame(height: Self.longContentHeight)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            palette.color(.codeBackground).opacity(0.55),
            in: RoundedRectangle(cornerRadius: 6, style: .continuous)
        )
    }
}

private struct RawToolScrollableText: UIViewRepresentable {
    let text: String
    let color: UIColor

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.isEditable = false
        view.isSelectable = true
        view.isScrollEnabled = true
        view.backgroundColor = .clear
        view.textContainerInset = UIEdgeInsets(top: 8, left: 8, bottom: 8, right: 8)
        view.textContainer.lineFragmentPadding = 0
        view.adjustsFontForContentSizeCategory = true
        view.font = UIFontMetrics(forTextStyle: .caption2).scaledFont(
            for: .monospacedSystemFont(ofSize: 11, weight: .regular)
        )
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        if view.text != text { view.text = text }
        view.textColor = color
    }
}

/// A human request record: question + the answer that resolved it, or a
/// waiting marker when the live banner is not showing it.
struct HumanRequestRecordRowView: View {
    let request: HumanRequestRecord
    let answers: [String]
    let outcome: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: "questionmark.bubble")
                    .foregroundStyle(palette.color(.warn))
                Text(request.title.isEmpty ? "Human request" : request.title)
                    .font(.subheadline.weight(.semibold))
            }
            if !request.description.isEmpty {
                Text(request.description)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            if !answers.isEmpty {
                ForEach(Array(answers.enumerated()), id: \.offset) { _, answer in
                    Label(answer, systemImage: "checkmark.circle")
                        .font(.footnote)
                        .textSelection(.enabled)
                }
            }
            Label(outcomeLabel, systemImage: outcomeSymbol)
                .font(.footnote)
                .foregroundStyle(palette.color(.textSecondary))
        }
        .padding(10)
        // The palette has no soft warn token, so the wash keeps its original
        // opacity over the warn color.
        .background(palette.color(.warn).opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }

    private var outcomeLabel: String {
        switch outcome {
        case "answered": return "Answered"
        case "waiting": return "Waiting"
        case "terminated": return "Terminated"
        case "cancelled": return "Cancelled"
        case "closed": return "The agent continued on its own"
        default: return outcome
        }
    }

    private var outcomeSymbol: String {
        switch outcome {
        case "answered": return "checkmark.circle"
        case "waiting": return "clock"
        case "closed": return "clock.arrow.circlepath"
        default: return "xmark.circle"
        }
    }
}

/// The turn's final response for completed turns.
struct FinalResponseRowView: View {
    let turn: Turn
    let artifacts: [ArtifactItem]
    let onOpenFile: (FileOpenAction) -> Void
    let onOpenWebLink: ((URL) -> Void)?
    let onOpenArtifact: (ArtifactItem) -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Result", systemImage: "checkmark.seal")
                .font(.caption)
                .foregroundStyle(palette.color(.ok))
            MarkdownMessageText(
                text: turn.response ?? "",
                workdir: turn.workdir,
                onOpenFile: onOpenFile,
                onOpenWebLink: onOpenWebLink
            )
            ForEach(artifacts) { artifact in
                Button {
                    onOpenArtifact(artifact)
                } label: {
                    Label(artifact.name, systemImage: "cylinder")
                        .font(.caption)
                }
                .buttonStyle(.plain)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        // The palette has no soft ok token, so the wash keeps its original
        // opacity over the ok color.
        .background(palette.color(.ok).opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}

struct ArtifactTimelineRowView: View {
    let artifact: ArtifactItem
    let onOpen: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Button(action: onOpen) {
            HStack(spacing: 8) {
                Image(systemName: "cylinder")
                Text(artifact.name)
                    .campusTextStyle(.command)
                Spacer(minLength: 6)
                Text(artifact.updateMode)
                    .campusTextStyle(.metadata)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

struct VerdictTimelineRowView: View {
    let text: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("VERDICT")
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.textSecondary))
            Text(text)
                .campusTextStyle(.body)
                .textSelection(.enabled)
        }
    }
}

struct TurnFailureRowView: View {
    let turn: Turn

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("TURN FAILED · error_code = \(turn.errorCode ?? "unknown")")
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.failure))
            if let message = turn.errorMessage, !message.isEmpty {
                Text(message)
                    .campusTextStyle(.body)
                    .textSelection(.enabled)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(palette.color(.failure).opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}
