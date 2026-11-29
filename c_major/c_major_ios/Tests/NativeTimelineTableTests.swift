import XCTest
@testable import c_major_ios

@MainActor
final class NativeTimelineTableTests: XCTestCase {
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
}
