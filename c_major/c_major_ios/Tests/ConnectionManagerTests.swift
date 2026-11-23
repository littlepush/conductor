import Combine
import XCTest
@testable import c_major_ios

@MainActor
final class ConnectionManagerTests: XCTestCase {
    private var directory: URL!
    private var manager: ConnectionManager!

    override func setUp() async throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-manager-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        manager = makeManager()
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: directory)
    }

    private func makeManager() -> ConnectionManager {
        ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
        )
    }

    private func makeRecord(authKind: AuthKind = .none) -> ServerConnection {
        ServerConnection(
            id: UUID(),
            name: "Test",
            baseURL: "http://192.168.1.5:4099",
            authKind: authKind,
            username: authKind == .basic ? "alice" : "",
            createdAt: Date()
        )
    }

    func testAddWithoutCredentialSavesRecordAndSelectsIt() throws {
        let record = makeRecord()
        try manager.addConnection(record, credential: nil)
        let stored = manager.servers.first
        XCTAssertNotNil(stored)
        // The stored record is the normalized one (the store also truncates
        // the creation time to the whole seconds the file holds), so the
        // field values — not object identity — are what the test checks.
        XCTAssertEqual(stored?.name, "Test")
        XCTAssertEqual(stored?.baseURL, "http://192.168.1.5:4099")
        XCTAssertEqual(stored?.authKind, AuthKind.none)
        XCTAssertEqual(manager.activeServer?.id, record.id, "a new connection becomes the active server")
        XCTAssertNil(manager.credentials.read(for: record.id))
    }

    func testAddWithTokenStoresCredential() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok")
    }

    /// The reserved `accountToken` kind (for the future `kind=conductor`
    /// records) flows through the same manager: credential stored, dropped
    /// when the kind changes away.
    func testAccountTokenKindStoresAndDropsItsCredential() throws {
        var record = makeRecord(authKind: .accountToken)
        record.kind = .conductor
        record.baseURL = "https://relay.example.com/p/abc123"
        try manager.addConnection(record, credential: "acc")
        XCTAssertEqual(manager.credentials.read(for: record.id), "acc")
        let stored = try XCTUnwrap(manager.servers.first { $0.id == record.id })
        let credential = manager.credential(for: stored)
        XCTAssertEqual(credential.authorizationHeader, "Bearer acc")

        record.authKind = .none
        try manager.updateConnection(record, credential: nil)
        XCTAssertNil(manager.credentials.read(for: record.id), "leaving the credential kinds drops the stored secret")
    }

    func testAddWithoutRequiredCredentialFailsCleanly() throws {
        let record = makeRecord(authKind: .basic)
        XCTAssertThrowsError(try manager.addConnection(record, credential: nil)) { error in
            guard error is ConnectionManager.ConnectionManagerError else {
                return XCTFail("expected missingCredential, got \(error)")
            }
        }
        XCTAssertTrue(manager.servers.isEmpty, "no half-written record is left behind")
        XCTAssertNil(manager.credentials.read(for: record.id))
    }

    func testUpdateDropsCredentialWhenAuthKindChangesToNone() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        var edited = record
        edited.authKind = .none
        try manager.updateConnection(edited, credential: nil)
        XCTAssertNil(manager.credentials.read(for: record.id), "the stored token is deleted when the kind no longer needs one")
    }

    func testUpdateKeepsStoredCredentialWhenBlank() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        var edited = record
        edited.name = "Renamed"
        try manager.updateConnection(edited, credential: nil)
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok", "a blank credential field on edit keeps the stored token")
    }

    /// The write entry refuses an update that would leave a
    /// credential-needing record without a credential: switching from
    /// `none` with a blank credential field is rejected before anything is
    /// written (review round 2).
    func testUpdateRefusesSwitchToCredentialKindWithoutExplicitCredential() throws {
        let record = makeRecord(authKind: .none)
        try manager.addConnection(record, credential: nil)

        var switched = try XCTUnwrap(manager.servers.first { $0.id == record.id })
        switched.authKind = .token
        XCTAssertThrowsError(try manager.updateConnection(switched, credential: "")) { error in
            guard error is ConnectionManager.ConnectionManagerError else {
                return XCTFail("expected missingCredential, got \(error)")
            }
        }
        XCTAssertEqual(try XCTUnwrap(manager.servers.first { $0.id == record.id }).authKind, .none)
        XCTAssertNil(manager.credentials.read(for: record.id))
    }

    /// A stored secret belongs to its own kind: switching between two
    /// credential kinds with a blank credential field is refused, and both
    /// the record and the stored secret stay untouched.
    func testUpdateRefusesSwitchBetweenCredentialKindsWithBlankCredential() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        var switched = try XCTUnwrap(manager.servers.first { $0.id == record.id })
        switched.authKind = .basic
        switched.username = "alice"
        XCTAssertThrowsError(try manager.updateConnection(switched, credential: "")) { error in
            guard error is ConnectionManager.ConnectionManagerError else {
                return XCTFail("expected missingCredential, got \(error)")
            }
        }
        XCTAssertEqual(try XCTUnwrap(manager.servers.first { $0.id == record.id }).authKind, .token)
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok")
    }

    func testDeleteRemovesCredentialAndRecord() throws {
        let first = makeRecord(authKind: .token)
        try manager.addConnection(first, credential: "tok-1")
        let second = makeRecord(authKind: .basic)
        try manager.addConnection(second, credential: "pass-1")
        XCTAssertEqual(manager.activeServer?.id, second.id)

        try manager.deleteConnection(id: second.id)
        XCTAssertNil(manager.credentials.read(for: second.id))
        XCTAssertEqual(manager.activeServer?.id, first.id, "the selection falls back to the first remaining connection")
    }

    func testStoreChangesAreForwardedToObservers() throws {
        // Views observe the manager, so a store change must reach the
        // manager's objectWillChange — otherwise a first successful save
        // would leave the first-launch form on screen.
        var changeCount = 0
        let cancellable = manager.objectWillChange.sink { _ in changeCount += 1 }
        defer { cancellable.cancel() }

        let record = makeRecord()
        try manager.addConnection(record, credential: nil)
        XCTAssertGreaterThanOrEqual(changeCount, 1, "saving a connection publishes a change")

        changeCount = 0
        try manager.deleteConnection(id: record.id)
        XCTAssertGreaterThanOrEqual(changeCount, 1, "deleting a connection publishes a change")

        changeCount = 0
        try manager.addConnection(makeRecord(), credential: nil)
        let activeID = try XCTUnwrap(manager.activeServer?.id)
        try manager.selectActive(id: activeID)
        XCTAssertGreaterThanOrEqual(changeCount, 1, "selecting the active server publishes a change")
    }

    func testAddConnectionReportsPersistenceFailureAndWritesNothing() throws {
        // Block the store file path so the record write fails; the
        // credential must not survive either.
        let storeFile = directory.appendingPathComponent("connections.json")
        try FileManager.default.createDirectory(at: storeFile, withIntermediateDirectories: true)

        let record = makeRecord(authKind: .token)
        XCTAssertThrowsError(try manager.addConnection(record, credential: "tok"))
        XCTAssertTrue(manager.servers.isEmpty, "no record is left behind when the store cannot be written")
        XCTAssertNil(manager.credentials.read(for: record.id), "no credential is left behind either")
    }

    func testDeleteFailureRestoresCredentialAndKeepsRecord() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        // Block the store file so the record delete fails after the
        // credential was already removed.
        let storeFile = directory.appendingPathComponent("connections.json")
        try FileManager.default.removeItem(at: storeFile)
        try FileManager.default.createDirectory(at: storeFile, withIntermediateDirectories: true)

        XCTAssertThrowsError(try manager.deleteConnection(id: record.id))
        XCTAssertEqual(manager.servers.count, 1, "the original record stays when the delete fails")
        XCTAssertEqual(manager.servers[0].id, record.id)
        XCTAssertEqual(
            manager.credentials.read(for: record.id),
            "tok",
            "the stored credential is restored, leaving the original connection usable"
        )
    }
}
