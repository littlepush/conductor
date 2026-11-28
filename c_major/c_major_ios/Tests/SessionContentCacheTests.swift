import XCTest
@testable import c_major_ios

/// The on-disk session cache (issue #315): a saved state reopens verbatim,
/// a schema mismatch discards the file, and the per-server capacity evicts
/// the least recently written session.
final class SessionContentCacheTests: XCTestCase {
    private var directory: URL!

    override func setUpWithError() throws {
        let root = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
        directory = root.appendingPathComponent("cache-tests-\(UUID().uuidString)", isDirectory: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    private func entry(turnCount: Int) -> SessionContentCache.Entry {
        var state = TimelineState()
        let turns = (0..<turnCount).map { index in
            Turn(
                turnID: "tn_\(index)",
                sessionID: "cs_1",
                provider: "opencode",
                agent: nil,
                thoughtLevel: nil,
                model: nil,
                workdir: "/tmp",
                status: "completed",
                stopReason: nil,
                errorCode: nil,
                errorMessage: nil,
                createdAt: "2026-11-01T10:00:00.000Z",
                startedAt: nil,
                finishedAt: nil,
                usage: nil,
                response: nil,
                resumedFrom: nil,
                waitKind: nil,
                waitingRequest: nil,
                stepsTotal: 1,
                templateName: nil
            )
        }
        TimelineReducer.loadTurns(&state, turns)
        return SessionContentCache.Entry(
            schema: SessionContentCache.schemaVersion,
            savedAt: Date(),
            state: state,
            seqCursors: ["tn_0": 42]
        )
    }

    func testSavedStateReopensVerbatim() {
        let cache = SessionContentCache(directory: directory)
        cache.save(entry(turnCount: 3), serverID: "srv", sessionID: "cs_1")

        let loaded = cache.load(serverID: "srv", sessionID: "cs_1")

        XCTAssertEqual(loaded?.state.order, ["tn_0", "tn_1", "tn_2"])
        XCTAssertEqual(loaded?.seqCursors["tn_0"], 42)
        XCTAssertEqual(loaded?.schema, SessionContentCache.schemaVersion)
    }

    func testMissingOrForeignSchemaDiscards() {
        let cache = SessionContentCache(directory: directory)
        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_missing"))

        var foreign = entry(turnCount: 1)
        foreign.schema = SessionContentCache.schemaVersion + 1
        cache.save(foreign, serverID: "srv", sessionID: "cs_1")

        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_1"))
    }

    func testRemoveClearsOneSession() {
        let cache = SessionContentCache(directory: directory)
        cache.save(entry(turnCount: 1), serverID: "srv", sessionID: "cs_1")
        cache.removeAll(serverID: "srv", sessionID: "cs_1")

        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_1"))
    }

    func testCapacityEvictsOldestWrittenSession() async throws {
        let cache = SessionContentCache(directory: directory)
        for index in 0..<(SessionContentCache.sessionCapacity + 2) {
            cache.save(entry(turnCount: 1), serverID: "srv", sessionID: "cs_\(index)")
            // Distinct mtimes so the eviction order is deterministic.
            try await Task.sleep(nanoseconds: 20_000_000)
        }

        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_0"), "the oldest write is evicted")
        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_1"), "the second oldest write is evicted")
        XCTAssertNotNil(cache.load(serverID: "srv", sessionID: "cs_2"), "the capacity window keeps the rest")
        XCTAssertNotNil(cache.load(serverID: "srv", sessionID: "cs_\(SessionContentCache.sessionCapacity + 1)"))
    }

    func testListEntryRoundTrip() {
        let cache = SessionContentCache(directory: directory)
        cache.saveList(
            SessionContentCache.ListEntry(
                schema: SessionContentCache.schemaVersion,
                savedAt: Date(),
                pagedSessions: [],
                extraSessions: [],
                openedAtByID: ["cs_1": "2026-11-01T10:00:00Z"],
                openedOrder: ["cs_1"],
                loadedFromPages: 0,
                total: 0
            ),
            serverID: "srv"
        )

        XCTAssertEqual(cache.loadList(serverID: "srv")?.openedOrder, ["cs_1"])
    }
}
