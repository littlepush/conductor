import SwiftUI

/// One saved reading position (design §3.6: scroll positions stay per
/// session; §3.3: the width switch returns to the same session and detail).
/// The anchor is the content row (turn header, message, tool call, human
/// request or final response) sitting nearest above the viewport's top —
/// row granularity, so the position mid-way through a long turn comes
/// back to the same row even though a pixel offset cannot be replayed.
struct TimelineReadingPosition: Equatable, Sendable {
    /// The composite row id (`<turnID>/<rowID>`) the reader is on.
    let anchorRowID: String?
    /// True when the reader sat on the tail; restoring then just follows
    /// the bottom like a fresh open would.
    let atBottom: Bool
}

/// The message timeline shared by both devices: turns in order, each with
/// its sub-agent groups, tool rows, human request records and the streaming
/// bubbles. Follows the reading-position rules from the design: while the
/// user is at the bottom, new content keeps the view pinned there; once the
/// user scrolls up, content stops moving and a "new messages" pill appears.
///
/// Bottom detection compares two measurements inside the scroll's named
/// coordinate space (which moves with the content): the content's own
/// bottom edge (constant per content) and the viewport's bottom edge
/// (moves with scrolling). The gap between them is the distance from the
/// tail — a small gap means the reader is at the bottom. Streaming text
/// that appends to an existing bubble also counts as new content via the
/// content signature.
///
/// The container can save and restore the reading position (`iPad` window
/// switches rebuild this view): every row (turn header, message, tool,
/// request, final response) reports its frame, the position is the row
/// whose top edge sits nearest above the viewport's top, and restoring
/// scrolls that row back under the top edge — message granularity, so a
/// position mid-way through a long turn comes back to the same row.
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
    /// Builds a turn's artifact load key (turn status + finished job
    /// count) — provided by the console model.
    var artifactsLoadKey: ((TurnEntry) -> String)? = nil
    /// Loads a turn's artifacts when its load key changes (turn id, key).
    var onLoadArtifacts: ((String, String) async -> Void)? = nil
    /// Opens one artifact's preview (turn id, artifact name).
    var onOpenArtifact: ((String, String) -> Void)? = nil
    /// Opens a turn's artifact list page (turn id).
    var onOpenArtifacts: ((String) -> Void)? = nil
    /// The position to restore on the first fill (iPad window switch).
    /// Nil or `atBottom` restores the normal bottom-follow behavior.
    var savedReadingPosition: TimelineReadingPosition? = nil
    /// Reports the current position as the reader scrolls (nil on iPhone —
    /// positions are only kept per session on the Pad shell).
    var onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil

    /// Gap below which the reader counts as sitting on the tail.
    private static let bottomThreshold: CGFloat = 240
    /// Tolerance when matching a turn's top edge against the viewport top.
    private static let anchorTolerance: CGFloat = 40

    @State private var contentBottomY: CGFloat = 0
    @State private var viewportFrame: CGRect = .zero
    @State private var rowFrames: [String: CGRect] = [:]
    @State private var isNearBottom = true
    @State private var unreadTail = false
    @State private var lastContentSignature = 0
    /// The first-fill settle runs once, when the measurements for the
    /// current content exist — not on the first content-signature change,
    /// which never fires when the console data is already complete (the
    /// width switch keeps it in the holder above this view).
    @State private var firstFillSettled = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    if state.order.isEmpty {
                        Text("No messages yet. Send the first input below.")
                            .font(.footnote)
                            .foregroundStyle(palette.color(.textSecondary))
                            .frame(maxWidth: .infinity, alignment: .center)
                            .padding(.top, 40)
                    }
                    ForEach(state.order, id: \.self) { turnID in
                        if let entry = state.turns[turnID] {
                            turnSection(entry)
                                .id(turnID)
                        }
                    }
                    Color.clear.frame(height: 1).id("timeline-bottom")
                }
                .padding(.horizontal)
                .padding(.vertical, 8)
                // The content's bottom edge: measured inside the named space,
                // so it reports the content height, not the viewport.
                .background(
                    GeometryReader { geometry in
                        Color.clear.preference(
                            key: TimelineContentBottomKey.self,
                            value: geometry.frame(in: .named("timeline")).maxY
                        )
                    }
                )
            }
            .coordinateSpace(name: "timeline")
            .overlay(alignment: .bottom) {
                if unreadTail {
                    Button {
                        unreadTail = false
                        isNearBottom = true
                        withAnimation {
                            proxy.scrollTo("timeline-bottom", anchor: .bottom)
                        }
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
            // The viewport's rect inside the content-anchored space: its
            // top edge moves with scrolling, its height is the viewport's.
            .background(
                GeometryReader { geometry in
                    Color.clear.preference(
                        key: TimelineViewportFrameKey.self,
                        value: geometry.frame(in: .named("timeline"))
                    )
                }
            )
            .onPreferenceChange(TimelineContentBottomKey.self) { value in
                contentBottomY = value
                recomputeFollow(proxy: proxy)
            }
            .onPreferenceChange(TimelineViewportFrameKey.self) { value in
                viewportFrame = value
                recomputeFollow(proxy: proxy)
            }
            .onPreferenceChange(TimelineRowFrameKey.self) { value in
                rowFrames = value
                recomputeFollow(proxy: proxy)
            }
            .onChange(of: contentSignature) { signature in
                // Streaming appends change the signature without adding rows.
                guard signature != lastContentSignature else { return }
                let firstContent = lastContentSignature == 0
                lastContentSignature = signature
                if firstContent && !firstFillSettled {
                    // Content arrived before the first measurement pass —
                    // the settle (below) places the reader once the
                    // preferences land; scrolling here would race it.
                    return
                }
                if isNearBottom {
                    // Reading at the tail: keep the view pinned to the
                    // newest content (design §3.4).
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo("timeline-bottom", anchor: .bottom)
                    }
                } else {
                    unreadTail = true
                }
            }
        }
    }

    private func recomputeFollow(proxy: ScrollViewProxy) {
        if !firstFillSettled {
            guard settleFirstFill(proxy: proxy) else { return }
            // The settle scrolled; the current measurements predate it. Wait
            // for the next measurement pass before reporting the position —
            // an early report would overwrite the saved entry this restore
            // just consumed.
            return
        }
        let gap = contentBottomY - viewportFrame.maxY
        isNearBottom = gap < Self.bottomThreshold
        if isNearBottom {
            unreadTail = false
        }
        reportReadingPosition()
    }

    /// The one-time first fill: with a saved mid-content position, scroll
    /// its anchor turn under the viewport top (the width switch rebuilt this
    /// view — design §3.3/§3.6); otherwise land on the tail like a fresh
    /// open. Returns false while the measurements are not in yet, so the
    /// settle runs on the first preference pass that has them.
    private func settleFirstFill(proxy: ScrollViewProxy) -> Bool {
        guard !state.order.isEmpty, viewportFrame != .zero else { return false }
        firstFillSettled = true
        if let saved = savedReadingPosition, !saved.atBottom,
           let anchor = saved.anchorRowID {
            proxy.scrollTo(anchor, anchor: .top)
        } else {
            proxy.scrollTo("timeline-bottom", anchor: .bottom)
        }
        return true
    }

    /// Reports the current position to the container: the measured row
    /// whose top edge sits nearest above (or within the tolerance of) the
    /// viewport's top — the row the reader is looking at. The selection is
    /// order-independent, so it works however the frames happened to
    /// materialize in the lazy stack.
    private func reportReadingPosition() {
        guard let onReadingPositionChanged else { return }
        var candidate: String?
        var candidateMinY = CGFloat.infinity
        for (anchor, frame) in rowFrames
        where frame.minY <= viewportFrame.minY + Self.anchorTolerance {
            if candidate == nil || frame.minY > candidateMinY {
                candidate = anchor
                candidateMinY = frame.minY
            }
        }
        onReadingPositionChanged(TimelineReadingPosition(
            anchorRowID: candidate,
            atBottom: isNearBottom
        ))
    }

    /// Rows plus text volume: grows when rows arrive AND when streaming
    /// text appends to an existing bubble, so long outputs raise the pill
    /// while the user reads above.
    private var contentSignature: Int {
        var rows = 0
        var textVolume = 0
        for entry in state.turns.values {
            rows += entry.messages.count + entry.liveMessages.count
                + entry.toolCalls.count + entry.humanRequests.count
            for message in entry.messages {
                textVolume += message.text.count
            }
            for live in entry.liveMessages {
                textVolume += live.text.count
            }
        }
        return rows * 1_000_000 + textVolume
    }

    // MARK: - Turn section

    /// The composite scroll-anchor id of one row: turn-scoped so ids from
    /// different turns can never collide in the reader's namespace.
    private func anchorID(turnID: String, rowID: String) -> String {
        "\(turnID)/\(rowID)"
    }

    /// One anchor element: tagged for `scrollTo` and measuring its own
    /// frame inside the scroll space (the reading-position row — design
    /// §3.6: per-session positions at row granularity, so a position
    /// mid-way through a long turn comes back to the same row).
    private func measuredRow<Content: View>(
        _ anchor: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        content()
            .id(anchor)
            .background(
                GeometryReader { geometry in
                    Color.clear.preference(
                        key: TimelineRowFrameKey.self,
                        value: [anchor: geometry.frame(in: .named("timeline"))]
                    )
                }
            )
    }

    @ViewBuilder
    private func turnSection(_ entry: TurnEntry) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            measuredRow(anchorID(turnID: entry.turn.turnID, rowID: "header")) {
                TurnHeaderView(entry: entry)
            }
            artifactsHeaderRow(entry)
            let groups = ConsoleRowBuilder.groups(for: entry)
            ForEach(groups) { group in
                if group.isMain {
                    ForEach(group.rows) { row in
                        measuredRow(anchorID(turnID: entry.turn.turnID, rowID: row.id)) {
                            rowView(row, workdir: entry.turn.workdir)
                        }
                    }
                    artifactChips(entry: entry, jobID: nil)
                } else {
                    let key = ConsoleRowBuilder.collapseKey(turnID: entry.turn.turnID, group: group)
                    VStack(alignment: .leading, spacing: 8) {
                        measuredRow(anchorID(turnID: entry.turn.turnID, rowID: "group-\(group.id)")) {
                            Button {
                                onToggleGroup(key)
                            } label: {
                                HStack(spacing: 6) {
                                    Image(systemName: collapsedGroups.contains(key) ? "chevron.right" : "chevron.down")
                                        .font(.caption.weight(.semibold))
                                    Text(group.displayName)
                                        .font(.subheadline.weight(.semibold))
                                    Text("\(group.rows.count) items")
                                        .font(.caption)
                                        .foregroundStyle(palette.color(.textSecondary))
                                    Spacer()
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(palette.color(.textPrimary))
                        }
                        if !collapsedGroups.contains(key) {
                            VStack(alignment: .leading, spacing: 8) {
                                ForEach(group.rows) { row in
                                    measuredRow(anchorID(turnID: entry.turn.turnID, rowID: row.id)) {
                                        rowView(row, workdir: entry.turn.workdir)
                                    }
                                }
                                artifactChips(entry: entry, jobID: group.jobID)
                            }
                            .padding(.leading, 14)
                        }
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel("Sub-agent \(group.subagent ?? "")")
                }
            }
        }
        .padding(.vertical, 4)
        // The turn's artifacts load once per load key change (status or
        // finished-job count moves — mid-turn writes surface without
        // waiting for the turn to end).
        .task(id: "artifacts-\(entry.turn.turnID)-\(artifactsLoadKey?(entry) ?? entry.turn.status)") {
            await onLoadArtifacts?(
                entry.turn.turnID,
                artifactsLoadKey?(entry) ?? entry.turn.status
            )
        }
    }

    /// The turn's "Artifacts" entry (design plate 59): shown once the turn
    /// has loaded artifacts; opens the turn's artifact list page.
    @ViewBuilder
    private func artifactsHeaderRow(_ entry: TurnEntry) -> some View {
        let artifacts = artifactsByTurn[entry.turn.turnID] ?? []
        if !artifacts.isEmpty, let onOpenArtifacts {
            Button {
                onOpenArtifacts(entry.turn.turnID)
            } label: {
                Label("Artifacts (\(artifacts.count))", systemImage: "cylinder")
                    .font(.caption.weight(.medium))
            }
            .buttonStyle(.bordered)
            .accessibilityLabel("This turn's artifacts")
        }
    }

    /// The producing job's artifact chips (design plate 01: "plan v1").
    /// Nil job id (the main agent's plain rows) never carries chips —
    /// artifacts always belong to a job.
    private func artifactChips(entry: TurnEntry, jobID: String?) -> some View {
        let artifacts = jobID.map { id in
            (artifactsByTurn[entry.turn.turnID] ?? []).filter { $0.jobID == id }
        } ?? []
        return Group {
            if !artifacts.isEmpty {
                FlowLayoutCompat(spacing: 6) {
                    ForEach(artifacts) { artifact in
                        Button {
                            onOpenArtifact?(entry.turn.turnID, artifact.name)
                        } label: {
                            Label("\(artifact.name) v\(artifact.version)", systemImage: "cylinder")
                                .font(.caption2)
                                .lineLimit(1)
                        }
                        .buttonStyle(.bordered)
                        .accessibilityLabel("Preview artifact \(artifact.name)")
                    }
                }
            }
        }
    }

    // MARK: - Rows

    @ViewBuilder
    private func rowView(_ row: ConsoleRow, workdir: String?) -> some View {
        switch row {
        case .message(let message):
            MessageRowView(
                message: message,
                workdir: workdir,
                onOpenFile: onOpenFile,
                onOpenWebLink: onOpenWebLink
            )
        case .live(let live):
            LiveMessageRowView(live: live)
        case .tool(let tool):
            ToolCallRowView(tool: tool, onOpenFile: onOpenFile)
        case .humanRequest(let request, let answer):
            HumanRequestRecordRowView(request: request, answer: answer)
        case .finalResponse(let turn):
            FinalResponseRowView(turn: turn)
        }
    }
}

/// Reports the content's own bottom edge inside the scroll coordinate space.
private struct TimelineContentBottomKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}

/// Reports the viewport's rect inside the content-anchored space — the top
/// edge moves as the user scrolls; the height is the viewport's.
private struct TimelineViewportFrameKey: PreferenceKey {
    static var defaultValue: CGRect = .zero
    static func reduce(value: inout CGRect, nextValue: () -> CGRect) {
        // One viewport reports; the union stays stable if several do.
        value = value.isNull ? nextValue() : value.union(nextValue())
    }
}

/// Collects each materialized anchor row's frame inside the scroll
/// coordinate space (the reading-position anchor reads it). Keys are the
/// composite `<turnID>/<rowID>` anchors.
private struct TimelineRowFrameKey: PreferenceKey {
    static var defaultValue: [String: CGRect] = [:]
    static func reduce(value: inout [String: CGRect], nextValue: () -> [String: CGRect]) {
        value.merge(nextValue()) { current, _ in current }
    }
}

/// Turn header: STEP n/m for orchestrated turns, provider or template,
/// status, and the stop/error line for failures.
struct TurnHeaderView: View {
    let entry: TurnEntry

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 8, height: 8)
                if let template = entry.turn.templateName, entry.turn.stepsTotal ?? 1 > 1 {
                    Text(template)
                        .font(.subheadline.weight(.semibold))
                } else if let provider = entry.turn.provider {
                    Text(provider)
                        .font(.subheadline.weight(.semibold))
                }
                if let steps = entry.turn.stepsTotal, steps > 1 {
                    Text("Steps \(executedSteps)/\(steps)")
                        .font(.caption)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                Spacer()
                Text(entry.turn.createdAt)
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
                    .lineLimit(1)
            }
            if entry.turn.status == "failed" || entry.turn.status == "incomplete" {
                Label {
                    Text(entry.turn.errorMessage ?? entry.turn.errorCode ?? "The turn ended with an error.")
                        .font(.footnote)
                } icon: {
                    Image(systemName: "exclamationmark.triangle.fill")
                }
                .foregroundStyle(palette.color(.err))
            }
        }
    }

    /// Distinct executed step count: deduplicated `step_id` over top-level
    /// step jobs (api.md §4.2b numerator rule).
    private var executedSteps: Int {
        Set(entry.jobs.filter { $0.kind == "step" }.compactMap { $0.stepID }).count
    }

    private var statusColor: Color {
        switch entry.turn.status {
        case "completed": return palette.color(.ok)
        case "failed", "incomplete": return palette.color(.err)
        case "cancelled", "terminated": return palette.color(.warn)
        case "pending", "running": return entry.turn.waitKind != nil ? palette.color(.warn) : palette.color(.info)
        default: return palette.color(.textSecondary)
        }
    }
}

/// One closed message. User input reads as a highlighted card with tappable
/// attachment chips; assistant text renders its markdown so file-shaped
/// links open the content page (api.md §13.4); reasoning as secondary text.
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
                if message.origin == "human" {
                    Label("Your answer", systemImage: "person.crop.circle")
                        .font(.caption)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                if !message.attachments.isEmpty {
                    attachmentChips
                }
                Text(message.text)
                    .textSelection(.enabled)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(palette.color(.accentSoft), in: RoundedRectangle(cornerRadius: 10))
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
                        .lineLimit(1)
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
struct MarkdownMessageText: View {
    let text: String
    let workdir: String?
    let onOpenFile: (FileOpenAction) -> Void
    var onOpenWebLink: ((URL) -> Void)? = nil

    var body: some View {
        Group {
            if let rendered = try? AttributedString(
                markdown: text,
                options: AttributedString.MarkdownParsingOptions(
                    interpretedSyntax: .inlineOnlyPreservingWhitespace
                )
            ) {
                Text(rendered)
            } else {
                Text(text)
            }
        }
        .textSelection(.enabled)
        .environment(\.openURL, OpenURLAction { url in
            if let path = FileTargets.filePathFromHref(url.absoluteString) {
                onOpenFile(.absolutePath(path, workdir: workdir))
                return .handled
            }
            if WebLinkRouter.opensInApp(url), let onOpenWebLink {
                onOpenWebLink(url)
                return .handled
            }
            return .systemAction
        })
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
            }
            HStack(spacing: 4) {
                ProgressView()
                    .controlSize(.small)
                Text("Writing")
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Compact tool call row: icon, name, status chip, and — for file-changing
/// actions — one chip per file target that opens the content page (api.md
/// §13.4: timeline tool rows are one of the three file entries).
struct ToolCallRowView: View {
    let tool: ToolCallRecord
    let onOpenFile: (FileOpenAction) -> Void

    @Environment(\.skinPalette) private var palette

    /// The plausible file targets of a file-changing tool call.
    private var fileTargets: [String] {
        guard FileSummary.fileActions.contains(tool.action) else { return [] }
        return (tool.targets?.arrayValue?.compactMap { $0.stringValue } ?? [])
            .filter { FileTargets.isPlausibleFilePath($0) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Image(systemName: "wrench.and.screwdriver")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(tool.title ?? tool.name ?? tool.kind ?? "Tool call")
                    .font(.subheadline)
                    .lineLimit(1)
                Spacer()
                Text(tool.status)
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(statusColor.opacity(0.15), in: Capsule())
                    .foregroundStyle(statusColor)
            }
            targetChips
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 10)
        .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 8))
        .accessibilityElement(children: .combine)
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
                            .font(.caption2)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                    .buttonStyle(.bordered)
                }
            }
        }
    }

    private var statusColor: Color {
        switch tool.status {
        case "success": return palette.color(.ok)
        case "error", "timeout": return palette.color(.err)
        case "cancelled", "aborted": return palette.color(.warn)
        default: return palette.color(.info)
        }
    }
}

/// A human request record: question + the answer that resolved it, or a
/// waiting marker when the live banner is not showing it.
struct HumanRequestRecordRowView: View {
    let request: HumanRequestRecord
    let answer: String?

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
            if let answer, !answer.isEmpty {
                Label(answer, systemImage: "checkmark.circle")
                    .font(.footnote)
                    .textSelection(.enabled)
            } else if request.closedAt != nil {
                Label("The agent continued on its own", systemImage: "clock.arrow.circlepath")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .padding(10)
        // The palette has no soft warn token, so the wash keeps its original
        // opacity over the warn color.
        .background(palette.color(.warn).opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}

/// The turn's final response for completed turns.
struct FinalResponseRowView: View {
    let turn: Turn

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Result", systemImage: "checkmark.seal")
                .font(.caption)
                .foregroundStyle(palette.color(.ok))
            Text(turn.response ?? "")
                .textSelection(.enabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        // The palette has no soft ok token, so the wash keeps its original
        // opacity over the ok color.
        .background(palette.color(.ok).opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}
