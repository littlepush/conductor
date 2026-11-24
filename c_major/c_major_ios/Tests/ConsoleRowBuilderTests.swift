import XCTest
@testable import c_major_ios

/// The console row identities the reading-position anchors depend on: the
/// streaming bubble and the closed message it becomes must share one row
/// id, so a saved anchor keeps resolving after the message closes.
final class ConsoleRowBuilderTests: XCTestCase {
    private func message(
        messageID: String, role: String, subagent: String?, jobID: String?
    ) -> MessageItem {
        Fixtures.message("""
        {"id": 42, "turn_id": "tn_1", "session_id": "cs_1",
         "message_id": "\(messageID)", "role": "\(role)",
         "subagent": \(Fixtures.jsonOptional(subagent)), "origin": "agent",
         "content": [], "text": "done",
         "started_at": "2026-11-01T10:00:00.000Z", "ended_at": null,
         "job_id": \(Fixtures.jsonOptional(jobID)), "request_id": null}
        """)
    }

    func testLiveAndClosedMessageRowsShareOneStableId() {
        let live = LiveMessage(
            messageID: "msg_7", role: "assistant", subagent: nil,
            jobID: "jb_1", text: "partial", startedAt: "t", appliedEventIDs: []
        )
        let closed = message(messageID: "msg_7", role: "assistant", subagent: nil, jobID: "jb_1")
        XCTAssertEqual(
            ConsoleRow.live(live).id,
            ConsoleRow.message(closed).id,
            "the closed row keeps the streaming row's anchor id"
        )
    }

    func testRolesAndSubagentsProduceDistinctIds() {
        let assistant = message(messageID: "msg_7", role: "assistant", subagent: nil, jobID: "jb_1")
        let reasoning = message(messageID: "msg_7", role: "reasoning", subagent: nil, jobID: "jb_1")
        let subAgent = message(messageID: "msg_7", role: "assistant", subagent: "reviewer", jobID: "jb_1")
        XCTAssertNotEqual(ConsoleRow.message(assistant).id, ConsoleRow.message(reasoning).id)
        XCTAssertNotEqual(ConsoleRow.message(assistant).id, ConsoleRow.message(subAgent).id)
    }

    func testJobsSharingOneMessageIDGetDistinctAnchors() {
        // api.md §5: message_id may repeat across jobs of one turn; the
        // persistent identity carries job_id, and so must the row id —
        // otherwise one job's reading anchor could restore onto the other
        // job's message.
        let first = message(messageID: "msg_7", role: "assistant", subagent: nil, jobID: "jb_1")
        let second = message(messageID: "msg_7", role: "assistant", subagent: nil, jobID: "jb_2")
        XCTAssertNotEqual(ConsoleRow.message(first).id, ConsoleRow.message(second).id)
    }

    func testLegacyRowsWithoutAJobCarryADistinctId() {
        // Turn-level and pre-field records carry job_id = null (api.md §5);
        // they must not collide with a job-owned row of the same triple.
        let legacy = message(messageID: "msg_7", role: "assistant", subagent: nil, jobID: nil)
        let owned = message(messageID: "msg_7", role: "assistant", subagent: nil, jobID: "jb_1")
        XCTAssertNotEqual(ConsoleRow.message(legacy).id, ConsoleRow.message(owned).id)
    }

    func testSubagentLiveAndClosedRowsShareOneStableId() {
        let live = LiveMessage(
            messageID: "msg_8", role: "assistant", subagent: "reviewer",
            jobID: "jb_1", text: "…", startedAt: "t", appliedEventIDs: []
        )
        let closed = message(messageID: "msg_8", role: "assistant", subagent: "reviewer", jobID: "jb_1")
        XCTAssertEqual(ConsoleRow.live(live).id, ConsoleRow.message(closed).id)
    }

    func testEqualTimestampsKeepTheBusinessOrder() {
        // User message, assistant reply and the final response sharing one
        // timestamp (aggregated writes can land on the same second) must
        // stay in that order. Sorting ties by the row id instead put the
        // final response first (its id starts with "final-") and reversed
        // the two messages by their message ids.
        func stamped(_ id: Int, messageID: String, role: String, origin: String) -> MessageItem {
            Fixtures.message("""
            {"id": \(id), "turn_id": "tn_1", "session_id": "cs_1",
             "message_id": "\(messageID)", "role": "\(role)",
             "subagent": null, "origin": "\(origin)", "content": [],
             "text": "row", "started_at": "2026-11-01T10:00:00.000Z",
             "ended_at": null, "job_id": null, "request_id": null}
            """)
        }
        let user = stamped(1, messageID: "zz", role: "user", origin: "podium")
        let assistant = stamped(2, messageID: "aa", role: "assistant", origin: "agent")
        // The completed turn's finishedAt matches the messages' timestamp.
        let turn = Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": null, "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null,
         "finished_at": "2026-11-01T10:00:00.000Z", "usage": null, "response": "done",
         "resumed_from": null, "wait_kind": null, "waiting_request": null, "steps_total": 1}
        """)
        var entry = TurnEntry(turn: turn)
        entry.messages = [user, assistant]

        let rows = ConsoleRowBuilder.rows(for: entry)
        XCTAssertEqual(
            rows.map { $0.id },
            [
                ConsoleRow.message(user).id,
                ConsoleRow.message(assistant).id,
                ConsoleRow.finalResponse(entry.turn).id,
            ],
            "equal timestamps keep the user, assistant, final order"
        )
    }

    func testFinalResponseIsNotRepeatedWhenAssistantAlreadyShowsIt() {
        let turn = Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null,
         "finished_at": "2026-11-01T10:00:02.000Z", "usage": null,
         "response": "The work is complete.", "resumed_from": null,
         "wait_kind": null, "waiting_request": null, "steps_total": 1}
        """)
        var entry = TurnEntry(turn: turn)
        entry.messages = [Fixtures.messageItem(
            id: 1,
            text: "The work is complete.",
            role: "assistant"
        )]

        XCTAssertEqual(ConsoleRowBuilder.rows(for: entry).count, 1)
    }
}
