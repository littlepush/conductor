import XCTest
@testable import c_major_ios

final class ConsoleRowBuilderTests: XCTestCase {
    private let timestamp = "2026-11-01T10:00:00.000Z"

    private func turn(
        status: String = "running",
        response: String? = nil,
        template: String? = nil
    ) -> Turn {
        Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": null, "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "\(status)",
         "stop_reason": null, "error_code": "broken", "error_message": "It failed.",
         "created_at": "\(timestamp)", "started_at": "\(timestamp)",
         "finished_at": "\(timestamp)", "usage": null,
         "response": \(Fixtures.jsonOptional(response)), "resumed_from": null,
         "wait_kind": null, "waiting_request": null, "steps_total": 2,
         "template_name": \(Fixtures.jsonOptional(template))}
        """)
    }

    private func message(
        id: Int,
        role: String,
        origin: String = "agent",
        text: String = "text",
        subagent: String? = nil,
        jobID: String? = nil
    ) -> MessageItem {
        Fixtures.message("""
        {"id": \(id), "turn_id": "tn_1", "session_id": "cs_1",
         "message_id": "msg_\(id)", "role": "\(role)",
         "subagent": \(Fixtures.jsonOptional(subagent)), "origin": "\(origin)",
         "content": [], "text": "\(text)", "started_at": "\(timestamp)",
         "ended_at": null, "job_id": \(Fixtures.jsonOptional(jobID)), "request_id": null}
        """)
    }

    private func job(
        id: String,
        kind: String = "step",
        status: String = "completed",
        seq: Int = 1
    ) -> Job {
        Fixtures.job("""
        {"job_id": "\(id)", "turn_id": "tn_1", "session_id": "cs_1",
         "kind": "\(kind)", "step_id": "step_\(seq)", "iteration": null,
         "seq": \(seq), "provider": null, "agent": null, "status": "\(status)",
         "error_code": null, "error_message": null, "created_at": "\(timestamp)",
         "started_at": "\(timestamp)", "finished_at": "\(timestamp)",
         "wait_kind": null, "waiting_request": null, "step_type": "agent"}
        """)
    }

    private func artifact(formatted: Bool = false, content: String? = "body") -> ArtifactItem {
        let contentJSON = content.map { "\"\($0)\"" } ?? "null"
        return try! JSONDecoder().decode(ArtifactItem.self, from: Data("""
        {"turn_id": "tn_1", "session_id": "cs_1", "name": "plan", "job_id": "jb_1",
         "formatted": \(formatted), "format": null, "update_mode": "overwrite",
         "consume": "always", "version": 1, "content": \(contentJSON),
         "created_at": "\(timestamp)", "source_turn_id": null}
        """.utf8))
    }

    private func transition(next: String? = "review") -> TransitionRecord {
        try! JSONDecoder().decode(TransitionRecord.self, from: Data("""
        {"id": 1, "from_job_id": "jb_1", "step_id": "step_1", "matched": null,
         "detail": {"tables": []}, "next_step_id": \(Fixtures.jsonOptional(next)),
         "created_at": "\(timestamp)"}
        """.utf8))
    }

    func testLiveIdentityUsesMessageRoleAndSubagentWithoutJob() {
        let main = LiveMessage(
            messageID: "msg", role: "assistant", subagent: nil,
            text: "A", startedAt: timestamp, appliedEventIDs: []
        )
        let reasoning = LiveMessage(
            messageID: "msg", role: "reasoning", subagent: nil,
            text: "B", startedAt: timestamp, appliedEventIDs: []
        )
        let child = LiveMessage(
            messageID: "msg", role: "assistant", subagent: "reviewer",
            text: "C", startedAt: timestamp, appliedEventIDs: []
        )
        XCTAssertNotEqual(main.id, reasoning.id)
        XCTAssertNotEqual(main.id, child.id)
    }

    func testToolCallDetailsExposeInputOutputContentAndRawData() {
        let tool = ToolCallRecord(
            toolCallID: "tool", turnID: "tn_1", jobID: "jb_1", subagent: nil,
            title: "Run", name: "Bash", kind: "shell", action: "execute",
            status: "success", targets: nil,
            content: .string("first line\nsecond line\nthird line"),
            startedAt: timestamp, endedAt: timestamp,
            raw: .object([
                "rawInput": .object(["command": .string("printf test")]),
                "rawOutput": .object(["exitCode": .number(0)]),
            ])
        )

        let details = ToolCallDisplayDetails.make(for: tool)

        XCTAssertEqual(details.inputSummary, "{\"command\":\"printf test\"}")
        XCTAssertEqual(details.outputSummary, "{\"exitCode\":0}")
        XCTAssertEqual(details.contentPreview, "first line\nsecond line …")
        XCTAssertTrue(details.rawText?.contains("\"rawInput\"") == true)
        XCTAssertFalse(details.isEmpty)

        let collapsed = ToolCallDisplayDetails.make(for: tool, includeRawText: false)
        XCTAssertTrue(collapsed.hasRaw)
        XCTAssertNil(collapsed.rawText)
        XCTAssertFalse(collapsed.isEmpty)
    }

    func testToolCallDetailsDeriveFileInputAndResultWithoutRawData() {
        let tool = ToolCallRecord(
            toolCallID: "tool", turnID: "tn_1", jobID: "jb_1", subagent: nil,
            title: "Write", name: "Write", kind: "write", action: "write_file",
            status: "success", targets: .array([.string("/tmp/output.txt")]),
            content: .string("one\ntwo"), startedAt: timestamp,
            endedAt: timestamp, raw: nil
        )

        let details = ToolCallDisplayDetails.make(for: tool)

        XCTAssertEqual(details.inputSummary, "{ path, bytes: 7 }")
        XCTAssertEqual(details.outputSummary, "written · 2 lines")
        XCTAssertEqual(details.contentPreview, "one\ntwo")
        XCTAssertNil(details.rawText)
    }

    func testFiltersMessagesLikeDesktop() {
        var entry = TurnEntry(turn: turn())
        entry.messages = [
            message(id: 1, role: "user", origin: "podium"),
            message(id: 2, role: "user", origin: "human"),
            message(id: 3, role: "user", origin: "agent"),
            message(id: 4, role: "system", origin: "agent"),
            message(id: 5, role: "system", origin: "auto_choose"),
            message(id: 6, role: "reasoning", text: "   "),
            message(id: 7, role: "reasoning", text: "thinking"),
            message(id: 8, role: "assistant", text: "answer"),
        ]

        XCTAssertEqual(
            ConsoleRowBuilder.rows(for: entry).map(\.id),
            ["u1", "u2", "m7", "ac5", "m8"]
        )
    }

    func testEqualTimestampUsesDesktopTypeOrder() {
        var entry = TurnEntry(turn: turn(template: "Flow"))
        entry.jobs = [job(id: "jb_step"), job(id: "jb_format", kind: "formatter", seq: 2)]
        entry.messages = [
            message(id: 1, role: "user", origin: "podium"),
            message(id: 2, role: "reasoning"),
            message(id: 3, role: "assistant"),
        ]
        entry.liveMessages = [LiveMessage(
            messageID: "live", role: "assistant", subagent: "reviewer",
            text: "child", startedAt: timestamp, appliedEventIDs: []
        )]
        entry.toolCalls = [ToolCallRecord(
            toolCallID: "tool", turnID: "tn_1", jobID: "jb_step", subagent: nil,
            title: "Read", name: "read", kind: nil, action: "read", status: "completed",
            targets: nil, content: nil, startedAt: timestamp, endedAt: timestamp, raw: nil
        )]
        entry.humanRequests = [HumanRequestRecord(
            requestID: "request", kind: "question", title: "Question", description: "",
            options: [], ts: timestamp, subagent: nil, jobID: "jb_step", closedAt: nil
        )]

        let segments = ConsoleRowBuilder.segments(
            for: entry,
            artifacts: [artifact()],
            transitions: [transition()]
        )
        XCTAssertEqual(segments.first?.header?.id, "jjb_step")
        XCTAssertEqual(
            segments.first?.nodes.map(\.id),
            ["u1", "m2", "ttool", "m3", "hrrequest", "fjb_format", "aplan", "v1", "subreviewer"]
        )
    }

    func testSameSubagentNameFormsOneGroupAcrossJobsAtFirstEventPosition() {
        var entry = TurnEntry(turn: turn())
        entry.messages = [
            Fixtures.messageItem(id: 1, text: "A", turnID: "tn_1"),
            Fixtures.messageItem(id: 2, text: "B", subagent: "reviewer", turnID: "tn_1", jobID: "one"),
            Fixtures.messageItem(id: 3, text: "C", turnID: "tn_1"),
            Fixtures.messageItem(id: 4, text: "D", subagent: "reviewer", turnID: "tn_1", jobID: "two"),
        ]

        let nodes = ConsoleRowBuilder.segments(for: entry).flatMap(\.nodes)
        XCTAssertEqual(nodes.map(\.id), ["m1", "subreviewer", "m3"])
        guard case .subagentGroup(let group) = nodes[1] else {
            return XCTFail("The sub-agent group is missing.")
        }
        XCTAssertEqual(group.rows.map(\.id), ["m2", "m4"])
    }

    func testTemplateKeepsEmptyStepAndPlainSingleJobHidesHeader() {
        var templateEntry = TurnEntry(turn: turn(template: "Flow"))
        templateEntry.jobs = [job(id: "jb_1")]
        let templateSegments = ConsoleRowBuilder.segments(for: templateEntry)
        XCTAssertEqual(templateSegments.count, 1)
        XCTAssertEqual(templateSegments.first?.header?.id, "jjb_1")

        var plainEntry = TurnEntry(turn: turn())
        plainEntry.jobs = [job(id: "jb_1")]
        plainEntry.messages = [message(id: 1, role: "assistant")]
        let plainSegments = ConsoleRowBuilder.segments(for: plainEntry)
        XCTAssertNil(plainSegments.first?.header)
        XCTAssertEqual(plainSegments.first?.nodes.map(\.id), ["m1"])
    }

    func testArtifactAndVerdictRowsUseStoredValues() {
        var entry = TurnEntry(turn: turn())
        entry.messages = [message(id: 1, role: "assistant")]
        let empty = artifact(content: "")
        let rows = ConsoleRowBuilder.rows(
            for: entry,
            artifacts: [empty, artifact()],
            transitions: [transition()]
        )
        XCTAssertEqual(rows.filter { if case .artifact = $0 { return true }; return false }.count, 1)
        XCTAssertEqual(ConsoleRowBuilder.verdictText(transition()), "⇒ review")
        XCTAssertEqual(ConsoleRowBuilder.verdictText(transition(next: nil)), "No rule matched")
    }

    func testFinalResponseRulesMatchDesktop() {
        var plain = TurnEntry(turn: turn(status: "completed", response: "Y"))
        plain.messages = [
            message(id: 1, role: "assistant", text: "X"),
            message(id: 2, role: "assistant", text: "Y"),
        ]
        XCTAssertTrue(ConsoleRowBuilder.tailRows(for: plain).isEmpty)

        plain.turn = turn(status: "completed", response: "X")
        XCTAssertEqual(ConsoleRowBuilder.tailRows(for: plain).map(\.id), ["final-tn_1"])

        plain.turn = turn(status: "completed", response: "Y", template: "Flow")
        XCTAssertEqual(ConsoleRowBuilder.tailRows(for: plain).map(\.id), ["final-tn_1"])

        plain.turn = turn(status: "completed", response: "Y")
        XCTAssertEqual(
            ConsoleRowBuilder.tailRows(for: plain, artifacts: [artifact(formatted: true)]).map(\.id),
            ["final-tn_1"]
        )

        plain.turn = turn(status: "error")
        XCTAssertEqual(ConsoleRowBuilder.tailRows(for: plain).map(\.id), ["failed-tn_1"])
    }

    func testHumanRequestOutcomeUsesTurnAndRequestRecords() {
        let completed = Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": null, "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": "human_request", "error_code": null, "error_message": null,
         "created_at": "\(timestamp)", "started_at": "\(timestamp)",
         "finished_at": "\(timestamp)", "usage": null, "response": null,
         "resumed_from": null, "wait_kind": null, "waiting_request": null,
         "steps_total": 1, "template_name": null}
        """)
        let request = HumanRequestRecord(
            requestID: "request", kind: "question", title: "Question", description: "",
            options: [], ts: timestamp, subagent: nil, jobID: nil, closedAt: nil
        )
        var entry = TurnEntry(turn: completed)
        entry.humanRequests = [request]
        guard case .humanRequest(_, _, let outcome)? = ConsoleRowBuilder.rows(for: entry).first else {
            return XCTFail("The request row is missing.")
        }
        XCTAssertEqual(outcome, "terminated")

        entry.humanRequests = [HumanRequestRecord(
            requestID: request.requestID, kind: request.kind, title: request.title,
            description: request.description, options: request.options, ts: request.ts,
            subagent: request.subagent, jobID: request.jobID, closedAt: timestamp
        )]
        guard case .humanRequest(_, _, let closed)? = ConsoleRowBuilder.rows(for: entry).first else {
            return XCTFail("The closed request row is missing.")
        }
        XCTAssertEqual(closed, "closed")
    }
}
