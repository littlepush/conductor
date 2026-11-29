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
            schema: SessionContentCache.contentSchemaVersion,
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
        XCTAssertEqual(loaded?.schema, SessionContentCache.contentSchemaVersion)
    }

    @MainActor
    func testConsoleCacheSkipsAnOldRunningTurn() {
        var state = entry(turnCount: 2).state
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_running"))
        let older = state.turns["tn_0"]!.turn.turnID
        let recent = SessionConsoleModel.cacheableState(state)

        XCTAssertEqual(recent.order, [older, "tn_1"])
        XCTAssertNil(recent.turns["tn_running"])
    }

    @MainActor
    func testRecentMemoryStateKeepsRunningTurnForReentry() {
        var state = entry(turnCount: 2).state
        TimelineReducer.upsertTurn(&state, Fixtures.runningTurn(id: "tn_running"))
        let visible = SessionConsoleModel.recentState(state)
        let record = SessionContentCache.Entry(
            schema: SessionContentCache.contentSchemaVersion,
            savedAt: Date(), state: visible, seqCursors: ["tn_running": 12]
        )
        RecentSessionStateStore.save(record, serverID: "memory-server", sessionID: "cs_1")
        defer { RecentSessionStateStore.remove(serverID: "memory-server", sessionID: "cs_1") }

        let reopened = RecentSessionStateStore.load(serverID: "memory-server", sessionID: "cs_1")
        XCTAssertEqual(reopened?.state.order, ["tn_0", "tn_1", "tn_running"])
        XCTAssertEqual(reopened?.seqCursors["tn_running"], 12)
    }

    func testOlderScheduledWriteCannotReplaceNewerState() async {
        let cache = SessionContentCache(directory: directory)
        let writer = SessionCacheWriter(cache: cache)
        await writer.save(entry(turnCount: 3), revision: 2, serverID: "srv", sessionID: "cs_1")
        await writer.save(entry(turnCount: 1), revision: 1, serverID: "srv", sessionID: "cs_1")

        XCTAssertEqual(cache.load(serverID: "srv", sessionID: "cs_1")?.state.order.count, 3)
    }

    func testMissingOrForeignSchemaDiscards() {
        let cache = SessionContentCache(directory: directory)
        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_missing"))

        var foreign = entry(turnCount: 1)
        foreign.schema = SessionContentCache.schemaVersion
        cache.save(foreign, serverID: "srv", sessionID: "cs_1")

        XCTAssertNil(cache.load(serverID: "srv", sessionID: "cs_1"),
                     "old content with missing tool times must be fetched again")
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

    func testTerminalTurnCacheKeepsFiveHundredRecentlyUsedTurns() async throws {
        let cache = TerminalTurnCache(directory: directory)
        let turns = entry(turnCount: TerminalTurnCache.capacity + 1).state.turns
        for index in 0..<TerminalTurnCache.capacity {
            let turn = try XCTUnwrap(turns["tn_\(index)"])
            await cache.save(turn, serverID: "srv", sessionID: "cs_1")
        }
        try await Task.sleep(nanoseconds: 20_000_000)
        let touched = await cache.load(serverID: "srv", sessionID: "cs_1", turnID: "tn_0")
        XCTAssertNotNil(touched)
        try await Task.sleep(nanoseconds: 20_000_000)
        let newest = try XCTUnwrap(turns["tn_500"])
        await cache.save(newest, serverID: "another-srv", sessionID: "cs_2")

        let preserved = await cache.load(serverID: "srv", sessionID: "cs_1", turnID: "tn_0")
        let latest = await cache.load(serverID: "another-srv", sessionID: "cs_2", turnID: "tn_500")
        XCTAssertNotNil(preserved)
        XCTAssertNotNil(latest)
        let files = FileManager.default.enumerator(at: directory, includingPropertiesForKeys: nil)?
            .compactMap { $0 as? URL }.filter { $0.pathExtension == "json" } ?? []
        XCTAssertEqual(files.count, TerminalTurnCache.capacity)
    }
}
