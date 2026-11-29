import SwiftUI
import UIKit

/// A table row represents one visible console record. Long turns therefore
/// reuse cells for their messages and tool calls, not just for turn headers.
struct NativeTimelineRow: Equatable, Identifiable {
    enum Kind: Equatable {
        case turnHeader(Turn, number: Int, expanded: Bool, prompt: String?)
        case artifacts(count: Int)
        case jobHeader(Job, number: Int)
        case groupHeader(name: String, count: Int, collapsed: Bool, key: String)
        case record(
            ConsoleRow, inGroup: Bool, lastInGroup: Bool,
            thinkingExpanded: Bool, toolExpanded: Bool, rawExpanded: Bool
        )
    }

    let id: String
    let turnID: String
    let kind: Kind
}

struct NativeTimelineSection: Equatable {
    let turnID: String
    let rows: [NativeTimelineRow]
    var revision = 0
}

/// A live turn normally adds rows at its end. Keep its existing cells and
/// update only the rows whose content changed.
struct NativeTimelineAppendPlan: Equatable {
    let changedRows: [Int]
    let appendedRows: Range<Int>

    static func make(before: [NativeTimelineRow], after: [NativeTimelineRow]) -> Self? {
        guard after.count >= before.count,
              before.indices.allSatisfy({ before[$0].id == after[$0].id }) else { return nil }
        return Self(
            changedRows: before.indices.filter { before[$0] != after[$0] },
            appendedRows: before.count..<after.count
        )
    }
}

/// Dragging away from the tail pauses automatic following until the reader
/// returns to the bottom or explicitly requests the new messages.
struct NativeTimelineFollowState {
    private(set) var isUserScrollingHistory: Bool

    init(savedPosition: TimelineReadingPosition? = nil) {
        isUserScrollingHistory = savedPosition?.atBottom == false
    }

    mutating func userBeganDragging() { isUserScrollingHistory = true }

    mutating func userEndedDragging(atBottom: Bool) {
        if atBottom { isUserScrollingHistory = false }
    }

    mutating func followRequested() { isUserScrollingHistory = false }

    func shouldFollow(incrementalContent: Bool) -> Bool {
        incrementalContent && !isUserScrollingHistory
    }
}

/// Builds the table's data from one turn. A terminal turn can keep its
/// section until its data or a disclosure choice actually changes.
enum NativeTimelineRows {
    static func section(
        for entry: TurnEntry,
        number: Int,
        artifacts: [ArtifactItem],
        transitions: [TransitionRecord],
        turnExpanded: Bool,
        collapsedGroups: Set<String>,
        expandedThinking: Set<String>,
        expandedTools: Set<String> = [],
        expandedRawTools: Set<String> = [],
        showsArtifacts: Bool
    ) -> NativeTimelineSection {
        let turnID = entry.turn.turnID
        func row(_ id: String, _ kind: NativeTimelineRow.Kind) -> NativeTimelineRow {
            NativeTimelineRow(id: "\(turnID)/\(id)", turnID: turnID, kind: kind)
        }
        func record(_ item: ConsoleRow, inGroup: Bool, lastInGroup: Bool) -> NativeTimelineRow {
            let thinkingKey: String?
            switch item {
            case .message(let message) where message.role == "reasoning":
                thinkingKey = LiveMessage.key(
                    messageID: message.messageID, role: message.role,
                    subagent: message.subagent
                )
            case .live(let message) where message.role == "reasoning":
                thinkingKey = message.id
            default:
                thinkingKey = nil
            }
            let toolKey = "\(turnID)/\(item.id)"
            return row(item.id, .record(
                item, inGroup: inGroup, lastInGroup: lastInGroup,
                thinkingExpanded: thinkingKey.map { expandedThinking.contains($0) } ?? false,
                toolExpanded: expandedTools.contains(toolKey),
                rawExpanded: expandedRawTools.contains(toolKey)
            ))
        }

        let prompt = entry.messages.first {
            $0.role == "user" && $0.origin == "podium"
        }?.text.split(separator: "\n", maxSplits: 1).first.map(String.init)
        var rows = [row("header", .turnHeader(
            entry.turn, number: number, expanded: turnExpanded, prompt: prompt
        ))]
        guard turnExpanded else {
            return NativeTimelineSection(turnID: turnID, rows: rows)
        }
        if showsArtifacts, !artifacts.isEmpty {
            rows.append(row("artifacts", .artifacts(count: artifacts.count)))
        }
        for segment in ConsoleRowBuilder.segments(
            for: entry, artifacts: artifacts, transitions: transitions
        ) {
            if let header = segment.header,
               case .jobHeader(let job, let ordinal) = header {
                rows.append(row(header.id, .jobHeader(job, number: ordinal)))
            }
            for node in segment.nodes {
                switch node {
                case .row(let item):
                    rows.append(record(item, inGroup: false, lastInGroup: false))
                case .subagentGroup(let group):
                    let key = ConsoleRowBuilder.collapseKey(turnID: turnID, group: group)
                    let collapsed = collapsedGroups.contains(key)
                    rows.append(row(group.id, .groupHeader(
                        name: group.name, count: group.rows.count,
                        collapsed: collapsed, key: key
                    )))
                    if !collapsed {
                        for (index, item) in group.rows.enumerated() {
                            rows.append(record(
                                item, inGroup: true,
                                lastInGroup: index == group.rows.count - 1
                            ))
                        }
                    }
                }
            }
        }
        for item in ConsoleRowBuilder.tailRows(for: entry, artifacts: artifacts) {
            rows.append(record(item, inGroup: false, lastInGroup: false))
        }
        return NativeTimelineSection(turnID: turnID, rows: rows)
    }
}

/// Keeps already assembled terminal sections while live updates arrive.
/// A streaming turn is rebuilt when its content changes; completed turns
/// are only revisited when their metadata, row counts, artifacts, or a
/// disclosure choice changes.
@MainActor
final class NativeTimelineSectionStore {
    private struct Stored {
        let entry: TurnEntry
        let artifacts: [ArtifactItem]
        let transitions: [TransitionRecord]
        let expanded: Bool
        let collapsedGroups: Set<String>
        let expandedThinking: Set<String>
        let expandedTools: Set<String>
        let expandedRawTools: Set<String>
        let showsArtifacts: Bool
        let section: NativeTimelineSection
    }

    private var saved: [String: Stored] = [:]
    private var nextRevision = 0

    func sections(
        state: TimelineState,
        artifactsByTurn: [String: [ArtifactItem]],
        transitionsByTurn: [String: [TransitionRecord]],
        collapsedTurns: Set<String>,
        collapsedGroups: Set<String>,
        expandedThinking: Set<String>,
        expandedTools: Set<String> = [],
        expandedRawTools: Set<String> = [],
        showsArtifacts: Bool
    ) -> [NativeTimelineSection] {
        var result: [NativeTimelineSection] = []
        for (index, turnID) in state.order.enumerated() {
            guard let entry = state.turns[turnID] else { continue }
            let artifacts = artifactsByTurn[turnID] ?? []
            let transitions = transitionsByTurn[turnID] ?? []
            let expanded = !collapsedTurns.contains(turnID)
            let prefix = "\(turnID)/"
            let turnExpandedTools = Set(expandedTools.filter { $0.hasPrefix(prefix) })
            let turnExpandedRawTools = Set(expandedRawTools.filter { $0.hasPrefix(prefix) })
            if let previous = saved[turnID],
               previous.artifacts == artifacts,
               previous.transitions == transitions,
               previous.expanded == expanded,
               previous.collapsedGroups == collapsedGroups,
               previous.expandedThinking == expandedThinking,
               previous.expandedTools == turnExpandedTools,
               previous.expandedRawTools == turnExpandedRawTools,
               previous.showsArtifacts == showsArtifacts,
               previous.section.rows.first == NativeTimelineRow(
                   id: "\(turnID)/header", turnID: turnID,
                   kind: .turnHeader(
                       entry.turn, number: index + 1, expanded: expanded,
                       prompt: entry.messages.first {
                           $0.role == "user" && $0.origin == "podium"
                       }?.text.split(separator: "\n", maxSplits: 1).first.map(String.init)
                   )
               ),
               (entry.turn.isTerminal
                    ? Self.sameTerminalContent(previous.entry, entry)
                    : previous.entry == entry) {
                result.append(previous.section)
                continue
            }
            var section = NativeTimelineRows.section(
                for: entry, number: index + 1,
                artifacts: artifacts, transitions: transitions,
                turnExpanded: expanded,
                collapsedGroups: collapsedGroups,
                expandedThinking: expandedThinking,
                expandedTools: turnExpandedTools,
                expandedRawTools: turnExpandedRawTools,
                showsArtifacts: showsArtifacts
            )
            nextRevision += 1
            section.revision = nextRevision
            saved[turnID] = Stored(
                entry: entry, artifacts: artifacts, transitions: transitions,
                expanded: expanded, collapsedGroups: collapsedGroups,
                expandedThinking: expandedThinking, expandedTools: turnExpandedTools,
                expandedRawTools: turnExpandedRawTools, showsArtifacts: showsArtifacts,
                section: section
            )
            result.append(section)
        }
        let loadedIDs = Set(state.order)
        saved = saved.filter { loadedIDs.contains($0.key) }
        return result
    }

    private static func sameTerminalContent(_ before: TurnEntry, _ after: TurnEntry) -> Bool {
        before.turn == after.turn
            && before.messages.count == after.messages.count
            && before.messages.last == after.messages.last
            && before.jobs.count == after.jobs.count
            && before.jobs.last == after.jobs.last
            && before.toolCalls == after.toolCalls
            && before.humanRequests.count == after.humanRequests.count
            && before.humanRequests.last == after.humanRequests.last
            && before.usage.count == after.usage.count
            && before.usage.last == after.usage.last
            && before.liveMessages == after.liveMessages
    }
}

/// Reports the viewport change after UIKit has laid out the table. This is
/// when the keyboard changes the visible height of the session timeline.
final class TimelineTableView: UITableView {
    var onViewportHeightChange: ((TimelineTableView) -> Void)?
    private var previousViewportHeight: CGFloat = 0

    override func layoutSubviews() {
        super.layoutSubviews()
        let height = bounds.height
        let previous = previousViewportHeight
        previousViewportHeight = height
        if previous > 0, height > 0, abs(height - previous) > 0.5 {
            onViewportHeightChange?(self)
        }
    }
}

/// Reuses UIKit cells while SwiftUI continues to own the appearance and
/// actions of each record. Heights are measured by the table and reused as
/// estimates until the row's content or available width changes.
struct NativeTimelineTable: UIViewRepresentable {
    let sections: [NativeTimelineSection]
    let palette: SkinPalette
    let content: (NativeTimelineRow) -> AnyView
    let onLoadOlder: (() async -> Void)?
    let onVisibleTurn: (String) -> Void
    let onReadingPosition: ((TimelineReadingPosition) -> Void)?
    let onUnreadChange: (Bool) -> Void
    let savedPosition: TimelineReadingPosition?
    let followRequestID: Int
    let contentUpdateID: Int

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> TimelineTableView {
        let table = TimelineTableView(frame: .zero, style: .plain)
        table.backgroundColor = .clear
        table.separatorStyle = .none
        table.rowHeight = UITableView.automaticDimension
        table.estimatedRowHeight = 64
        table.sectionHeaderHeight = .leastNormalMagnitude
        table.sectionFooterHeight = .leastNormalMagnitude
        table.keyboardDismissMode = .interactive
        table.dataSource = context.coordinator
        table.delegate = context.coordinator
        let coordinator = context.coordinator
        table.onViewportHeightChange = { [weak coordinator] table in
            coordinator?.viewportHeightDidChange(table)
        }
        table.register(UITableViewCell.self, forCellReuseIdentifier: "timeline")
        let refresh = UIRefreshControl()
        refresh.addTarget(context.coordinator, action: #selector(Coordinator.refresh), for: .valueChanged)
        table.refreshControl = refresh
        context.coordinator.table = table
        context.coordinator.sections = sections
        return table
    }

    func updateUIView(_ table: TimelineTableView, context: Context) {
        context.coordinator.update(self, table: table)
    }

    @MainActor
    final class Coordinator: NSObject, UITableViewDataSource, UITableViewDelegate {
        var parent: NativeTimelineTable
        weak var table: UITableView?
        var sections: [NativeTimelineSection] = []
        private var heights: [String: CGFloat] = [:]
        private var width: CGFloat = 0
        private var initialPositionApplied = false
        private var initialPositionSettled = false
        private var lastFollowRequest = 0
        private var lastContentUpdateID = 0
        private var followState: NativeTimelineFollowState
        private var reportedPosition: TimelineReadingPosition?
        private var reportedUnread: Bool?
        private var isApplyingBatch = false
        private var pendingUpdate: NativeTimelineTable?

        init(_ parent: NativeTimelineTable) {
            self.parent = parent
            followState = NativeTimelineFollowState(savedPosition: parent.savedPosition)
        }

        func numberOfSections(in tableView: UITableView) -> Int { sections.count }

        func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
            sections[section].rows.count
        }

        func tableView(
            _ tableView: UITableView, cellForRowAt indexPath: IndexPath
        ) -> UITableViewCell {
            let cell = tableView.dequeueReusableCell(withIdentifier: "timeline", for: indexPath)
            cell.selectionStyle = .none
            cell.backgroundColor = .clear
            let row = sections[indexPath.section].rows[indexPath.row]
            let content = parent.content(row)
            let palette = parent.palette
            cell.contentConfiguration = UIHostingConfiguration {
                content.environment(\.skinPalette, palette)
            }
            .margins(.all, 0)
            .minSize(height: 0)
            .background(.clear)
            return cell
        }

        func tableView(
            _ tableView: UITableView, estimatedHeightForRowAt indexPath: IndexPath
        ) -> CGFloat {
            heights[sections[indexPath.section].rows[indexPath.row].id] ?? 64
        }

        func tableView(
            _ tableView: UITableView, willDisplay cell: UITableViewCell, forRowAt indexPath: IndexPath
        ) {
            let row = sections[indexPath.section].rows[indexPath.row]
            heights[row.id] = cell.bounds.height
            let callback = parent.onVisibleTurn
            DispatchQueue.main.async { callback(row.turnID) }
        }

        func scrollViewDidScroll(_ scrollView: UIScrollView) {
            reportPosition()
        }

        func scrollViewWillBeginDragging(_ scrollView: UIScrollView) {
            followState.userBeganDragging()
        }

        func scrollViewDidEndDragging(_ scrollView: UIScrollView, willDecelerate: Bool) {
            if !willDecelerate { finishUserScroll() }
        }

        func scrollViewDidEndDecelerating(_ scrollView: UIScrollView) {
            finishUserScroll()
        }

        func viewportHeightDidChange(_ table: UITableView) {
            guard !followState.isUserScrollingHistory,
                  !table.isDragging, !table.isDecelerating else { return }
            let bottom = max(
                -table.adjustedContentInset.top,
                table.contentSize.height - table.bounds.height + table.adjustedContentInset.bottom
            )
            if abs(table.contentOffset.y - bottom) > 0.5 {
                table.setContentOffset(CGPoint(x: 0, y: bottom), animated: false)
            }
        }

        private func finishUserScroll() {
            guard let table else { return }
            followState.userEndedDragging(atBottom: isNearBottom(table))
            if !followState.isUserScrollingHistory { setUnread(false) }
            reportPosition()
        }

        private func isNearBottom(_ table: UITableView) -> Bool {
            table.contentSize.height - table.contentOffset.y - table.bounds.height
                - table.adjustedContentInset.bottom < 40
        }

        private func firstVisible(_ table: UITableView) -> (id: String, offset: CGFloat)? {
            guard let indexPath = table.indexPathsForVisibleRows?.min(),
                  sections.indices.contains(indexPath.section),
                  sections[indexPath.section].rows.indices.contains(indexPath.row) else { return nil }
            let row = sections[indexPath.section].rows[indexPath.row]
            return (row.id, table.contentOffset.y - table.rectForRow(at: indexPath).minY)
        }

        private func indexPath(for id: String) -> IndexPath? {
            for (sectionIndex, section) in sections.enumerated() {
                if let rowIndex = section.rows.firstIndex(where: { $0.id == id }) {
                    return IndexPath(row: rowIndex, section: sectionIndex)
                }
            }
            return nil
        }

        private func restore(_ position: (id: String, offset: CGFloat)?, in table: UITableView) {
            guard let position, let indexPath = indexPath(for: position.id) else { return }
            table.layoutIfNeeded()
            let desired = table.rectForRow(at: indexPath).minY + position.offset
            let maximum = max(-table.adjustedContentInset.top,
                table.contentSize.height - table.bounds.height + table.adjustedContentInset.bottom)
            table.setContentOffset(CGPoint(
                x: 0, y: min(max(desired, -table.adjustedContentInset.top), maximum)
            ), animated: false)
        }

        private func scrollToBottom(_ table: UITableView, animated: Bool) {
            guard let last = sections.indices.last,
                  let row = sections[last].rows.indices.last else { return }
            table.scrollToRow(at: IndexPath(row: row, section: last), at: .bottom, animated: animated)
        }

        func update(_ next: NativeTimelineTable, table: UITableView) {
            if isApplyingBatch {
                pendingUpdate = next
                return
            }
            let oldSections = sections
            let oldPalette = parent.palette
            let wasNearBottom = isNearBottom(table)
            let incrementalContent = next.contentUpdateID > lastContentUpdateID
            lastContentUpdateID = next.contentUpdateID
            let position = firstVisible(table)
            var contentChanged = false
            var tailChanged = oldSections.last?.turnID != next.sections.last?.turnID
                || oldSections.last?.revision != next.sections.last?.revision
            parent = next
            if width != table.bounds.width {
                width = table.bounds.width
                heights.removeAll()
                sections = next.sections
                table.reloadData()
                restore(position, in: table)
            } else if !oldSections.isEmpty,
                      oldPalette == next.palette,
                      next.sections.count > oldSections.count,
                      Array(next.sections.suffix(oldSections.count).map(\.turnID))
                        == oldSections.map(\.turnID) {
                let inserted = next.sections.count - oldSections.count
                sections = next.sections
                contentChanged = true
                tailChanged = false
                isApplyingBatch = true
                UIView.performWithoutAnimation {
                    table.performBatchUpdates {
                        table.insertSections(IndexSet(integersIn: 0..<inserted), with: .none)
                    } completion: { _ in
                        let headers = table.indexPathsForVisibleRows?.filter {
                            $0.section >= inserted && $0.row == 0
                        } ?? []
                        UIView.performWithoutAnimation {
                            table.reloadRows(at: headers, with: .none)
                        }
                        if next.followRequestID > self.lastFollowRequest {
                            self.followState.followRequested()
                            self.scrollToBottom(table, animated: false)
                            self.setUnread(false)
                        } else {
                            self.restore(position, in: table)
                        }
                        self.lastFollowRequest = next.followRequestID
                        self.reportPosition()
                        self.finishBatch(in: table)
                    }
                }
            } else if oldSections.map(\.turnID) != next.sections.map(\.turnID)
                || oldPalette != next.palette {
                contentChanged = true
                sections = next.sections
                table.reloadData()
                if initialPositionApplied, !wasNearBottom { restore(position, in: table) }
            } else {
                sections = next.sections
                var changed = [IndexPath]()
                var appended = [IndexPath]()
                var requiresReload = false
                for index in next.sections.indices
                where oldSections[index].revision != next.sections[index].revision {
                    let before = oldSections[index].rows
                    let after = next.sections[index].rows
                    guard let plan = NativeTimelineAppendPlan.make(before: before, after: after) else {
                        requiresReload = true
                        break
                    }
                    for row in plan.changedRows {
                        heights.removeValue(forKey: after[row].id)
                        changed.append(IndexPath(row: row, section: index))
                    }
                    appended += plan.appendedRows.map { IndexPath(row: $0, section: index) }
                }
                if requiresReload {
                    contentChanged = true
                    heights.removeAll()
                    UIView.performWithoutAnimation { table.reloadData() }
                    if !wasNearBottom { restore(position, in: table) }
                } else if !appended.isEmpty || !changed.isEmpty {
                    contentChanged = true
                    isApplyingBatch = true
                    let animatesAppendedRows = initialPositionSettled
                        && incrementalContent && !appended.isEmpty
                    let applyRows: () -> Void = {
                        table.performBatchUpdates {
                            table.insertRows(at: appended, with: animatesAppendedRows ? .fade : .none)
                            table.reloadRows(at: changed, with: .none)
                        } completion: { _ in
                            if next.followRequestID > self.lastFollowRequest {
                                self.followState.followRequested()
                                self.scrollToBottom(table, animated: animatesAppendedRows)
                                self.setUnread(false)
                            } else if self.followState.shouldFollow(
                                incrementalContent: incrementalContent && tailChanged
                            ) {
                                self.scrollToBottom(table, animated: animatesAppendedRows)
                            } else {
                                self.restore(position, in: table)
                                if incrementalContent && tailChanged { self.setUnread(true) }
                            }
                            self.lastFollowRequest = next.followRequestID
                            self.reportPosition()
                            self.finishBatch(in: table)
                        }
                    }
                    if animatesAppendedRows {
                        applyRows()
                    } else {
                        UIView.performWithoutAnimation { applyRows() }
                    }
                }
            }

            if isApplyingBatch {
                return
            }

            if !initialPositionApplied, !sections.isEmpty {
                initialPositionApplied = true
                DispatchQueue.main.async { [weak self, weak table] in
                    guard let self, let table else { return }
                    table.layoutIfNeeded()
                    if let saved = next.savedPosition, !saved.atBottom,
                       let id = saved.anchorRowID, let indexPath = self.indexPath(for: id) {
                        table.scrollToRow(at: indexPath, at: .top, animated: false)
                    } else {
                        self.scrollToBottom(table, animated: false)
                    }
                    self.initialPositionSettled = true
                    self.reportPosition()
                }
            } else if initialPositionApplied, next.followRequestID > lastFollowRequest {
                followState.followRequested()
                scrollToBottom(table, animated: true)
                setUnread(false)
            } else if contentChanged, tailChanged, incrementalContent,
                      followState.isUserScrollingHistory {
                setUnread(true)
            } else if contentChanged, tailChanged,
                      followState.shouldFollow(incrementalContent: incrementalContent) {
                scrollToBottom(table, animated: false)
            }
            lastFollowRequest = next.followRequestID
        }

        private func finishBatch(in table: UITableView) {
            DispatchQueue.main.async { [weak self, weak table] in
                guard let self, let table else { return }
                let pending = self.pendingUpdate
                self.pendingUpdate = nil
                self.isApplyingBatch = false
                if let pending { self.update(pending, table: table) }
            }
        }

        private func reportPosition() {
            guard let table, initialPositionSettled else { return }
            let nearBottom = isNearBottom(table)
            if nearBottom && !followState.isUserScrollingHistory { setUnread(false) }
            let position = TimelineReadingPosition(
                anchorRowID: firstVisible(table)?.id,
                atBottom: nearBottom
            )
            guard reportedPosition != position else { return }
            reportedPosition = position
            let callback = parent.onReadingPosition
            DispatchQueue.main.async { callback?(position) }
        }

        private func setUnread(_ unread: Bool) {
            guard reportedUnread != unread else { return }
            reportedUnread = unread
            let callback = parent.onUnreadChange
            DispatchQueue.main.async { callback(unread) }
        }

        @objc func refresh() {
            guard let table else { return }
            Task { [weak self, weak table] in
                await self?.parent.onLoadOlder?()
                table?.refreshControl?.endRefreshing()
            }
        }
    }
}
