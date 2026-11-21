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
}
