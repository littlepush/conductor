import XCTest
@testable import c_major_ios

/// FILES summary computed from tool-call targets (design §3.5): per-turn
/// rows, session-level merging, derived counts and the unified-diff display
/// parsing — the same rules as the web console.
final class FileSummaryTests: XCTestCase {
    /// A turn with a custom workdir.
    private func turnWithWorkdir(_ workdir: String, id: String = "tn_1") -> Turn {
        Fixtures.turn("""
        {"turn_id": "\(id)", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "\(workdir)", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
         "usage": null, "response": null, "resumed_from": null,
         "wait_kind": null, "waiting_request": null, "steps_total": 1}
        """)
    }

    private func tool(
        id: String,
        action: String,
        targets: [String],
        content: JSONValue? = nil,
        turnID: String = "tn_1"
    ) -> ToolCallRecord {
        ToolCallRecord(
            toolCallID: id, turnID: turnID, jobID: nil, subagent: nil,
            title: "Edit", name: "Edit", kind: "edit",
            action: action, status: "success",
            targets: .array(targets.map { .string($0) }),
            content: content, startedAt: "2026-11-01T10:00:00.000Z",
            endedAt: "2026-11-01T10:00:01.000Z", raw: nil
        )
    }

    private func entry(turn: Turn, tools: [ToolCallRecord]) -> TurnEntry {
        var entry = TurnEntry(turn: turn)
        entry.toolCalls = tools
        return entry
    }

    // MARK: - Per turn rows

    func testRowsFromWriteTool() {
        let entry = entry(
            turn: turnWithWorkdir("/w"),
            tools: [tool(id: "tc_1", action: "write_file", targets: ["/w/src/util.py"],
                         content: .string("line1\nline2\nline3"))]
        )
        let rows = FileSummary.rows(for: entry)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].path, "/w/src/util.py")
        XCTAssertEqual(rows[0].display, "src/util.py")
        XCTAssertFalse(rows[0].outsideRoot)
        XCTAssertEqual(rows[0].added, 3) // the web counts split("\n").length the same way
        XCTAssertEqual(rows[0].removed, 0)
    }

    func testRowsSkipJunkTargetsAndWorkdirItself() {
        let entry = entry(
            turn: turnWithWorkdir("/w"),
            tools: [tool(id: "tc_1", action: "write_file",
                         targets: ["/w", "2>/dev/null", "/w/ok.txt", "/w/bad/*.txt"],
                         content: .string("a"))]
        )
        let rows = FileSummary.rows(for: entry)
        XCTAssertEqual(rows.map { $0.path }, ["/w/ok.txt"])
    }

    func testRowsKeepSpaceContainingNames() {
        let entry = entry(
            turn: turnWithWorkdir("/w"),
            tools: [tool(id: "tc_1", action: "write_file",
                         targets: ["/w/my report final.pdf", "/w/ok.txt"],
                         content: .string("a"))]
        )
        let rows = FileSummary.rows(for: entry)
        XCTAssertEqual(rows.map { $0.path }, ["/w/my report final.pdf", "/w/ok.txt"])
    }

    func testRowsMarkOutsideWorkdir() {
        let entry = entry(
            turn: turnWithWorkdir("/w"),
            tools: [tool(id: "tc_1", action: "write_file", targets: ["/tmp/agents/shot.png"],
                         content: .string("a"))]
        )
        let rows = FileSummary.rows(for: entry)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].display, "/tmp/agents/shot.png")
        XCTAssertTrue(rows[0].outsideRoot)
    }

    func testNonFileActionsAreIgnored() {
        let entry = entry(
            turn: turnWithWorkdir("/w"),
            tools: [tool(id: "tc_1", action: "read_file", targets: ["/w/secret.py"])]
        )
        XCTAssertTrue(FileSummary.rows(for: entry).isEmpty)
    }

    func testEditCountsDiffLines() {
        let diff = """
        --- a/f.py
        +++ b/f.py
        @@ -1,3 +1,3 @@
         keep
        -old
        +new
        +newer
        """
        let entry = entry(
            turn: turnWithWorkdir("/w"),
            tools: [tool(id: "tc_1", action: "edit_file", targets: ["/w/f.py"],
                         content: .string(diff))]
        )
        let rows = FileSummary.rows(for: entry)
        XCTAssertEqual(rows[0].added, 2)
        XCTAssertEqual(rows[0].removed, 1)
    }

    // MARK: - Session merge

    func testSessionRowsMergeSamePathAcrossTurns() {
        var state = TimelineState()
        TimelineReducer.loadTurns(&state, [
            turnWithWorkdir("/w", id: "tn_1"),
            turnWithWorkdir("/w", id: "tn_2"),
        ])
        applyToolEvent(&state, turnID: "tn_1", toolCallID: "tc_1",
                       action: "write_file", targets: ["/w/a.py"], content: "x\ny")
        applyToolEvent(&state, turnID: "tn_2", toolCallID: "tc_2",
                       action: "edit_file", targets: ["/w/a.py"], content: "-a\n+b")
        let rows = FileSummary.sessionRows(from: state)
        XCTAssertEqual(rows.count, 1)
        // 2 added from the write + 1 from the edit; 1 removed from the edit.
        XCTAssertEqual(rows[0].added, 3)
        XCTAssertEqual(rows[0].removed, 1)
    }

    /// Applies a `tool_call` event through the public reducer path, the way
    /// live frames and history replays do.
    private func applyToolEvent(
        _ state: inout TimelineState,
        turnID: String,
        toolCallID: String,
        action: String,
        targets: [String],
        content: String
    ) {
        let targetsJSON = targets.map { "\"\($0)\"" }.joined(separator: ",")
        let contentJSON = content
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\n", with: "\\n")
        let event = Fixtures.event("""
        {"seq": 1, "event_id": "ev_\(toolCallID)", "turn_id": "\(turnID)", "session_id": "cs_1",
         "event": "tool_call", "ts": "2026-11-01T10:05:00.000Z", "job_id": null,
         "step_id": null, "subagent": null,
         "data": {"tool_call_id": "\(toolCallID)", "name": "Edit", "status": "success",
                  "action": "\(action)", "title": "Edit",
                  "targets": [\(targetsJSON)], "content": "\(contentJSON)"}}
        """)
        TimelineReducer.applyEvent(&state, event: event, frameTurnID: turnID, frameJobID: nil)
    }

    // MARK: - Diff display

    func testParseUnifiedDiffClassifiesLines() {
        let lines = FileSummary.parseUnifiedDiff("@@ -1 +1 @@\n context\n-old\n+new")
        XCTAssertEqual(lines.map { $0.kind }, [
            .header, .context, .remove, .add,
        ])
        XCTAssertTrue(FileSummary.parseUnifiedDiff("").isEmpty)
    }

    func testCoerceDiffTextUnwrapsJSONEnvelope() {
        let envelope = #"{"display":{"structuredPatch":[{"lines":["-a","+b"]}]}}"#
        XCTAssertEqual(FileSummary.coerceDiffText(envelope), "-a\n+b")
        // Plain unified diff text passes through untouched.
        XCTAssertEqual(FileSummary.coerceDiffText("-a\n+b"), "-a\n+b")
        // Broken JSON falls back to the raw text.
        XCTAssertEqual(FileSummary.coerceDiffText("{not json"), "{not json")
    }

    func testDiffTextOnlyForEditActions() {
        let edit = tool(id: "tc_1", action: "edit_file", targets: ["/w/a.py"],
                        content: .string("-a\n+b"))
        let write = tool(id: "tc_2", action: "write_file", targets: ["/w/a.py"],
                         content: .string("text"))
        XCTAssertNotNil(FileSummary.diffText(for: edit))
        XCTAssertNil(FileSummary.diffText(for: write))
    }

    // MARK: - Attachment extraction from messages

    func testMessageAttachmentsExtractNamesFromResourceLinks() {
        let message = Fixtures.message("""
        {"id": 1, "turn_id": "tn_1", "session_id": "cs_1", "message_id": "m1",
         "role": "user", "subagent": null, "origin": "podium",
         "content": [
            {"type": "resource_link", "uri": "file:///uploads/sessions/cs_1/shot.png", "name": "shot.png"},
            {"type": "text", "text": "see picture"}
         ],
         "text": "see picture", "synthetic_message_id": false,
         "started_at": "2026-11-01T10:00:00.000Z", "ended_at": null,
         "job_id": null, "request_id": null}
        """)
        XCTAssertEqual(message.attachments, ["shot.png"])
    }
}
