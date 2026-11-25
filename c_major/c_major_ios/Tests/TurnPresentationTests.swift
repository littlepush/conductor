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

    func testJobTitlesKeepAllTwentyTwoStepPathsAndIterations() {
        let records: [(path: String, iteration: Int, kind: String)] = [
            ("problem_analysis", 1, "step"),
            ("fix_problem#0#write_code", 1, "step"),
            ("fix_problem#0#code_review", 1, "step"),
            ("fix_problem#0#write_code", 2, "step"),
            ("fix_problem#0#code_review", 2, "step"),
            ("fix_problem#0#run_tests", 1, "step"),
            ("fix_problem#0#write_code", 3, "step"),
            ("fix_problem#0#code_review", 3, "step"),
            ("fix_problem#0#write_code", 4, "step"),
            ("fix_problem#0#code_review", 4, "step"),
            ("fix_problem#0#write_code", 5, "step"),
            ("fix_problem#0#run_tests", 2, "step"),
            ("fix_problem#0#code_review", 5, "step"),
            ("fix_problem#1#prepare", 1, "step"),
            ("fix_problem#1#write_code", 1, "step"),
            ("fix_problem#1#code_review", 1, "step"),
            ("fix_problem#1#write_code", 2, "step"),
            ("fix_problem#1#code_review", 2, "step"),
            ("fix_problem#1#write_code", 3, "step"),
            ("fix_problem#1#code_review", 3, "step"),
            ("fix_problem#1#run_tests", 1, "step"),
            ("turn_response_formatter", 1, "formatter"),
        ]
        let expectedTitles = [
            "#1 problem_analysis",
            "#2 fix_problem#0#write_code",
            "#3 fix_problem#0#code_review",
            "#4 fix_problem#0#write_code · i2",
            "#5 fix_problem#0#code_review · i2",
            "#6 fix_problem#0#run_tests",
            "#7 fix_problem#0#write_code · i3",
            "#8 fix_problem#0#code_review · i3",
            "#9 fix_problem#0#write_code · i4",
            "#10 fix_problem#0#code_review · i4",
            "#11 fix_problem#0#write_code · i5",
            "#12 fix_problem#0#run_tests · i2",
            "#13 fix_problem#0#code_review · i5",
            "#14 fix_problem#1#prepare",
            "#15 fix_problem#1#write_code",
            "#16 fix_problem#1#code_review",
            "#17 fix_problem#1#write_code · i2",
            "#18 fix_problem#1#code_review · i2",
            "#19 fix_problem#1#write_code · i3",
            "#20 fix_problem#1#code_review · i3",
            "#21 fix_problem#1#run_tests",
            "#22 turn_response_formatter",
        ]

        let jobs = records.enumerated().map { index, record in
            let provider = [5, 11].contains(index) ? "null" : #""codex""#
            return Fixtures.job("""
            {"job_id": "jb_\(index + 1)", "turn_id": "tn_1", "session_id": "cs_1",
             "kind": "\(record.kind)", "step_id": "\(record.path)",
             "iteration": \(record.iteration), "seq": \(index + 1),
             "provider": \(provider), "agent": \(provider), "status": "completed",
             "error_code": null, "error_message": null,
             "created_at": "2026-11-01T10:00:00.000Z", "started_at": null,
             "finished_at": null, "wait_kind": null, "waiting_request": null,
             "step_type": null}
            """)
        }

        XCTAssertEqual(
            jobs.enumerated().map { TurnPresentation.jobTitle($0.element, number: $0.offset + 1) },
            expectedTitles
        )
        XCTAssertEqual(jobs.map(\.kind), records.map(\.kind))
        XCTAssertEqual(jobs[16].iteration, 2)
        XCTAssertNil(jobs[5].provider)
        XCTAssertNil(jobs[11].agent)
    }

    func testJobTitleFallsBackToJobIDAndKeepsTheActualKind() {
        let job = Fixtures.job("""
        {"job_id": "jb_format", "turn_id": "tn_1", "session_id": "cs_1",
         "kind": "formatter", "step_id": null, "iteration": 3, "seq": 1,
         "provider": null, "agent": null, "status": "completed",
         "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null,
         "finished_at": null, "wait_kind": null, "waiting_request": null,
         "step_type": null}
        """)

        XCTAssertEqual(TurnPresentation.jobTitle(job, number: 1), "#1 jb_format · i3")
        XCTAssertEqual(job.kind, "formatter")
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
