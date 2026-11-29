import XCTest
@testable import c_major_ios

/// The timeline reducer: keyed upserts, streaming chunks, tool replacement,
/// human request records, terminal finalization, snapshot replacement and
/// queue frames. These cover the merge guarantees the design requires:
/// duplicate frames converge on one copy; replays never double text.
final class TimelineStateTests: XCTestCase {
    // MARK: - Turns

    func testTerminalStatusesMatchDesktop() {
        for status in ["completed", "failed", "cancelled", "incomplete", "error"] {
            XCTAssertTrue(TimelineReducer.isTerminalStatus(status), status)
        }
        XCTAssertFalse(TimelineReducer.isTerminalStatus("terminated"))
        XCTAssertFalse(TimelineReducer.isTerminalStatus("running"))
    }

    func testTurnUpsertKeepsOneCopyAndOrdersByCreatedTime() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_2", createdAt: "2026-11-01T10:05:00.000Z"))
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z"))
        // A duplicate delivery changes nothing.
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z"))
        XCTAssertEqual(state.order, ["tn_1", "tn_2"])
        XCTAssertEqual(state.turns.count, 2)
    }

    func testLateRunningPageCannotReopenCompletedTurn() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_1"))
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_1"))

        XCTAssertEqual(state.turns["tn_1"]?.turn.status, "completed")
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

    func testToolCallPausesWritingUntilTheNextChunk() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(
                seq: 1, eventID: "c1", messageID: "mA", text: "Before the tool"
            ), frameTurnID: "tn_2", frameJobID: nil
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.isWriting, true)

        TimelineReducer.applyEvent(
            &state, event: Fixtures.toolCallEvent(
                seq: 2, eventID: "t1", toolCallID: "bash", status: "success"
            ), frameTurnID: "tn_2", frameJobID: nil
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.isWriting, false)
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.text, "Before the tool")

        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(
                seq: 3, eventID: "c2", messageID: "mA", text: " after the tool"
            ), frameTurnID: "tn_2", frameJobID: nil
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.isWriting, true)

        TimelineReducer.applyEvent(
            &state, event: Fixtures.toolCallEvent(
                seq: 4, eventID: "t2", toolCallID: "bash", status: "success"
            ), frameTurnID: "tn_2", frameJobID: nil
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.isWriting, true)
    }

    func testToolCallHidesEmptyPausedWritingRow() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(
                seq: 1, eventID: "c1", messageID: "mA", text: ""
            ), frameTurnID: "tn_2", frameJobID: nil
        )
        TimelineReducer.applyEvent(
            &state, event: Fixtures.toolCallEvent(
                seq: 2, eventID: "t1", toolCallID: "bash", status: "success"
            ), frameTurnID: "tn_2", frameJobID: nil
        )

        XCTAssertEqual(ConsoleRowBuilder.rows(for: state.turns["tn_2"]!).map(\.id), ["tbash"])
    }

    func testMessageFrameBeforeTurnFrameIsParkedUntilTheTurnArrives() {
        var state = TimelineState()
        let message = Fixtures.messageItem(id: 7, text: "early", messageID: "mA", turnID: "tn_late")

        // The closed message lands before its turn frame (issue #313 D2).
        TimelineReducer.upsertMessage(&state, message)
        XCTAssertTrue(state.pendingMessages["tn_late"]?.count == 1)
        XCTAssertTrue(state.turns["tn_late"] == nil)

        // The turn arrives later: the parked message merges in and the
        // matching live row (had one been streaming) is removed.
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_late"))
        XCTAssertEqual(state.turns["tn_late"]?.messages.first?.text, "early")
        XCTAssertTrue(state.pendingMessages.isEmpty)
    }

    func testEventBeforeTurnKeepsItsOwner() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_current"))
        let sample = Fixtures.toolCallEvent(
            seq: 1, eventID: "e_before", toolCallID: "tool_before", status: "running"
        )
        let event = StoredEvent(
            seq: sample.seq, eventID: sample.eventID, turnID: "tn_late",
            sessionID: sample.sessionID, event: sample.event, ts: sample.ts,
            jobID: sample.jobID, stepID: sample.stepID,
            subagent: sample.subagent, data: sample.data
        )

        TimelineReducer.applyEvent(
            &state, event: event, frameTurnID: "tn_late", frameJobID: "jb_late"
        )
        XCTAssertTrue(state.turns["tn_current"]?.toolCalls.isEmpty ?? false)
        XCTAssertEqual(state.pendingEvents["tn_late"]?.count, 1)

        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_late"))
        XCTAssertEqual(state.turns["tn_late"]?.toolCalls.first?.toolCallID, "tool_before")
        XCTAssertTrue(state.pendingEvents.isEmpty)
    }

    func testTerminalTurnIgnoresChunksEvenBeforeTheClosedMessageLands() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_9"))
        // Terminal frame arrived, the closed message has not yet.
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "ghost"),
            frameTurnID: "tn_9", frameJobID: nil
        )
        XCTAssertTrue(
            state.turns["tn_9"]?.liveMessages.isEmpty ?? false,
            "no ghost streaming rows between the terminal frame and the closed message"
        )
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

    func testReplayingClosedMessageChunksDoesNotRestoreWritingInRunningTurn() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.loadMessages(
            &state, turnID: "tn_2",
            [Fixtures.messageItem(
                id: 1, text: "Complete response", messageID: "mA",
                turnID: "tn_2", jobID: "jb_1"
            )]
        )

        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.chunkEvent(
                seq: 1, eventID: "old_chunk", messageID: "mA", text: "Complete response"
            ),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )

        let entry = state.turns["tn_2"]!
        XCTAssertTrue(entry.liveMessages.isEmpty)
        XCTAssertEqual(entry.messages.count, 1)
    }

    func testJobsSharingOneLiveIdentityAppendIntoOneRow() {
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
        XCTAssertEqual(liveRows.count, 1)
        XCTAssertEqual(liveRows.first?.text, "from one: from two: ")

        // A complete message with the same desktop live key replaces the row.
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(
                id: 1, text: "job one done", messageID: "mA", turnID: "tn_2", jobID: "jb_1"
            )
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.isEmpty, true)

        // A second persisted message remains a separate history row by numeric id.
        TimelineReducer.upsertMessage(
            &state, Fixtures.messageItem(
                id: 2, text: "job two done", messageID: "mA", turnID: "tn_2", jobID: "jb_2"
            )
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.isEmpty, true)
        XCTAssertEqual(state.turns["tn_2"]?.messages.count, 2)
    }

    func testLoadingMessagesRemovesOnlyMatchingLiveRows() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.chunkEvent(
                seq: 1, eventID: "c1", messageID: "shared", text: "answer"
            ),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.chunkEvent(
                seq: 2, eventID: "c2", messageID: "shared", text: "thought",
                role: "reasoning"
            ),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )
        TimelineReducer.applyEvent(
            &state,
            event: Fixtures.chunkEvent(
                seq: 3, eventID: "c3", messageID: "shared", text: "child",
                subagent: "reviewer"
            ),
            frameTurnID: "tn_2", frameJobID: "jb_2"
        )

        TimelineReducer.loadMessages(
            &state,
            turnID: "tn_2",
            [Fixtures.messageItem(
                id: 1, text: "answer complete", messageID: "shared",
                turnID: "tn_2"
            )]
        )

        let remaining = state.turns["tn_2"]?.liveMessages ?? []
        XCTAssertEqual(remaining.count, 2)
        XCTAssertEqual(Set(remaining.map(\.role)), ["assistant", "reasoning"])
        XCTAssertEqual(remaining.first { $0.role == "assistant" }?.subagent, "reviewer")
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

    func testToolEventTimePlacesItBetweenMessagesAndSurvivesLateBackfill() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let before = Fixtures.message("""
        {"id": 1, "turn_id": "tn_2", "session_id": "cs_1", "message_id": "before",
         "role": "assistant", "subagent": null, "origin": "agent", "content": [],
         "text": "Before", "started_at": "2026-11-01T10:04:00.000Z",
         "ended_at": null, "job_id": "jb_1", "request_id": null}
        """)
        let after = Fixtures.message("""
        {"id": 2, "turn_id": "tn_2", "session_id": "cs_1", "message_id": "after",
         "role": "assistant", "subagent": null, "origin": "agent", "content": [],
         "text": "After", "started_at": "2026-11-01T10:06:00.000Z",
         "ended_at": null, "job_id": "jb_1", "request_id": null}
        """)
        TimelineReducer.loadMessages(&state, turnID: "tn_2", [before, after])

        func event(_ seq: Int, _ status: String, _ time: String) -> StoredEvent {
            let base = Fixtures.toolCallEvent(
                seq: seq, eventID: "tool_\(seq)", toolCallID: "tool", status: status
            )
            return StoredEvent(
                seq: base.seq, eventID: base.eventID, turnID: base.turnID,
                sessionID: base.sessionID, event: base.event, ts: time,
                jobID: base.jobID, stepID: base.stepID,
                subagent: base.subagent, data: base.data
            )
        }

        // The live completion can arrive before the historical start event.
        TimelineReducer.applyEvent(
            &state, event: event(2, "completed", "2026-11-01T10:05:10.000Z"),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )
        TimelineReducer.applyEvent(
            &state, event: event(1, "in_progress", "2026-11-01T10:05:00.000Z"),
            frameTurnID: "tn_2", frameJobID: "jb_1"
        )

        let entry = state.turns["tn_2"]!
        XCTAssertEqual(entry.toolCalls.first?.status, "completed")
        XCTAssertEqual(entry.toolCalls.first?.startedAt, "2026-11-01T10:05:00.000Z")
        XCTAssertEqual(entry.toolCalls.first?.endedAt, "2026-11-01T10:05:10.000Z")
        XCTAssertEqual(ConsoleRowBuilder.rows(for: entry).map(\.id), ["m1", "ttool", "m2"])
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

    func testUnrelatedJobFrameKeepsTurnWaitingRequest() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(
            &state,
            Fixtures.runningTurn(
                id: "tn_2",
                waitKind: "declared",
                waitJSON: #"{"kind":"input","title":"Notes?","description":"","options":[],"phase":"input"}"#
            )
        )
        let otherJob = Fixtures.job("""
        {"job_id": "jb_1", "turn_id": "tn_2", "session_id": "cs_1", "kind": "step",
         "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null,
         "status": "running", "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null,
         "finished_at": null, "wait_kind": null, "waiting_request": null,
         "step_type": "agent"}
        """)

        TimelineReducer.upsertJob(&state, otherJob)

        XCTAssertEqual(state.turns["tn_2"]?.turn.waitKind, "declared")
        XCTAssertEqual(state.turns["tn_2"]?.turn.waitingRequest?.title, "Notes?")
        XCTAssertEqual(state.waitingTurnEntry?.turn.turnID, "tn_2")
    }

    func testOldWaitingJobEndKeepsNewTurnWaitingRequest() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        let oldWaitingJob = Fixtures.job("""
        {"job_id": "jb_1", "turn_id": "tn_2", "session_id": "cs_1", "kind": "step",
         "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null,
         "status": "waiting_human", "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null,
         "finished_at": null, "wait_kind": "declared",
         "waiting_request": {"kind":"input","title":"First?","description":"",
                             "options":[],"phase":"input","request_id":""},
         "step_type": "human"}
        """)
        TimelineReducer.upsertJob(&state, oldWaitingJob)
        TimelineReducer.upsertTurn(
            &state,
            Fixtures.runningTurn(
                id: "tn_2",
                waitKind: "declared",
                waitJSON: #"{"kind":"input","title":"Second?","description":"","options":[],"phase":"input","request_id":""}"#
            )
        )
        TimelineReducer.upsertJob(&state, oldWaitingJob)
        XCTAssertEqual(
            state.turns["tn_2"]?.turn.waitingRequest?.title,
            "Second?",
            "a late old waiting frame cannot replace the new turn wait"
        )
        XCTAssertNil(state.turns["tn_2"]?.waitingJobID)
        let oldJobFinished = Fixtures.job("""
        {"job_id": "jb_1", "turn_id": "tn_2", "session_id": "cs_1", "kind": "step",
         "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null,
         "status": "completed", "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null,
         "finished_at": "2026-11-01T10:06:00.000Z", "wait_kind": null,
         "waiting_request": null, "step_type": "human"}
        """)

        TimelineReducer.upsertJob(&state, oldJobFinished)

        XCTAssertEqual(state.turns["tn_2"]?.turn.waitKind, "declared")
        XCTAssertEqual(state.turns["tn_2"]?.turn.waitingRequest?.title, "Second?")
        XCTAssertEqual(state.waitingTurnEntry?.turn.turnID, "tn_2")
    }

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

        // A repeated turn frame for the same wait keeps its job association.
        TimelineReducer.upsertTurn(
            &state,
            Fixtures.runningTurn(
                id: "tn_2",
                waitKind: "agent_question",
                waitJSON: #"{"kind":"question","title":"DB?","description":"","options":["PostgreSQL","MySQL"],"request_id":"hr_1"}"#
            )
        )
        XCTAssertEqual(state.turns["tn_2"]?.waitingJobID, "jb_1")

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

    func testSameSubagentNameInDifferentJobsFormsOneGroup() {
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
        let nodes = ConsoleRowBuilder.segments(for: state.turns["tn_2"]!).flatMap(\.nodes)
        let scoutGroups = nodes.compactMap { node -> SubagentGroup? in
            if case .subagentGroup(let group) = node, group.name == "scout" { return group }
            return nil
        }
        XCTAssertEqual(scoutGroups.count, 1)
        XCTAssertEqual(scoutGroups.first?.rows.count, 2)
    }

    func testChunkIdentityDoesNotSplitByJob() {
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_2"))
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 1, eventID: "c1", messageID: "mA", text: "Hi", subagent: "scout"),
            frameTurnID: "tn_2", frameJobID: "jb_scout"
        )
        TimelineReducer.applyEvent(
            &state, event: Fixtures.chunkEvent(seq: 2, eventID: "c2", messageID: "mA", text: " there", subagent: "scout"),
            frameTurnID: "tn_2", frameJobID: "jb_other"
        )
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.count, 1)
        XCTAssertEqual(state.turns["tn_2"]?.liveMessages.first?.text, "Hi there")
    }

    func testSubagentGroupsKeepMainFirstAndPreserveOrder() {
        let entry = TurnEntry(turn: Fixtures.runningTurn(id: "tn_2"))
        var state = TimelineState()
        state.turns["tn_2"] = entry
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 2, text: "scout report", subagent: "scout", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 3, text: "main answer", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 1, text: "user input", role: "user", origin: "podium", turnID: "tn_2"))
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(id: 4, text: "scout more", subagent: "scout", turnID: "tn_2"))

        let nodes = ConsoleRowBuilder.segments(for: state.turns["tn_2"]!).flatMap(\.nodes)
        XCTAssertEqual(nodes.map(\.id), ["u1", "subscout", "m3"])
        let scout = nodes.compactMap { node -> SubagentGroup? in
            if case .subagentGroup(let group) = node { return group }
            return nil
        }.first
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
        TimelineReducer.upsertMessage(&state, Fixtures.messageItem(
            id: 3, text: "PostgreSQL", role: "user", origin: "human",
            turnID: "tn_2", requestID: "hr_1"
        ))

        let rows = ConsoleRowBuilder.rows(for: state.turns["tn_2"]!)
        let requestRow = rows.first {
            if case .humanRequest(let request, _, _) = $0 { return request.requestID == "hr_1" }
            return false
        }
        guard case .humanRequest(_, let answers, let outcome)? = requestRow else {
            return XCTFail("the request row is missing")
        }
        XCTAssertEqual(answers, ["PostgreSQL"])
        XCTAssertEqual(outcome, "answered")
    }
}
