import XCTest
@testable import c_major_ios

/// The OPEN HISTORY tab's row rule: opened sessions are excluded from the
/// server page and the list caps at the five most recent reopenable
/// entries (OpenSessionModal.tsx).
final class PadHistoryListTests: XCTestCase {
    private func item(_ id: String) -> SessionItem {
        try! JSONDecoder().decode(SessionItem.self, from: Data("""
        {"session_id": "\(id)", "title": "S \(id)", "default_provider": null,
         "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
         "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
         "last_turn_status": null, "last_turn_created_at": null}
        """.utf8))
    }

    func testOpenedSessionsAreExcluded() {
        let rows = historyRows(
            from: [item("a"), item("b"), item("c")],
            openedIDs: ["b"]
        )
        XCTAssertEqual(rows.map { $0.sessionID }, ["a", "c"], "the opened session leaves the history list")
    }

    func testListCapsAtFiveReopenableEntries() {
        // Opened sessions are interleaved with the plain ones, like a real
        // server page: the exclusion happens before the cap.
        let all = [
            item("s1"), item("o1"), item("s2"), item("o2"), item("s3"),
            item("o3"), item("s4"), item("s5"), item("s6"),
        ]
        let rows = historyRows(from: all, openedIDs: ["o1", "o2", "o3"])
        XCTAssertEqual(rows.map { $0.sessionID }, ["s1", "s2", "s3", "s4", "s5"], "the list caps at five reopenable rows")
    }

    func testEverythingOpenedLeavesAnEmptyList() {
        let rows = historyRows(from: [item("a"), item("b")], openedIDs: ["a", "b"])
        XCTAssertTrue(rows.isEmpty, "all-opened servers show the already-open empty state")
    }
}
