import XCTest
@testable import c_major_ios

final class TurnPresentationTests: XCTestCase {
    func testSelectionUsesRequestedThenActiveThenLatestTurn() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1"))
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))

        XCTAssertEqual(TurnPresentation.selectedTurnID(in: state, requested: "tn_1"), "tn_1")
        XCTAssertEqual(TurnPresentation.selectedTurnID(in: state, requested: "missing"), "tn_2")

        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(
            id: "tn_2",
            createdAt: "2026-11-01T10:05:00.000Z"
        ))
        XCTAssertEqual(TurnPresentation.selectedTurnID(in: state, requested: nil), "tn_2")

        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_3"))
        XCTAssertEqual(TurnPresentation.selectedTurnID(in: state, requested: nil), "tn_3")
    }

    func testTurnLabelsFollowSessionOrder() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_2", createdAt: "2026-11-01T10:05:00.000Z"))
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z"))

        XCTAssertEqual(TurnPresentation.turnLabel(for: "tn_1", in: state), "Turn 01")
        XCTAssertEqual(TurnPresentation.turnLabel(for: "tn_2", in: state), "Turn 02")
    }

    func testDurationsUseStartAndFinishTimes() throws {
        let now = try XCTUnwrap(PodiumTimestamp.parse("2026-11-01T10:01:00.000Z"))
        let seconds = TurnPresentation.elapsedSeconds(
            startedAt: "2026-11-01T10:00:45.500Z",
            createdAt: "2026-11-01T10:00:00.000Z",
            finishedAt: nil,
            now: now
        )

        XCTAssertEqual(seconds, 14.5)
        XCTAssertEqual(TurnPresentation.clockDuration(seconds), "00:14")
        XCTAssertEqual(TurnPresentation.shortDuration(seconds), "14s")
    }

    func testUsageSupportsDocumentedProviderKeyVariants() {
        let turn = Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null,
         "finished_at": null, "usage": {"input_tokens": 12400, "output_tokens": 1400},
         "response": null, "resumed_from": null, "wait_kind": null,
         "waiting_request": null, "steps_total": 1}
        """)

        XCTAssertEqual(TurnPresentation.inputUsage(turn.usage), "12.4k")
        XCTAssertEqual(TurnPresentation.outputUsage(turn.usage), "1400")
        XCTAssertEqual(TurnPresentation.inputUsage(nil), "—")
    }

    func testCampusSessionSpacingMatchesBothDeviceBoards() {
        XCTAssertEqual(CampusSessionLayoutMetrics.timelineInset(isPad: false), 20)
        XCTAssertEqual(CampusSessionLayoutMetrics.timelineInset(isPad: true), 32)
        XCTAssertEqual(CampusSessionLayoutMetrics.expandedTurnInset, 16)
        XCTAssertEqual(CampusSessionLayoutMetrics.disclosureTargetWidth, 44)
        XCTAssertEqual(CampusSessionLayoutMetrics.turnHeaderLeadingOffset(isPad: false), -20)
        XCTAssertEqual(CampusSessionLayoutMetrics.turnHeaderLeadingOffset(isPad: true), -31)
        XCTAssertEqual(CampusSessionLayoutMetrics.disclosureLeadingPosition(isPad: false), 0)
        XCTAssertEqual(CampusSessionLayoutMetrics.disclosureLeadingPosition(isPad: true), 1)
        XCTAssertEqual(CampusSessionLayoutMetrics.disclosureTrailingPosition(isPad: false), 44)
        XCTAssertEqual(CampusSessionLayoutMetrics.disclosureTrailingPosition(isPad: true), 45)
        XCTAssertEqual(CampusSessionLayoutMetrics.detailsLeadingPosition(isPad: false), 44)
        XCTAssertEqual(CampusSessionLayoutMetrics.detailsLeadingPosition(isPad: true), 45)
        XCTAssertEqual(CampusSessionLayoutMetrics.phoneDetailsInset, 24)
        XCTAssertEqual(CampusSessionLayoutMetrics.padInspectorInset, 20)
        XCTAssertEqual(CampusSessionLayoutMetrics.compactPadHeaderHorizontalInset, 24)
        XCTAssertEqual(CampusSessionLayoutMetrics.compactPadBannerHorizontalInset, 22)
        XCTAssertEqual(CampusSessionLayoutMetrics.compactPadWindowTopInset, 44)
        XCTAssertEqual(CampusSessionLayoutMetrics.compactPadBannerTopInset, 11)
    }
}
