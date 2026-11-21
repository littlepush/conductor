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
}
