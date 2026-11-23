import XCTest
@testable import c_major_ios

@MainActor
final class ConnectionStoreTests: XCTestCase {
    private var directory: URL!

    override func setUp() async throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-store-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: directory)
    }

    private func makeRecord(
        name: String = "",
        baseURL: String = "http://192.168.1.5:4099",
        authKind: AuthKind = .none,
        username: String = ""
    ) -> ServerConnection {
        ServerConnection(
            id: UUID(),
            name: name,
            baseURL: baseURL,
            authKind: authKind,
            username: username,
            createdAt: Date()
        )
    }

    func testEmptyStoreStartsEmpty() {
        let store = ConnectionStore(directory: directory)
        XCTAssertTrue(store.servers.isEmpty)
        XCTAssertNil(store.activeServerID)
        XCTAssertNil(store.activeServer)
    }

    func testSavePersistsAcrossReopen() throws {
        let store = ConnectionStore(directory: directory)
        let saved = try store.save(makeRecord(name: "Lab"))
        XCTAssertEqual(store.servers, [saved])

        let reopened = ConnectionStore(directory: directory)
        XCTAssertEqual(reopened.servers, [saved])
        XCTAssertEqual(reopened.activeServerID, saved.id, "the first saved connection becomes the selection")
    }

    func testSaveAppliesRecordRules() throws {
        let store = ConnectionStore(directory: directory)
        let saved = try store.save(makeRecord(
            name: "  ",
            baseURL: "http://host:4099///",
            authKind: .token,
            username: "leftover"
        ))
        XCTAssertEqual(saved.name, "host", "a blank name falls back to the address host")
        XCTAssertEqual(saved.baseURL, "http://host:4099", "the base URL is normalized at the write entry")
        XCTAssertEqual(saved.username, "", "non-basic connections keep no username")

        let basic = try store.save(makeRecord(
            baseURL: "http://host:4099",
            authKind: .basic,
            username: " alice "
        ))
        // username is passed through for basic; trimming stays the form's job
        XCTAssertEqual(basic.username, " alice ")
    }

    func testSaveRejectsBrokenAddresses() {
        let store = ConnectionStore(directory: directory)
        XCTAssertThrowsError(try store.save(makeRecord(baseURL: "host:4099"))) { error in
            guard case ConnectionStore.ConnectionStoreError.invalidRecord = error else {
                return XCTFail("expected invalidRecord, got \(error)")
            }
        }
    }

    func testUpdateKeepsIdentityAndPosition() throws {
        let store = ConnectionStore(directory: directory)
        let first = try store.save(makeRecord(name: "First"))
        let second = try store.save(makeRecord(name: "Second"))
        XCTAssertEqual(store.servers.map(\.name), ["First", "Second"])

        var edited = second
        edited.name = "Second renamed"
        edited.baseURL = "http://10.0.0.9:4099"
        let updated = try store.save(edited)
        XCTAssertEqual(updated.id, second.id)
        XCTAssertEqual(updated.createdAt, second.createdAt)
        XCTAssertEqual(store.servers.map(\.name), ["First", "Second renamed"], "an update keeps list position")
        _ = first
    }

    func testDeleteReassignsActiveSelection() throws {
        let store = ConnectionStore(directory: directory)
        let first = try store.save(makeRecord(name: "First"))
        let second = try store.save(makeRecord(name: "Second"))
        try store.setActive(id: second.id)
        XCTAssertEqual(store.activeServerID, second.id)

        try store.delete(id: second.id)
        XCTAssertEqual(store.activeServerID, first.id, "deleting the active server selects the first remaining one")
        XCTAssertThrowsError(try store.delete(id: second.id), "deleting an unknown id throws")
    }

    func testDeleteLastConnectionClearsSelection() throws {
        let store = ConnectionStore(directory: directory)
        let only = try store.save(makeRecord(name: "Only"))
        try store.delete(id: only.id)
        XCTAssertTrue(store.servers.isEmpty)
        XCTAssertNil(store.activeServerID, "no servers left means no selection, which shows the first-launch form")

        let reopened = ConnectionStore(directory: directory)
        XCTAssertTrue(reopened.servers.isEmpty)
    }

    func testSetActiveRequiresExistingServer() throws {
        let store = ConnectionStore(directory: directory)
        XCTAssertThrowsError(try store.setActive(id: UUID()))
        let saved = try store.save(makeRecord(name: "Only"))
        try store.setActive(id: saved.id)
        XCTAssertEqual(store.activeServer?.id, saved.id)
    }

    func testUnreadableFileIsKeptAsideAndStoreStartsEmpty() throws {
        let store = ConnectionStore(directory: directory)
        _ = try store.save(makeRecord(name: "Old"))
        let fileURL = directory.appendingPathComponent("connections.json")
        try Data("not json at all".utf8).write(to: fileURL)

        let reopened = ConnectionStore(directory: directory)
        XCTAssertTrue(reopened.servers.isEmpty, "an unreadable store starts empty instead of crashing")

        let backup = directory.appendingPathComponent("connections.corrupt.json")
        XCTAssertTrue(
            (try? Data(contentsOf: backup)) != nil,
            "the unreadable file is kept aside so nothing is silently lost"
        )
    }

    /// Blocks the store file path by placing a directory where the JSON
    /// file would be written; every write to the store then fails.
    private func makeBlockedStore() throws -> ConnectionStore {
        let storeFile = directory.appendingPathComponent("connections.json")
        try FileManager.default.createDirectory(at: storeFile, withIntermediateDirectories: true)
        return ConnectionStore(directory: directory)
    }

    func testSaveReportsPersistenceFailureAndKeepsMemoryState() throws {
        let store = try makeBlockedStore()
        XCTAssertThrowsError(try store.save(makeRecord(name: "First"))) { error in
            guard case ConnectionStore.ConnectionStoreError.persistenceFailed = error else {
                return XCTFail("expected persistenceFailed, got \(error)")
            }
        }
        XCTAssertTrue(store.servers.isEmpty, "a failed write must not leave a record that only exists in memory")
    }

    func testSecondSaveReportsFailureAndKeepsPreviousState() throws {
        // Start healthy, then block the file between mutations.
        let store = ConnectionStore(directory: directory)
        let first = try store.save(makeRecord(name: "First"))
        let storeFile = directory.appendingPathComponent("connections.json")
        try FileManager.default.removeItem(at: storeFile)
        try FileManager.default.createDirectory(at: storeFile, withIntermediateDirectories: true)

        XCTAssertThrowsError(try store.save(makeRecord(name: "Second")))
        XCTAssertEqual(store.servers, [first], "memory keeps the last successfully persisted state")
        XCTAssertThrowsError(try store.delete(id: first.id), "delete fails the same way")
        XCTAssertEqual(store.servers, [first], "delete does not change memory when the write fails")
        XCTAssertThrowsError(try store.setActive(id: first.id), "setActive fails the same way")
        XCTAssertEqual(store.servers, [first])
    }

    func testAddSelectsActiveInOneWrite() throws {
        let store = ConnectionStore(directory: directory)
        let older = try store.save(makeRecord(name: "Older"))
        try store.setActive(id: older.id)

        let added = try store.add(makeRecord(name: "New"))
        XCTAssertEqual(store.servers.map(\.name), ["Older", "New"])
        XCTAssertEqual(store.activeServerID, added.id, "add selects the new record as the active server")

        // The selection survives a reload, proving it was persisted
        // together with the record in the same write.
        let reopened = ConnectionStore(directory: directory)
        XCTAssertEqual(reopened.activeServerID, added.id)
    }

    func testAddReportsPersistenceFailureAndKeepsMemoryState() throws {
        let store = try makeBlockedStore()
        XCTAssertThrowsError(try store.add(makeRecord(name: "First"))) { error in
            guard case ConnectionStore.ConnectionStoreError.persistenceFailed = error else {
                return XCTFail("expected persistenceFailed, got \(error)")
            }
        }
        XCTAssertTrue(store.servers.isEmpty)
        XCTAssertNil(store.activeServerID, "no selection is left behind either")
    }

    /// The reserved `kind=conductor` record keeps its relay path prefix and
    /// the kind itself across the write entry and a reload (design §6.1).
    /// A direct record still rejects a path in the same store.
    func testConductorRecordKeepsKindAndPrefixAcrossReopen() throws {
        let store = ConnectionStore(directory: directory)
        var record = makeRecord(name: "Relay", baseURL: "https://relay.example.com/p/abc123/")
        record.kind = .conductor
        record.authKind = .accountToken
        let saved = try store.save(record)
        XCTAssertEqual(saved.kind, .conductor)
        XCTAssertEqual(saved.baseURL, "https://relay.example.com/p/abc123", "the relay prefix survives normalization")

        let reopened = ConnectionStore(directory: directory)
        let loaded = try XCTUnwrap(reopened.servers.first)
        XCTAssertEqual(loaded.kind, .conductor)
        XCTAssertEqual(loaded.baseURL, "https://relay.example.com/p/abc123")

        var misdirect = makeRecord(name: "Bad", baseURL: "http://host:4099/api")
        misdirect.kind = .direct
        XCTAssertThrowsError(try store.save(misdirect), "a direct record never carries a path")
    }

    /// The store file spells the selection field `activeConnectionID` and
    /// every record carries `kind`, matching the design's local field table
    /// (§6.1); a file written in that shape loads back unchanged.
    func testStoreFileUsesTheDesignFieldNames() throws {
        let store = ConnectionStore(directory: directory)
        // `add` writes the record together with the active selection, so
        // the selection key is present (a nil selection is omitted).
        let saved = try store.add(makeRecord(name: "Lab"))

        let fileURL = directory.appendingPathComponent("connections.json")
        let raw = try XCTUnwrap(String(data: Data(contentsOf: fileURL), encoding: .utf8))
        XCTAssertTrue(raw.contains(#""activeConnectionID""#), "the selection key follows the design field table")
        XCTAssertTrue(raw.contains(#""servers""#))
        XCTAssertTrue(raw.contains(#""kind""#), "each record names its connection kind")

        // A hand-written file in the same shape loads without repair.
        let handcrafted = """
        {
          "servers" : [
            {
              "authKind" : "account_token",
              "baseURL" : "https://relay.example.com/p/abc123",
              "createdAt" : "2026-11-23T00:00:00Z",
              "id" : "\(saved.id)",
              "kind" : "conductor",
              "name" : "Relay",
              "username" : ""
            }
          ],
          "activeConnectionID" : "\(saved.id)"
        }
        """
        try Data(handcrafted.utf8).write(to: fileURL)
        let reopened = ConnectionStore(directory: directory)
        let loaded = try XCTUnwrap(reopened.servers.first)
        XCTAssertEqual(loaded.kind, .conductor)
        XCTAssertEqual(loaded.authKind, .accountToken)
        XCTAssertEqual(loaded.baseURL, "https://relay.example.com/p/abc123")
        XCTAssertEqual(reopened.activeServerID, saved.id)
    }
}

/// Conductor service records (`remoteServiceID != nil`) keep the
/// `/p/{service_id}` base shape; their validation is a separate rule set
/// in the same write entry (design §8).
extension ConnectionStoreTests {
    private func makeRemoteRecord(
        baseURL: String,
        serviceID: String = "5ef50000-0000-4000-8000-000000000001",
        name: String = "Studio"
    ) -> ServerConnection {
        ServerConnection(
            id: UUID(),
            kind: .conductor,
            name: name,
            baseURL: baseURL,
            authKind: .token,
            username: "",
            createdAt: Date(),
            remoteServiceID: serviceID
        )
    }

    func testSaveRemoteServiceKeepsThePrefixBase() throws {
        let store = ConnectionStore(directory: directory)
        let saved = try store.save(makeRemoteRecord(
            baseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001/"
        ))
        XCTAssertEqual(
            saved.baseURL,
            "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001",
            "the service base is stored canonically"
        )
        XCTAssertEqual(saved.remoteServiceID, "5ef50000-0000-4000-8000-000000000001")

        let reopened = ConnectionStore(directory: directory)
        XCTAssertEqual(reopened.servers.first?.remoteServiceID, saved.remoteServiceID, "the marker survives the reload")
    }

    func testSaveRemoteServiceRejectsForeignBaseShapes() throws {
        let store = ConnectionStore(directory: directory)
        XCTAssertThrowsError(try store.save(makeRemoteRecord(baseURL: "https://conductor.example.com"))) { error in
            guard case ConnectionStore.ConnectionStoreError.invalidRecord = error else {
                XCTFail("unexpected error: \(error)")
                return
            }
        }
        XCTAssertThrowsError(try store.save(makeRemoteRecord(
            baseURL: "https://conductor.example.com/p/ffffffff-0000-4000-8000-000000000001"
        )), "a base pointing at another service id is a broken record")
    }

    func testEmptyRemoteMarkerBehavesLikeALocalRecord() throws {
        let store = ConnectionStore(directory: directory)
        let saved = try store.save(makeRemoteRecord(baseURL: "http://192.168.1.5:4099", serviceID: "  "))
        XCTAssertNil(saved.remoteServiceID, "an empty marker is no marker")
        XCTAssertEqual(saved.baseURL, "http://192.168.1.5:4099")
    }
}

/// The bulk write entries the conductor account flows use: removal is
/// all-or-nothing, and the rollback partner puts the snapshot back.
extension ConnectionStoreTests {
    private func setDirectoryWritable(_ writable: Bool) throws {
        try FileManager.default.setAttributes(
            [.posixPermissions: writable ? 0o755 : 0o555],
            ofItemAtPath: directory.path
        )
    }

    func testDeleteRecordsIsAllOrNothing() throws {
        let store = ConnectionStore(directory: directory)
        let local = try store.save(makeRecord(name: "local"))
        // `add` selects the added record (the real app flow), so the
        // active record is one of the removed ones here.
        let remoteA = try store.add(makeRemoteRecord(
            baseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001"
        ))
        let remoteB = try store.add(makeRemoteRecord(
            baseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000009",
            serviceID: "5ef50000-0000-4000-8000-000000000009"
        ))

        try setDirectoryWritable(false)
        defer { try? setDirectoryWritable(true) }
        XCTAssertThrowsError(try store.deleteRecords(ids: [remoteA.id, remoteB.id]))
        try setDirectoryWritable(true)

        XCTAssertEqual(store.servers.map(\.id), [local.id, remoteA.id, remoteB.id], "a failed write leaves every record in place")
        XCTAssertEqual(store.activeServerID, remoteB.id, "the selection is unchanged too")
    }

    func testRestoreRecordsPutsTheSnapshotBack() throws {
        let store = ConnectionStore(directory: directory)
        let local = try store.save(makeRecord(name: "local"))
        let remoteA = try store.add(makeRemoteRecord(
            baseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001"
        ))
        let remoteB = try store.add(makeRemoteRecord(
            baseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000009",
            serviceID: "5ef50000-0000-4000-8000-000000000009"
        ))
        let snapshot = store.servers

        try store.deleteRecords(ids: [remoteA.id, remoteB.id])
        XCTAssertEqual(store.servers.map(\.id), [local.id])
        XCTAssertEqual(store.activeServerID, local.id, "removing the active record selects the first remaining one")

        try store.restoreRecords([remoteA, remoteB])
        XCTAssertEqual(store.servers, snapshot, "the rollback restores the exact records")

        // The next removal+restore round carries the snapshot's selection:
        // the active service the snapshot was taken with comes back.
        try store.deleteRecords(ids: [remoteA.id, remoteB.id])
        try store.restoreRecords([remoteA, remoteB], previousActiveServerID: remoteB.id)
        XCTAssertEqual(store.servers, snapshot)
        XCTAssertEqual(store.activeServerID, remoteB.id, "the snapshot's active record is selected again")
    }

    func testDeleteRecordsIgnoresUnknownIds() throws {
        let store = ConnectionStore(directory: directory)
        let local = try store.save(makeRecord(name: "local"))
        try store.deleteRecords(ids: [UUID()])
        XCTAssertEqual(store.servers.map(\.id), [local.id], "unknown ids are skipped without error")
    }
}
