import SwiftUI
import UIKit
import XCTest
@testable import c_major_ios

@MainActor
final class NativeTimelineTableTests: XCTestCase {
    func testDownwardPanFinishesKeyboardDismissalOnce() {
        let timeline = NativeTimelineTable(
            sections: [], palette: SkinPalette(.silver),
            content: { _ in AnyView(EmptyView()) }, onLoadOlder: nil,
            onVisibleTurn: { _ in }, onReadingPosition: nil,
            onUnreadChange: { _ in }, savedPosition: nil,
            followRequestID: 0, contentUpdateID: 0
        )
        let coordinator = timeline.makeCoordinator()
        let window = KeyboardDismissWindow(frame: CGRect(x: 0, y: 0, width: 402, height: 874))
        let view = UIView(frame: window.bounds)
        window.addSubview(view)
        let gesture = DownwardPanGestureRecognizer()
        view.addGestureRecognizer(gesture)

        gesture.dragDistance = 39
        coordinator.handleTimelinePan(gesture)
        XCTAssertEqual(window.dismissals, 0)
        gesture.dragDistance = 80
        coordinator.handleTimelinePan(gesture)
        coordinator.handleTimelinePan(gesture)
        XCTAssertEqual(window.dismissals, 1)
    }

    func testCollapsedToolCellsUseCompactHeightInTheTable() throws {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let statuses = ["pending", "in_progress", "completed", "failed", "cancelled"]
        state.turns["tn_2"]?.toolCalls = (0..<5).map { index in
            ToolCallRecord(
                toolCallID: "tool-\(index)", turnID: "tn_2", jobID: nil,
                subagent: nil, title: "Bash", name: "bash", kind: nil,
                action: "other", status: statuses[index], targets: nil,
                content: nil, startedAt: "2026-11-01T10:00:00Z",
                endedAt: index < 2 ? nil : "2026-11-01T10:00:01Z",
                raw: .object(["rawInput": .string("pwd")])
            )
        }
        let timeline = MessageTimelineView(
            state: state, collapsedGroups: [], onToggleGroup: { _ in },
            onOpenFile: { _ in }
        )
        .environment(\.skinPalette, SkinPalette(.silver))
        let host = UIHostingController(rootView: timeline)
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 402, height: 874))
        window.rootViewController = host
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        host.view.frame = window.bounds
        host.view.layoutIfNeeded()

        func findTable(in view: UIView) -> UITableView? {
            if let table = view as? UITableView { return table }
            for child in view.subviews {
                if let table = findTable(in: child) { return table }
            }
            return nil
        }
        let table = try XCTUnwrap(findTable(in: host.view))
        table.layoutIfNeeded()
        XCTAssertEqual(table.keyboardDismissMode, .interactive)
        XCTAssertEqual(table.numberOfRows(inSection: 0), 6)
        let heights = (1..<6).map { table.rectForRow(at: IndexPath(row: $0, section: 0)).height }
        XCTAssertTrue(heights.allSatisfy { $0 <= 32 }, "tool row heights: \(heights)")
        let toolCalls = try XCTUnwrap(state.turns["tn_2"]?.toolCalls)
        let statusList = VStack(spacing: 0) {
            ForEach(toolCalls, id: \.toolCallID) { tool in
                ToolCallRowView(tool: tool, onOpenFile: { _ in })
            }
        }
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 346)
        .background(Color.white)
        let image = try XCTUnwrap(ImageRenderer(content: statusList).uiImage)
        let attachment = XCTAttachment(image: image)
        attachment.name = "Tool status rows"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    func testFollowStatePausesForManualScrollAndResumesAtBottomOrButton() {
        var follow = NativeTimelineFollowState()
        XCTAssertTrue(follow.shouldFollow(incrementalContent: true))
        XCTAssertFalse(follow.shouldFollow(incrementalContent: false))

        follow.userBeganDragging()
        follow.userEndedDragging(atBottom: false)
        XCTAssertTrue(follow.isUserScrollingHistory)
        XCTAssertFalse(follow.shouldFollow(incrementalContent: true))

        follow.followRequested()
        XCTAssertFalse(follow.isUserScrollingHistory)
        XCTAssertTrue(follow.shouldFollow(incrementalContent: true))

        follow.userBeganDragging()
        follow.userEndedDragging(atBottom: true)
        XCTAssertTrue(follow.shouldFollow(incrementalContent: true))
    }

    func testSavedHistoryPositionStartsWithFollowingPaused() {
        var follow = NativeTimelineFollowState(savedPosition: TimelineReadingPosition(
            anchorRowID: "tn_1/m1", atBottom: false
        ))
        XCTAssertFalse(follow.shouldFollow(incrementalContent: true))
        follow.followRequested()
        XCTAssertTrue(follow.shouldFollow(incrementalContent: true))
    }

    func testMessagesAndSubagentRecordsHaveSeparateTableRows() {
        var entry = TurnEntry(turn: Fixtures.runningTurn())
        entry.messages = [
            Fixtures.messageItem(id: 1, text: "main", turnID: "tn_2"),
            Fixtures.messageItem(id: 2, text: "scout one", subagent: "scout", turnID: "tn_2"),
            Fixtures.messageItem(id: 3, text: "scout two", subagent: "scout", turnID: "tn_2"),
        ]

        let section = NativeTimelineRows.section(
            for: entry, number: 1, artifacts: [], transitions: [],
            turnExpanded: true, collapsedGroups: [],
            expandedThinking: [], showsArtifacts: false
        )

        XCTAssertEqual(section.rows.map(\.id), [
            "tn_2/header", "tn_2/m1", "tn_2/subscout", "tn_2/m2", "tn_2/m3"
        ])
        XCTAssertEqual(Set(section.rows.map(\.id)).count, section.rows.count)
    }

    func testCollapsingOneTurnRemovesItsContentRows() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn())
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(id: 1, text: "visible", turnID: "tn_2")
        )
        let store = NativeTimelineSectionStore()
        let expanded = store.sections(
            state: state, artifactsByTurn: [:], transitionsByTurn: [:],
            collapsedTurns: [], collapsedGroups: [],
            expandedThinking: [], showsArtifacts: false
        )
        let collapsed = store.sections(
            state: state, artifactsByTurn: [:], transitionsByTurn: [:],
            collapsedTurns: ["tn_2"], collapsedGroups: [],
            expandedThinking: [], showsArtifacts: false
        )

        XCTAssertEqual(expanded[0].rows.count, 2)
        XCTAssertEqual(collapsed[0].rows.map(\.id), ["tn_2/header"])
    }

    func testStreamingChangeKeepsOtherTurnSectionsAndHeightsStable() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_1"))
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let store = NativeTimelineSectionStore()

        func sections() -> [NativeTimelineSection] {
            store.sections(
                state: state, artifactsByTurn: [:], transitionsByTurn: [:],
                collapsedTurns: [], collapsedGroups: [],
                expandedThinking: [], showsArtifacts: false
            )
        }

        let before = sections()
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(id: 1, text: "new content", turnID: "tn_2")
        )
        let after = sections()

        XCTAssertEqual(after[0].revision, before[0].revision)
        XCTAssertNotEqual(after[1].revision, before[1].revision)
        XCTAssertEqual(after[1].rows.last?.id, "tn_2/m1")
    }

    func testLiveAppendKeepsExistingRowsAndAddsOnlyTheNewRow() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn())
        let store = NativeTimelineSectionStore()

        func rows() -> [NativeTimelineRow] {
            store.sections(
                state: state, artifactsByTurn: [:], transitionsByTurn: [:],
                collapsedTurns: [], collapsedGroups: [],
                expandedThinking: [], showsArtifacts: false
            )[0].rows
        }

        let before = rows()
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(id: 1, text: "new content", turnID: "tn_2")
        )
        let plan = NativeTimelineAppendPlan.make(before: before, after: rows())

        XCTAssertEqual(plan?.changedRows, [])
        XCTAssertEqual(plan?.appendedRows, 1..<2)
    }

    func testRemovingRowsRequiresAFullTableRefresh() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn())
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(id: 1, text: "content", turnID: "tn_2")
        )
        let store = NativeTimelineSectionStore()
        func rows(collapsed: Bool) -> [NativeTimelineRow] {
            store.sections(
                state: state, artifactsByTurn: [:], transitionsByTurn: [:],
                collapsedTurns: collapsed ? ["tn_2"] : [], collapsedGroups: [],
                expandedThinking: [], showsArtifacts: false
            )[0].rows
        }

        XCTAssertNil(NativeTimelineAppendPlan.make(
            before: rows(collapsed: false), after: rows(collapsed: true)
        ))
    }

    func testTerminalSectionRefreshesWhenAnEarlierToolTimeChanges() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_2"))
        let first = Fixtures.toolCallEvent(
            seq: 1, eventID: "tool_1", toolCallID: "first", status: "completed"
        )
        let second = Fixtures.toolCallEvent(
            seq: 2, eventID: "tool_2", toolCallID: "second", status: "completed"
        )
        TimelineReducer.applyEvent(&state, event: first, frameTurnID: "tn_2", frameJobID: nil)
        TimelineReducer.applyEvent(&state, event: second, frameTurnID: "tn_2", frameJobID: nil)
        let store = NativeTimelineSectionStore()
        func section() -> NativeTimelineSection {
            store.sections(
                state: state, artifactsByTurn: [:], transitionsByTurn: [:],
                collapsedTurns: [], collapsedGroups: [], expandedThinking: [],
                showsArtifacts: false
            )[0]
        }
        let before = section()
        let previous = state.turns["tn_2"]!.toolCalls[0]
        state.turns["tn_2"]!.toolCalls[0] = previous.replacingTiming(
            startedAt: "2026-11-01T09:00:00.000Z", endedAt: previous.endedAt
        )
        let after = section()

        XCTAssertNotEqual(after.revision, before.revision)
    }

    func testExpandingToolChangesOnlyItsRow() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_2"))
        let first = Fixtures.toolCallEvent(
            seq: 1, eventID: "tool_1", toolCallID: "first", status: "completed"
        )
        let second = Fixtures.toolCallEvent(
            seq: 2, eventID: "tool_2", toolCallID: "second", status: "completed"
        )
        TimelineReducer.applyEvent(&state, event: first, frameTurnID: "tn_2", frameJobID: nil)
        TimelineReducer.applyEvent(&state, event: second, frameTurnID: "tn_2", frameJobID: nil)
        let store = NativeTimelineSectionStore()
        func rows(expandedTools: Set<String>) -> [NativeTimelineRow] {
            store.sections(
                state: state, artifactsByTurn: [:], transitionsByTurn: [:],
                collapsedTurns: [], collapsedGroups: [], expandedThinking: [],
                expandedTools: expandedTools, showsArtifacts: false
            )[0].rows
        }

        let before = rows(expandedTools: [])
        let after = rows(expandedTools: ["tn_2/tfirst"])
        let plan = NativeTimelineAppendPlan.make(before: before, after: after)
        XCTAssertEqual(plan?.changedRows.map { after[$0].id }, ["tn_2/tfirst"])
        XCTAssertTrue(plan?.appendedRows.isEmpty == true)
    }

    func testRawRowCanExpandAndCollapseWithoutChangingOtherRows() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.toolCallEvent(
                seq: 1, eventID: "tool_1", toolCallID: "first", status: "completed"
            ),
            frameTurnID: "tn_2", frameJobID: nil
        )
        let store = NativeTimelineSectionStore()
        func rows(rawExpanded: Bool) -> [NativeTimelineRow] {
            store.sections(
                state: state, artifactsByTurn: [:], transitionsByTurn: [:],
                collapsedTurns: [], collapsedGroups: [], expandedThinking: [],
                expandedTools: ["tn_2/tfirst"],
                expandedRawTools: rawExpanded ? ["tn_2/tfirst"] : [],
                showsArtifacts: false
            )[0].rows
        }

        let closed = rows(rawExpanded: false)
        let opened = rows(rawExpanded: true)
        let closedAgain = rows(rawExpanded: false)
        let openChange = NativeTimelineAppendPlan.make(before: closed, after: opened)
        let closeChange = NativeTimelineAppendPlan.make(before: opened, after: closedAgain)
        XCTAssertEqual(openChange?.changedRows.map { opened[$0].id }, ["tn_2/tfirst"])
        XCTAssertEqual(closeChange?.changedRows.map { closedAgain[$0].id }, ["tn_2/tfirst"])
        XCTAssertEqual(closed, closedAgain)
    }
}

private final class DownwardPanGestureRecognizer: UIPanGestureRecognizer {
    var dragDistance: CGFloat = 0
    private var mockedState: UIGestureRecognizer.State = .changed

    override var state: UIGestureRecognizer.State {
        get { mockedState }
        set { mockedState = newValue }
    }

    override func translation(in view: UIView?) -> CGPoint {
        CGPoint(x: 0, y: dragDistance)
    }
}

private final class KeyboardDismissWindow: UIWindow {
    var dismissals = 0

    override func endEditing(_ force: Bool) -> Bool {
        dismissals += 1
        return true
    }
}
