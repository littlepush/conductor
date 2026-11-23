import XCTest
@testable import c_major_ios

/// The timeline reducer: keyed upserts, streaming chunks, tool replacement,
/// human request records, terminal finalization, snapshot replacement and
/// queue frames. These cover the merge guarantees the design requires:
/// duplicate frames converge on one copy; replays never double text.
final class TimelineStateTests: XCTestCase {
    // MARK: - Turns

    func testTurnUpsertKeepsOneCopyAndOrdersByCreatedTime() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_2", createdAt: "2026-11-01T10:05:00.000Z"))
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z"))
        // A duplicate delivery changes nothing.
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z"))
        XCTAssertEqual(state.order, ["tn_1", "tn_2"])
        XCTAssertEqual(state.turns.count, 2)
    }

    func testTerminalTurnFinalizesOpenToolCalls() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.toolCallEvent(seq: 1, eventID: "e1", toolCallID: "t1", status: "pending"),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )
        // The terminal snapshot arrives via a turn frame.
        let finished = Fixtures.turn("""
        {"turn_id": "tn_2", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null,
         "finished_at": "2026-11-01T10:09:00.000Z", "usage": null, "response": "ok",
         "resumed_from": null, "wait_kind": null, "waiting_request": null, "steps_total": 1}
        """)
        TimelineReducer.upsertTurn(&state, finished)
        let call = state.turns["tn_2"]?.toolCalls.first { $0.toolCallID == "t1" }
        XCTAssertEqual(call?.status, "cancelled", "a tool call still running at turn end is closed as cancelled")
        XCTAssertEqual(call?.endedAt, "2026-11-01T10:09:00.000Z")
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.isEmpty, true)
    }

    // MARK: - Messages and chunks

    func testMessageUpsertMergesByIDAndClearsOwnLiveAggregation() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "Hel"),
            frameTurnID: "tn_2", frameJobID: nil
        )
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 2, eventID: "c2", messageID: "mA", text: "lo"),
            frameTurnID: "tn_2", frameJobID: nil
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.text, "Hello", "chunks accumulate into one aggregation")
        // The closed message frame replaces its own aggregation only.
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 1, text: "Hello, world", messageID: "mA", turnID: "tn_2"))
        XCTAssertEqual(state.turns["tn_2"]?.messages.first?.text, "Hello, world")
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.isEmpty, true)
    }

    func testChunkReplayNeverDoublesText() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let event = Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "Hel")
        TimelineReducer.applyEvent(&state, event: event, frameTurnID: "tn_2", frameJobID: nil)
        // Replay (reconnect refetch or buffered duplicate).
        TimelineReducer.applyEvent(&state, event: event, frameTurnID: "tn_2", frameJobID: nil)
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.text, "Hel")
    }

    func testChunkIntoTerminalTurnWithClosedMessageIsDropped() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 1, text: "closed", messageID: "mA"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "late"),
            frameTurnID: "tn_1", frameJobID: nil
        )
        XCTAssertEqual(state.turns["tn_1"]?.liveMessages.isEmpty, true, "no stream restarts on a closed terminal turn")
    }

    func testJobsSharingOneMessageIDStreamIntoSeparateRows() {
        // api.md §5: message_id may repeat across jobs of one turn. Two
        // jobs with the same message id, role and sub-agent stream into
        // two aggregations, and one job's closed message removes only its
        // own — the other job's stream keeps running.
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "from one: "),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 2, eventID: "c2", messageID: "mA", text: "from two: "),
            frameTurnID: "tn_2", frameJobID: "jb_2"
        )
        let liveRows = state.turns["tn_2"]?.liveMessages ?? []
        XCTAssertEqual(liveRows.count, 2, "same message_id on two jobs stays two streams")
        XCTAssertEqual(liveRows.first { $0.jobID == "jb_1" }?.text, "from one: ")
        XCTAssertEqual(liveRows.first { $0.jobID == "jb_2" }?.text, "from two: ")

        // Job 1 closes its message — job 2's stream must survive.
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(
                id: 1, text: "job one done", messageID: "mA", turnID: "tn_2", jobID: "jb_1"
            )
        )
        let afterClose = state.turns["tn_2"]?.liveMessages ?? []
        XCTAssertEqual(afterClose.count, 1)
        XCTAssertEqual(afterClose.first?.jobID, "jb_2")

        // Job 2 closes its message — its own aggregation is replaced too.
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(
                id: 2, text: "job two done", messageID: "mA", turnID: "tn_2", jobID: "jb_2"
            )
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.isEmpty, true)
        XCTAssertEqual(state.turns["tn_2"]?.messages.count, 2)
    }

    // MARK: - Tool calls

    func testToolCallUpdatesReplaceTheSameRecord() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(&state, event: Fixtures.toolCallEvent(seq: 1, eventID: "e1", toolCallID: "t1", status: "pending"), frameTurnID: "tn_2", frameJobID: "jb_1")
        TimelineReducer.applyEvent(&state, event: Fixtures.toolCallEvent(seq: 2, eventID: "e2", toolCallID: "t1", status: "success"), frameTurnID: "tn_2", frameJobID: "jb_1")
        let calls = state.turns["tn_2"]?.toolCalls ?? []
        XCTAssertEqual(calls.count, 1, "each update replaces the one record")
        XCTAssertEqual(calls.first?.status, "success")
    }

    // MARK: - Human requests

    func testHumanRequestRecordIsIdempotentAndCloses() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let request = Fixtures.event("""
        {"seq": 1, "event_id": "h1", "turn_id": "tn_2", "session_id": "cs_1",
         "event": "human_request", "ts": "2026-11-01T10:06:00.000Z", "job_id": "jb_1",
         "step_id": null, "subagent": null,
         "data": {"request_id": "hr_1", "kind": "question", "title": "DB?",
                  "description": "Pick one", "options": ["PostgreSQL", "MySQL"]}}
        """)
        TimelineReducer.applyEvent(&state, event: request, frameTurnID: "tn_2", frameJobID: "jb_1")
        TimelineReducer.applyEvent(&state, event: request, frameTurnID: "tn_2", frameJobID: "jb_1")
        XCTAssertEqual(state.turns["tn_2"]?.humanRequests.count, 1, "replay does not duplicate the record")
        let closed = Fixtures.event("""
        {"seq": 2, "event_id": "h2", "turn_id": "tn_2", "session_id": "cs_1",
         "event": "human_request_closed", "ts": "2026-11-01T10:07:00.000Z",
         "job_id": "jb_1", "step_id": null, "subagent": null,
         "data": {"request_id": "hr_1"}}
        """)
        TimelineReducer.applyEvent(&state, event: closed, frameTurnID: "tn_2", frameJobID: nil)
        XCTAssertEqual(state.turns["tn_2"]?.humanRequests.first?.closedAt, "2026-11-01T10:07:00.000Z")
    }

    // MARK: - Snapshot replacement

    func testSnapshotReplacesRecordsButKeepsLiveClosedTime() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1"))
        // A live record closed by an event carries the closing time.
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.event("""
            {"seq": 1, "event_id": "h1", "turn_id": "tn_1", "session_id": "cs_1",
             "event": "human_request", "ts": "2026-11-01T10:06:00.000Z", "job_id": "jb_1",
             "step_id": null, "subagent": null,
             "data": {"request_id": "hr_1", "kind": "question", "title": "DB?",
                      "description": "", "options": ["A", "B"]}}
            """),
            frameTurnID: "tn_1", frameJobID: nil
        )
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.event("""
            {"seq": 2, "event_id": "h2", "turn_id": "tn_1", "session_id": "cs_1",
             "event": "human_request_closed", "ts": "2026-11-01T10:07:00.000Z",
             "job_id": null, "step_id": null, "subagent": null, "data": {"request_id": "hr_1"}}
            """),
            frameTurnID: "tn_1", frameJobID: nil
        )
        let snapshot = Fixtures.snapshot("""
        {"tool_calls": [{"tool_call_id": "t9", "job_id": "jb_1",
                         "subagent": null, "title": "Read", "name": "Read", "kind": null,
                         "action": "read", "targets": null, "status": "success",
                         "background": false, "content": null, "locations": null,
                         "started_at": null, "ended_at": null, "raw": null}],
         "usage": [{"ts": "2026-11-01T10:08:00.000Z", "used": 1000, "size": null}],
         "human_requests": [{"request_id": "hr_1", "kind": "question", "title": "DB?",
                             "description": "", "options": ["A", "B"],
                             "ts": "2026-11-01T10:06:00.000Z", "subagent": null,
                             "job_id": "jb_1"}]}
        """)
        TimelineReducer.loadSnapshot(&state, turnID: "tn_1", snapshot: snapshot)
        let entry = state.turns["tn_1"]
        XCTAssertEqual(entry?.toolCalls.map { $0.toolCallID }, ["t9"], "snapshot is a full replacement")
        // The snapshot's items carry no turn id (the real endpoint omits it);
        // the loader fills it from the request's turn.
        XCTAssertEqual(entry?.toolCalls.first?.turnID, "tn_1", "the owning turn fills in from the load call")
        XCTAssertEqual(entry?.humanRequests.first?.closedAt, "2026-11-01T10:07:00.000Z", "the live closing time beats the snapshot row")
        XCTAssertEqual(entry?.usage.first?.used, 1000)
    }

    // MARK: - Wait mirror

    func testJobFrameMirrorsWaitingRequestOntoTurn() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let waitingJob = Fixtures.job("""
        {"job_id": "jb_1", "turn_id": "tn_2", "session_id": "cs_1", "kind": "step",
         "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null,
         "status": "waiting_human", "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null, "finished_at": null,
         "wait_kind": "agent_question",
         "waiting_request": {"kind": "question", "title": "DB?", "description": "",
                             "options": ["PostgreSQL", "MySQL"], "request_id": "hr_1"},
         "step_type": null}
        """)
        TimelineReducer.upsertJob(&state, waitingJob)
        XCTAssertEqual(state.turns["tn_2"]?.turn.waitKind, "agent_question")
        XCTAssertEqual(state.turns["tn_2"]?.turn.waitingRequest?.requestID, "hr_1")
        XCTAssertEqual(state.waitingTurnEntry?.turn.turnID, "tn_2")

        // The answer moves the job back to running; the mirror clears.
        let resumed = Fixtures.job("""
        {"job_id": "jb_1", "turn_id": "tn_2", "session_id": "cs_1", "kind": "step",
         "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null,
         "status": "running", "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null, "finished_at": null,
         "wait_kind": null, "waiting_request": null, "step_type": null}
        """)
        TimelineReducer.upsertJob(&state, resumed)
        XCTAssertNil(state.turns["tn_2"]?.turn.waitKind)
        XCTAssertNil(state.waitingTurnEntry)
    }

    // MARK: - Queue frames

    func testQueueFramesApplyIncrementally() {
        var state = TimelineState()
        let item = Fixtures.queueItem("""
        {"queue_id": "qu_1", "session_id": "cs_1", "created_at": "2026-11-01T10:00:00.000Z",
         "provider": "opencode", "agent": null, "thought_level": null, "model": null,
         "workdir": "/tmp", "prompt": [{"type": "text", "text": "second input"}],
         "conductor_template": null, "preferred": false}
        """)
        TimelineReducer.applyQueue(&state, action: "enqueue", queueID: "qu_1", item: item)
        XCTAssertEqual(state.queue.count, 1)
        TimelineReducer.applyQueue(&state, action: "prefer", queueID: "qu_1", item: nil)
        XCTAssertEqual(state.queue.first?.preferred, true)
        TimelineReducer.applyQueue(&state, action: "dequeue", queueID: "qu_1", item: nil)
        XCTAssertTrue(state.queue.isEmpty)
    }

    func testQueuePreferMarksOnlyTheSelectedItem() {
        var state = TimelineState()
        let first = Fixtures.queueItem("""
        {"queue_id": "qu_1", "session_id": "cs_1", "created_at": "2026-11-01T10:00:00.000Z",
         "provider": null, "agent": null, "thought_level": null, "model": null,
         "workdir": "/tmp", "prompt": [{"type": "text", "text": "one"}],
         "conductor_template": null, "preferred": false}
        """)
        let second = Fixtures.queueItem("""
        {"queue_id": "qu_2", "session_id": "cs_1", "created_at": "2026-11-01T10:01:00.000Z",
         "provider": null, "agent": null, "thought_level": null, "model": null,
         "workdir": "/tmp", "prompt": [{"type": "text", "text": "two"}],
         "conductor_template": null, "preferred": false}
        """)
        TimelineReducer.loadQueue(&state, [first, second])
        TimelineReducer.applyQueue(&state, action: "prefer", queueID: "qu_2", item: nil)
        XCTAssertEqual(state.queue.map { $0.preferred }, [false, true])
    }

    // MARK: - Rows and grouping

    /// The design groups sub-agent output by `job_id` and `subagent`: two
    /// jobs running the same sub-agent name stay in separate groups so each
    /// keeps its own expansion state (review finding 5).
    func testSameSubagentNameInDifferentJobsFormsSeparateGroups() {
        var state = TimelineState()
        state.turns["tn_2"] = TurnEntry(turn: Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 2, text: "scout run one", subagent: "scout", turnID: "tn_2"))
        // Give the two messages different jobs through the job field.
        let second = Fixtures.messageItem(id: 3, text: "scout run two", subagent: "scout", turnID: "tn_2")
        let withJob = MessageItem(
            id: second.id, turnID: second.turnID, sessionID: second.sessionID,
            messageID: second.messageID, role: second.role, subagent: second.subagent,
            origin: second.origin, content: second.content, text: second.text,
            startedAt: second.startedAt, endedAt: nil, jobID: "jb_2", requestID: nil
        )
        TimelineReducer.upsertMessage(&state, withJob)
        let groups = ConsoleRowBuilder.groups(for: state.turns["tn_2"]!)
        let scoutGroups = groups.filter { $0.subagent == "scout" }
        XCTAssertEqual(scoutGroups.count, 2, "same name, different jobs -> separate groups")
        XCTAssertEqual(Set(scoutGroups.map { $0.jobID }), [nil, "jb_2"])
        XCTAssertTrue(scoutGroups.contains { $0.displayName.contains("jb_2") || $0.displayName.contains("scout") })
    }

    func testChunkEventRecordsOwningJobForGrouping() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "Hi", subagent: "scout"),
            frameTurnID: "tn_2", frameJobID: "jb_scout"
        )
        let live = state.turns["tn_2"]?.liveMessages.first
        XCTAssertEqual(live?.jobID, "jb_scout", "the streaming bubble keeps its job for grouping")
    }

    func testSubagentGroupsKeepMainFirstAndPreserveOrder() {
        let entry = TurnEntry(turn: Fixtures.runningTurn(id: "tn_2"))
        var state = TimelineState()
        state.turns["tn_2"] = entry
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 2, text: "scout report", subagent: "scout", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 3, text: "main answer", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 1, text: "user input", role: "user", origin: "podium", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 4, text: "scout more", subagent: "scout", turnID: "tn_2"))

        let groups = ConsoleRowBuilder.groups(for: state.turns["tn_2"]!)
        XCTAssertEqual(groups.first?.isMain, true)
        XCTAssertEqual(groups.first?.rows.count, 2, "user input + main answer")
        let scout = groups.first { $0.subagent == "scout" }
        XCTAssertEqual(scout?.rows.count, 2)
        XCTAssertEqual(scout?.rows.map { row in
            if case .message(let m) = row { return m.id } else { return -1 }
        }, [2, 4], "row order inside a group follows arrival order")
    }

    func testHumanRequestRowCarriesItsAnswerText() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        // The request record arrives via its event; the answer arrives as a
        // message carrying the same request id.
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.event("""
            {"seq": 1, "event_id": "h1", "turn_id": "tn_2", "session_id": "cs_1",
             "event": "human_request", "ts": "2026-11-01T10:06:00.000Z", "job_id": "jb_1",
             "step_id": null, "subagent": null,
             "data": {"request_id": "hr_1", "kind": "question", "title": "DB?",
                      "description": "Pick one", "options": ["PostgreSQL", "MySQL"]}}
            """),
            frameTurnID: "tn_2", frameJobID: nil
        )
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 2, text: "question context", role: "user", origin: "podium", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 3, text: "PostgreSQL", origin: "human", turnID: "tn_2", requestID: "hr_1"))

        let rows = ConsoleRowBuilder.rows(for: state.turns["tn_2"]!)
        let requestRow = rows.first {
            if case .humanRequest(let request, _) = $0 { return request.requestID == "hr_1" }
            return false
        }
        guard case .humanRequest(_, let answer)? = requestRow else {
            return XCTFail("the request row is missing")
        }
        XCTAssertEqual(answer, "PostgreSQL")
    }
}
