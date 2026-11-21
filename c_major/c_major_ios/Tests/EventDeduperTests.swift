import XCTest
@testable import c_major_ios

final class EventDeduperTests: XCTestCase {
    func testLiveFramesDeduplicateByID() {
        var deduper = EventDeduper()
        XCTAssertTrue(deduper.noteLive(eventID: "e1"))
        XCTAssertTrue(deduper.noteLive(eventID: "e2"))
        XCTAssertFalse(deduper.noteLive(eventID: "e1"), "a repeated live frame is a duplicate")
    }

    func testLiveFramesNeverAdvanceTheCursor() {
        // Live frames carry no seq: the reconnect must refetch them via
        // after_seq, so the cursor stays untouched.
        var deduper = EventDeduper()
        deduper.noteLive(eventID: "e1")
        XCTAssertEqual(deduper.maxSeq, 0)
    }

    func testBackfillDeduplicatesAndAdvancesCursorToBatchMax() {
        var deduper = EventDeduper()
        deduper.noteLive(eventID: "e2")
        let page = [
            StoredEvent(seq: 1, eventID: "e1", turnID: "tn", sessionID: "cs", event: "tool_call", ts: "t", jobID: nil, stepID: nil, subagent: nil, data: nil),
            StoredEvent(seq: 2, eventID: "e2", turnID: "tn", sessionID: "cs", event: "tool_call", ts: "t", jobID: nil, stepID: nil, subagent: nil, data: nil),
            StoredEvent(seq: 3, eventID: "e3", turnID: "tn", sessionID: "cs", event: "tool_call", ts: "t", jobID: nil, stepID: nil, subagent: nil, data: nil),
        ]
        let fresh = deduper.mergeBackfill(page)
        XCTAssertEqual(fresh.map { $0.eventID }, ["e1", "e3"], "the live-seen e2 is dropped")
        XCTAssertEqual(deduper.maxSeq, 3, "the cursor advances to the batch maximum")
    }

    func testBackfillOrdersBySeq() {
        var deduper = EventDeduper()
        let page = [
            StoredEvent(seq: 5, eventID: "e5", turnID: "tn", sessionID: "cs", event: "x", ts: "t", jobID: nil, stepID: nil, subagent: nil, data: nil),
            StoredEvent(seq: 4, eventID: "e4", turnID: "tn", sessionID: "cs", event: "x", ts: "t", jobID: nil, stepID: nil, subagent: nil, data: nil),
        ]
        let fresh = deduper.mergeBackfill(page)
        XCTAssertEqual(fresh.map { $0.seq }, [4, 5])
    }

    func testSeenSetIsCappedFIFO() {
        var deduper = EventDeduper()
        for index in 0..<(EventDeduper.seenCap + 50) {
            deduper.noteLive(eventID: "e\(index)")
        }
        XCTAssertEqual(deduper.seen.count, EventDeduper.seenCap)
        // The oldest ids were evicted: re-registering them succeeds again.
        XCTAssertTrue(deduper.noteLive(eventID: "e0"))
        // Recent ids are still known.
        XCTAssertFalse(deduper.noteLive(eventID: "e\(EventDeduper.seenCap + 49)"))
    }
}
