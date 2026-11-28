import SwiftUI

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

    /// Alias used by the visible-turn window (issue #315 N6).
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
    /// The position to restore on the first fill (iPad window switch).
    /// Nil starts a newly opened session at the top. A saved bottom
    /// position resumes bottom-follow behavior.
    var savedReadingPosition: TimelineReadingPosition? = nil
    /// Reports the current position as the reader scrolls (nil on iPhone —
    /// positions are only kept per session on the Pad shell).
    var onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil
    /// The reader approached the top of the loaded content (issue #315):
    /// the model answers with the next older turn page, or ignores the call
    /// when a fetch is in flight or the session start is reached.
    var onLoadOlderTurns: (() -> Void)? = nil

    /// Gap below which the reader counts as sitting on the tail.
    private static let bottomThreshold: CGFloat = 40
    /// Tolerance when matching a turn's top edge against the viewport top.
    private static let anchorTolerance: CGFloat = 40
    /// Distance from the loaded content's top that asks for older turns —
    /// about a screen ahead, so the page usually lands before the reader
    /// reaches the edge.
    private static let olderLoadThreshold: CGFloat = 600

    @State private var contentBottomY: CGFloat = 0
    @State private var viewportFrame: CGRect = .zero
    @State private var rowFrames: [String: CGRect] = [:]
    /// Issue #315 N6: only turns inside this index window render their real
    /// sections; the window follows the reader so scrollTo never has to
    /// materialize the whole history.
    @State private var windowBaseIndex = 0
    @State private var windowAnchorTurnID: String? = nil
    @State private var followState = TimelineFollowState()
    @State private var unreadTail = false
    @State private var lastContentSignature = 0
    /// Turns start expanded. Frame updates never change a manual choice.
    @State private var collapsedTurnIDs: Set<String> = []
    @State private var expandedThinkingKeys: Set<String> = []
    /// The first-fill settle runs once, when the measurements for the
    /// current content exist — not on the first content-signature change,
    /// which never fires when the console data is already complete (the
    /// width switch keeps it in the holder above this view).
    @State private var firstFillSettled = false
    /// The row the reader sits on when an older page was requested — after
    /// that page prepends content above, the view scrolls this row back
    /// under the top edge so the reading position does not jump.
    @State private var olderLoadAnchorRowID: String? = nil

    @Environment(\.skinPalette) private var palette

    /// The visible turn window: 30 turns around the reading position (or
    /// the first 30 when nothing has anchored yet). Keeps a short history
    /// rendering cheaply and a long one scrollable without materializing
    /// every section.
    private var visibleWindow: [String] {
        let order = state.order
        guard !order.isEmpty else { return [] }
        let radius = 15
        var base = 0
        if let anchor = windowAnchorTurnID,
           let idx = order.firstIndex(of: anchor) {
            base = idx
        }
        let lower = max(0, base - radius)
        let upper = min(order.count, base + radius + 1)
        return Array(order[lower..<upper])
    }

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
                    ForEach(Array(visibleWindow.enumerated()), id: \.element) { windowIndex, turnID in
                        let index = state.order.firstIndex(of: turnID) ?? windowIndex
                        if let entry = state.turns[turnID] {
                            turnSection(entry, number: index + 1)
                                .id(turnID)
                        }
                    }
                    Color.clear.frame(height: 1).id("timeline-bottom")
                }
                .padding(.horizontal, CampusSessionLayoutMetrics.timelineInset(
                    isPad: UIDevice.current.userInterfaceIdiom == .pad
                ))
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
            // Issue #314 P1: dragging the timeline dismisses the keyboard.
            // The SwiftUI scrollDismissesKeyboard modifier segfaults this
            // runtime inside ScrollViewReader + LazyVStack, so the UIKit
            // dismiss mode is set on the backing scroll view instead.
            .background(ScrollViewKeyboardDismiss())
            .coordinateSpace(name: "timeline")
            .overlay(alignment: .bottom) {
                if unreadTail {
                    Button {
                        unreadTail = false
                        followState.requestBottomFollow()
                        // N6: point the window at the tail before jumping
                        // so the scroll target exists without materializing
                        // the whole history.
                        windowAnchorTurnID = state.order.last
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
                updateWindowAnchor()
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
                if followState.isNearBottom {
                    // Reading at the tail: keep the view pinned to the
                    // newest content (design §3.4).
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo("timeline-bottom", anchor: .bottom)
                    }
                } else {
                    unreadTail = true
                }
            }
            .onChange(of: followRequestID) { _, requestID in
                guard requestID > 0 else { return }
                unreadTail = false
                followState.requestBottomFollow()
                withAnimation(.easeOut(duration: 0.2)) {
                    proxy.scrollTo("timeline-bottom", anchor: .bottom)
                }
            }
            .onChange(of: state.order.count) { _, count in
                // An older page prepended turns above the reader. Put the
                // captured row back under the top edge so the position the
                // reader had stays on screen (issue #315).
                guard let anchor = olderLoadAnchorRowID, count > 0 else { return }
                olderLoadAnchorRowID = nil
                proxy.scrollTo(anchor, anchor: .top)
            }
        }
    }

    /// The topmost rendered turn whose frame reaches the viewport becomes
    /// the window anchor; the window then centers on the reader.
    private func updateWindowAnchor() {
        guard let topmost = TimelineReadingPosition.topmostTurn(
            in: rowFrames,
            viewportMinY: viewportFrame.minY,
            tolerance: Self.anchorTolerance
        ), topmost != windowAnchorTurnID else { return }
        windowAnchorTurnID = topmost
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
        followState.update(
            distanceToBottom: gap,
            threshold: Self.bottomThreshold
        )
        if followState.isNearBottom {
            unreadTail = false
        }
        updateOlderPages()
        reportReadingPosition()
    }

    /// Near the loaded content's top: ask the model for the older turn page
    /// (issue #315). The call is cheap to repeat — the model ignores it
    /// while a fetch is in flight or when the session start is reached. The
    /// row the reader sits on is captured once per pass; when the older
    /// content prepends, `state.order.count` changes and the handler scrolls
    /// that row back under the top edge so the position never jumps.
    private func updateOlderPages() {
        guard viewportFrame.minY < Self.olderLoadThreshold else {
            olderLoadAnchorRowID = nil
            return
        }
        if olderLoadAnchorRowID == nil {
            olderLoadAnchorRowID = TimelineReadingPosition.topmostTurn(
                in: rowFrames,
                viewportMinY: viewportFrame.minY,
                tolerance: Self.anchorTolerance
            ) ?? state.order.first
        }
        onLoadOlderTurns?()
    }

    /// The one-time first fill: the console opens on the latest turn (the
    /// tail), while a saved position restores its visible row. Returns
    /// false while the measurements are not in yet, so this runs on the
    /// first preference pass that has them.
    private func settleFirstFill(proxy: ScrollViewProxy) -> Bool {
        guard !state.order.isEmpty, viewportFrame != .zero else { return false }
        firstFillSettled = true
        let target = TimelineReadingPosition.initialScrollTarget(
            for: savedReadingPosition,
            followRequested: followRequestID > 0
        )
        followState.settle(at: target)
        switch target {
        case .top:
            windowAnchorTurnID = state.order.first
        case .bottom:
            windowAnchorTurnID = state.order.last
            proxy.scrollTo("timeline-bottom", anchor: .bottom)
        case .row(let anchor):
            windowAnchorTurnID = anchor
            proxy.scrollTo(anchor, anchor: .top)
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
        onReadingPositionChanged(TimelineReadingPosition(
            anchorRowID: TimelineReadingPosition.nearestAnchor(
                in: rowFrames,
                viewportMinY: viewportFrame.minY,
                tolerance: Self.anchorTolerance
            ),
            atBottom: followState.isNearBottom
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
                + (artifactsByTurn[entry.turn.turnID] ?? []).filter {
                    !($0.content ?? "").isEmpty
                }.count
                + (transitionsByTurn[entry.turn.turnID] ?? []).count
            for message in entry.messages {
                textVolume += message.text.count
            }
            for live in entry.liveMessages {
                textVolume += live.text.count
            }
            for artifact in artifactsByTurn[entry.turn.turnID] ?? [] {
                textVolume += artifact.content?.count ?? 0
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
    private func turnSection(_ entry: TurnEntry, number: Int) -> some View {
        let expanded = isTurnExpanded(entry.turn.turnID)
        let artifacts = artifactsByTurn[entry.turn.turnID] ?? []
        let transitions = transitionsByTurn[entry.turn.turnID] ?? []
        let segments = ConsoleRowBuilder.segments(
            for: entry, artifacts: artifacts, transitions: transitions
        )
        VStack(alignment: .leading, spacing: 10) {
            measuredRow(anchorID(turnID: entry.turn.turnID, rowID: "header")) {
                TurnHeaderView(
                    entry: entry,
                    number: number,
                    expanded: expanded,
                    onToggle: { toggleTurn(entry.turn.turnID) },
                    onSelect: { onOpenTurnDetails?(entry.turn.turnID) }
                )
            }
            if expanded {
                VStack(alignment: .leading, spacing: 10) {
                    artifactsHeaderRow(entry)
                    ForEach(segments) { segment in
                        VStack(alignment: .leading, spacing: 8) {
                            if let header = segment.header,
                               case .jobHeader(let job, let ordinal) = header {
                                measuredRow(anchorID(turnID: entry.turn.turnID, rowID: header.id)) {
                                    JobHeaderView(
                                        job: job,
                                        number: ordinal
                                    )
                                }
                            }
                            ForEach(segment.nodes) { node in
                                switch node {
                                case .row(let row):
                                    measuredRow(anchorID(turnID: entry.turn.turnID, rowID: row.id)) {
                                        rowView(row, entry: entry)
                                    }
                                case .subagentGroup(let group):
                                    subagentGroupView(group, entry: entry)
                                }
                            }
                        }
                    }
                    ForEach(ConsoleRowBuilder.tailRows(for: entry, artifacts: artifacts)) { row in
                        measuredRow(anchorID(turnID: entry.turn.turnID, rowID: row.id)) {
                            rowView(row, entry: entry)
                        }
                    }
                }
                .padding(.leading, CampusSessionLayoutMetrics.expandedTurnInset)
            }
        }
        .padding(.vertical, 4)
        // The turn's artifacts load once per load key change (status or
        // finished-job count moves — mid-turn writes surface without
        // waiting for the turn to end).
        .task(id: "artifacts-\(entry.turn.turnID)-\(artifactsLoadKey?(entry) ?? entry.turn.status)") {
            let loadKey = artifactsLoadKey?(entry) ?? entry.turn.status
            await onLoadArtifacts?(entry.turn.turnID, loadKey)
            await onLoadTransitions?(entry.turn.turnID, loadKey)
        }
    }

    private func isTurnExpanded(_ turnID: String) -> Bool {
        !collapsedTurnIDs.contains(turnID)
    }

    private func toggleTurn(_ turnID: String) {
        if isTurnExpanded(turnID) {
            collapsedTurnIDs.insert(turnID)
        } else {
            collapsedTurnIDs.remove(turnID)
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

    /// The producing job's artifact chips. The API version is an opaque
    /// update identifier, so it is not presented as a numeric revision.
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
                        CampusButton(
                            title: artifact.name,
                            systemImage: "cylinder",
                            style: .secondary
                        ) {
                            onOpenArtifact?(entry.turn.turnID, artifact.name)
                        }
                        .accessibilityLabel("Preview artifact \(artifact.name)")
                    }
                }
            }
        }
    }

    // MARK: - Rows

    private func subagentGroupView(
        _ group: SubagentGroup,
        entry: TurnEntry
    ) -> some View {
        let key = ConsoleRowBuilder.collapseKey(turnID: entry.turn.turnID, group: group)
        return VStack(alignment: .leading, spacing: 8) {
            measuredRow(anchorID(turnID: entry.turn.turnID, rowID: group.id)) {
                Button {
                    onToggleGroup(key)
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: collapsedGroups.contains(key)
                            ? "chevron.right" : "chevron.down")
                            .font(.caption.weight(.semibold))
                        Image(systemName: "shippingbox")
                            .font(.caption)
                        Text(group.name)
                            .font(.subheadline.weight(.semibold))
                        Spacer()
                        Text("\(group.rows.count) items")
                            .font(.caption)
                            .foregroundStyle(palette.color(.textSecondary))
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
                            rowView(row, entry: entry)
                        }
                    }
                }
                .padding(.leading, 14)
            }
        }
        .padding(10)
        .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 10))
    }

    @ViewBuilder
    private func rowView(_ row: ConsoleRow, entry: TurnEntry) -> some View {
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
                thinkingRow(key: live.id, text: live.text, live: true)
            } else {
                LiveMessageRowView(live: live)
            }
        case .tool(let tool):
            ToolCallRowView(tool: tool, onOpenFile: onOpenFile)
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
        TimelineView(.periodic(from: .now, by: 1)) { context in
            HStack(spacing: 0) {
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
                                now: context.date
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
        TimelineView(.periodic(from: .now, by: 1)) { context in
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
                        now: context.date
                    ))
                    .campusTextStyle(.metadata)
                    .foregroundStyle(palette.color(.textSecondary))
                }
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

/// Tool call row: activity or completion mark, action, target, and elapsed
/// time. File-changing targets remain buttons into the content page.
struct ToolCallDisplayDetails: Equatable, Sendable {
    let inputSummary: String?
    let outputSummary: String?
    let contentPreview: String?
    let rawText: String?

    var isEmpty: Bool {
        inputSummary == nil && outputSummary == nil
            && contentPreview == nil && rawText == nil
    }

    static func make(for tool: ToolCallRecord) -> ToolCallDisplayDetails {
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
            rawText: tool.raw.flatMap { prettyJSON($0) }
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

    @Environment(\.skinPalette) private var palette
    @State private var detailsExpanded = false
    @State private var rawExpanded = false

    /// The plausible file targets of a file-changing tool call.
    private var fileTargets: [String] {
        guard FileSummary.fileActions.contains(tool.action) else { return [] }
        return (tool.targets?.arrayValue?.compactMap { $0.stringValue } ?? [])
            .filter { FileTargets.isPlausibleFilePath($0) }
    }

    private var details: ToolCallDisplayDetails {
        ToolCallDisplayDetails.make(for: tool)
    }

    var body: some View {
        // No extra vertical padding here (issue #315 T7): tool rows sit on
        // the same segment rhythm as every other row — bash output used to
        // read as double-spaced next to the message rows.
        VStack(alignment: .leading, spacing: 4) {
            toolHeader
            targetChips
            if detailsExpanded {
                detailContent
            }
        }
        .accessibilityElement(children: .contain)
    }

    private var toolHeader: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            CampusDataRow(
                title: tool.title ?? tool.name ?? tool.kind ?? "Tool call",
                customLeading: AnyView(toolStatusIndicator),
                titleStyle: .command,
                isExpanded: details.isEmpty ? nil : detailsExpanded,
                onToggleExpansion: details.isEmpty ? nil : { detailsExpanded.toggle() }
            ) {
                Text(tool.isTerminal
                    ? TurnPresentation.duration(
                        startedAt: tool.startedAt,
                        createdAt: tool.startedAt ?? tool.endedAt ?? "",
                        finishedAt: tool.endedAt,
                        now: context.date
                    )
                    : "Active")
                    .campusTextStyle(.metadata)
                    .foregroundStyle(tool.isTerminal
                        ? palette.color(.textSecondary)
                        : statusColor)
            }
            .contentShape(Rectangle())
        }
    }

    @ViewBuilder
    private var toolStatusIndicator: some View {
        if tool.isTerminal {
            Image(systemName: TurnPresentation.statusSymbol(tool.status))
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
            if let rawText = details.rawText {
                Button {
                    rawExpanded.toggle()
                } label: {
                    Label("Raw", systemImage: rawExpanded ? "chevron.down" : "chevron.right")
                        .campusTextStyle(.metadata)
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.textSecondary))
                if rawExpanded {
                    Text(rawText)
                        .font(.system(.caption2, design: .monospaced))
                        .foregroundStyle(palette.color(.textSecondary))
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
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
