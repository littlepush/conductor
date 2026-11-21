import XCTest
@testable import c_major_ios

/// The console row identities the reading-position anchors depend on: the
/// streaming bubble and the closed message it becomes must share one row
/// id, so a saved anchor keeps resolving after the message closes.
final class ConsoleRowBuilderTests: XCTestCase {
    private func message(messageID: String, role: String, subagent: String?) -> MessageItem {
        Fixtures.message("""
        {"id": 42, "turn_id": "tn_1", "session_id": "cs_1",
         "message_id": "\(messageID)", "role": "\(role)",
         "subagent": \(Fixtures.jsonOptional(subagent)), "origin": "agent",
         "content": [], "text": "done",
         "started_at": "2026-11-01T10:00:00.000Z", "ended_at": null,
         "job_id": null, "request_id": null}
        """)
    }

    func testLiveAndClosedMessageRowsShareOneStableId() {
        let live = LiveMessage(
            messageID: "msg_7", role: "assistant", subagent: nil,
            jobID: nil, text: "partial", startedAt: "t", appliedEventIDs: []
        )
        let closed = message(messageID: "msg_7", role: "assistant", subagent: nil)
        XCTAssertEqual(
            ConsoleRow.live(live).id,
            ConsoleRow.message(closed).id,
            "the closed row keeps the streaming row's anchor id"
        )
    }

    func testRolesAndSubagentsProduceDistinctIds() {
        let assistant = message(messageID: "msg_7", role: "assistant", subagent: nil)
        let reasoning = message(messageID: "msg_7", role: "reasoning", subagent: nil)
        let subAgent = message(messageID: "msg_7", role: "assistant", subagent: "reviewer")
        XCTAssertNotEqual(ConsoleRow.message(assistant).id, ConsoleRow.message(reasoning).id)
        XCTAssertNotEqual(ConsoleRow.message(assistant).id, ConsoleRow.message(subAgent).id)
    }

    func testSubagentLiveAndClosedRowsShareOneStableId() {
        let live = LiveMessage(
            messageID: "msg_8", role: "assistant", subagent: "reviewer",
            jobID: "jb_1", text: "…", startedAt: "t", appliedEventIDs: []
        )
        let closed = message(messageID: "msg_8", role: "assistant", subagent: "reviewer")
        XCTAssertEqual(ConsoleRow.live(live).id, ConsoleRow.message(closed).id)
    }
}
